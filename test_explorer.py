import hashlib, os, struct, tempfile, unittest, sys, subprocess
from unittest.mock import patch
from pathlib import Path
from fat12 import FAT12,FATError
from session import Session,exclusive_copy

def fixture(p):
    b=bytearray(360*1024); b[:3]=b'\xeb\x3c\x90'; struct.pack_into('<HBHBHHBHHH',b,11,512,2,1,2,112,720,0xfd,2,9,2)
    fat=bytearray(1024); fat[:3]=b'\xfd\xff\xff'
    def mark(c,v):
        pos=c+c//2; n=int.from_bytes(fat[pos:pos+2],'little'); n=(n&15)|(v<<4) if c&1 else (n&0xf000)|v; fat[pos:pos+2]=n.to_bytes(2,'little')
    for c in (2,3,4): mark(c,0xfff)
    b[512:1536]=fat; b[1536:2560]=fat
    def entry(off,name,attr,cluster,size):
        b[off:off+11]=name; b[off+11]=attr; struct.pack_into('<HI',b,off+26,cluster,size)
    entry(2560,b'README  TXT',32,2,6); entry(2592,b'SUBDIR     ',16,3,0)
    data=12*512; b[data:data+6]=b'hello\n'; entry(data+1024,b'BINARY  DAT',32,4,4); b[data+2048:data+2052]=b'\x00\x01\x02\xff'; p.write_bytes(b)

class Tests(unittest.TestCase):
    def test_reader_and_extraction(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'disk with spaces.img'; fixture(p); before=p.read_bytes(); f=FAT12(p); entries=list(f.walk()); self.assertEqual([e.path for e in entries],['README.TXT','SUBDIR','SUBDIR/BINARY.DAT']); self.assertEqual(f.read(entries[0]),b'hello\n'); dest=Path(d)/'out'; dest.mkdir(); f.extract(entries,dest); self.assertEqual((dest/'SUBDIR/BINARY.DAT').read_bytes(),b'\0\1\2\xff'); self.assertEqual(p.read_bytes(),before); self.assertRaises(FileExistsError,f.extract,entries,dest)
    def test_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'bad.img'; p.write_bytes(bytes(360*1024)); self.assertRaises(FATError,FAT12,p)
    def test_session(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'original with spaces.img'; fixture(p); before=p.read_bytes(); b=Path(d)/'second.img'; fixture(b); work=Path(d)/'workspace'
            s=Session([p],b,work,command=sys.executable)
            try:
                config=s.config.read_text(encoding='mbcs' if os.name=='nt' else 'ascii'); self.assertIn('imgmount a',config); self.assertIn('imgmount b',config); self.assertIn('mount c',config); self.assertNotIn(str(p),config)
                launch=subprocess.Popen
                def fake_emulator(args,**kw):
                    self.assertEqual(args,[sys.executable,'-conf',str(s.config)])
                    return launch([sys.executable,'-c',"from pathlib import Path; Path('disk-1.img').write_bytes(b'changed')"],**kw)
                with patch('session.subprocess.Popen',side_effect=fake_emulator): s.launch()
                self.assertEqual(s.process.wait(),0); self.assertEqual(p.read_bytes(),before); self.assertEqual(s.copies[0].read_bytes(),b'changed')
                save=Path(d)/'saved.img'; exclusive_copy(s.copies[0],save); self.assertEqual(save.read_bytes(),b'changed'); self.assertRaises(FileExistsError,exclusive_copy,s.copies[0],save); root=s.root
            finally: s.cleanup()
            self.assertFalse(root.exists())
    def test_boot_queue(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'a.img'; fixture(p); s=Session([p,p],boot=True,command=sys.executable); self.assertIn('boot ',s.config.read_text(encoding='mbcs' if os.name=='nt' else 'ascii')); self.assertNotIn('mount c',s.config.read_text(encoding='mbcs' if os.name=='nt' else 'ascii')); s.cleanup()
class TreeviewStyleTests(unittest.TestCase):
    def test_rows_follow_font_metrics_with_minimum_height(self):
        from unittest.mock import Mock
        from explorer import configure_treeview_rows

        for font, linespace, height in (
            ('TkDefaultFont', 16, 26),
            ('TkDefaultFont', 24, 30),
            ('TkDefaultFont', 37, 43),
            ('CustomTreeFont', 32, 38),
            ('', 20, 26),
        ):
            with self.subTest(font=font, linespace=linespace):
                win, style = Mock(), Mock()
                style.lookup.return_value = font
                win.tk.call.return_value = linespace
                configure_treeview_rows(win, style)
                style.lookup.assert_called_once_with('Treeview', 'font')
                win.tk.call.assert_called_once_with(
                    'font', 'metrics', font or 'TkDefaultFont', '-linespace')
                style.configure.assert_called_once_with('Treeview', rowheight=height)


if __name__=='__main__': unittest.main()
