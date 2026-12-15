"""Group selection, browser context actions, and ordered membership editing."""
from copy import deepcopy
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from groups import GROUP_FIELDS, group_title, natural_key, new_group, validate_group
from dialog_layout import dialog_layout, show_modal


def choose_group(app, parent, action, allowed=None):
    choices = sorted(((key, group) for key, group in app.catalog_data['groups'].items()
                      if allowed is None or key in allowed), key=lambda item: natural_key(item[1]['name']))
    if not choices:
        messagebox.showinfo('Disk groups', 'No matching groups.', parent=parent)
        return
    win = tk.Toplevel(parent)
    win.title('Choose a group')
    win.transient(parent)
    previous_grab = parent.grab_current()
    win.grab_set()
    listing = tk.Listbox(win, width=55, height=min(12, len(choices)), exportselection=False)
    listing.pack(fill='both', expand=True, padx=12, pady=12)
    for _, group in choices:
        listing.insert('end', group_title(group))
    listing.selection_set(0)

    def close():
        win.destroy()
        if previous_grab and previous_grab.winfo_exists():
            previous_grab.grab_set()

    def select(event=None):
        indices = listing.curselection()
        if indices:
            key = choices[indices[0]][0]
            close()
            if key in app.catalog_data['groups']:
                action(key)

    listing.bind('<Double-1>', select)
    win.protocol('WM_DELETE_WINDOW', close)
    ttk.Button(win, text='Choose', command=select).pack(pady=(0, 12))


def save_group(app, group, base, done=None):
    validate_group(group['id'], group)
    app.apply_catalog(lambda data: data['groups'].update({group['id']: group}), base=base, done=done)


def delete_group(app, key, parent):
    name = app.catalog_data['groups'][key]['name']
    base = app.catalog_data['revision']
    if messagebox.askyesno('Delete group', f'Delete the group “{name}”? Its disk images will be preserved.',
                          parent=parent):
        app.apply_catalog(lambda data: data['groups'].pop(key), base=base)


def edit_group(app, parent=None, key=None, paths=(), focus_path=None):
    parent = parent or app.win
    if key and key not in app.catalog_data['groups']:
        app.error('The selected group no longer exists. Refresh the catalog and select it again.')
        return
    base = app.catalog_data['revision']
    group = deepcopy(app.catalog_data['groups'][key]) if key else new_group('', paths)
    win = tk.Toplevel(parent)
    win.title('Edit disk group' if key else 'Create disk group')
    win.transient(parent)
    previous_grab = parent.grab_current()
    generation = app.generation
    frame, footer = dialog_layout(win)
    fields = ttk.Frame(frame)
    fields.pack(fill='x')
    properties = {}
    for index, field in enumerate((*GROUP_FIELDS, 'expected')):
        column = 2 * (index % 2)
        row = index // 2
        ttk.Label(fields, text='Expected disks' if field == 'expected' else field.capitalize()).grid(
            row=row, column=column, sticky='w', pady=3)
        value = group.get(field)
        variable = properties[field] = tk.StringVar(win, value='' if value is None else str(value))
        ttk.Entry(fields, textvariable=variable).grid(row=row, column=column+1, sticky='ew', padx=7)
        fields.columnconfigure(column+1, weight=1)
    members = group['members']

    def close():
        win.destroy()
        if previous_grab and previous_grab.winfo_exists():
            previous_grab.grab_set()

    win.protocol('WM_DELETE_WINDOW', close)
    tree = app.tree(frame, ('number', 'role'), ('Disk number', 'Role'), ('Image',))
    tree.column('#0', width=420)
    tree.column('number', width=90, stretch=False)
    tree.column('role', width=190)

    def refresh(selected=None):
        tree.delete(*tree.get_children())
        for index, member in enumerate(members):
            tree.insert('', 'end', iid=str(index), text=member['path'] or 'Missing volume',
                        values=(member['number'] or '', member['role']))
        if selected is not None and 0 <= selected < len(members):
            tree.selection_set(str(selected))
            tree.see(str(selected))

    def selection():
        return int(tree.selection()[0]) if tree.selection() else None

    def add_image():
        path = filedialog.askopenfilename(parent=win, initialdir=app.root,
                                          filetypes=[('Disk images', '*.img *.ima *.imd *.dsk *.scp *.td0 *.86f'),
                                                     ('All files', '*')])
        if path:
            try:
                name = app.collection.identity(Path(path))
                if any(member['path'] == name for member in members):
                    raise ValueError('This image is already a member of the group.')
                index = selection()
                if index is not None and members[index]['path'] is None:
                    members[index]['path'] = name
                    refresh(index)
                else:
                    members.append(dict(path=name, number=None, role=''))
                    refresh(len(members)-1)
            except (ValueError, OSError) as error:
                messagebox.showerror('Disk group', str(error), parent=win)

    def placeholder():
        number = simpledialog.askinteger('Missing volume', 'Disk number', minvalue=1, maxvalue=10000, parent=win)
        if number is not None:
            members.append(dict(path=None, number=number, role=''))
            refresh(len(members)-1)

    def edit_member(event=None):
        index = selection()
        if index is None:
            return
        member = members[index]
        value = simpledialog.askstring('Disk number and role', 'Disk number (blank for unnumbered)',
                                      initialvalue=str(member['number'] or ''), parent=win)
        if value is None:
            return
        try:
            number = int(value) if value.strip() else None
        except ValueError:
            messagebox.showerror('Disk number', 'Enter a whole number or leave it blank.', parent=win)
            return
        role = simpledialog.askstring('Disk number and role', 'Role', initialvalue=member['role'], parent=win)
        if role is not None:
            member.update(number=number, role=role)
            refresh(index)

    def remove():
        index = selection()
        if index is not None:
            members.pop(index)
            refresh(min(index, len(members)-1))

    def move(step):
        index = selection()
        if index is not None and 0 <= index + step < len(members):
            members[index + step], members[index] = members[index], members[index + step]
            refresh(index + step)

    def save():
        if generation != app.generation:
            close()
            return
        try:
            for field in GROUP_FIELDS:
                group[field] = properties[field].get().strip()
            count = properties['expected'].get().strip()
            group['expected'] = int(count) if count else None
            save_group(app, deepcopy(group), base,
                       lambda: close() if win.winfo_exists() else None)
        except ValueError as error:
            messagebox.showerror('Disk group', str(error), parent=win)

    actions = ttk.Frame(frame)
    actions.pack(fill='x', pady=5)
    for text, command in (('Add image…', add_image), ('Missing volume…', placeholder),
                          ('Number / role…', edit_member), ('Remove', remove),
                          ('Move up', lambda: move(-1)), ('Move down', lambda: move(1))):
        app.btn(actions, text, command)
    ttk.Button(footer, text='Save group', command=save).pack(side='right', padx=5)
    ttk.Button(footer, text='Close', command=close).pack(side='right')
    tree.bind('<Double-1>', edit_member)
    refresh(next((index for index, member in enumerate(members)
                  if focus_path is not None and member['path'] == focus_path), None))
    show_modal(win, parent, next(widget for widget in fields.winfo_children() if isinstance(widget, ttk.Entry)))
    return win


