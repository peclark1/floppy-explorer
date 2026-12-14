"""Synthetic fixtures only; no historical proprietary media redistributed."""
import io, struct, tarfile, tempfile, unittest
from pathlib import Path
from historical import open_fs, Xenix512, TarDisk, FormatError
from archive_index import ArchiveIndex

def early_fixture(path):
    b=bytearray(64*512)
    # 16-bit values little endian, 32-bit values high word then low word.
    struct.pack_into('<HHHH',b,512,4,0,64,1)
    struct.pack_into('<HH',b,520,0,63)
    def inode(n,mode,size,blocks):
        off=1024+(n-1)*64
        struct.pack_into('<HHHHHH',b,off,mode,1,0,0,size>>16,size&65535)
        for i,v in enumerate(blocks):
            b[off+12+3*i:off+15+3*i]=bytes([v>>16,v&255,(v>>8)&255])
    def directory(block,items):
        for i,(n,name) in enumerate(items): struct.pack_into('<H14s',b,block*512+16*i,n,name)
    inode(2,0x41ed,48,[4]); directory(4,[(2,b'.'),(2,b'..'),(3,b'bin')])
    inode(3,0x41ed,48,[5]); directory(5,[(3,b'.'),(2,b'..'),(4,b'hello')])
    inode(4,0x81a4,11*512+5,list(range(6,16))+[16])
    for i in range(6,16): b[i*512:(i+1)*512]=bytes([i])*512
    struct.pack_into('<HHHH',b,16*512,0,17,0,18)
    b[17*512:18*512]=b'X'*512; b[18*512:18*512+5]=b'WORLD'
    path.write_bytes(b)
    return b''.join(bytes([i])*512 for i in range(6,16))+b'X'*512+b'WORLD'

def tar_fixture(path,link='bin/hello',filename='bin/hello'):
    m=tarfile.TarInfo(filename); m.size=5
    h=m.tobuf(format=tarfile.USTAR_FORMAT)
    # Remove the ustar extension and recompute checksum, matching classic TAR.
    def old(h):
        h=bytearray(h); h[257:]=bytes(255); h[148:156]=b' '*8
        h[148:156]=f'{sum(h):06o}\0 '.encode(); return bytes(h)
    l=tarfile.TarInfo('bin/copy'); l.type=tarfile.LNKTYPE; l.linkname=link; l.size=5
    path.write_bytes(old(h)+b'HELLO'+bytes(507)+old(l.tobuf())+bytes(1024)+b'padding')

class LegacyTests(unittest.TestCase):
    def test_legacy_layout_and_index(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'disk.img'; expected=early_fixture(p); original=p.read_bytes(); fs=open_fs(p)
            self.assertIsInstance(fs,Xenix512); entries=list(fs.walk()); self.assertEqual([e.path for e in entries],['bin','bin/hello']); self.assertEqual(fs.read(entries[1]),expected)
            with ArchiveIndex(Path(d)/'idx') as idx: self.assertEqual(idx.scan(p,'hello').matches[0].size,len(expected))
            out=Path(d)/'out';out.mkdir();fs.extract(entries,out);self.assertEqual((out/'bin/hello').read_bytes(),expected);self.assertEqual(p.read_bytes(),original)
    def test_legacy_invalid_indirect(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'disk.img';early_fixture(p);b=bytearray(p.read_bytes());struct.pack_into('<HH',b,16*512,0,1000);p.write_bytes(b)
            self.assertRaises(FormatError,Xenix512,p)
    def test_traditional_tar_and_links(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'disk.img';tar_fixture(p);original=p.read_bytes();fs=open_fs(p);self.assertIsInstance(fs,TarDisk);entries=list(fs.walk());self.assertEqual([e.path for e in entries],['bin','bin/hello','bin/copy']);out=Path(d)/'out';out.mkdir();fs.extract(entries,out)
            for name in ('hello','copy'): self.assertEqual((out/'bin'/name).read_bytes(),b'HELLO');self.assertFalse((out/'bin'/name).is_symlink())
            self.assertEqual(p.read_bytes(),original)
            with ArchiveIndex(Path(d)/'idx') as idx: self.assertEqual(len(idx.scan(p,'*').matches),2)
    def test_tar_bad_checksum_truncation_and_path(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'disk.img';tar_fixture(p);b=p.read_bytes();p.write_bytes(b[:1536]);self.assertRaises(FormatError,TarDisk,p)
            p.write_bytes(b'X'+b[1:]);self.assertRaises(FormatError,TarDisk,p)
            tar_fixture(p,filename='../hello');self.assertRaises(FormatError,TarDisk,p)
            tar_fixture(p,link='missing');self.assertRaises(FormatError,TarDisk,p)

    def test_absolute_tar_paths_and_links(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'disk.img'; tar_fixture(p,filename='/bin/hello',link='/bin/hello')
            fs=open_fs(p); self.assertIsInstance(fs,TarDisk)
            self.assertIn('absolute',fs.warning)
            out=Path(d)/'out';out.mkdir();fs.extract(list(fs.walk()),out)
            self.assertEqual((out/'bin/hello').read_bytes(),b'HELLO')
            self.assertEqual((out/'bin/copy').read_bytes(),b'HELLO')
            tar_fixture(p,filename='/../hello');self.assertRaises(FormatError,TarDisk,p)
            tar_fixture(p,link='/../hello');self.assertRaises(FormatError,TarDisk,p)

    def test_tar_full_floppy_without_end_marker(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'disk.img'; m=tarfile.TarInfo('lastfile'); m.size=720*1024-512-17
            payload=b'Y'*m.size; h=m.tobuf(format=tarfile.USTAR_FORMAT)
            raw=h+payload+bytes(17);p.write_bytes(raw)
            fs=open_fs(p);self.assertIsInstance(fs,TarDisk)
            self.assertIn('no end marker',fs.warning)
            self.assertEqual(fs.read(list(fs.walk())[0]),payload)
            p.write_bytes(raw[:-512]);self.assertRaises(FormatError,TarDisk,p)
            p.write_bytes(raw[:-1]);self.assertRaises(FormatError,TarDisk,p)
            # Full-sized media alone must not excuse a payload extending past EOF.
            m.size=720*1024; p.write_bytes(m.tobuf()+raw[512:]);self.assertRaises(FormatError,TarDisk,p)

if __name__=='__main__': unittest.main()
