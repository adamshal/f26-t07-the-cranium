#!/usr/bin/python3
"""One automounter per session; keep removable USB music working."""
import fcntl
import importlib.util
import json
import time
import os
from pathlib import Path
import shutil
import signal
import subprocess


POLICY = 'device_config:\n  - options: [ro, nosuid, nodev, noexec]\n'


def command(find=shutil.which, config=None):
    if executable := find('udiskie'):
        return [executable, '--no-tray', '--no-notify', '--no-file-manager', '--no-password-prompt', '--config', str(config or Path.home() / '.config/cranium/udiskie-readonly.yml')]
    raise RuntimeError('udiskie is required for protected USB mounting. No writable fallback was started.')


def mount_snapshot(storage, root=Path('/')):
    rows=[]
    for target in storage.usb_drives(root):
        for mount in storage.related_mounts(root,target):
            name=next(n for n,number in target['nodes'].items() if number==mount['dev'])
            try:kernel=(root/'sys/class/block'/name/'ro').read_text().strip()=='1'
            except OSError:kernel=False
            readonly='ro' in mount['options']
            rows.append({'disk':target['disk'],'disk_sequence':target['sequence'],
                         'device':'/dev/'+name,'mount':mount['path'],
                         'filesystem_read_only':readonly,'kernel_read_only':kernel,
                         'protected':readonly and kernel})
    return rows


def load_storage_helper(helper=None):
    if helper is None:
        helper=Path(__file__).with_name('cranium-storage')
        if not helper.exists():helper=Path(__file__).with_name('storage.py')
    from importlib.machinery import SourceFileLoader
    spec=importlib.util.spec_from_loader('media_storage',SourceFileLoader('media_storage',str(helper)))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


def main():
    runtime = Path(os.environ['XDG_RUNTIME_DIR'])
    state = Path.home() / '.local/state/cranium'
    state.mkdir(parents=True, exist_ok=True)
    config=Path.home() / '.config/cranium/udiskie-readonly.yml'
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(POLICY)
    with (runtime / 'cranium-media.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        path = state / 'media.log'
        if path.exists() and path.stat().st_size > 1_000_000:
            path.replace(path.with_suffix('.previous.log'))
        with path.open('a') as log:
            storage=load_storage_helper()
            child = subprocess.Popen(command(config=config), stdout=log, stderr=log)
            def stop(_signum, _frame):
                child.terminate()
            signal.signal(signal.SIGTERM, stop)
            signal.signal(signal.SIGINT, stop)
            previous=None
            while child.poll() is None:
                try:snapshot={'mounts':mount_snapshot(storage)}
                except (OSError,ValueError,storage.Refused) as error:snapshot={'status':'unverified','message':str(error)}
                encoded=json.dumps(snapshot,sort_keys=True)
                if encoded!=previous:
                    try:storage.log_event(snapshot,state/'usb-mounts.jsonl')
                    except OSError:pass
                    previous=encoded
                time.sleep(1)
            raise SystemExit(child.wait())


if __name__ == '__main__':
    main()
