"""Bounded procfs diagnostics without a device or command invocation."""
import importlib.util
import io
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('diagnostics',Path(__file__).parent/'pi/diag.py')
diag=importlib.util.module_from_spec(spec);spec.loader.exec_module(diag)


class DiagnosticsTests(unittest.TestCase):
    def test_mount_snapshot_reads_nonseekable_procfs_and_stays_bounded(self):
        class Proc(io.BytesIO):
            def seek(self,*args):raise io.UnsupportedOperation('procfs cannot seek to end')
        data=b'1 0 8:1 / /media/pi/MUSIC ro - exfat /dev/sda1 ro\n'*1000
        def opened(path,*args,**kwargs):
            if str(path)=='/proc/self/mountinfo':return Proc(data)
            raise FileNotFoundError(str(path))
        with patch.object(diag.Path,'open',opened),patch.object(diag.Path,'glob',return_value=[]),\
                patch.object(diag.subprocess,'run',return_value=subprocess.CompletedProcess([],0,'','')):
            evidence=diag.capture()
        self.assertEqual(evidence['mounts'],data[:32768].decode())
