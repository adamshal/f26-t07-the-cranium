"""USB lifecycle against synthetic sysfs/proc; never access a real device."""
import importlib.util
from pathlib import Path
import os
import stat
import subprocess
import tempfile
import types
import unittest

spec = importlib.util.spec_from_file_location('storage_guard', Path(__file__).parent / 'pi/storage.py')
storage = importlib.util.module_from_spec(spec);spec.loader.exec_module(storage)


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name);self.calls = []
        self.write('proc/self/mountinfo', '1 0 179:2 / / rw - ext4 /dev/mmcblk0p2 rw\n')
        self.write('proc/swaps', 'Filename Type Size Used Priority\n')
        self.disk('sda', '1-1.3', 8, ['1', '2'])
        self.mount('8:1', '/media/pi/EFI');self.mount('8:2', '/media/pi/MUSIC\\040A')

    def write(self, path, text):
        p = self.root / path;p.parent.mkdir(parents=True, exist_ok=True);p.write_text(text);return p

    def disk(self, name, usb, major, parts):
        parent = self.root / 'sys/devices/platform/usb1/1-1' / usb
        parent.mkdir(parents=True, exist_ok=True);(parent/'idVendor').write_text('1234');(parent/'bDeviceClass').write_text('00')
        disk = parent / ('host-'+name) / 'block' / name;disk.mkdir(parents=True, exist_ok=True)
        (disk/'diskseq').write_text(str(major+10));(disk/'dev').write_text(f'{major}:0')
        for suffix in ['', *parts]:
            node = disk if not suffix else disk/(name+suffix);node.mkdir(exist_ok=True)
            if suffix:(node/'partition').write_text(suffix);(node/'dev').write_text(f'{major}:{suffix}')
            (node/'holders').mkdir(exist_ok=True)
            link=self.root/'sys/class/block'/(name+suffix);link.parent.mkdir(parents=True,exist_ok=True);link.symlink_to(node)

    def mount(self, dev, path, mode='ro'):
        with (self.root/'proc/self/mountinfo').open('a') as stream:stream.write(f'2 1 {dev} / {path} {mode} - exfat /dev/test {mode}\n')

    def remove_mount(self, dev):
        p=self.root/'proc/self/mountinfo';p.write_text('\n'.join(line for line in p.read_text().splitlines() if line.split()[2]!=dev)+'\n')

    def run(self, *args, **kwargs):
        # unittest uses run(result); keep its runner distinct from the fake command.
        return super().run(*args, **kwargs)

    def command(self, args, **kwargs):
        self.calls.append(args);self.assertEqual(kwargs['timeout'],15)
        name=args[args.index('--block-device')+1].split('/')[-1]
        if args[1]=='unmount':
            self.remove_mount((self.root/'sys/class/block'/name/'dev').read_text())
        elif args[1]=='power-off':
            disk=(self.root/'sys/class/block'/name).resolve()
            for p in (self.root/'sys/class/block').iterdir():
                if p.resolve()==disk or p.resolve().parent==disk:p.unlink()
        else:self.fail('Unexpected command')
        return subprocess.CompletedProcess(args,0,'','')

    def eject(self, command=None):
        return storage.remove(self.root,'/dev/sda2','/media/pi/MUSIC A',run=command or self.command,sleep=lambda _:None)

    def test_whole_drive_eject_unmounts_all_partitions_then_detaches(self):
        result=self.eject();self.assertEqual(result['status'],'safe')
        self.assertEqual([a[1] for a in self.calls],['unmount','unmount','power-off'])
        self.assertEqual({self.calls[0][3],self.calls[1][3]},{'/dev/sda1','/dev/sda2'})
        self.assertEqual(self.calls[-1][3],'/dev/sda')
        self.assertTrue(all('--force' not in a and '-l' not in a for a in self.calls))

    def test_busy_sibling_aborts_without_detaching_or_claiming_success(self):
        def command(args,**kwargs):
            self.calls.append(args);return subprocess.CompletedProcess(args,1,'','busy')
        with self.assertRaisesRegex(storage.Refused,'still in use'):self.eject(command)
        self.assertEqual(len(self.calls),1)

    def test_successful_exit_without_actual_unmount_is_failure(self):
        def command(args,**kwargs):return subprocess.CompletedProcess(args,0,'','')
        with self.assertRaisesRegex(storage.Refused,'still mounted'):self.eject(command)

    def test_system_mount_is_rejected_before_any_command(self):
        self.mount('8:1','/boot/firmware')
        with self.assertRaisesRegex(storage.Refused,'System storage'):self.eject()
        self.assertEqual(self.calls,[])

    def test_swap_and_device_mapper_holders_are_rejected(self):
        self.write('proc/swaps','Filename Type Size Used Priority\n/dev/sda1 partition 1 0 0\n')
        with self.assertRaisesRegex(storage.Refused,'used by the system'):self.eject()
        self.write('proc/swaps','Filename Type Size Used Priority\n')
        self.write('sys/class/block/sda2/holders/dm-0','holder')
        with self.assertRaisesRegex(storage.Refused,'active storage user'):self.eject()
        self.assertEqual(self.calls,[])

    def test_shutdown_unmounts_all_drives_and_never_itself_calls_poweroff(self):
        self.disk('sdb','1-1.4',9,['1']);self.mount('9:1','/media/pi/SECOND')
        result=storage.remove(self.root,shutdown=True,run=self.command)
        self.assertEqual(result,{'status':'safe','operation':'shutdown-usb','drives':2})
        self.assertEqual(len(self.calls),3);self.assertTrue(all(a[1]=='unmount' for a in self.calls))

    def test_shutdown_without_usb_is_safe_without_commands(self):
        for node in (self.root/'sys/class/block').iterdir():node.unlink()
        result=storage.remove(self.root,shutdown=True,run=self.command)
        self.assertEqual(result['drives'],0);self.assertEqual(self.calls,[])

    def test_new_usb_during_shutdown_is_not_silently_omitted(self):
        def command(args,**kwargs):
            result=self.command(args,**kwargs)
            if not (self.root/'sys/class/block/sdb').exists():self.disk('sdb','1-1.4',9,['1'])
            return result
        with self.assertRaisesRegex(storage.Refused,'connections changed'):storage.remove(self.root,shutdown=True,run=command)

    def test_reused_device_name_does_not_eject_replacement(self):
        def command(args,**kwargs):
            result=self.command(args,**kwargs);(self.root/'sys/class/block/sda/diskseq').write_text('999');return result
        with self.assertRaisesRegex(storage.Refused,'connection changed'):self.eject(command)
        self.assertEqual(len(self.calls),1)

    def test_duplicate_mounts_and_bad_paths_are_refused(self):
        self.mount('8:2','/media/pi/OTHER')
        with self.assertRaisesRegex(storage.Refused,'multiple active mount'):self.eject()
        for path in ['/','/boot','/media/pi/../..']:
            with self.assertRaises(storage.Refused):storage.remove(self.root,'/dev/sda2',path,run=self.command)
        self.assertEqual(self.calls,[])

    def test_shared_reader_refuses_single_drive_detach_but_shutdown_unmounts_all(self):
        self.disk('sdb','1-1.3',9,['1']);self.mount('9:1','/media/pi/OTHER')
        with self.assertRaisesRegex(storage.Refused,'multiple drives'):self.eject()
        self.assertEqual(self.calls,[])
        self.assertEqual(storage.remove(self.root,shutdown=True,run=self.command)['drives'],2)
        self.assertTrue(all(a[1]=='unmount' for a in self.calls))

    def test_detach_timeout_and_unconfirmed_disappearance_are_failures(self):
        def command(args,**kwargs):
            if args[1]=='power-off':raise subprocess.TimeoutExpired(args,15)
            return self.command(args,**kwargs)
        with self.assertRaisesRegex(storage.Refused,'did not finish'):self.eject(command)
        # Restore mount state for a second attempt with a dishonest success.
        self.mount('8:2','/media/pi/MUSIC\\040A')
        def no_detach(args,**kwargs):
            return subprocess.CompletedProcess(args,0,'','') if args[1]=='power-off' else self.command(args,**kwargs)
        with self.assertRaisesRegex(storage.Refused,'not confirmed'):self.eject(no_detach)

    def test_remount_during_shutdown_is_detected(self):
        def command(args,**kwargs):
            result=self.command(args,**kwargs)
            if args[3]=='/dev/sda1':self.mount('8:2','/media/pi/MUSIC\\040A')
            return result
        with self.assertRaisesRegex(storage.Refused,'still mounted'):storage.remove(self.root,shutdown=True,run=command)

    def test_write_lock_only_uses_read_descriptor_and_verifies_kernel_flag(self):
        events=[];flag=[0]
        def opener(path,mode):events.append(('open',path,mode));return 17
        def ioctl(fd,command,value,*args):
            events.append(('ioctl',command))
            if command==storage.BLKROGET:value[0]=flag[0]
            elif command==storage.BLKROSET:flag[0]=value[0]
            else:self.fail('Unexpected ioctl')
        fstat=lambda _:types.SimpleNamespace(st_mode=stat.S_IFBLK,st_rdev=os.makedev(8,2))
        self.assertEqual(storage.set_read_only(self.root,'/dev/sda2',opener,ioctl,lambda fd:events.append(('close',fd)),fstat)['status'],'locked')
        self.assertEqual(events[0][2],os.O_RDONLY|os.O_CLOEXEC);self.assertEqual(flag[0],1)
        self.assertEqual(events[-1],('close',17));events.clear()
        storage.set_read_only(self.root,'/dev/sda2',opener,ioctl,lambda _:None,fstat)
        self.assertNotIn(('ioctl',storage.BLKROSET),events)

    def test_write_lock_never_changes_a_writable_mounted_drive(self):
        self.mount('8:2','/media/pi/WRITABLE','rw')
        with self.assertRaisesRegex(storage.Refused,'mounted writable'):storage.set_read_only(self.root,'/dev/sda2',opener=lambda *_:self.fail('Must not open'))

    def test_lock_refuses_a_replaced_block_node_or_unverified_flag(self):
        def opener(*_):return 17
        with self.assertRaisesRegex(storage.Refused,'identity changed'):
            storage.set_read_only(self.root,'/dev/sda2',opener,lambda *_:None,lambda _:None,
                lambda _:types.SimpleNamespace(st_mode=stat.S_IFREG,st_rdev=0))
        with self.assertRaisesRegex(storage.Refused,'could not be verified'):
            storage.set_read_only(self.root,'/dev/sda2',opener,lambda *_:None,lambda _:None,
                lambda _:types.SimpleNamespace(st_mode=stat.S_IFBLK,st_rdev=os.makedev(8,2)))

    def test_non_usb_missing_disk_identity_and_malformed_mount_state_fail_closed(self):
        (self.root/'sys/class/block/sda/diskseq').write_text('unknown')
        with self.assertRaises(storage.Refused):self.eject()
        self.write('proc/self/mountinfo','broken\n')
        with self.assertRaises(storage.Refused):storage.remove(self.root,shutdown=True,run=self.command)
        self.assertEqual(self.calls,[])

    def test_mount_audit_checks_actual_filesystem_and_kernel_flags(self):
        spec=importlib.util.spec_from_file_location('media_audit',Path(__file__).parent/'pi/media.py')
        media=importlib.util.module_from_spec(spec);spec.loader.exec_module(media)
        for name in ['sda','sda1','sda2']:self.write('sys/class/block/'+name+'/ro','1')
        rows=media.mount_snapshot(storage,self.root)
        self.assertEqual(len(rows),2);self.assertTrue(all(r['protected'] for r in rows))
        self.write('sys/class/block/sda2/ro','0')
        rows=media.mount_snapshot(storage,self.root)
        self.assertFalse(next(r for r in rows if r['device']=='/dev/sda2')['protected'])

    def test_update_boot_guard_blocks_old_recovery_and_only_removes_owned_marker(self):
        volume=self.root/'boot';(volume/'CNUPDATE').mkdir(parents=True)
        storage.stage_boot_guard(volume,'source');marker=volume/'cranium-no-usb-recovery'
        self.assertTrue(marker.exists());storage.stage_boot_guard(volume,'replacement')
        storage.finish_boot_guard(volume);self.assertFalse(marker.exists())
        marker.write_text('developer override')
        (volume/'CNUPDATE/storage-boot-guard.json').unlink()
        storage.stage_boot_guard(volume,'source');storage.finish_boot_guard(volume)
        self.assertEqual(marker.read_text(),'developer override')

    def test_extensionless_installed_helper_loads_before_mounting(self):
        spec=importlib.util.spec_from_file_location('media_loader',Path(__file__).parent/'pi/media.py')
        media=importlib.util.module_from_spec(spec);spec.loader.exec_module(media)
        helper=self.root/'cranium-storage';helper.write_bytes((Path(__file__).parent/'pi/storage.py').read_bytes())
        self.assertTrue(callable(media.load_storage_helper(helper).remove))
        with self.assertRaises(FileNotFoundError):media.load_storage_helper(self.root/'missing')

    def test_malformed_boot_guard_metadata_keeps_protection_without_breaking_install(self):
        volume=self.root/'boot';(volume/'CNUPDATE').mkdir(parents=True)
        storage.stage_boot_guard(volume,'source');state=volume/'CNUPDATE/storage-boot-guard.json'
        for text in ['broken','[]','false']:
            state.write_text(text);storage.finish_boot_guard(volume)
            self.assertTrue((volume/'cranium-no-usb-recovery').exists())

    def test_modified_boot_guard_is_preserved(self):
        volume=self.root/'boot';(volume/'CNUPDATE').mkdir(parents=True)
        storage.stage_boot_guard(volume,'source');marker=volume/'cranium-no-usb-recovery';marker.write_text('manual change')
        storage.finish_boot_guard(volume);self.assertEqual(marker.read_text(),'manual change')


if __name__=='__main__':unittest.main()
