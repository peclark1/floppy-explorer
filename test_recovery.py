import io, tarfile, tempfile, unittest, hashlib, struct
from pathlib import Path
from recovery import Geometry, Media, Recovery
from content_index import ContentIndex
from dos_backup import BackupSet
from test_explorer import fixture

def imd(path, data, g, bad=(), crc=(), omit=()):
    out=bytearray(b'IMD test\x1a'); size=g.size; code=size.bit_length()-8
    for c in range(g.cylinders):
        for h in range(g.heads):
            if (c,h) in omit: continue
            out.extend(bytes((5,c,h,g.sectors,code))); out.extend(range(g.first,g.first+g.sectors))
            for r in range(g.first,g.first+g.sectors):
                i=g.index(c,h,r); b=data[i*size:(i+1)*size]; kind=0 if i in bad else 5 if i in crc else 2 if b==b[:1]*size else 1
                out.append(kind)
                if kind: out.extend(b if kind%2 else b[:1])
    path.write_bytes(out)

def backup_fixture(p, volume=1, last=True, part=1, partlast=True, body=b'payload'):
    fixture(p); b=bytearray(p.read_bytes()); b[2560:2560+96]=bytes(96)
    def entry(off,name,c,n):
        b[off:off+11]=name; b[off+11]=32; struct.pack_into('<HI',b,off+26,c,n)
    entry(2560,b'BACKUPID@@@',2,128); entry(2592,b'FILE    TXT',3,128+len(body)); base=12*512; b[base:base+3072]=bytes(3072)
    marker=bytearray(128);marker[0]=255 if last else 0;struct.pack_into('<HHBB',marker,1,volume,1991,1,2);b[base:base+128]=marker
    header=bytearray(128);header[0]=255 if partlast else 0;struct.pack_into('<H',header,1,part);name=b'\\DIR\\FILE.TXT';header[5:5+len(name)]=name;header[83]=len(name)+1;b[base+1024:base+1152]=header;b[base+1152:base+1152+len(body)]=body;p.write_bytes(b)

