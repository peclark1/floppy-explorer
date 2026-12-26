import hashlib, struct, tempfile, unittest
from pathlib import Path
from capture_health import read_imd, IMDError, inventory, matching_imds, raw_hint

HEADER=b'IMD 1.18: synthetic fixture\r\n\x1a'
def track(c=0,h=0,mode=5,kinds=(0,1,2,3,4,5,6,7,8),ids=None,sizes=None,cs=None,hs=None):
    n=len(kinds); flags=h|(128 if cs is not None else 0)|(64 if hs is not None else 0); size_list=sizes if sizes is not None else [128]*n
    out=bytes((mode,c,flags,n,255 if sizes is not None else 0))+bytes(ids if ids is not None else range(1,n+1))
    if cs is not None: out+=bytes(cs)
    if hs is not None: out+=bytes(hs)
    if sizes is not None: out+=struct.pack('<'+'H'*n,*sizes)
    for kind,size in zip(kinds,size_list): out+=bytes([kind])+b'\xe5'*(0 if not kind else size if kind%2 else 1)
    return out

class HealthTests(unittest.TestCase):
    def setUp(self): self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
    def tearDown(self): self.tmp.cleanup()
    def write(self,data,name='disk.imd'):
        p=self.root/name; p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes(data); return p
    def test_all_record_types(self):
        p=self.write(HEADER+track()); before=hashlib.sha256(p.read_bytes()).digest(); r=read_imd(p)
        self.assertEqual((r.sectors,r.missing,r.errors,r.deleted),(9,1,4,4)); self.assertEqual(r.available_bytes,8*128); self.assertEqual(r.nominal_bytes,9*128); self.assertEqual(r.status,'Recorded read issues'); self.assertEqual(hashlib.sha256(p.read_bytes()).digest(),before)
    def test_maps_and_variable_sizes(self):
        p=self.write(HEADER+track(c=4,h=1,kinds=(2,3),ids=(7,0),sizes=(256,1024),cs=(2,4),hs=(0,1))+track(c=8,kinds=(1,)))
        r=read_imd(p); s=r.tracks[0].sectors[0]; self.assertEqual((s.cylinder,s.head,s.id,s.size),(2,0,7,256)); self.assertEqual(r.nominal_bytes,1408); self.assertEqual(r.status,'Review layout'); self.assertEqual(r.errors,0); self.assertIn('2 distinct cylinders (4–8)',r.geometry)
    def test_deleted_not_error(self):
        r=read_imd(self.write(HEADER+track(kinds=(3,4)))); self.assertEqual(r.status,'No recorded read errors'); self.assertEqual(r.deleted,2)
    def test_malformed(self):
        for data in (b'bad',b'IMD no terminator',HEADER,HEADER+b'\x05',HEADER+track(kinds=(1,))[:-1],HEADER+track(kinds=(9,)),HEADER+track(mode=6,kinds=()),HEADER+track(kinds=(0,),sizes=(0,))):
            with self.subTest(data=data[:30]), self.assertRaises(IMDError): read_imd(self.write(data))
    def test_duplicate_tracks_ids(self):
        r=read_imd(self.write(HEADER+track(kinds=(2,2),ids=(1,1))+track(kinds=(2,2)))); self.assertIn('Repeated track coordinates',r.warnings); self.assertIn('Repeated sector CHR IDs',r.warnings)
    def test_inventory_and_matching(self):
        self.write(HEADER+track(kinds=(2,)),'a/disk.imd'); img=self.write(b'0','a/disk.IMG'); self.write(b'0','a/disk.scp'); self.write(b'0','b/only.scp'); self.write(b'bad','c/other.imd'); self.write(HEADER+track(kinds=(0,)),'a/other.IMD'); self.write(b'ignored','a/notes.txt')
        exact,candidates=matching_imds(img); self.assertEqual([x.name for x in exact],['disk.imd']); self.assertEqual(len(candidates),2)
        rows,errors=inventory(self.root); self.assertFalse(errors); self.assertEqual(len(rows),3); self.assertEqual(rows[0][1]['.imd'],2); self.assertEqual(rows[1][3],[]); self.assertEqual(rows[2][3][0][1],'Parse/read failure'); self.assertEqual(inventory(self.root,lambda:True)[0],[])
    def test_geometry_hint(self):
        self.assertIn('not verified',raw_hint(360*1024)); self.assertIn('unknown',raw_hint(12345))

if __name__=='__main__': unittest.main()

class CoverageTests(unittest.TestCase):
    def test_declared_geometry_counts_missing_tracks_and_ids(self):
        import json
        from capture_health import expected_layout, expected_coverage
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); p=root/'disk-read1.imd'
            p.write_bytes(HEADER+track(kinds=(2,5),ids=(1,2)))
            (root/'archive.json').write_text(json.dumps({'cylinders':2,'heads':2,
                'track_layouts':[{'sector_size':128,'sector_ids':[1,2,3]}]}))
            result=expected_coverage(read_imd(p),expected_layout(p))
            self.assertEqual((result['good'],result['expected'],result['absent'],result['crc']),(1,12,10,1))
            self.assertEqual(len(result['missing_tracks']),3)
            self.assertIsNone(expected_layout(root/'probe-L.imd'))
            self.assertIsNone(expected_layout(root/'disk-read1.physical-scan.imd'))
            self.assertIsNone(expected_coverage(read_imd(p),(1,1,128,(1,))))
