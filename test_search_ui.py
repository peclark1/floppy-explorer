"""Cached search regression checks (no graphical display required)."""
import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from content_index import ContentIndex
from test_explorer import fixture

class SearchCacheTests(unittest.TestCase):
    def test_scope_counts_and_cached_modes(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); a=root/'a.img'; b=root/'b.img'; fixture(a); fixture(b)
            with ContentIndex(root/'index.db') as db:
                db.scan(a); db.scan(b)
                self.assertEqual(db.counts([a,b]),(2,4)); self.assertEqual(db.counts([a]),(1,2))
                with patch('content_index.open_fs',side_effect=AssertionError('Unexpected image read')):
                    self.assertEqual(len(list(db.results([a,b],'Files',pattern='readme.txt'))),2)
                    self.assertEqual(len(list(db.results([a,b],'Content','hello'))),2)
                    self.assertEqual(len(list(db.results([a,b],'Duplicate disks'))),2)
                    self.assertEqual(len(list(db.results([a],'Duplicate files'))),0)
    def test_duplicate_disk_size_from_cache(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); a=root/'a.img'; b=root/'b.img'; fixture(a); fixture(b)
            with ContentIndex(root/'index.db') as db:
                db.scan(a); db.scan(b); a.unlink(); b.unlink()
                self.assertEqual([r[2] for r in db.results([a,b],'Duplicate disks')],[360*1024]*2)
