import tempfile, unittest, struct
from pathlib import Path
from historical import CPM, CPM_PROFILES, Pascal, Xenix, FormatError, open_fs, skew_order
from archive_index import ArchiveIndex

CPM3740='CP/M IBM 3740 (logical order)'
CPM3740S='CP/M IBM 3740 (sector-ID order, skew 6)'
CPM320='CP/M-86 IBM PC 320K (logical order)'

def cpm_fixture(path,profile=CPM3740):
    p=CPM_PROFILES[profile]; raw=bytearray(b'\xe5'*p.size); start=p.boot*p.sectors*p.sector_size; reserved=(p.entries*32+p.block-1)//p.block
    def entry(i,user,name,ex,rc,blocks):
        d=bytearray(32); d[0]=user; d[1:12]=name; d[12]=ex&31; d[14]=ex>>5; d[15]=rc; d[16:16+len(blocks)]=bytes(blocks); raw[start+i*32:start+(i+1)*32]=d
    # IBM 3740 uses one extent per 16K; IBM PC 320K uses two per allocation entry.
    blocks=list(range(reserved,reserved+16)); length=16*p.block
    entry(0,0,b'BIG     COM',length//16384-1,128,blocks)
    entry(1,0,b'BIG     COM',length//16384,1,[reserved+16]); entry(2,7,b'README  TXT',0,1,[reserved+17]); entry(3,0,b'EMPTY   DAT',0,0,[])
    raw[start+reserved*p.block:start+(reserved+16)*p.block]=bytes([65])*length
    raw[start+(reserved+16)*p.block:start+(reserved+16)*p.block+128]=b'B'*128
    raw[start+(reserved+17)*p.block:start+(reserved+17)*p.block+128]=b'HELLO'+b'\x1a'*123
    if p.skew!=1:
        # Independent published first-track sector sequence for 3740 (one based).
        seq=[1,7,13,19,25,5,11,17,23,3,9,15,21,2,8,14,20,26,6,12,18,24,4,10,16,22]
        out=bytearray(len(raw)); track=p.sectors*p.sector_size
        for t in range(0,len(raw),track):
            for logical,physical in enumerate(seq): out[t+(physical-1)*128:t+physical*128]=raw[t+logical*128:t+(logical+1)*128]
        raw=out
    path.write_bytes(raw)

def pascal_fixture(path,endian='<'):
    b=bytearray(280*512); struct.pack_into(endian+'HHH',b,1024,0,6,0); b[1030:1035]=b'\x04TEST'; struct.pack_into(endian+'HH',b,1038,280,2)
    for i,(name,start,stop,last) in enumerate([(b'SYSTEM.CODE',6,8,3),(b'EMPTY',8,8,0)]):
        off=1050+i*26; struct.pack_into(endian+'HHH',b,off,start,stop,2); b[off+6]=len(name); b[off+7:off+7+len(name)]=name; struct.pack_into(endian+'H',b,off+22,last)
    b[3072:3584]=b'P'*512; b[3584:3587]=b'END'; path.write_bytes(b)

def xenix_fixture(path):
    b=bytearray(64*1024); struct.pack_into('<HI',b,1024,4,64); struct.pack_into('<II',b,2040,0x2b5544,2)
    def inode(n,mode,size,blocks):
        off=2048+(n-1)*64; struct.pack_into('<HHHHI',b,off,mode,1,0,0,size)
        for i,p in enumerate(blocks): b[off+12+i*3:off+15+i*3]=p.to_bytes(3,'little')
    def directory(block,items):
        for i,(n,name) in enumerate(items): struct.pack_into('<H14s',b,block*1024+i*16,n,name)
    inode(2,0x41ed,64,[4]); directory(4,[(2,b'.'),(2,b'..'),(3,b'bin'),(5,b'device')]); inode(3,0x41ed,48,[5]); directory(5,[(3,b'.'),(2,b'..'),(4,b'hello')]); inode(4,0x81a4,11*1024+5,list(range(6,16))+[16]); inode(5,0x21a4,0,[])
    for i in range(6,16): b[i*1024:(i+1)*1024]=bytes([i])*1024
    struct.pack_into('<II',b,16*1024,17,18); b[17*1024:18*1024]=b'X'*1024; b[18*1024:18*1024+5]=b'WORLD'; path.write_bytes(b)

class HistoricalTests(unittest.TestCase):
    def test_cpm_logical_and_skew_and_multiextent(self):
        for profile in (CPM3740,CPM3740S,CPM320):
            with self.subTest(profile=profile), tempfile.TemporaryDirectory() as d:
                p=Path(d)/'disk.img'; cpm_fixture(p,profile); before=p.read_bytes(); fs=open_fs(p,profile); files={e.path:e for e in fs.walk() if not e.directory}; n=16*CPM_PROFILES[profile].block
                self.assertEqual(fs.read(files['USER00/BIG.COM']),b'A'*n+b'B'*128); self.assertEqual(fs.read(files['USER00/EMPTY.DAT']),b''); self.assertEqual(fs.read(files['USER07/README.TXT']),b'HELLO'+b'\x1a'*123)
                out=Path(d)/'out'; out.mkdir(); fs.extract(fs.walk(),out); self.assertEqual((out/'USER00/BIG.COM').read_bytes(),b'A'*n+b'B'*128); self.assertEqual(p.read_bytes(),before); self.assertRaises(FileExistsError,fs.extract,fs.walk(),out)
    def test_cpm_requires_explicit_profile_and_invalidates_index(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'disk.img'; cpm_fixture(p); self.assertRaises(FormatError,open_fs,p); self.assertRaises(FormatError,open_fs,p,CPM320)
            with ArchiveIndex(Path(d)/'index.db') as idx:
                self.assertTrue(idx.scan(p,'*').error); result=idx.scan(p,'*.com',profile=CPM3740); self.assertFalse(result.cached); self.assertEqual(result.matches[0].path,'USER00/BIG.COM'); self.assertTrue(idx.scan(p,'*.com',profile=CPM3740).cached); self.assertTrue(idx.scan(p,'*').error)
    def test_cpm_crosslinked_block_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'disk.img'; cpm_fixture(p); b=bytearray(p.read_bytes()); b[2*26*128+32+16]=2; p.write_bytes(b); self.assertRaises(FormatError,CPM,p,CPM3740)
    def test_pascal_endianness_and_extraction(self):
        for order in ('<','>'):
            with self.subTest(order=order), tempfile.TemporaryDirectory() as d:
                p=Path(d)/'disk.img'; pascal_fixture(p,order); original=p.read_bytes(); fs=open_fs(p); self.assertIsInstance(fs,Pascal); self.assertEqual(fs.label,'TEST'); entries=list(fs.walk()); self.assertEqual(fs.read(entries[0]),b'P'*512+b'END'); self.assertEqual(fs.read(entries[1]),b''); out=Path(d)/'out'; out.mkdir(); fs.extract(entries,out); self.assertEqual((out/'SYSTEM.CODE').read_bytes(),b'P'*512+b'END'); self.assertEqual(p.read_bytes(),original)
    def test_pascal_invalid_extent(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'disk.img'; pascal_fixture(p); b=bytearray(p.read_bytes()); struct.pack_into('<H',b,1052,281); p.write_bytes(b); self.assertRaises(FormatError,Pascal,p)
    def test_xenix_indirect_and_nested_extraction(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'disk.img'; xenix_fixture(p); original=p.read_bytes(); fs=open_fs(p); self.assertIsInstance(fs,Xenix); entries=list(fs.walk()); self.assertEqual([e.path for e in entries],['bin','bin/hello']); expected=b''.join(bytes([i])*1024 for i in range(6,16))+b'X'*1024+b'WORLD'; self.assertEqual(fs.read(entries[1]),expected); self.assertEqual(fs.skipped,1); out=Path(d)/'out'; out.mkdir(); fs.extract(entries,out); self.assertEqual((out/'bin/hello').read_bytes(),expected); self.assertEqual(p.read_bytes(),original)
    def test_xenix_bad_block_and_directory_cycle(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'disk.img'; xenix_fixture(p); b=bytearray(p.read_bytes()); struct.pack_into('<I',b,16*1024,1000); p.write_bytes(b); fs=Xenix(p); self.assertRaises(FormatError,fs.read,list(fs.walk())[1]); struct.pack_into('<H',b,5*1024+32,2); p.write_bytes(b); self.assertRaises(FormatError,Xenix,p)
    def test_other_filesystems_index(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); p=root/'pascal.img'; x=root/'xenix.img'; pascal_fixture(p); xenix_fixture(x)
            with ArchiveIndex(root/'index.db') as idx:
                self.assertEqual(idx.scan(p,'*.CODE').matches[0].path,'SYSTEM.CODE'); self.assertEqual(idx.scan(x,'hello').matches[0].path,'bin/hello')

if __name__=='__main__': unittest.main()