class NewTests(unittest.TestCase):
    def test_content_duplicate_and_cache(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); a=p/'a.img';b=p/'b.img';fixture(a);fixture(b)
            with ContentIndex(p/'cache.sqlite') as db:
                self.assertFalse(db.scan(a)[0]); self.assertTrue(db.scan(a)[0]);db.scan(b)
                self.assertEqual(len(list(db.results([a,b],'Content','HELLO'))),2)
                self.assertEqual(len(list(db.results([a,b],'Duplicate files'))),4)
                self.assertEqual(len(list(db.results([a,b],'Duplicate disks'))),2)
                self.assertEqual(len(list(db.results([a],'Duplicate disks'))),0)
                self.assertEqual(len(list(db.results([a,b],'Files',pattern='*.TXT',minimum=6,maximum=6))),2)
                data=bytearray(b.read_bytes());data[12*512:12*512+5]=b'world';b.write_bytes(data);self.assertFalse(db.scan(b)[0]);self.assertEqual(len(list(db.results([a,b],'Content','hello'))),1)
    def test_fat_missing_and_conflict(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); img=p/'a.img'; fixture(img); data=img.read_bytes(); g=Geometry(40,2,9); a=p/'a.imd'; b=p/'b.imd'; imd(a,data,g,bad=[12],crc=[16]); orig=hashlib.sha256(a.read_bytes()).hexdigest(); r=Recovery(Media([a],g),'FAT12'); self.assertEqual([f.path for f in r.files],['README.TXT','SUBDIR/BINARY.DAT']);self.assertTrue(all(not f.intact for f in r.files)); self.assertEqual(r.export(p/'none'),0)
            imd(b,data,g);r=Recovery(Media([a,b],g),'FAT12');self.assertEqual(r.export(p/'ok'),2);self.assertEqual((p/'ok/README.TXT').read_bytes(),b'hello\n'); self.assertEqual(hashlib.sha256(a.read_bytes()).hexdigest(),orig)
            changed=bytearray(data);changed[12*512]=99;imd(a,data,g);imd(b,changed,g);r=Recovery(Media([a,b],g),'FAT12');self.assertFalse(r.files[0].intact);self.assertEqual(r.media.status[12],'conflict')
    def test_missing_fat_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);img=p/'a.img';fixture(img);a=p/'a.imd';g=Geometry(40,2,9);imd(a,img.read_bytes(),g,bad=[1]);self.assertRaises(ValueError,Recovery,Media([a],g),'FAT12')
    def test_tar_resync(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); g=Geometry(40,2,9); stream=io.BytesIO()
            with tarfile.open(fileobj=stream,mode='w',format=tarfile.USTAR_FORMAT) as t:
                for name in ('one','two','three'):
                    h=tarfile.TarInfo(name);h.size=10;t.addfile(h,io.BytesIO(b'0123456789'))
            data=stream.getvalue().ljust(g.length,b'\0'); a=p/'a.imd';imd(a,data,g,bad=[2]); r=Recovery(Media([a],g),'TAR');self.assertEqual([x.path for x in r.files],['one','three']);self.assertIn('provisional',r.files[1].note);self.assertEqual(r.export(p/'out'),2)
    def test_backup_split_and_missing(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); a=p/'a.img'; b=p/'b.img';backup_fixture(a,last=False,partlast=False,body=b'abc');backup_fixture(b,volume=2,part=2,body=b'def');r=BackupSet([b,a]);self.assertEqual(r.complete,{'DIR/FILE.TXT':b'abcdef'});self.assertEqual(r.export(p/'out'),1);self.assertEqual((p/'out/DIR/FILE.TXT').read_bytes(),b'abcdef');self.assertFalse(BackupSet([b]).complete);self.assertRaises(ValueError,BackupSet,[a,a])
    def test_absent_track_geometry(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'a.imd';g=Geometry(2,2,9);imd(p,bytes(g.length),g,omit=[(1,1)]);m=Media([p],g);self.assertEqual(m.status.count('missing/unavailable'),9)

class SectorRecoveryTests(unittest.TestCase):
    def test_coverage_export_and_conflict(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); src=root/'sources'; src.mkdir()
            g=Geometry(2,2,9); data=bytes(range(256))*(g.length//256)
            a=src/'a.imd'; b=src/'b.imd'; imd(a,data,g,omit=[(1,1)],crc=[0]); imd(b,data,g,bad=[1])
            old=[hashlib.sha256(p.read_bytes()).digest() for p in (a,b)]
            m=Media([a],g)
            self.assertEqual(m.summary()['good_sectors'],26)
            self.assertEqual(m.summary()['absent_sectors'],9)
            self.assertEqual(m.summary()['crc_error_sectors'],1)
            self.assertFalse(m.summary()['complete_img_allowed'])
            with self.assertRaises(ValueError): m.export_image(root/'incomplete')
            m=Media([a,b],g); self.assertEqual(m.summary()['recovery_percent'],100)
            self.assertEqual(m.export_image(root/'recovered').read_bytes(),data)
            r=json.loads((root/'recovered/recovery.json').read_text())
            self.assertEqual(r['image_sha256'],hashlib.sha256(data).hexdigest())
            self.assertEqual(r['sector_provenance'][0]['sources'],[1])
            self.assertEqual(old,[hashlib.sha256(p.read_bytes()).digest() for p in (a,b)])
            with self.assertRaises(FileExistsError): m.export_image(root/'recovered')
            changed=bytearray(data); changed[512*2]=42; imd(b,changed,g)
            m=Media([a,b],g)
            self.assertEqual(m.summary()['conflicting_sectors'],1)
            self.assertEqual(len(m.report()['sector_provenance'][2]['variants']),2)
            with self.assertRaises(ValueError): m.export_image(root/'conflict')

    def test_physical_step_and_bad_record(self):
        from recovery import Capture
        from test_health import HEADER, track
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'scan.imd'; g=Geometry(2,1,2,128)
            p.write_bytes(HEADER+track(c=0,kinds=(2,5))+track(c=1,kinds=(2,),ids=(2,),cs=(0,))+
                          track(c=2,kinds=(2,2),cs=(1,1)))
            m=Media([Capture(p,'physical IMD',2)],g)
            self.assertEqual(m.summary()['good_sectors'],4)
            self.assertEqual(m.report()['sector_provenance'][1]['observations'][0]['track'],[1,0])
            with self.assertRaises(ValueError): Media([p],g)
            p.write_bytes(p.read_bytes()+track(c=3,kinds=(5,),ids=(136,),cs=(1,)))
            m=Media([Capture(p,'physical IMD',2)],g)
            self.assertEqual(m.summary()['layout_anomalies'],1)
            self.assertFalse(m.summary()['complete_img_allowed'])

    def test_deleted_mark_is_not_exportable_as_raw(self):
        from test_health import HEADER, track
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'a.imd';p.write_bytes(HEADER+track(kinds=(4,)))
            m=Media([p],Geometry(1,1,1,128))
            self.assertEqual(m.summary()['good_sectors'],1)
            self.assertEqual(m.summary()['deleted_mark_sectors'],1)
            self.assertFalse(m.summary()['complete_img_allowed'])

    def test_scp_offline_decode(self):
        from recovery import Capture
        from test_health import HEADER, track
        from unittest.mock import patch
        from subprocess import CompletedProcess
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'disk.scp';p.write_bytes(b'synthetic SCP')
            def run(command,**kwargs):
                self.assertEqual(command[1],'convert')
                self.assertIn('--tracks=c=0-1:h=0-0',command)
                Path(command[-1]).write_bytes(HEADER+track(kinds=(2,)))
                return CompletedProcess(command,0,'decoded')
            with patch('recovery.subprocess.run',side_effect=run):
                m=Media([Capture(p,'SCP',2)],Geometry(1,1,1,128),gw='gw')
            self.assertEqual(m.summary()['good_sectors'],1)
            self.assertIn('decoded_sha256',m.sources[0])
            self.assertEqual(p.read_bytes(),b'synthetic SCP')
