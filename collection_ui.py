"""Collection setup, catalog recovery, and review-before-import dialogs."""
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from uuid import uuid4

from catalog_store import CatalogStore
from collections_model import Collection, lexical_absolute
from dialog_layout import dialog_layout
from migration import legacy_preview, portable_preview, read_document


def collection_settings(app):
    win = tk.Toplevel(app.win)
    win.title('Collections')
    win.transient(app.win)
    win.grab_set()
    frame, footer = dialog_layout(win)
    frame.columnconfigure(1, weight=1)
    records = app.state['collections']
    identities = list(records)
    picker = ttk.Combobox(frame, state='readonly', width=52,
                          values=[f'{records[key]["name"]} · {records[key]["media_root"]}'
                                  for key in identities])
    picker.grid(row=0, column=0, columnspan=3, sticky='ew', pady=5)
    name, media, location, mode = (tk.StringVar(win) for _ in range(4))

    def choose(var):
        selected = filedialog.askdirectory(parent=win, mustexist=True)
        if selected:
            var.set(selected)

    for row, (label, value) in enumerate([('Display name', name), ('Media directory', media),
                                         ('Catalog directory', location)], 1):
        ttk.Label(frame, text=label).grid(row=row, column=0, sticky='w', pady=4)
        ttk.Entry(frame, textvariable=value, width=64).grid(row=row, column=1, sticky='ew', padx=8)
        if row > 1:
            ttk.Button(frame, text='Browse…', command=lambda var=value: choose(var)).grid(row=row, column=2)
    ttk.Label(frame, text='Catalog mode').grid(row=4, column=0, sticky='w')
    ttk.Combobox(frame, state='readonly', values=('local', 'shared'),
                 textvariable=mode, width=10).grid(row=4, column=1, sticky='w', padx=8)
    detail = tk.StringVar(win)
    ttk.Label(frame, textvariable=detail, wraplength=650).grid(row=5, column=0, columnspan=3,
                                                             sticky='w', pady=8)

    def selected(event=None):
        index = picker.current()
        if index < 0:
            return
        record = records[identities[index]]
        for var, key in ((name, 'name'), (media, 'media_root'), (location, 'catalog_location'), (mode, 'mode')):
            var.set(record[key])
        detail.set('Collection UUID  ' + record['id'])

    picker.current(identities.index(app.collection.id))
    picker.bind('<<ComboboxSelected>>', selected)
    selected()

    def new_local():
        identity = str(uuid4())
        name.set('')
        media.set('')
        picker.set('')
        mode.set('local')
        location.set(str(app.preference_file.parent / 'catalogs' / identity))
        detail.set('Choose your media directory. Create catalog initializes a collection.')

    def connect(create=False):
        app.remember_note()
        if app.session:
            detail.set('Exit the running emulator before switching collections.')
            return
        if app.note_drafts:
            detail.set('Save the open note drafts before switching collections.')
            return
        if any((app.generation, lane) in app.jobs for lane in ('catalog-write', 'catalog-pending')):
            detail.set('Wait for the catalog write to finish.')
            return
        if not media.get().strip() or not location.get().strip():
            detail.set('Enter both directories.')
            return
        try:
            root, catalog = map(lexical_absolute, (media.get().strip(), location.get().strip()))
            index = picker.current()
            identity = str(uuid4()) if create or index < 0 else identities[index]
            label = name.get().strip() or root.name or str(root)
            config = Collection(identity, label, root, catalog, mode.get(),
                                boot_directory=records.get(identity, {}).get('boot_directory'))
        except ValueError as error:
            detail.set(str(error))
            return
        original = records.get(identity)
        if not create and original and catalog == lexical_absolute(original['catalog_location']):
            # Saved settings can be reopened during an outage.
            app.use_collection(config)
            win.destroy()
            return

        def work():
            store = CatalogStore(catalog, config.mode, identity if create or original else None)
            if create:
                local_base = app.preference_file.parent / 'catalogs'
                if config.mode == 'local' and catalog.parent == local_base:
                    catalog.mkdir(parents=True, exist_ok=True)
                if catalog.resolve().is_relative_to(root.resolve()):
                    raise ValueError('Catalog directory overlaps the media root')
                snapshot = store.create(identity, label)
            else:
                snapshot = store.open()
            return Collection(snapshot.data['collection_id'], label if name_value else snapshot.data['name'],
                              root, catalog, config.mode, boot_directory=records.get(
                                  snapshot.data['collection_id'], {}).get('boot_directory'))

        def connected(collection):
            app.use_collection(collection)
            if win.winfo_exists():
                win.destroy()

        def failed(error):
            if win.winfo_exists():
                detail.set(str(error))

        name_value = name.get().strip()
        detail.set('Connecting to catalog…')
        app.background('collection-settings', work, connected, failed)

    buttons = footer
    app.btn(buttons, 'New settings', new_local)
    app.btn(buttons, 'Open / switch', connect)
    app.btn(buttons, 'Create catalog', lambda: connect(True))
    app.btn(buttons, 'Close', win.destroy)


