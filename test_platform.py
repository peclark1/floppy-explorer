import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from platform_support import locations, find_emulator, validate_windows_paths
from install_windows import install_files, APP_FILES, shortcut

class PlatformTests(unittest.TestCase):
    def test_locations_windows(self):
        h=Path('home'); d,s,i,w=locations(h,True,{'APPDATA':'roaming','LOCALAPPDATA':'local'})
        self.assertEqual(d,h/'floppy-archives/IBM'); self.assertEqual(s,Path('roaming/Floppy Archive Explorer/state.json')); self.assertEqual(i.parent,Path('local/Floppy Archive Explorer/cache')); self.assertEqual(w,Path('local/Floppy Archive Explorer/dosbox-c'))
    def test_locations_linux_unchanged(self):
        h=Path('home'); d,s,i,w=locations(h,False,{})
        self.assertEqual(s,h/'.config/floppy-archive-explorer/state.json'); self.assertEqual(i,h/'.cache/floppy-archive-explorer/filename-index-v2.sqlite3'); self.assertEqual(w,h/'.local/share/floppy-archive-explorer/dosbox-c')
    def test_windows_emulator_discovery(self):
        with tempfile.TemporaryDirectory() as d, patch('platform_support.shutil.which',return_value=None):
            exe=Path(d)/'DOSBox-X/dosbox-x.exe'; exe.parent.mkdir(); exe.touch()
            self.assertEqual(find_emulator(windows=True,env={'ProgramFiles':d}),str(exe)); self.assertEqual(find_emulator(exe,True),str(exe.resolve())); self.assertIsNone(find_emulator(exe.with_suffix('.txt'),True)); self.assertIsNone(find_emulator(exe.with_name('absent.exe'),True))
    def test_windows_extraction_names(self):
        validate_windows_paths(['bin','bin/ls','etc/mtab','usr/bin/A.TXT'])
        for invalid in ['../bad','/absolute','bin/NUL.txt','COM1','LPT².dat','CONIN$','a:stream','a\\b','a.','a ','a?b','bin//a']:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError): validate_windows_paths([invalid])
        for paths in [['bin/a','BIN/b'],['bin/a','bin/A']]:
            with self.assertRaises(ValueError): validate_windows_paths(paths)
    def test_install_files_upgrade_keeps_data(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); source=root/'source'; source.mkdir(); app=root/'data/app'; workspace=root/'data/dosbox-c'; workspace.mkdir(parents=True); (workspace/'keep.txt').write_text('keep')
            for name in APP_FILES: (source/name).write_text('old')
            install_files(source,app); (source/'explorer.py').write_text('new'); install_files(source,app)
            self.assertEqual((app/'explorer.py').read_text(),'new'); self.assertEqual((workspace/'keep.txt').read_text(),'keep')
    def test_shortcut_arguments(self):
        with tempfile.TemporaryDirectory() as d, patch('install_windows.subprocess.run') as run:
            base=Path(d); script=base/'A space & app/explorer.py'; target=base/'pythonw.exe'; link=base/'Menu/Floppy Archive Explorer.lnk'; shortcut(target,script,link)
            args,kw=run.call_args; self.assertEqual(args[0][0],'powershell.exe'); self.assertNotIn(str(script),args[0][-1]); self.assertEqual(kw['env']['FAE_SCRIPT'],str(script)); self.assertTrue(kw['check'])