def browser_menu(app, event):
    mouse = getattr(event, 'num', None) == 3
    row = app.disks.identify_row(event.y) if mouse else app.disks.focus()
    if row and row not in app.disks.selection():
        app.disks.selection_set(row)
        app.disks.focus(row)
        app.select_disk()
    paths = [key for path in app.selected_disks() if (key := app.disk_key(path)) is not None]
    selected = set(paths)
    groups = app.catalog_data['groups']
    key = app.row_groups.get(row)
    if key is None and paths:
        candidates = [identifier for identifier, group in groups.items()
                      if selected <= {member['path'] for member in group['members']}]
        if len(candidates) == 1:
            key = candidates[0]
    menu = tk.Menu(app.win, tearoff=False)

    def command(label, call, enabled=True, edit=False):
        def run():
            if edit and (reason := app.catalog_edit_error()):
                app.error(reason)
            elif edit and key is not None and key not in app.catalog_data['groups']:
                app.error('The selected group was removed. Select a group and try again.')
            else:
                call()
        menu.add_command(label=label, command=lambda: app.win.after_idle(run),
                         state='normal' if enabled else 'disabled')

    def add(target):
        group = deepcopy(app.catalog_data['groups'][target])
        known = {member['path'] for member in group['members']}
        group['members'].extend(dict(path=path, number=None, role='') for path in paths if path not in known)
        save_group(app, group, app.catalog_data['revision'])

    def remove():
        group = deepcopy(app.catalog_data['groups'][key])
        group['members'] = [member for member in group['members'] if member['path'] not in selected]
        save_group(app, group, app.catalog_data['revision'])

    def rename(target):
        group = deepcopy(app.catalog_data['groups'][target])
        base = app.catalog_data['revision']
        name = simpledialog.askstring('Rename group', 'Group name', initialvalue=group['name'], parent=app.win)
        if name and name.strip():
            group['name'] = name.strip()
            save_group(app, group, base)

    related = {key for key, group in groups.items() if any(member['path'] in selected
                                                          for member in group['members'])}

    def target_group(action):
        if key is not None:
            action(key)
        elif related:
            choose_group(app, app.win, action, related)

    def reveal(target):
        app.view.set('Groups')
        app.filter.set('All disks')
        app.search.set('')
        app.change_view()
        node = next((item for item, value in app.browser_nodes.items() if value == target), None)
        if node:
            app.disks.item(node, open=True)
            app.disks.see(node)

    def edit_notes():
        app.tabs.select(1)
        app.notes.focus_set()

    command('Create group from selected disks…', lambda: edit_group(app, paths=paths), bool(paths), edit=True)
    command('Add to existing group…', lambda: choose_group(app, app.win, add), bool(paths and groups), edit=True)
    command('Remove from selected group', remove, bool(key in related), edit=True)
    command('Set disk number and role…', lambda: target_group(lambda target: edit_group(app, key=target, focus_path=app.disk_key(app.current))), bool(key or related), edit=True)
    command('View related disks…', lambda: choose_group(app, app.win, reveal, related), bool(related))
    menu.add_separator()
    command('Edit group properties…', lambda: target_group(lambda target: edit_group(app, key=target, focus_path=app.disk_key(app.current))), bool(key or related), edit=True)
    command('Rename group…', lambda: target_group(rename), bool(key or related), edit=True)
    command('Delete group…', lambda: delete_group(app, key, app.win), key is not None, edit=True)
    command('Edit disk notes', edit_notes, bool(app.current) and str(app.notes['state']) == 'normal')
    if paths:
        from boot_ui import boot_editor
        command('Add to boot disk library…', lambda: boot_editor(app, archive=paths[0]), len(paths) == 1, edit=True)
    menu.add_separator()
    command('Expand all', lambda: app.expand_all(True))
    command('Collapse all', lambda: app.expand_all(False))
    previous = getattr(app, '_disk_menu', None)
    if previous:
        previous.destroy()
    app._disk_menu = menu
    app.appearance.paint(menu)
    try:
        menu.tk_popup(event.x_root if mouse else app.disks.winfo_rootx()+20,
                      event.y_root if mouse else app.disks.winfo_rooty()+20)
    finally:
        menu.grab_release()
    return 'break'
