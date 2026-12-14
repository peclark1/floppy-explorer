import os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from emulator_profiles import ExternalSession, validate_profile, DEFAULTS
from historical import configure_custom_cpm, CPM_PROFILES, profile_signature

class ProfilesTests(unittest.TestCase):
    def test_copy_and_launch(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'name with spaces.img'; p.write_bytes(b'original')
            with patch('emulator_profiles.executable',return_value=sys.executable):
                s=ExternalSession([p],{'kind':'Custom','args':['-c','import pathlib,sys; pathlib.Path(sys.argv[1]).write_bytes(b"changed")','{disk1}']})
                try:
                    s.launch(); self.assertEqual(s.process.wait(timeout=10),0); self.assertEqual(p.read_bytes(),b'original'); self.assertEqual(s.copies[0].read_bytes(),b'changed'); self.assertNotIn(str(p),s.argv)
                finally: s.cleanup()
                self.assertFalse(s.root.exists())
    def test_mame_arguments_and_imd(self):
        with tempfile.TemporaryDirectory() as d, patch('emulator_profiles.executable',return_value='mame'):
            a=Path(d)/'a.img'; b=Path(d)/'b.imd'; a.write_bytes(b'x'); b.write_bytes(b'y')
            s=ExternalSession([a,b],{'kind':'MAME','args':['ibm5170','-flop1','{disk1}','-flop2','{disk2}','-rompath','/roms with spaces']})
            try: self.assertEqual(s.argv[-1],'/roms with spaces'); self.assertEqual(s.copies[1].suffix,'.imd'); self.assertEqual(s.argv[3],str(s.copies[0])); self.assertEqual(s.argv[5],str(s.copies[1]))
            finally: s.cleanup()
    def test_simh_script(self):
        with tempfile.TemporaryDirectory() as d, patch('emulator_profiles.executable',return_value='altairz80'), patch('emulator_profiles.shutil.which',return_value='/usr/bin/gnome-terminal'):
            p=Path(d)/'a.img'; p.write_bytes(b'x'); s=ExternalSession([p],{'kind':'SIMH','args':['{script}'],'script':'attach dsk0 {disk1}\nboot dsk0'})
            try: self.assertEqual((s.root/'startup.ini').read_text(),'attach dsk0 disk-1.img\nboot dsk0\n'); self.assertNotIn(str(p),s.argv)
            finally: s.cleanup()
    def test_86box_private_vm(self):
        with tempfile.TemporaryDirectory() as d, patch('emulator_profiles.executable',return_value='86Box'):
            p=Path(d)/'a.img'; p.write_bytes(b'x'); s=ExternalSession([p],{'kind':'86Box','args':DEFAULTS['86Box']})
            try: self.assertEqual(s.argv,['86Box','-P',str(s.root)]); self.assertTrue(s.copies[0].is_relative_to(s.root))
            finally: s.cleanup()
    def test_invalid_placeholders(self):
        with tempfile.TemporaryDirectory() as d, patch('emulator_profiles.executable',return_value='mame'):
            p=Path(d)/'a.img'; p.write_bytes(b'x')
            with self.assertRaises(ValueError): ExternalSession([p],{'kind':'MAME','args':['ibm5170','-flop1','{disk1}','-flop2','{disk2}']})
        with self.assertRaises(ValueError): validate_profile({'kind':'Custom','args':'abc'})
    def test_custom_profile_validation_and_signature(self):
        config={'test':{'tracks':77,'sectors':26,'sector_size':128,'boot':2,'block':1024,'entries':64}}
        try:
            configure_custom_cpm(config); name='CP/M custom: test'; self.assertIn(name,CPM_PROFILES); old=profile_signature(name)
            config['test']['skew']=6; configure_custom_cpm(config); self.assertNotEqual(profile_signature(name),old)
            config['test']['sector_size']=5
            with self.assertRaises(ValueError): configure_custom_cpm(config)
            self.assertEqual(CPM_PROFILES[name].skew,6)
        finally: configure_custom_cpm({})
    def test_86box_persistent_vm_separation(self):
        with tempfile.TemporaryDirectory() as d, patch('emulator_profiles.executable',return_value='86Box'):
            root=Path(d).resolve()/'archives'; root.mkdir(); p=root/'a.img'; p.write_bytes(b'x'); vm=Path(d).resolve()/'vm'; vm.mkdir()
            cfg={'kind':'86Box','args':DEFAULTS['86Box'],'vm_dir':str(vm)}
            s=ExternalSession([p],cfg,root)
            try: self.assertEqual(s.argv,['86Box','-P',str(vm)]); self.assertFalse(s.copies[0].is_relative_to(vm))
            finally: s.cleanup()
            self.assertTrue(vm.exists()); self.assertEqual(p.read_bytes(),b'x')
            cfg['vm_dir']=str(root)
            with self.assertRaises(ValueError): ExternalSession([p],cfg,root)
