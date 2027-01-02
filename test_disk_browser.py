"""Regression coverage for inferred disk sets and preservation-safe decoding."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4
from types import SimpleNamespace

from collection_browser import inventory
from collections_model import Collection
from disk_browser import disk_inventory, infer_sets, set_identity
from disk_actions import decode
from recovery import Geometry
from test_recovery import imd


class DiskBrowserTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.media = self.root / 'media'
        self.media.mkdir()
        self.collection = Collection(str(uuid4()), 'fixture', self.media, self.root / 'catalog')

    def file(self, name, data=b'capture'):
        p = self.media / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return p

    def test_v0131_saved_collection_with_boot_directory_round_trips(self):
        saved = self.collection.config()
        boot = self.root / 'BootDisks'
        saved['boot_directory'] = str(boot)
        restored = Collection(**json.loads(json.dumps(saved)))
        self.assertEqual(restored.boot_directory, boot)
        self.assertEqual(restored.config()['boot_directory'], str(boot))
        self.assertEqual(restored.media_root, self.media)

    def test_disk_inventory_capture_only_manifest_and_variants(self):
        self.file('a/archive.json', json.dumps({'label':'IBM DOS 5.0 Disk 1 of 3'}).encode())
        self.file('a/disk.scp')
        self.file('a/disk.img')
        self.file('a/disk.decoded-ibm.360.img')
        self.file('b/archive.json', json.dumps({'label':'IBM DOS 5.0 Disk 3 of 3'}).encode())
        self.file('b/disk.scp')
        self.file('c/archive.json', b'{"label":"No capture"}')
        self.file('loose/one.img')
        self.file('loose/two.scp')
        available, sizes, labels = inventory(self.collection)
        self.assertTrue(available)
        rows = disk_inventory(self.media, sizes, labels.manifests, labels.dates)
        self.assertEqual(len(rows), 5)
        a = next(x for x in rows if x.folder.name == 'a')
        self.assertEqual(a.preferred.name, 'disk.img')
        self.assertEqual(len(a.images), 2)
        self.assertEqual(next(x for x in rows if x.folder.name == 'b').status, 'Needs decoding')
        self.assertEqual(next(x for x in rows if x.folder.name == 'c').status, 'Incomplete')
        group = next(x for x in infer_sets(rows) if x[0] == 'IBM DOS 5.0')
        self.assertEqual([d.folder.name for d in group[1]], ['a', 'b'])
        self.assertEqual(group[2], (2,))

    def test_natural_sort_and_version_platform_separation(self):
        for name in ('DOS-5.0-PC-Disk-10-of-11.img', 'DOS_5.0_PC_Disk_2_of_11.img',
                     'DOS-6.0-PC-Disk-1.img', 'DOS-5.0-PS2-Disk-1.img'):
            self.file(name)
        _, sizes, labels = inventory(self.collection)
        sets = infer_sets(disk_inventory(self.media, sizes, labels.manifests))
        self.assertEqual(len(sets), 3)
        group = next(x for x in sets if len(x[1]) == 2)
        self.assertIn('Disk_2_', group[1][0].title)
        self.assertIn('Disk-10-', group[1][1].title)
        self.assertEqual(set_identity('WordPerfect 5.1')[1], None)

    def test_decode_scp_no_overwrite_and_decoder_failure(self):
        source = self.file('disk.scp')
        target = self.media / 'disk.decoded-ibm.360.img'
        def run(args, **kwargs):
            self.assertEqual(args[:5], ['gw','convert','--format','ibm.360',str(source)])
            Path(args[-1]).write_bytes(b'new image')
            return SimpleNamespace(returncode=0, stdout='Decoded', stderr='')
        with patch('disk_actions.subprocess.run', side_effect=run):
            self.assertEqual(decode(source, target, 'ibm.360', 'gw', self.collection), 'Decoded')
            with self.assertRaises(FileExistsError):
                decode(source, target, 'ibm.360', 'gw', self.collection)
        self.assertEqual(source.read_bytes(), b'capture')
        self.assertEqual(target.read_bytes(), b'new image')
        with patch('disk_actions.subprocess.run', return_value=SimpleNamespace(returncode=1, stdout='', stderr='bad')):
            with self.assertRaises(ValueError): decode(source, self.media/'failed.img', 'ibm.360', 'gw', self.collection)
        self.assertFalse((self.media/'failed.img').exists())

    def test_imd_conversion_refuses_missing_sectors(self):
        source = self.file('disk.imd')
        target = self.media / 'disk.decoded-ibm.360.img'
        geometry = Geometry(40,2,9)
        data = bytes([0x5a]) * geometry.length
        imd(source, data, geometry, bad=(5,))
        with self.assertRaises(ValueError):
            decode(source, target, 'ibm.360', '', self.collection)
        self.assertFalse(target.exists())
        imd(source, data, geometry)
        decode(source, target, 'ibm.360', '', self.collection)
        self.assertEqual(target.read_bytes(), data)