def migration_dialog(app, *, legacy=False, parent=None):
    parent = parent or app.win
    if not app.metadata_writable():
        app.status.set('Connect to a writable catalog to import metadata.')
        return
    filename = filedialog.askopenfilename(parent=parent, title='Select metadata to preview',
                    initialdir=app.preference_file.parent,
                    filetypes=[('JSON files', '*.json'), ('All files', '*')])
    if not filename:
        return
    collection, current = app.collection, app.catalog_data
    win = tk.Toplevel(parent)
    win.title('Legacy migration preview' if legacy else 'Portable metadata preview')
    win.transient(parent)
    win.geometry('840x560')
    frame = ttk.Frame(win, padding=12)
    frame.pack(fill='both', expand=True)
    if legacy:
        ttk.Label(frame, text='Enter one old absolute root per line. Use TAB followed by a relative prefix '
                  'when the old root corresponds to a subdirectory, such as IBM.',
                  wraplength=780).pack(anchor='w')
        aliases = tk.Text(frame, height=4, wrap='none')
        aliases.pack(fill='x', pady=6)
        if app.legacy_state.get('root') and app.legacy_state['root'] != str(collection.media_root):
            ttk.Label(frame, text='Recorded local root  ' + app.legacy_state['root'],
                      wraplength=780).pack(anchor='w')
    display = tk.Text(frame, wrap='word', state='disabled')
    scroll = ttk.Scrollbar(frame, command=display.yview)
    display.configure(yscrollcommand=scroll.set)
    bar = ttk.Frame(frame)
    bar.pack(side='bottom', fill='x', pady=5)
    scroll.pack(side='right', fill='y')
    display.pack(fill='both', expand=True)
    result = None

    def show(text):
        display.configure(state='normal')
        display.delete('1.0', 'end')
        display.insert('1.0', text)
        display.configure(state='disabled')

    def preview():
        nonlocal result
        result = None
        apply.state(['disabled'])
        mappings = []
        if legacy:
            for line in aliases.get('1.0', 'end-1c').splitlines():
                if line.strip():
                    source, _, prefix = line.partition('\t')
                    mappings.append((source.strip(), prefix.strip()))
        preview_button.state(['disabled'])
        show('Checking references…')

        def work():
            document = read_document(Path(filename))
            if legacy:
                return legacy_preview(collection, current, document, mappings)
            return portable_preview(collection, current, document)

        def failed(error):
            if win.winfo_exists():
                show(str(error))
                preview_button.state(['!disabled'])

        def received(report):
            nonlocal result
            if not win.winfo_exists():
                return
            result = report
            show(report.report())
            preview_button.state(['!disabled'])
            if report.added:
                apply.state(['!disabled'])

        app.background('migration', work, received, failed)

    def commit():
        if result is None or app.collection.id != collection.id:
            return
        text = 'Apply the additions shown in this preview? Conflicting and unresolved records will remain in the source file.'
        if messagebox.askyesno('Apply reviewed additions', text, parent=win):
            data = result.data
            if data['schema'] > current['schema']:
                from boot_ui import approve_upgrade
                if not approve_upgrade(app, win):
                    return
            app.apply_catalog(lambda document: document.update(data), base=current['revision'],
                              done=lambda: win.destroy() if win.winfo_exists() else None)

    preview_button = app.btn(bar, 'Preview', preview)
    apply = app.btn(bar, 'Apply reviewed additions', commit)
    apply.state(['disabled'])
    app.btn(bar, 'Close', win.destroy)
    if not legacy:
        preview()


def recover_catalog(app, parent):
    if app.catalog_status != 'recovery':
        app.status.set('There is no recovery revision to restore.')
        return
    reviewed = app.catalog_data
    revision = reviewed['revision']
    if messagebox.askyesno('Restore catalog revision',
            f'Restore revision {revision} as a new catalog revision?', parent=parent):
        store = app.store
        app.ordered_catalog_write(lambda: store.recover(reviewed))
