"""Boot-disk catalog, physical identities and disposable launch regressions."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

from boot_library import assignment, enable_library, entry_path, image_digest, import_master, new_boot_disk
from catalog_store import CatalogStore, validate
from collections_model import Collection
from groups import natural_key
from migration import portable_document, portable_preview
from session import Session
from test_explorer import fixture


class BootLibraryTests(unittest.TestCase):
    def setUp(self):
        self.directory = self.enterContext(tempfile.TemporaryDirectory())
        root = Path(self.directory).resolve()
        media, catalog = root / 'media', root / 'catalog'
        media.mkdir()
        catalog.mkdir()
        self.collection = Collection(str(uuid4()), 'Boot tests', media, catalog)
        self.store = CatalogStore(catalog, 'local', self.collection.id)
        self.original = self.store.create(self.collection.id, self.collection.name).data
        self.boot = media / 'boot.img'
        self.data = media / 'data.img'
        fixture(self.boot)
        fixture(self.data)

    def test_natural_order(self):
        self.assertEqual(sorted(['dIsK 10', 'Disk 2', 'disk 1', 'disk 11'], key=natural_key),
                         ['disk 1', 'Disk 2', 'dIsK 10', 'disk 11'])

    def test_lazy_schema_upgrade_and_archive_reference(self):
        entry = new_boot_disk('Archive DOS', 'archive', 'boot.img')
        self.assertEqual(self.original['schema'], 1)

        def add(data):
            enable_library(data)
            data['boot_disks'][entry['id']] = entry

        catalog = self.store.commit(0, add).data
        self.assertEqual(catalog['schema'], 2)
        self.assertEqual(self.store.open().data, catalog)
        self.assertEqual(entry_path(self.collection, entry), self.boot)
        with self.assertRaises(ValueError):
            validate(dict(self.original, boot_disks={entry['id']: entry}))
        with self.assertRaises(ValueError):
            self.store.commit(1, lambda data: data.update(schema=1))
        export = portable_document(catalog)
        preview = portable_preview(self.collection, self.original, export)
        self.assertEqual(preview.data['boot_disks'], catalog['boot_disks'])

    def test_import_edit_and_remove_retains_master(self):
        boot_id = str(uuid4())
        entry = new_boot_disk('Imported DOS', 'imported', boot_id + '.img', boot_id)
        original = self.boot.read_bytes()
        entry['sha256'] = hashlib.sha256(original).hexdigest()

        def add(data):
            enable_library(data)
            data['boot_disks'][boot_id] = entry

        self.store.commit(0, add, prepare=lambda directory: import_master(directory, self.boot, entry))
        master = entry_path(self.collection, entry)
        self.assertEqual(master.read_bytes(), original)
        self.store.commit(1, lambda data: data['boot_disks'][boot_id].update(status='Known good'))
        self.assertEqual(self.store.open().data['boot_disks'][boot_id]['status'], 'Known good')
        self.store.commit(2, lambda data: data['boot_disks'].pop(boot_id))
        self.assertEqual(self.store.open().data['boot_disks'], {})
        self.assertEqual(master.read_bytes(), original)
        self.assertEqual(self.boot.read_bytes(), original)

    def test_boot_pair_copies_and_bios_slots(self):
        before = self.boot.read_bytes(), self.data.read_bytes()
        a, b = assignment('Boot from library', self.data, self.boot)
        self.assertEqual((a, b), (self.boot, self.data))
        self.assertEqual(assignment('Boot installed hard disk', self.data, disk_in_b=True), (None, self.data))
        self.assertEqual(assignment('Boot from library', self.data, self.boot, swap=True), (self.data, self.boot))
        session = Session([a], b, boot=True, command='dosbox')
        try:
            config = session.config.read_text()
            self.assertIn('imgmount 0', config)
            self.assertIn('imgmount 1', config)
            self.assertIn('boot -l a', config)
            self.assertNotIn(str(self.boot), config)
            for copy in session.copies:
                copy.write_bytes(b'guest writes')
        finally:
            session.cleanup()
        self.assertEqual((self.boot.read_bytes(), self.data.read_bytes()), before)
        self.assertFalse(session.root.exists())

    def test_startup_confirmation_only_controls_prompt(self):
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from emulator_ui import box86_start
        app = SimpleNamespace(state={}, session=None, root=self.collection.media_root, win=Mock(),
                              digest_file=image_digest, status=Mock(), save_state=Mock(), poll=Mock())
        profile = {'kind': '86Box', 'args': ['-P', '{session}']}
        with patch('emulator_ui.messagebox.askokcancel', return_value=False) as prompt, \
                patch('emulator_ui.ExternalSession') as session:
            self.assertFalse(box86_start(app, [self.boot], profile, False))
            prompt.assert_called_once()
            session.assert_not_called()
            prompt.reset_mock()
            app.state['confirm_86box_launch'] = False
            self.assertTrue(box86_start(app, [self.boot], profile, False))
            prompt.assert_not_called()
            session.assert_called_once()

    def test_86box_default_drive_and_independent_slots(self):
        from box86 import FloppyConfig, fields, SECTION
        vm = Path(self.directory) / 'stopped VM'
        vm.mkdir()
        config = vm / '86box.cfg'
        config.write_text('[Machine]\nmachine = ibmat\n[Floppy and CD-ROM drives]\n')
        working = Path(self.directory) / 'disposable.img'
        fixture(working)
        first = FloppyConfig(vm, [working], ['Auto', 'Auto'], slots=[1], strict=True)
        try:
            values = fields(config.read_text())
            self.assertEqual(values[(SECTION.casefold(),'fdd_02_fn')], working.as_posix())
            self.assertNotIn((SECTION.casefold(),'fdd_01_fn'), values)
            with self.assertRaisesRegex(ValueError, 'already in use'):
                FloppyConfig(vm, [working], ['Auto', 'Auto'], slots=[1], strict=True)
            config.write_text(config.read_text() + '\n[Video]\nnew_appearance = on\n')
        finally:
            first.finish(True)
        self.assertIn('new_appearance = on', config.read_text())
        self.assertNotIn(working.name, config.read_text())

    def test_physical_rename_preserves_catalog_and_checksum_references(self):
        from group_ui import rename_archive_image
        from groups import new_group
        from catalog import verify
        before = self.boot.read_bytes()
        checksum = image_digest(self.boot)
        manifest = self.boot.parent / 'SHA256SUMS'
        manifest.write_text(f'{checksum}  boot.img\n')
        group = new_group('DOS disks', ['boot.img', 'data.img'])
        entry = new_boot_disk('DOS boot', 'archive', 'boot.img')

        def add(data):
            enable_library(data)
            data['groups'][group['id']] = group
            data['boot_disks'][entry['id']] = entry
            data['images']['boot.img'] = {'notes': 'Keep this note', 'favorite': True,
                                          'checksums': checksum}
            data['images']['data.img'] = {'catalog_documents': ['boot.img']}

        self.store.commit(0, add)
        result = rename_archive_image(self.collection, self.store, 'boot.img',
                                      'Corrected name.img', 1)
        target = self.boot.with_name('Corrected name.img')
        self.assertEqual(result.detail, '')
        self.assertEqual(target.read_bytes(), before)
        self.assertFalse(self.boot.exists())
        self.assertEqual(result.data['revision'], 2)
        self.assertNotIn('boot.img', result.data['images'])
        self.assertEqual(result.data['images']['Corrected name.img']['notes'], 'Keep this note')
        self.assertTrue(result.data['images']['Corrected name.img']['favorite'])
        self.assertEqual(result.data['images']['Corrected name.img']['checksums'], checksum)
        self.assertEqual(result.data['groups'][group['id']]['members'][0]['path'], 'Corrected name.img')
        self.assertEqual(result.data['images']['data.img']['catalog_documents'], ['Corrected name.img'])
        self.assertEqual(entry_path(self.collection, result.data['boot_disks'][entry['id']]), target)
        self.assertEqual(manifest.read_text(), f'{checksum}  Corrected name.img\n')
        self.assertEqual([row[1] for row in verify(self.collection.media_root)], ['MATCH'])
        self.assertEqual(self.store.open().data, result.data)

    def test_physical_rename_rejects_collisions_and_invalid_names(self):
        from group_ui import rename_archive_image
        original = self.boot.read_bytes()
        other = self.data.read_bytes()
        for name in ('data.img', 'DATA.img', '../escape.img', 'elsewhere/boot.img',
                     'bad.imd', 'boot.img', 'CON.img'):
            with self.subTest(name=name), self.assertRaises((OSError, ValueError)):
                rename_archive_image(self.collection, self.store, 'boot.img', name, 0)
        self.assertEqual(self.boot.read_bytes(), original)
        self.assertEqual(self.data.read_bytes(), other)
        self.assertEqual(self.store.open().data['revision'], 0)

    def test_physical_rename_without_metadata_and_stale_revision(self):
        from group_ui import rename_archive_image
        self.store.commit(0, lambda data: data.update(name='Updated collection'))
        with self.assertRaises(ValueError):
            rename_archive_image(self.collection, self.store, 'boot.img', 'new.img', 0)
        self.assertTrue(self.boot.exists())
        self.assertFalse(self.boot.with_name('new.img').exists())
        original = self.boot.read_bytes()
        result = rename_archive_image(self.collection, self.store, 'boot.img', 'new.img', 1)
        self.assertEqual(result.data['revision'], 2)
        self.assertEqual(self.boot.with_name('new.img').read_bytes(), original)
        self.assertFalse(self.boot.exists())

    def test_physical_rename_keeps_original_if_publication_fails(self):
        from group_ui import rename_archive_image
        from unittest.mock import patch
        original = self.boot.read_bytes()
        with patch('catalog_store._publish', side_effect=OSError('publication failed')):
            with self.assertRaisesRegex(ValueError, 'original was retained'):
                rename_archive_image(self.collection, self.store, 'boot.img', 'new.img', 0)
        self.assertEqual(self.boot.read_bytes(), original)
        self.assertEqual(self.boot.with_name('new.img').read_bytes(), original)

