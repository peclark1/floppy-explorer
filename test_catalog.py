import json,tempfile,unittest,hashlib,sys
from pathlib import Path
from unittest.mock import patch
from catalog import scan,verify,portable,import_metadata,missing_volumes,write_new,report_bytes
from machine_profiles import recommend,build_profile
from emulator_profiles import ExternalSession

class CatalogTests(unittest.TestCase):
    def test_manifest_and_reports(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); p=root/'disk'; p.mkdir(); (p/'disk.img').write_bytes(b'abc'); (p/'archive.json').write_text(json.dumps({'label':'<script>','status':'Recorded','cylinders':40,'heads':2,'sectors_per_track':9,'sector_size':512})); rows,errors=scan(root)
            self.assertEqual(len(rows),1); self.assertEqual(rows[0]['geometry'],'40 × 2 × 9 × 512'); self.assertEqual(rows[0]['bytes'],3); self.assertIn(b'&lt;script&gt;',report_bytes(rows,'HTML')); self.assertNotIn(b'<script>',report_bytes(rows,'HTML'))
            rows[0]['label']='=1+1'; self.assertIn(b"'=1+1",report_bytes(rows,'CSV'))
            with self.assertRaises(ValueError): write_new(root,p/'report.html',b'x')
    def test_checksums(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); p=root/'vol'; p.mkdir(); (p/'good.img').write_bytes(b'good'); (p/'bad.img').write_bytes(b'bad'); h=hashlib.sha256(b'good').hexdigest(); (p/'SHA256SUMS').write_text(f'{h}  good.img\n{h}  bad.img\n{h}  absent.img\n{h}  ../outside\ninvalid\n'); before=(p/'SHA256SUMS').read_bytes(); r=verify(root)
            self.assertEqual([x[1] for x in r],['MATCH','MISMATCH','MISSING','ERROR','ERROR']); self.assertEqual((p/'SHA256SUMS').read_bytes(),before)
    def test_portable_metadata(self):
        with tempfile.TemporaryDirectory() as a,tempfile.TemporaryDirectory() as b:
            a,b=Path(a).resolve(),Path(b).resolve(); p=a/'disk.img'; p.write_bytes(b'x'); q=b/'disk.img'; q.write_bytes(b'x'); s={'notes':{str(p):'note'},'favorites':[str(p)],'catalog_documents':{str(p):['label.jpg']},'catalog_packages':{'Test':{'root':str(a),'expected':2,'volumes':{'1':'disk.img'}}}}; obj=portable(a,s); target={'notes':{str(q):'local'}}; n,c=import_metadata(b,target,obj); self.assertEqual(target['notes'][str(q)],'local'); self.assertEqual(len(c),1); self.assertIn(str(q),target['favorites']); self.assertEqual(missing_volumes(b,target['catalog_packages']['Test']),[2]); self.assertEqual(target['catalog_documents'][str(q)],['label.jpg']); obj['images']['../escape.img']={}; before=json.dumps(target); self.assertRaises(ValueError,import_metadata,b,target,obj); self.assertEqual(json.dumps(target),before)
    def test_no_overwrite(self):
        with tempfile.TemporaryDirectory() as a,tempfile.TemporaryDirectory() as b:
            out=Path(b)/'report.json'; write_new(a,out,b'original'); self.assertRaises(FileExistsError,write_new,a,out,b'new'); self.assertEqual(out.read_bytes(),b'original')

class MachineTests(unittest.TestCase):
    def test_templates(self):
        p=build_profile('IBM AT 5170 (MAME)',2,rompath='/some roms'); self.assertEqual(p['args'][:5],['ibm5170','-flop1','{disk1}','-flop2','{disk2}']); self.assertIn('experimental',recommend('XENIX.img','Traditional TAR')); self.assertRaises(ValueError,build_profile,'Altos 586 (MAME, experimental)',2)
        p=build_profile('AltairZ80 HDSK (SIMH)',2,boot=True); self.assertIn('attach hdsk1 {disk2}',p['script']); self.assertTrue(p['script'].endswith('boot hdsk0'))
    def test_persistent_workspace(self):
        with tempfile.TemporaryDirectory() as d,patch('emulator_profiles.executable',return_value='mame'):
            root=Path(d).resolve()/'archive'; root.mkdir(); p=root/'disk.img'; p.write_bytes(b'original'); ws=Path(d).resolve()/'vm'; profile=build_profile('IBM PC 5150 (MAME)',1,workspace=str(ws)); s=ExternalSession([p],profile,root)
            try:
                self.assertIn(str(ws/'nvram'),s.argv); (ws/'nvram'/'state').write_bytes(b'persist'); self.assertNotIn(str(p),s.argv)
            finally:s.cleanup()
            self.assertEqual((ws/'nvram'/'state').read_bytes(),b'persist'); self.assertEqual(p.read_bytes(),b'original'); profile['workspace']=str(root/'unsafe'); self.assertRaises(ValueError,ExternalSession,[p],profile,root)
