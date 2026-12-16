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

    def test_directory_discovery_geometry_and_preferred_disk(self):
        from dataclasses import replace
        from boot_library import discover_directory, enable_directory_library, preferred_boot_id
        root = Path(self.directory) / 'shared boot disks'
        root.mkdir()
        a, b = root / 'Dos6.22.img', root / 'Dos6.22-5.25.img'
        a.write_bytes(b'A' * (1440 * 1024))
        b.write_bytes(b'B' * (1200 * 1024))
        (root / 'notes.txt').write_text('not a disk')
        (root / 'Empty.img').touch()
        collection = replace(self.collection, boot_directory=root)
        self.assertEqual(Collection(**collection.config()), collection)
        entries, skipped = discover_directory(collection, {})
        self.assertEqual(len(entries), 2)
        self.assertEqual(len(skipped), 1)
        preferred = preferred_boot_id(entries)
        self.assertEqual(entries[preferred]['name'], 'DOS 6.22')
        self.assertEqual(entries[preferred]['drive_type'], '3.5" 1.44 MB')
        self.assertEqual(entries[preferred]['status'], 'Unverified')
        other = next(key for key in entries if key != preferred)
        self.assertEqual(entries[other]['drive_type'], '5.25" 1.2 MB')
        self.assertEqual(preferred_boot_id(entries, other), other)
        before = {path: image_digest(path) for path in (a, b)}

        def add(data):
            enable_directory_library(data)
            data['boot_disks'].update(entries)

        result = self.store.commit(0, add).data
        self.assertEqual(result['schema'], 3)
        self.assertEqual(self.store.open().data, result)
        self.assertEqual(entry_path(collection, entries[preferred]), a)
        self.assertFalse((collection.catalog_location / 'Boot Disks').exists())
        self.assertEqual({path: image_digest(path) for path in (a, b)}, before)
        self.assertEqual(discover_directory(collection, entries)[0], {})
        self.assertEqual(discover_directory(collection, {})[0], entries)
        entries[preferred]['name'] = 'My edited boot disk'
        self.assertEqual(discover_directory(collection, entries)[0], {})
        self.assertEqual(entries[preferred]['name'], 'My edited boot disk')

    def test_directory_library_preserves_schema_two_entries_and_exports(self):
        from dataclasses import replace
        from boot_library import discover_directory, enable_directory_library
        root = Path(self.directory) / 'masters'
        root.mkdir()
        source = root / 'Dos5.0.img'
        fixture(source)
        collection = replace(self.collection, boot_directory=root)
        archive = new_boot_disk('Original', 'archive', 'boot.img')
        def add_old(data):
            enable_library(data)
            data['boot_disks'][archive['id']] = archive
        self.store.commit(0, add_old)
        new, _ = discover_directory(collection, {})
        def add_new(data):
            enable_directory_library(data)
            data['boot_disks'].update(new)
        data = self.store.commit(1, add_new).data
        self.assertEqual(data['boot_disks'][archive['id']], archive)
        document = portable_document(data)
        self.assertEqual(document['schema'], 'floppy-explorer-catalog-v4')
        self.assertEqual(portable_preview(collection, self.original, document).data['boot_disks'],
                         data['boot_disks'])
        missing = portable_preview(self.collection, self.original, document)
        self.assertEqual(len(missing.unresolved), 1)
        self.assertEqual(missing.data['boot_disks'], {archive['id']: archive})
        entry = next(iter(new.values()))
        with self.assertRaises(ValueError):
            entry_path(self.collection, entry)
        source.write_bytes(b'changed master')
        with self.assertRaisesRegex(ValueError, 'checksum'):
            entry_path(collection, entry)
        self.assertEqual(discover_directory(collection, new)[0], {})
        with self.assertRaises(ValueError):
            validate(dict(data, schema=2))

    def test_directory_references_cannot_escape_or_omit_checksum(self):
        from dataclasses import replace
        from boot_library import discover_directory, validate_library
        root = Path(self.directory) / 'masters'
        root.mkdir()
        source = root / 'disk.img'
        fixture(source)
        collection = replace(self.collection, boot_directory=root)
        entries, _ = discover_directory(collection, {})
        entry = next(iter(entries.values()))
        for name in ('../boot.img', 'nested/boot.img', '/boot.img'):
            altered = dict(entry, image=dict(kind='directory', path=name))
            with self.assertRaises(ValueError):
                validate_library({'boot_disks': {entry['id']: altered}})
        with self.assertRaises(ValueError):
            validate_library({'boot_disks': {entry['id']: dict(entry, sha256='')}})
        if hasattr(source, 'symlink_to'):
            try:
                (root / 'link.img').symlink_to(self.boot)
            except OSError:
                return  # Windows may require developer mode.
            discovered, skipped = discover_directory(collection, entries)
            self.assertFalse(discovered)
            self.assertTrue(any('link.img' in notice for notice in skipped))

    def _capture_fixture(self, root):
        import json
        folder = root / 'IBM' / 'ASSEMBLER'
        folder.mkdir(parents=True)
        for ext in ('img', 'imd', 'scp'):
            (folder / ('ASSEMBLER-read1.' + ext)).write_bytes(('original ' + ext).encode())
        (folder / 'ASSEMBLER-read2.scp').write_bytes(b'original retry')
        (folder / 'capture-read1.log').write_text('Original capture command')
        (folder / 'archive.json').write_text(json.dumps({
            'label': 'Assembler', 'source': 'ASSEMBLER-read1.scp',
            'source_scp': '/home/peclark/floppy-archives/IBM/ASSEMBLER/ASSEMBLER-read1.scp',
            'details': {'image': 'ASSEMBLER-read1.img'}}))
        (folder / 'SHA256SUMS').write_text(''.join(
            f'{image_digest(path)}  {path.name}\n' for path in sorted(folder.iterdir())))
        return folder

    def test_rename_entire_capture_and_staging(self):
        import json
        from group_ui import rename_capture
        from groups import new_group
        from catalog import verify
        shared = self._capture_fixture(self.collection.media_root)
        staging = Path(self.directory) / 'staging'
        staged = self._capture_fixture(staging)
        old = 'IBM/ASSEMBLER/ASSEMBLER-read1.img'
        new = 'IBM/Microsoft-MASM/Microsoft-MASM-read1.img'
        hashes = {p.name: image_digest(p) for p in shared.iterdir()
                  if p.name not in ('archive.json', 'SHA256SUMS')}
        group = new_group('Tools', [old])
        entry = new_boot_disk('Archive image', 'archive', old)

        def metadata(data):
            enable_library(data)
            data['images'][old] = {'notes': 'Preserve notes', 'favorite': True}
            data['groups'][group['id']] = group
            data['boot_disks'][entry['id']] = entry

        self.store.commit(0, metadata)
        result, paths = rename_capture(self.collection, self.store, old,
                                       'Microsoft-MASM', 1, staging_root=staging)
        self.assertEqual(result.detail, '')
        self.assertEqual(paths[old], new)
        self.assertFalse(shared.exists())
        self.assertFalse(staged.exists())
        for root in (self.collection.media_root, staging):
            renamed = root / 'IBM' / 'Microsoft-MASM'
            for filename, digest in hashes.items():
                self.assertEqual(image_digest(renamed / filename.replace('ASSEMBLER', 'Microsoft-MASM')), digest)
            manifest = json.loads((renamed / 'archive.json').read_text())
            self.assertEqual(manifest['label'], 'Microsoft-MASM')
            self.assertEqual(manifest['source'], 'Microsoft-MASM-read1.scp')
            self.assertTrue(manifest['source_scp'].endswith('/Microsoft-MASM/Microsoft-MASM-read1.scp'))
            self.assertEqual(manifest['rename_history'][0]['previous_label'], 'Assembler')
            self.assertTrue(all(row[1] == 'MATCH' for row in verify(renamed)))
        self.assertEqual(result.data['images'][new]['notes'], 'Preserve notes')
        self.assertEqual(result.data['groups'][group['id']]['members'][0]['path'], new)
        self.assertEqual(result.data['boot_disks'][entry['id']]['image']['path'], new)
        self.assertEqual(self.store.open().data, result.data)

    def test_capture_rename_blocks_collision_and_preserves_old_on_failure(self):
        from group_ui import rename_capture
        from unittest.mock import patch
        folder = self._capture_fixture(self.collection.media_root)
        old = 'IBM/ASSEMBLER/ASSEMBLER-read1.img'
        collision = folder.with_name('Existing')
        collision.mkdir()
        with self.assertRaises(FileExistsError):
            rename_capture(self.collection, self.store, old, 'Existing', 0)
        with self.assertRaises(ValueError):
            rename_capture(self.collection, self.store, old, '../escape', 0)
        original = (folder / 'ASSEMBLER-read1.img').read_bytes()
        with patch('catalog_store._publish', side_effect=OSError('publication interrupted')):
            with self.assertRaisesRegex(ValueError, 'Original captures were retained'):
                rename_capture(self.collection, self.store, old, 'Corrected', 0)
        self.assertEqual((folder / 'ASSEMBLER-read1.img').read_bytes(), original)
        self.assertEqual((folder.with_name('Corrected') / 'Corrected-read1.img').read_bytes(), original)

    def test_capture_rename_refuses_bad_checksum(self):
        from group_ui import rename_capture
        folder = self._capture_fixture(self.collection.media_root)
        image = folder / 'ASSEMBLER-read1.img'
        image.write_bytes(b'changed after capture')
        with self.assertRaisesRegex(ValueError, 'Existing checksum mismatch'):
            rename_capture(self.collection, self.store, 'IBM/ASSEMBLER/ASSEMBLER-read1.img', 'New', 0)
        self.assertEqual(image.read_bytes(), b'changed after capture')
        self.assertEqual(self.store.open().data['revision'], 0)

    def test_86box_explicit_confirmation_survives_stale_preference_saves(self):
        import json
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from emulator_ui import box86_start, launch_confirmation_enabled, save_launch_confirmation
        preference = Path(self.directory) / 'preferences-v013.json'
        preference.write_text(json.dumps({'confirm_86box_launch': False}))
        app = SimpleNamespace(state={'confirm_86box_launch': True}, session=None,
                              preference_file=preference, root=self.collection.media_root,
                              win=Mock(), digest_file=image_digest, status=Mock(),
                              save_state=Mock(), poll=Mock())
        self.assertFalse(launch_confirmation_enabled(app))
        save_launch_confirmation(app, False)
        # A stale instance overwrites the ordinary preferences, but not the explicit choice.
        preference.write_text(json.dumps({'confirm_86box_launch': True}))
        app.state['confirm_86box_launch'] = True
        self.assertFalse(launch_confirmation_enabled(app))
        with patch('emulator_ui.messagebox.askokcancel') as prompt, \
                patch('emulator_ui.ExternalSession'):
            self.assertTrue(box86_start(app, [self.boot], {'kind': '86Box'}, False))
            prompt.assert_not_called()
        save_launch_confirmation(app, True)
        app.state['confirm_86box_launch'] = False
        self.assertTrue(launch_confirmation_enabled(app))

