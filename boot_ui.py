"""Boot library editing and startup selection."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from uuid import uuid4

from boot_library import (BOOT_SCHEMA, FIELDS, FORMATS, MAX_IMAGE, STATUSES, enable_library,
                          entry_path, image_digest, import_master, new_boot_disk, validate_library,
                          DIRECTORY_SCHEMA, discover_directory, enable_directory_library, preferred_boot_id)
from box86 import DRIVES
from dialog_layout import dialog_layout, show_modal
from groups import natural_key
from health_ui import show_text
from historical import open_fs


def library_picker(app, parent, emulator, saved=None):
    entries = app.catalog_data.get('boot_disks', {})
    choices = {}
    for key, entry in sorted(entries.items(), key=lambda item: natural_key(item[1]['name'])):
        if entry['compatible'] and not any(value == emulator or f'({emulator})' in value for value in entry['compatible']):
            continue
        label = f'{entry["name"]} · {entry["status"]} ({key[:8]})'
        choices[label] = key
    preferred = preferred_boot_id(entries, saved or app.state.get('default_boot_disks', {}).get(app.collection.id))
    value = tk.StringVar(parent, value=next((name for name, key in choices.items() if key == preferred), ''))
    field = ttk.Combobox(parent, textvariable=value, values=list(choices), width=42, state='readonly')

    def selection():
        key = choices.get(value.get())
        entry = app.catalog_data.get('boot_disks', {}).get(key)
        if not entry:
            raise ValueError('Choose a compatible boot disk from the library')
        return key, entry, entry_path(app.collection, entry)

    return field, selection


def approve_upgrade(app, parent):
    if app.catalog_data['schema'] >= BOOT_SCHEMA:
        return True
    return messagebox.askyesno(
        'Upgrade catalog for boot disks',
        'Save the boot library and upgrade this catalog to schema 2? The prior revision is retained. '
        'Install v0.13.1 on other computers before editing this collection there.', parent=parent)


def boot_editor(app, parent=None, *, key=None, archive=None, source=None, updated=None):
    parent = parent or app.win
    base = app.catalog_data['revision']
    identifier = key or str(uuid4())
    if key:
        draft = deepcopy(app.catalog_data['boot_disks'][key])
    else:
        try:
            if archive is None and source is None:
                return
            if source:
                suffix = source.suffix.lower()
                if suffix not in FORMATS or not 0 < source.stat().st_size <= MAX_IMAGE:
                    raise ValueError('Choose a nonempty supported floppy image no larger than 64 MiB')
                draft = new_boot_disk(source.stem, 'imported', identifier + suffix, identifier)
                draft['sha256'] = image_digest(source)
            else:
                draft = new_boot_disk(Path(archive).stem, 'archive', archive, identifier)
                entry_path(app.collection, draft, verify=False)
        except (OSError, ValueError) as error:
            app.error(error)
            return
    win = tk.Toplevel(parent)
    win.title('Edit boot disk' if key else 'Add boot disk')
    previous = parent.grab_current()
    body, footer = dialog_layout(win)
    ttk.Label(body, text=draft['image']['path'], wraplength=550).pack(anchor='w')
    values = {}
    grid = ttk.Frame(body)
    grid.pack(fill='x')
    grid.columnconfigure(1, weight=1)
    labels = dict(os='Operating system', drive_type='86Box drive type', sha256='Verified SHA-256',
                  compatible='Compatible emulators (comma separated)', status='Boot verification')
    for row, field in enumerate((*FIELDS, 'compatible', 'sha256', 'status')):
        ttk.Label(grid, text=labels.get(field, field.capitalize())).grid(row=row, column=0, sticky='w', pady=3)
        value = draft.get(field, '')
        values[field] = tk.StringVar(win, value=', '.join(value) if field == 'compatible' else value)
        if field == 'status':
            control = ttk.Combobox(grid, textvariable=values[field], values=STATUSES, state='readonly')
        elif field == 'drive_type':
            control = ttk.Combobox(grid, textvariable=values[field], values=('', *DRIVES), state='readonly')
        else:
            control = ttk.Entry(grid, textvariable=values[field], width=48,
                                state='readonly' if source and field == 'sha256' else 'normal')
        control.grid(row=row, column=1, sticky='ew', padx=(10, 0))

    def close():
        win.destroy()
        if previous and previous.winfo_exists():
            previous.grab_set()

    def finished():
        if win.winfo_exists():
            close()
        if updated:
            updated()

    def save():
        for field in (*FIELDS, 'sha256', 'status'):
            draft[field] = values[field].get().strip()
        draft['compatible'] = [item.strip() for item in values['compatible'].get().split(',') if item.strip()]
        try:
            validate_library({'boot_disks': {identifier: draft}})
            if not app.catalog_edit_error() and not approve_upgrade(app, win):
                return
            def edit(data):
                enable_library(data)
                data['boot_disks'][identifier] = deepcopy(draft)
            prepare = (lambda directory: import_master(directory, source, draft)) if source else None
            app.apply_catalog(edit, base=base, done=finished, prepare=prepare)
        except (OSError, ValueError) as error:
            messagebox.showerror('Boot disk', str(error), parent=win)

    ttk.Button(footer, text='Save boot disk', command=save).pack(side='right')
    ttk.Button(footer, text='Close', command=close).pack(side='right', padx=6)
    win.protocol('WM_DELETE_WINDOW', close)
    show_modal(win, parent)
    return win


def boot_library_dialog(app):
    win = tk.Toplevel(app.win)
    win.title('Boot Disk Library')
    win.transient(app.win)
    body, footer = dialog_layout(win)
    directory = tk.StringVar(win, value=str(app.collection.boot_directory or 'Not configured'))
    scan_status = tk.StringVar(win, value='Directory images are referenced in place, not copied.')
    settings = ttk.Frame(body)
    settings.pack(fill='x', pady=(0, 5))
    ttk.Label(settings, text='Boot disk directory').pack(anchor='w')
    directory_row = ttk.Frame(settings)
    directory_row.pack(fill='x')
    ttk.Label(directory_row, textvariable=directory, wraplength=550).pack(side='left', fill='x', expand=True)
    ttk.Button(directory_row, text='Choose directory…', command=lambda: choose_directory()).pack(side='right')
    ttk.Button(directory_row, text='Refresh library', command=lambda: refresh_directory()).pack(side='right', padx=4)
    ttk.Label(settings, textvariable=scan_status, wraplength=680).pack(anchor='w', pady=4)
    tree = app.tree(body, ('os', 'geometry', 'status'), ('Operating system', 'Geometry', 'Boot verification'), ('Boot disk',))
    tree.configure(height=10)
    tree.column('#0', width=220)
    tree.column('geometry', width=240)
    default = app.state.setdefault('default_boot_disks', {})

    def listing():
        selection = tree.selection()
        tree.delete(*tree.get_children())
        for key, entry in sorted(app.catalog_data.get('boot_disks', {}).items(),
                                 key=lambda item: natural_key(item[1]['name'])):
            name = ('★ ' if key == preferred_boot_id(app.catalog_data.get('boot_disks', {}), default.get(app.collection.id)) else '') + entry['name']
            os_version = ' '.join(filter(None, (entry.get('os'), entry.get('version'))))
            tree.insert('', 'end', iid=key, text=name,
                        values=(os_version, entry.get('drive_type') or entry.get('geometry', ''), entry['status']))
        if selection and tree.exists(selection[0]):
            tree.selection_set(selection[0])

    def choose_directory():
        path = filedialog.askdirectory(parent=win, title='Choose shared boot disk directory',
                                       initialdir=app.collection.boot_directory or app.collection.catalog_location.parent,
                                       mustexist=True)
        if not path:
            return
        try:
            collection = replace(app.collection, boot_directory=Path(path))
            if collection.boot_directory.is_symlink() or not collection.boot_directory.is_dir():
                raise ValueError('Choose an existing directory, not a symbolic link.')
            if collection.boot_directory != app.collection.boot_directory and any(
                    entry['image']['kind'] == 'directory' for entry in app.catalog_data.get('boot_disks', {}).values()):
                if not messagebox.askyesno('Change boot disk directory',
                        'Existing directory references will use the new location on this computer. '
                        'Their recorded checksums must still match. Continue?', parent=win):
                    return
            app.collection = collection
            app.state.setdefault('collections', {})[collection.id] = collection.config()
            app.save_state()
            directory.set(str(collection.boot_directory))
            refresh_directory()
        except (OSError, ValueError) as error:
            app.error(error)

    def refresh_directory():
        collection = app.collection
        if collection.boot_directory is None:
            scan_status.set('Choose the directory containing your boot images.')
            return
        scan_status.set('Scanning boot disk directory…')
        entries = deepcopy(app.catalog_data.get('boot_disks', {}))

        def failed(error):
            if win.winfo_exists():
                scan_status.set('Directory scan failed: ' + str(error))

        def scanned(result):
            if not win.winfo_exists() or collection != app.collection:
                return
            additions, skipped = result
            listing()
            current = app.catalog_data.get('boot_disks', {})
            existing = {entry['image']['path'].casefold() for entry in current.values()
                        if entry['image']['kind'] == 'directory'}
            additions = {key: entry for key, entry in additions.items()
                         if key not in current and entry['image']['path'].casefold() not in existing}
            summary = f'{len(additions)} new boot disk(s)' + (f'; {len(skipped)} skipped' if skipped else '')
            if not additions:
                scan_status.set('Library up to date. ' + summary + ('. ' + '; '.join(skipped[:3]) if skipped else ''))
                return
            if reason := app.catalog_edit_error():
                scan_status.set(summary + '. ' + reason + ' Use Refresh library to retry.')
                return
            if app.catalog_data['schema'] < DIRECTORY_SCHEMA and not messagebox.askyesno(
                    'Upgrade catalog for directory boot disks',
                    f'Add {len(additions)} directory image(s) by reference and upgrade the catalog to schema 3? '
                    'The previous revision is retained. Update Explorer on all computers before using this catalog.',
                    parent=win):
                scan_status.set('Directory discovery deferred. Refresh library to retry.')
                return

            def edit(data):
                enable_directory_library(data)
                for key, entry in additions.items():
                    data['boot_disks'].setdefault(key, entry)

            def saved():
                if win.winfo_exists():
                    listing()
                    scan_status.set(summary + ' added by reference; no image files copied.' +
                                    (' ' + '; '.join(skipped[:3]) if skipped else ''))

            if not app.apply_catalog(edit, done=saved):
                scan_status.set('Catalog busy. Use Refresh library to retry.')

        if not app.background('boot-directory', lambda: discover_directory(collection, entries), scanned, failed):
            scan_status.set('A directory scan is already running. Refresh again when it completes.')

    def chosen():
        selected = tree.selection()
        return selected[0] if selected else None

    def add(external=False):
        path = filedialog.askopenfilename(parent=win, initialdir=Path.home() if external else app.root,
                                          filetypes=[('Floppy images', ' '.join('*' + ext for ext in FORMATS)),
                                                     ('All files', '*')])
        if not path:
            return
        try:
            if external:
                boot_editor(app, win, source=Path(path), updated=listing)
            else:
                boot_editor(app, win, archive=app.collection.identity(Path(path)), updated=listing)
        except (OSError, ValueError) as error:
            app.error(error)

    def with_entry(action):
        key = chosen()
        if not key:
            messagebox.showinfo('Boot Disk Library', 'Select a boot disk first.', parent=win)
            return
        entry = app.catalog_data.get('boot_disks', {}).get(key)
        if entry is None:
            listing()
            return
        try:
            action(key, entry)
        except (OSError, ValueError) as error:
            app.error(error)

    def prefer(key, entry):
        default[app.collection.id] = key
        app.save_state()
        listing()

    def remove(key, entry):
        base = app.catalog_data['revision']
        notice = (' The directory image will be rediscovered on the next refresh.'
                  if entry['image']['kind'] == 'directory' else '')
        if messagebox.askyesno('Remove boot disk', f'Remove {entry["name"]} from the library? '
                               'The master image will be kept.' + notice, parent=win):
            app.apply_catalog(lambda data: data['boot_disks'].pop(key), base=base, done=listing)

    def contents(key, entry):
        fs = open_fs(entry_path(app.collection, entry))
        rows = ['/' + item.path for item in fs.walk()]
        show_text(win, entry['name'], '\n'.join(rows) or 'The filesystem is empty.')

    def test(key, entry):
        path = entry_path(app.collection, entry)
        app.start([path], None, True, False, 'auto', 'svga_s3', False)

    commands = [('Add archive image…', lambda: add()), ('Import image…', lambda: add(True)),
                ('Edit…', lambda: with_entry(lambda key, entry: boot_editor(app, win, key=key, updated=listing))),
                ('Remove', lambda: with_entry(remove)), ('Preferred', lambda: with_entry(prefer)),
                ('Browse contents', lambda: with_entry(contents)), ('Test in DOSBox', lambda: with_entry(test))]
    for index, (label, action) in enumerate(commands):
        ttk.Button(footer, text=label, command=action).grid(row=index // 4, column=index % 4, sticky='ew', padx=2, pady=2)
    ttk.Button(footer, text='Close', command=win.destroy).grid(row=1, column=3, padx=2, pady=2)
    tree.bind('<Double-1>', lambda _: with_entry(contents))
    def close():
        app.win.unbind('<<CatalogChanged>>', binding)
        win.destroy()

    binding = app.win.bind('<<CatalogChanged>>', lambda _: listing() if win.winfo_exists() else None, add='+')
    win.protocol('WM_DELETE_WINDOW', close)
    # The Close button is created above; its command must also remove the binding.
    for widget in footer.winfo_children():
        if isinstance(widget, ttk.Button) and widget.cget('text') == 'Close':
            widget.configure(command=close)
    listing()
    if app.collection.boot_directory is not None:
        win.after_idle(refresh_directory)
    return win
