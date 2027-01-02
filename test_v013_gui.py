"""Opt-in Tk integration tests, run on Linux with an isolated display."""
from contextlib import contextmanager
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

import catalog_store
from collections_model import Collection
from groups import new_group
from test_explorer import fixture


@unittest.skipUnless(os.environ.get('FLOPPY_GUI_TESTS') == '1', 'requires a test display')
class BrowserGUITests(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        import explorer
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.media = self.base / 'media'
        self.media.mkdir()
        fixture(self.media / 'Disk A.img')
        fixture(self.media / 'Disk B.img')
        self.win = tk.Tk()
        self.win.geometry('1200x800')
        self.enterContext(patch.object(explorer, 'STATE', self.base / 'config' / 'state.json'))
        self.app = explorer.App(self.win, self.media)
        self.addCleanup(self.app.close)
        self.wait_for(lambda: self.app.metadata_writable() and self.app.fs is not None)

    def wait_for(self, condition):
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            self.win.update()
            if condition():
                return
            time.sleep(.02)
        self.fail('Timed out waiting for Tk state')

    def test_theme_switch_persists_and_resizes_treeviews(self):
        import json
        from tkinter import font
        default = font.nametofont('TkDefaultFont', root=self.win)
        original = default.actual('size')
        self.addCleanup(default.configure, size=original)
        default.configure(size=25)
        for mode in ('Dark', 'Light', 'System'):
            self.app.theme_choice.set(mode)
            self.app.change_appearance()
            style = self.app.appearance.style
            self.assertGreaterEqual(int(style.lookup('Treeview', 'rowheight')), default.metrics('linespace') + 6)
            self.assertEqual(json.loads(self.app.preference_file.read_text())['appearance'], mode)

    def test_group_search_multi_selection_and_disk_notes(self):
        app = self.app
        group = new_group('Historical release', ['Disk A.img', 'Disk B.img'])
        group.update(expected=3)
        group['members'][0].update(number=1, role='System')
        group['members'][1].update(number=2, role='Tools')
        app.apply_catalog(lambda data: data['groups'].update({group['id']: group}))
        self.wait_for(lambda: group['id'] in app.catalog_data['groups'])
        app.view.set('Groups')
        app.change_view()
        app.search.set('historical')
        row = app.disks.get_children()[0]
        self.assertEqual(app.disks.item(row, 'text'), 'Historical release (2/3)')
        a, b, missing = app.disks.get_children(row)
        self.assertIn('Missing', app.disks.item(missing, 'text'))
        app.disks.focus(b)
        app.disks.selection_set(a, b)
        app.select_disk()
        self.assertEqual(app.current.name, 'Disk B.img')
        self.assertIn('2 selected', app.active_disk.get())
        app.notes.insert('1.0', 'Shared research')
        self.win.update()
        app.save_note()
        self.wait_for(lambda: app.catalog_data['images'].get('Disk B.img', {}).get('notes') == 'Shared research')
        self.assertEqual(str(app.disks['selectmode']), 'extended')

    def test_disk_list_grouping_missing_capture_and_variant_selection(self):
        app = self.app
        for number in (1, 3):
            folder = self.media / f'Example disk {number}'
            folder.mkdir()
            (folder / 'archive.json').write_text('{"label":"Example Disk '+str(number)+' of 3"}')
            (folder / 'example.scp').write_bytes(b'capture')
            if number == 1:
                fixture(folder / 'example.img')
                fixture(folder / 'example.decoded-ibm.360.img')
        app.refresh()
        self.wait_for(lambda: len(app.disk_rows) == 4)
        app.search.set('example')
        self.assertEqual(len(app.disk_rows), 2)
        self.assertTrue(all(not app.disks.get_children(row) for row in app.disks.get_children()))
        header = next(iter(app.set_rows))
        self.assertIn('1 possibly missing', app.disks.item(header, 'text'))
        app.disks.focus(header)
        app.select_set()
        self.assertEqual(len(app.disks.selection()), 2)
        self.assertEqual(len(app.selected_disks()), 1)
        image_row = next(row for row,d in app.disk_rows.items() if d.images)
        app.disks.focus(image_row)
        app.disks.selection_set(image_row)
        app.select_disk()
        app.image_choice.set('example.decoded-ibm.360.img')
        app.choose_archive_image()
        self.assertEqual(app.current.name, 'example.decoded-ibm.360.img')
        app.populate()
        self.assertEqual(app.current.name, 'example.decoded-ibm.360.img')
        app.filter.set('Without images')
        app.populate()
        self.assertEqual(len(app.disk_rows), 1)
        self.assertIsNone(app.current)
        self.assertEqual(app.active_archive.status, 'Needs decoding')
        self.assertNotIn('disabled', app.decode_button.state())

    def test_shared_mode_refresh_and_disconnection_with_mock_transport(self):
        app = self.app
        external_directory = self.base / 'shared'
        external_directory.mkdir()
        collection = Collection(str(uuid4()), 'Shared fixture', self.media, external_directory, 'shared')
        original_directory = catalog_store._directory

        @contextmanager
        def test_directory(path, shared, **options):
            with original_directory(path, False, **options) as directory:
                yield directory

        with patch('catalog_store._directory', test_directory):
            independent = catalog_store.CatalogStore(external_directory, 'local', collection.id)
            independent.create(collection.id, collection.name)
            app.use_collection(collection)
            self.wait_for(lambda: app.metadata_writable() and app.current is not None)
            independent.commit(0, lambda data: data['images'].update({'Disk A.img': {'favorite': True}}))
            self.wait_for(lambda: app.catalog_data['revision'] == 1)
            external_directory.rename(self.base / 'offline')
            app.read_catalog()
            self.wait_for(lambda: app.catalog_status == 'unavailable')
            self.assertTrue(app.catalog_data['images']['Disk A.img']['favorite'])
            self.assertIn('stale metadata (read-only)', app.connection.get())
            self.assertEqual(str(app.notes['state']), 'disabled')
            self.assertFalse(external_directory.exists())
            self.assertTrue(app.media_available)
