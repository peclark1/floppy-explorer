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

    def test_historical_pc_dialog(self):
        from historical_pc_ui import historical_pc_dialog
        import tkinter.ttk as ttk
        dialog=historical_pc_dialog(self.app,self.base/'historical-pcs')
        self.win.update()
        self.assertIsNotNone(dialog)
        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)
        widgets=list(descendants(dialog))
        labels=[str(w.cget('text')) for w in widgets if isinstance(w,ttk.Button)]
        self.assertIn('Run 86Box',labels)
        self.assertIn('Duplicate / customize…',labels)
        self.assertIn('Snapshot machine as OS template…',labels)
        profiles=next(w for w in widgets if isinstance(w,ttk.Combobox) and
                      any('IBM PC 5150' in v for v in w.cget('values')))
        self.assertEqual(len(profiles.cget('values')),10)
        dialog.destroy()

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

    def test_single_disk_folder_multi_selection_and_expand_persistence(self):
        import json
        self.app.view.set('Folders')
        self.app.change_view()
        for folder, names in [('Disk 10', ['a.img']), ('Disk 2', ['a.img']), ('Disk 3', ['a.img','b.img'])]:
            path = self.media / folder
            path.mkdir()
            for name in names:
                fixture(path / name)
        self.app.refresh()
        self.wait_for(lambda: len(self.app.images) == 6)
        tree = self.app.disks
        rows = {tree.item(row, 'text'): row for row in tree.get_children()}
        names = [tree.item(row, 'text') for row in tree.get_children() if row in self.app.browser_nodes]
        self.assertEqual(names, ['Disk 2', 'Disk 3', 'Disk 10'])
        one, two, multi = rows['Disk 2'], rows['Disk 10'], rows['Disk 3']
        tree.focus(one)
        tree.selection_set(one, two)
        self.app.select_disk()
        self.assertEqual(self.app.current, self.media / 'Disk 2/a.img')
        self.assertEqual(set(self.app.selected_disks()), {self.media / 'Disk 2/a.img', self.media / 'Disk 10/a.img'})
        tree.focus(multi)
        tree.selection_set(multi)
        self.app.select_disk()
        self.assertIsNone(self.app.current)
        self.app.expand_all(True)
        self.app.disks.column('#0', width=570)
        self.app.panes.sashpos(0, 490)
        self.app.save_state()
        stored = json.loads(self.app.preference_file.read_text())
        self.assertIn('Disk 3', stored['expanded_browser'][self.app.collection.id]['Folders'])
        self.assertEqual(stored['browser_dimensions']['name'], 570)
        self.assertEqual(stored['browser_dimensions']['pane'], 490)
        self.app.populate()
        row = next(r for r in tree.get_children() if tree.item(r, 'text') == 'Disk 3')
        self.assertTrue(tree.item(row, 'open'))
        self.assertEqual(tree.selection(), (row,))

    def test_group_context_menu_rename_heading_and_edit_member(self):
        from types import SimpleNamespace
        import tkinter as tk
        from tkinter import ttk
        from catalog_store import CatalogStore
        app = self.app
        group = new_group('Group 2', ['Disk A.img'])
        key = group['id']
        app.apply_catalog(lambda data: data['groups'].update({key: group}))
        self.wait_for(lambda: key in app.catalog_data['groups'])
        app.view.set('Groups')
        app.search.set('Group 2')
        app.change_view()
        self.win.update()
        tree = app.disks
        heading = next(row for row in tree.get_children() if app.row_groups.get(row) == key)
        tree.item(heading, open=True)
        self.win.update()

        def menu(row, label):
            _, y, _, h = tree.bbox(row)
            event = SimpleNamespace(num=3, y=y + h // 2, x_root=tree.winfo_rootx()+40,
                                    y_root=tree.winfo_rooty()+y+h//2)
            app.browser_menu(event)
            menu = app._disk_menu
            index = next(index for index in range(menu.index('end') + 1)
                         if menu.type(index) == 'command' and menu.entrycget(index,'label') == label)
            menu.invoke(index)
            menu.unpost()

        with patch('group_ui.simpledialog.askstring', return_value='Group 10'):
            menu(heading, 'Rename group…')
            self.wait_for(lambda: app.catalog_data['groups'][key]['name'] == 'Group 10')
        app.search.set('Group 10')
        heading = next(row for row in tree.get_children() if app.row_groups.get(row) == key)
        self.win.update()
        member = tree.get_children(heading)[0]
        menu(member, 'Edit group properties…')
        self.wait_for(lambda: any(isinstance(w,tk.Toplevel) and w.title() == 'Edit disk group'
                                  for w in self.win.winfo_children()))
        dialog = next(w for w in self.win.winfo_children() if isinstance(w,tk.Toplevel) and w.title() == 'Edit disk group')
        def widgets(widget):
            yield widget
            for child in widget.winfo_children():
                yield from widgets(child)
        control = next(w for w in widgets(dialog) if isinstance(w,ttk.Button) and w['text']=='Number / role…')
        with patch('group_ui.simpledialog.askstring', side_effect=['2','Installer']):
            control.invoke()
        button = next(w for w in widgets(dialog) if isinstance(w,ttk.Button) and w['text']=='Save group')
        self.assertTrue(button.winfo_viewable())
        button.invoke()
        self.wait_for(lambda: app.catalog_data['revision'] == 3)
        restarted = CatalogStore(app.collection.catalog_location, 'local', app.collection.id).open()
        self.assertEqual(restarted.data['groups'][key]['members'][0],dict(path='Disk A.img',number=2,role='Installer'))

    def test_launch_actions_visible_with_large_fonts(self):
        from tkinter import ttk, font
        from emulator_ui import box86_dialog
        app = self.app
        default = font.nametofont('TkDefaultFont', root=self.win)
        default.configure(size=23)
        for theme in ('Light', 'Dark', 'System'):
            app.appearance.set(theme)
            for dialog, caption in ((box86_dialog(app), 'Launch 86Box'), (app.launch_dialog(), 'Launch DOSBox')):
                self.win.update()
                pending = list(dialog.winfo_children())
                while pending:
                    child = pending.pop()
                    if isinstance(child, ttk.Button) and child['text'] == caption:
                        break
                    pending.extend(child.winfo_children())
                else:
                    self.fail(caption + ' was not created')
                self.assertTrue(child.winfo_viewable())
                self.assertLessEqual(child.winfo_rooty()+child.winfo_height(),
                                     dialog.winfo_rooty()+dialog.winfo_height())
                self.assertLessEqual(child.winfo_rootx()+child.winfo_width(),
                                     dialog.winfo_rootx()+dialog.winfo_width())
                dialog.destroy()

    def test_invalid_saved_pane_position_and_collapsed_sash_recovery(self):
        import json
        app = self.app
        self.win.update()
        self.assertGreaterEqual(app.panes.winfo_width(), 600)
        for invalid in (0, -10, 100000, None):
            app._pane_ready = False
            app._saved_pane = invalid
            app.restore_pane()
            self.win.update()
            self.assertGreaterEqual(app.panes.sashpos(0), 260)
            self.assertLessEqual(app.panes.sashpos(0), app.panes.winfo_width() - 320)
            self.assertGreater(app.disks.winfo_width(), 100)
        app.panes.sashpos(0, 0)
        app.finish_pane_resize()
        self.win.update()
        saved = json.loads(app.preference_file.read_text())
        self.assertGreaterEqual(saved['browser_dimensions']['pane'], 260)
        app.panes.sashpos(0, app.panes.winfo_width())
        app.finish_pane_resize()
        self.assertLessEqual(app.panes.sashpos(0), app.panes.winfo_width() - 320)

    def test_valid_saved_pane_restored_before_preferences_are_rewritten(self):
        import json
        app = self.app
        self.win.update()
        app._pane_ready = False
        app._saved_pane = 380
        app.state.setdefault('browser_dimensions', {})['pane'] = 380
        app.panes.sashpos(0, 0)
        app.save_state()
        self.assertEqual(json.loads(app.preference_file.read_text())['browser_dimensions']['pane'], 380)
        app.restore_pane()
        self.win.update()
        self.assertEqual(app.panes.sashpos(0), 380)

    def test_emulator_settings_save_disables_86box_launch_prompt(self):
        import json
        from tkinter import ttk
        from emulator_ui import box86_start, launch_confirmation_enabled
        app = self.app
        dialog = app.emulator_settings()
        self.win.update()
        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)
        checkbox = next(w for w in descendants(dialog)
                        if isinstance(w, ttk.Checkbutton) and
                        w['text'] == 'Confirm before launching an 86Box virtual machine')
        self.assertTrue(checkbox.instate(['selected']))
        checkbox.invoke()
        self.assertFalse(checkbox.instate(['selected']))
        save = next(w for w in descendants(dialog) if isinstance(w, ttk.Button) and w['text'] == 'Save')
        save.invoke()
        self.assertFalse(launch_confirmation_enabled(app))
        persisted = app.preference_file.with_name('86box-launch-confirmation.json')
        self.assertIs(json.loads(persisted.read_text())['confirm_86box_launch'], False)
        app.state['confirm_86box_launch'] = True
        app.save_state()
        with patch('emulator_ui.messagebox.askokcancel') as prompt, \
                patch('emulator_ui.ExternalSession'), \
                patch.object(app.win, 'after'):
            try:
                self.assertTrue(box86_start(app, [app.current], {'kind': '86Box'}, False))
                prompt.assert_not_called()
            finally:
                app.session = None
        dialog = app.emulator_settings()
        self.win.update()
        checkbox = next(w for w in descendants(dialog) if isinstance(w, ttk.Checkbutton)
                        and w['text'] == 'Confirm before launching an 86Box virtual machine')
        self.assertFalse(checkbox.instate(['selected']))
        dialog.destroy()
