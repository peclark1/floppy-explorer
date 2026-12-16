from pathlib import Path
import tempfile
import unittest

from fat12 import FAT12
from file_export import export_selection, stage_drag
from test_explorer import fixture


class FileExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.archive = self.temp / 'archive'
        self.archive.mkdir()
        self.image = self.archive / 'test.img'
        fixture(self.image)
        self.reader = FAT12(self.image)
        self.entries = list(self.reader.walk())

    def test_drag_offers_files_and_folders_once_from_a_private_copy(self):
        original = self.image.read_bytes()
        file, folder, child = self.entries
        roots, entries = export_selection(self.entries, [folder, child, file])
        self.assertEqual(roots, [file, folder])
        batch, paths = stage_drag(
            self.reader, roots, entries, self.temp / 'export with spaces', self.archive)
        self.assertEqual(tuple(Path(path) for path in paths), (batch/'README.TXT', batch/'SUBDIR'))
        self.assertEqual((batch/'README.TXT').read_bytes(), b'hello\n')
        self.assertEqual((batch/'SUBDIR/BINARY.DAT').read_bytes(), b'\0\1\2\xff')
        self.assertEqual(self.image.read_bytes(), original)

    def test_single_nested_file_is_offered_directly(self):
        child = self.entries[-1]
        roots, entries = export_selection(self.entries, [child])
        batch, paths = stage_drag(self.reader, roots, entries, self.temp/'export', self.archive)
        self.assertEqual(paths, (str(batch/'SUBDIR/BINARY.DAT'),))
        self.assertFalse((batch/'README.TXT').exists())

    def test_drag_staging_refuses_archive_overlap(self):
        with self.assertRaisesRegex(ValueError, 'overlaps the archive'):
            stage_drag(self.reader, self.entries, self.entries, self.archive/'exports', self.archive)
        self.assertFalse((self.archive/'exports').exists())
