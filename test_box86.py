import tempfile, unittest, sys, subprocess
from pathlib import Path
from unittest.mock import patch
from box86 import discover_vms, vm_directory, FloppyConfig, drive_for, fields, SECTION
from emulator_profiles import ExternalSession, DEFAULTS

CFG='''[Machine]
machine = ibmat
[Hard disks]
hdd_01_fn = installed.vhd
[Floppy and CD-ROM drives]
fdd_01_type = 525_2hd
fdd_01_fn = original.img
fdd_01_image_history_01 = original.img
fdd_02_fn = old-b.img
fdd_03_host_device = /dev/fd0
cdrom_01_type = test
'''
class BoxTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.root=Path(self.tmp.name).resolve()
        self.vm=self.root/'Virtual Machines'/'IBM PCAT 5170'; self.vm.mkdir(parents=True); self.cfg=self.vm/'86box.cfg'; self.cfg.write_bytes(CFG.encode()); self.hdd=self.vm/'installed.vhd'; self.hdd.write_bytes(b'installed OS')
        self.archive=self.root/'archives'; self.archive.mkdir(); self.a=self.archive/'a.img'; self.a.write_bytes(bytes(360*1024)); self.b=self.archive/'b.img'; self.b.write_bytes(bytes(720*1024))
    def profile(self): return {'kind':'86Box','args':DEFAULTS['86Box'],'vm_dir':str(self.cfg),'auto_mount':True,'drive_types':['Auto','5.25" 720 KB']}
    def test_discovery_and_file_path(self):
        self.assertEqual(discover_vms([self.vm.parent]),[self.vm]); self.assertEqual(vm_directory(self.cfg),self.vm)
    def test_geometry(self):
        self.assertEqual(drive_for(self.a,'525_2hd'),'525_2hd'); self.assertEqual(drive_for(self.a,'none'),'525_2dd')
        self.assertEqual(drive_for(self.b,'35_2dd'),'35_2dd'); self.assertEqual(drive_for(self.b,'none','5.25" 720 KB'),'525_2qd')
        with self.assertRaises(ValueError): drive_for(self.b,'525_2dd')
    def test_mount_and_rollback_before_launch(self):
        with patch('emulator_profiles.executable',return_value='86Box'):
            s=ExternalSession([self.a,self.b],self.profile(),self.archive)
            try:
                t=self.cfg.read_text(); f=fields(t); sec=SECTION.casefold(); self.assertEqual(f[(sec,'fdd_01_type')],'525_2hd'); self.assertEqual(f[(sec,'fdd_02_type')],'525_2qd'); self.assertEqual(f[(sec,'fdd_01_fn')],s.copies[0].as_posix()); self.assertEqual(f[(sec,'fdd_02_fn')],s.copies[1].as_posix()); self.assertNotIn('original.img',t); self.assertNotIn('old-b.img',t); self.assertNotIn('host_device',t); self.assertEqual(f[('hard disks','hdd_01_fn')],'installed.vhd')
                self.assertEqual(s.argv,['86Box','-P',str(self.vm)]); self.assertTrue(s.floppy_config.backup.exists())
            finally: s.cleanup()
        self.assertEqual(self.cfg.read_bytes(),CFG.encode()); self.assertFalse(s.floppy_config.backup.exists())
    def test_session_exit_retains_vm_and_scrubs_media(self):
        with patch('emulator_profiles.executable',return_value='86Box'):
            s=ExternalSession([self.a],self.profile(),self.archive)
            try:
                # Real foreground child modifies both a working floppy and persistent VM state.
                s.argv=[sys.executable,'-c','from pathlib import Path; import sys; Path(sys.argv[1]).write_bytes(b"changed"); p=Path(sys.argv[2]); p.write_text(p.read_text()+"\\nfdd_01_image_history_01 = <usr_path>/temp.img\\n[New settings]\\nnew = 42\\n"); Path(sys.argv[3]).write_bytes(b"updated OS")',str(s.copies[0]),str(self.cfg),str(self.hdd)]
                s.launch(); self.assertEqual(s.process.wait(timeout=10),0); self.assertEqual(s.copies[0].read_bytes(),b'changed')
            finally: s.cleanup()
        self.assertEqual(self.a.read_bytes(),bytes(360*1024)); self.assertEqual(self.hdd.read_bytes(),b'updated OS'); t=self.cfg.read_text(); self.assertIn('new = 42',t); self.assertNotIn('fdd_01_fn',t); self.assertNotIn('image_history',t); self.assertNotIn('fdd_02_fn',t); self.assertFalse(s.root.exists()); self.assertFalse(s.floppy_config.backup.exists())
    def test_interrupted_session_blocks_overwrite(self):
        backup=self.cfg.with_name('86box.cfg.fae-backup'); backup.write_bytes(b'keep')
        with self.assertRaises(ValueError): FloppyConfig(self.vm,[self.a],['Auto','Auto'])
        self.assertEqual(backup.read_bytes(),b'keep'); self.assertEqual(self.cfg.read_bytes(),CFG.encode())
    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux VM ownership check')
    def test_recover_missing_session_folder_before_launch(self):
        old_session = self.root / 'floppy-explorer-ab123'
        missing = old_session / 'disk-1.img'
        backup = self.cfg.with_name('86box.cfg.fae-backup')
        backup.write_bytes(CFG.encode())
        current = CFG.replace('fdd_01_fn = original.img', f'fdd_01_fn = {missing.as_posix()}')
        current = current.replace('fdd_01_image_history_01 = original.img',
                                  f'fdd_01_image_history_01 = {missing.as_posix()}\n'
                                  'fdd_01_image_history_02 = /personal/disk-1.img')
        self.cfg.write_text(current + '\n[New settings]\nnew = 42\n')
        with patch('box86.tempfile.gettempdir', return_value=str(self.root)):
            with patch('box86.active_native_vm', return_value=True):
                with self.assertRaisesRegex(ValueError, 'already running'):
                    FloppyConfig(self.vm, [self.a], ['Auto', 'Auto'])
            old_session.mkdir()
            with self.assertRaisesRegex(ValueError, 'verify that the backup is stale'):
                FloppyConfig(self.vm, [self.a], ['Auto', 'Auto'])
            self.assertEqual(backup.read_bytes(), CFG.encode())
            self.assertIn(missing.as_posix(), self.cfg.read_text())
            old_session.rmdir()
            session = FloppyConfig(self.vm, [self.a], ['Auto', 'Auto'])
        session.finish(False)
        cleaned = self.cfg.read_text()
        self.assertNotIn(missing.as_posix(), cleaned)
        self.assertIn('/personal/disk-1.img', cleaned)
        self.assertIn('fdd_02_fn = old-b.img', cleaned)
        self.assertIn('new = 42', cleaned)
        self.assertEqual(self.hdd.read_bytes(), b'installed OS')
        self.assertFalse(backup.exists())

    def test_nonzero_guest_exit_releases_mount_backup(self):
        with patch('emulator_profiles.executable', return_value='86Box'):
            session = ExternalSession([self.a], self.profile(), self.archive)
        try:
            session.argv = [sys.executable, '-c', 'raise SystemExit(7)']
            session.launch()
            self.assertEqual(session.process.wait(timeout=10), 7)
            session.started -= 4
        finally:
            session.cleanup()
        self.assertFalse(session.floppy_config.backup.exists())
        self.assertFalse(session.root.exists())
        self.assertNotIn(str(session.copies[0]), self.cfg.read_text())

    def test_launch_failure_rollback(self):
        with patch('emulator_profiles.executable',return_value='86Box'), patch('emulator_profiles.subprocess.Popen',side_effect=OSError('launch failed')):
            s=ExternalSession([self.a],self.profile(),self.archive)
            try:
                with self.assertRaises(OSError): s.launch()
            finally: s.cleanup()
        self.assertEqual(self.cfg.read_bytes(),CFG.encode()); self.assertFalse(s.root.exists())

    def test_library_boot_rejects_wrong_drive_even_if_explicit(self):
        boot = self.archive / 'Dos5.0.img'
        boot.write_bytes(bytes(1440*1024))
        for selection in ('5.25" 1.2 MB', 'Keep configured drive', 'Auto'):
            with self.subTest(selection=selection):
                with self.assertRaisesRegex(ValueError, 'Drive A:'):
                    FloppyConfig(self.vm, [boot,self.a], [selection,'Auto'], strict=True)
                self.assertEqual(self.cfg.read_bytes(), CFG.encode())
                self.assertFalse(self.cfg.with_name('86box.cfg.fae-backup').exists())
        text = CFG.replace('fdd_01_type = 525_2hd','fdd_01_type = 35_2hd')
        self.cfg.write_text(text)
        session = FloppyConfig(self.vm, [boot,self.a], ['Auto','Auto'], strict=True)
        try:
            values = fields(self.cfg.read_text())
            self.assertEqual(values[(SECTION.casefold(),'fdd_01_type')], '35_2hd')
            self.assertEqual(values[(SECTION.casefold(),'fdd_02_type')], '525_2dd')
        finally:
            session.finish(False)
