"""Boot library editing and startup selection."""
from copy import deepcopy
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from uuid import uuid4

from boot_library import (BOOT_SCHEMA, FIELDS, FORMATS, MAX_IMAGE, STATUSES, enable_library,
                          entry_path, image_digest, import_master, new_boot_disk, validate_library)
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
    preferred = saved or app.state.get('default_boot_disks', {}).get(app.collection.id)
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
    tree = app.tree(body, ('os', 'status'), ('Operating system', 'Boot verification'), ('Boot disk',))
    tree.configure(height=10)
    tree.column('#0', width=300)
    default = app.state.setdefault('default_boot_disks', {})

    def listing():
        selection = tree.selection()
        tree.delete(*tree.get_children())
        for key, entry in sorted(app.catalog_data.get('boot_disks', {}).items(),
                                 key=lambda item: natural_key(item[1]['name'])):
            name = ('★ ' if key == default.get(app.collection.id) else '') + entry['name']
            tree.insert('', 'end', iid=key, text=name, values=(entry.get('os', ''), entry['status']))
        if selection and tree.exists(selection[0]):
            tree.selection_set(selection[0])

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
        if messagebox.askyesno('Remove boot disk', f'Remove {entry["name"]} from the library? '
                               'The master image will be kept.', parent=win):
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
    listing()
    return win
