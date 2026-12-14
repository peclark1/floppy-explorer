import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from archive_index import ArchiveIndex, matches
from test_explorer import fixture

class IndexTests(unittest.TestCase):
    def test_matching(self):
        self.assertTrue(matches('SUBDIR/BINARY.DAT','*.dat'))
        self.assertTrue(matches('SUBDIR/BINARY.DAT',r'subdir\binary.*'))
        self.assertTrue(matches('README.TXT','readme'))
        self.assertFalse(matches('SUBDIR/BINARY.DAT','*.bas'))
        self.assertFalse(matches('SUBDIR/BINARY.DAT','subdir'))
    def test_cache_and_invalidation(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); image=root/'original.img'; fixture(image); original=image.read_bytes(); db=root/'cache'/'index.db'
            with ArchiveIndex(db) as idx:
                scan=idx.scan(image,'*.dat'); self.assertFalse(scan.cached); self.assertEqual([m.path for m in scan.matches],['SUBDIR/BINARY.DAT']); self.assertEqual(scan.matches[0].size,4)
            with ArchiveIndex(db) as idx:
                with patch('archive_index.open_fs',side_effect=AssertionError('cache should be used')):
                    scan=idx.scan(image,'README'); self.assertTrue(scan.cached); self.assertEqual(scan.matches[0].path,'README.TXT')
                self.assertEqual(image.read_bytes(),original)
                modified=bytearray(original); modified[2560:2568]=b'CHANGED '; image.write_bytes(modified)
                scan=idx.scan(image,'changed'); self.assertFalse(scan.cached); self.assertEqual(len(scan.matches),1)
                self.assertFalse(idx.scan(image,'readme').matches)
                self.assertFalse(idx.scan(image,'changed',rebuild=True).cached)
    def test_unsupported_and_deleted(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); p=root/'invalid.img'; p.write_bytes(bytes(360*1024))
            with ArchiveIndex(root/'index.db') as idx:
                self.assertTrue(idx.scan(p,'*').error); self.assertTrue(idx.scan(p,'*').cached)
                fixture(p); self.assertEqual(len(idx.scan(p,'*').matches),2)
                p.unlink(); self.assertTrue(idx.scan(p,'*').error)
    def test_warning(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); p=root/'warning.img'; fixture(p); b=bytearray(p.read_bytes()); b[1600]=1; p.write_bytes(b)
            with ArchiveIndex(root/'index.db') as idx:
                self.assertTrue(idx.scan(p,'*').warning); self.assertTrue(idx.scan(p,'*').warning)
