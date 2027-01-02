"""Group selection, browser context actions, and ordered membership editing."""
from copy import deepcopy
from pathlib import Path, PurePosixPath
import os
import shutil
from uuid import uuid4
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



def rename_archive_image(collection, store, old, filename, revision):
    """Rename one image, not its capture folder. Keep the source until publication."""
    from catalog import HASH, MEDIA
    from collections_model import relative_name
    from boot_library import image_digest

    source = collection.path(old)
    if (not filename or filename != filename.strip() or '/' in filename or '\\' in filename
            or any(ord(c) < 32 for c in filename)):
        raise ValueError('Enter a filename only, without a directory or control characters.')
    if Path(filename).suffix.lower() != source.suffix.lower() or source.suffix.lower() not in MEDIA:
        raise ValueError('Keep the existing disk image extension.')
    if filename.casefold() == source.name.casefold():
        raise ValueError('Choose a different filename (case-only changes are not supported).')
    new = relative_name(source.with_name(filename).relative_to(collection.media_root).as_posix())
    target = collection.path(new)
    created = False
    digest = None
    manifests = []

    def edit(data):
        if (new in data['images'] or any(m['path'] == new for g in data['groups'].values()
                for m in g['members']) or any(e['image']['kind'] == 'archive' and
                e['image']['path'] == new for e in data.get('boot_disks', {}).values())):
            raise ValueError('The destination is already referenced by the catalog.')
        data['images'][new] = data['images'].pop(old, {})
        for group in data['groups'].values():
            for member in group['members']:
                if member['path'] == old:
                    member['path'] = new
        for record in data['images'].values():
            if 'catalog_documents' in record:
                record['catalog_documents'] = list(dict.fromkeys(
                    new if p == old else p for p in record['catalog_documents']))
        for entry in data.get('boot_disks', {}).values():
            image = entry['image']
            if image['kind'] == 'archive' and image['path'] == old:
                image['path'] = new

    def prepare(_directory):
        nonlocal created, digest
        if collection.path(old) != source or collection.path(new) != target or not source.is_file():
            raise ValueError('The source image is unavailable.')
        if any(p.name.casefold() == filename.casefold() for p in source.parent.iterdir()):
            raise FileExistsError('A file or directory with that name already exists.')
        # Rewrite only checksum filename references, not recorded capture labels or logs.
        for parent in source.parents:
            if not parent.is_relative_to(collection.media_root):
                break
            manifest = parent / 'SHA256SUMS'
            if not manifest.exists() and not manifest.is_symlink():
                continue
            collection.identity(manifest)
            if not manifest.is_file() or manifest.stat().st_size > 8_000_000:
                raise ValueError('Unsafe or oversized checksum manifest: ' + str(manifest))
            original = manifest.read_bytes()
            lines = original.decode('utf-8-sig').splitlines(keepends=True)
            old_ref = source.relative_to(parent).as_posix()
            new_ref = target.relative_to(parent).as_posix()
            changed = []
            for line in lines:
                body = line.rstrip('\r\n')
                match = HASH.fullmatch(body)
                if match and PurePosixPath(match[2]).as_posix() == old_ref:
                    line = body[:66] + new_ref + line[len(body):]
                changed.append(line)
            rewritten = (b'\xef\xbb\xbf' if original.startswith(b'\xef\xbb\xbf') else b'') + ''.join(changed).encode('utf-8')
            if rewritten != original:
                manifests.append((manifest, original, rewritten))
        digest = image_digest(source)
        try:
            # Exclusive creation prevents replacing an existing image even on SMB.
            with target.open('xb') as output:
                created = True
                with source.open('rb') as stream:
                    shutil.copyfileobj(stream, output)
                output.flush()
                os.fsync(output.fileno())
            if image_digest(target) != digest or image_digest(source) != digest:
                raise ValueError('Image changed or copy verification failed.')
        except Exception:
            if created:
                target.unlink(missing_ok=True)
                created = False
            raise

    def finish():
        # Publication already succeeded. On any cleanup error retain both copies.
        try:
            if image_digest(source) != digest or image_digest(target) != digest:
                raise ValueError('Image changed during rename.')
            for manifest, original, rewritten in manifests:
                if manifest.read_bytes() != original:
                    raise ValueError('Checksum manifest changed during rename: ' + str(manifest))
                temporary = manifest.with_name('.rename-' + uuid4().hex + '.tmp')
                try:
                    with temporary.open('xb') as output:
                        output.write(rewritten)
                        output.flush()
                        os.fsync(output.fileno())
                    shutil.copymode(manifest, temporary)
                    os.replace(temporary, manifest)
                finally:
                    temporary.unlink(missing_ok=True)
            source.unlink()
        except (OSError, ValueError) as error:
            return 'New filename is cataloged, but the old copy was retained or cleanup is incomplete: ' + str(error)
        return ''

    try:
        return store.commit(revision, edit, prepare=prepare, finish=finish)
    except (OSError, ValueError) as error:
        if created:
            raise ValueError(f'Rename interrupted; the original was retained. Inspect both {source} and {target} before retrying: {error}') from error
        raise


def rename_file_dialog(app, path):
    if app.session:
        app.error('Close the active emulator session before renaming a file.')
        return
    if reason := app.catalog_edit_error():
        app.error(reason)
        return
    old = app.disk_key(path)
    if old is None:
        app.error('Select a disk within the collection.')
        return
    app.remember_note()
    if (app.collection.id, path) in app.note_drafts:
        app.error('Save the disk note before renaming the file.')
        return
    filename = simpledialog.askstring('Rename file', 'New filename (keep the extension):',
                                    initialvalue=path.name, parent=app.win)
    if filename is None or filename == path.name:
        return
    if not messagebox.askokcancel('Rename archive file',
            f'Rename {path.name} to {filename}?\n\n'
            'Only this image filename changes; its capture folder, original capture labels and other images stay unchanged.\n\n'
            'Close other archive editors and pause capture/backup jobs. If this image was published from a staging directory, '
            'correct the corresponding source filename and checksum references separately before the next backup, '
            'or the old filename may reappear.', parent=app.win):
        return
    collection, store, revision = app.collection, app.store, app.catalog_data['revision']
    outcome = []

    def work():
        snapshot = rename_archive_image(collection, store, old, filename, revision)
        outcome.append(snapshot.detail)
        return snapshot

    def done():
        target = path.with_name(filename)
        for name in ('external_disk_profiles', 'emulator_associations', 'dosbox_startup'):
            values = app.state.get(name, {})
            if str(path) in values and str(target) not in values:
                values[str(target)] = values.pop(str(path))
        if 'recent' in app.state:
            app.state['recent'] = list(dict.fromkeys(str(target) if p == str(path) else p
                                                    for p in app.state['recent']))
        app.refresh(prefer=target, done=app.save_state)
        if outcome[0]:
            messagebox.showwarning('Rename file', outcome[0], parent=app.win)

    if reason := app.catalog_edit_error():
        app.error(reason)
    elif not app.ordered_catalog_write(work, done):
        app.error('Another catalog operation is saving. Try again after it finishes.')



def capture_rename_plan(root, folder, name):
    """Plan a complete capture rename without touching the filesystem."""
    from collections_model import relative_name
    from platform_support import validate_windows_paths
    from catalog import MEDIA

    root, folder = Path(root), Path(folder)
    if not name or name != name.strip() or '/' in name or '\\' in name:
        raise ValueError('Enter a new capture folder name, not a path.')
    relative_name(name)
    if folder == root or not folder.is_relative_to(root) or folder.resolve() != root.resolve() / folder.relative_to(root):
        raise ValueError('Select a capture folder inside the archive.')
    if name.casefold() == folder.name.casefold():
        raise ValueError('Choose a different capture name (case-only changes are not supported).')
    if not folder.is_dir() or not any((folder / marker).is_file() for marker in ('archive.json', 'SHA256SUMS')):
        raise ValueError('This is not a recognized capture folder (archive.json or SHA256SUMS required).')
    target = folder.with_name(name)
    if any(p.name.casefold() == name.casefold() for p in folder.parent.iterdir()):
        raise FileExistsError('A destination capture folder already exists: ' + str(target))
    # A parent checksum manifest could describe this whole capture. Do not invalidate it.
    for parent in folder.parents:
        if not parent.is_relative_to(root):
            break
        if (parent / 'SHA256SUMS').exists():
            raise ValueError('A parent SHA256SUMS exists; review it before renaming: ' + str(parent))

    def component(part):
        old = folder.name
        if part.casefold().startswith(old.casefold()) and part[len(old):len(old)+1] in ('-', '_', '.'):
            return name + part[len(old):]
        return part

    mapping = {}
    directories = []
    for item in sorted(folder.rglob('*')):
        if item.is_symlink() or item.resolve() != folder.resolve() / item.relative_to(folder):
            raise ValueError('Capture contains a symbolic link or junction: ' + str(item))
        rel = item.relative_to(folder)
        new = Path(*(component(part) for part in rel.parts))
        if item.is_dir():
            directories.append((rel, new))
        elif item.is_file():
            mapping[rel] = new
        else:
            raise ValueError('Unsupported capture entry: ' + str(item))
    if not any(path.suffix.lower() in MEDIA for path in mapping):
        raise ValueError('No disk images were found in this capture.')
    destinations = [new.as_posix() for _, new in directories] + [new.as_posix() for new in mapping.values()]
    validate_windows_paths(destinations)
    if len(set(p.casefold() for p in destinations)) != len(destinations):
        raise ValueError('The proposed names collide.')
    return target, mapping, directories


def _capture_snapshot(folder):
    """Fingerprint every regular file, including manifests and logs."""
    from boot_library import image_digest
    entries = {}
    for path in folder.rglob('*'):
        if path.is_symlink() or path.resolve() != folder.resolve() / path.relative_to(folder):
            raise ValueError('Capture contains a link: ' + str(path))
        if path.is_dir():
            entries[path.relative_to(folder)] = None
        elif path.is_file():
            entries[path.relative_to(folder)] = image_digest(path)
        else:
            raise ValueError('Unexpected capture entry: ' + str(path))
    return entries


def _copy_renamed_capture(folder, target, mapping, directories, label, renamed_at):
    """Create a verified replacement; leave every original file untouched."""
    import hashlib
    import json
    from catalog import HASH
    from boot_library import image_digest

    original = _capture_snapshot(folder)
    target.mkdir()  # exclusive: never replace an existing capture
    renamed = {old.as_posix(): new.as_posix() for old, new in mapping.items()}
    for old, new in directories:
        (target / new).mkdir(parents=True, exist_ok=True)

    def rewrite(value, manifest_parent):
        if isinstance(value, list):
            return [rewrite(item, manifest_parent) for item in value]
        if isinstance(value, dict):
            return {key: rewrite(item, manifest_parent) for key, item in value.items()}
        if not isinstance(value, str):
            return value
        # Match complete path references, not arbitrary prose or historic command logs.
        for old, new in renamed.items():
            relative = (folder / old)
            try:
                local = relative.relative_to(manifest_parent).as_posix()
            except ValueError:
                local = None
            if value == old:
                return new
            if local is not None and value == local:
                return (target / new).relative_to(target / manifest_parent.relative_to(folder)).as_posix()
            suffix = '/' + folder.name + '/' + old
            if value.endswith(suffix):
                return value[:-len(suffix)] + '/' + target.name + '/' + new
        return value

    # Copy non-manifest files verbatim first. Capture logs intentionally retain history.
    for old, new in mapping.items():
        if old.name in ('archive.json', 'SHA256SUMS'):
            continue
        destination = target / new
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(folder / old, destination)
        if image_digest(destination) != original[old]:
            raise ValueError('Copy verification failed: ' + str(old))

    for old, new in mapping.items():
        if old.name != 'archive.json':
            continue
        source = folder / old
        if source.stat().st_size > 2_000_000:
            raise ValueError('Oversized archive manifest: ' + str(source))
        document = json.loads(source.read_text(encoding='utf-8-sig'))
        if not isinstance(document, dict):
            raise ValueError('Invalid archive manifest: ' + str(source))
        history = document.get('rename_history', [])
        if not isinstance(history, list):
            raise ValueError('Invalid capture rename history')
        updated = rewrite(document, source.parent)
        updated['rename_history'] = history + [{
            'previous_label': document.get('label', folder.name),
            'previous_folder': folder.name,
            'previous_manifest_sha256': original[old],
            'renamed_at': renamed_at,
        }]
        updated['label'] = label
        destination = target / new
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(updated, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')

    # SHA256SUMS can contain archive.json itself. Verify old recorded hashes;
    # retain media/log hashes and recalculate only rewritten manifest hashes.
    for old, new in mapping.items():
        if old.name != 'SHA256SUMS':
            continue
        source = folder / old
        if source.stat().st_size > 8_000_000:
            raise ValueError('Oversized checksum manifest: ' + str(source))
        lines = []
        for line in source.read_text(encoding='utf-8-sig').splitlines():
            match = HASH.fullmatch(line)
            if not match:
                raise ValueError('Malformed checksum entry: ' + str(source))
            expected, file = match.groups()
            candidate = old.parent / Path(file)
            if candidate not in mapping or candidate.name == 'SHA256SUMS':
                raise ValueError('Checksum refers outside the capture or to an unsupported file: ' + file)
            if original[candidate] != expected.lower():
                raise ValueError('Existing checksum mismatch: ' + str(candidate))
            destination = mapping[candidate]
            relative = destination.relative_to(new.parent).as_posix()
            actual = image_digest(target / destination)
            if candidate.name != 'archive.json' and actual != expected.lower():
                raise ValueError('Captured bytes changed: ' + str(candidate))
            lines.append((actual if candidate.name == 'archive.json' else expected) + line[64:66] + relative)
        (target / new).write_text('\n'.join(lines) + '\n', encoding='utf-8')
    if _capture_snapshot(folder) != original:
        raise ValueError('The capture changed while it was being copied.')
    verified = _capture_snapshot(target)
    for old, new in mapping.items():
        if old.name not in ('archive.json', 'SHA256SUMS') and verified.get(new) != original[old]:
            raise ValueError('Capture verification failed: ' + str(old))
    return original, verified


def rename_capture(collection, store, old, name, revision, *, staging_root=None, label=None):
    """Publish renamed capture references before removing verified source copies."""
    from datetime import datetime, timezone
    source = collection.path(old)
    folder = source.parent
    if not source.is_file():
        raise ValueError('The selected disk image is unavailable.')
    target, mapping, directories = capture_rename_plan(collection.media_root, folder, name)
    label = label or name
    plans = [(folder, target, mapping, directories)]
    if staging_root is not None:
        root = Path(staging_root).expanduser().resolve()
        staged = root / folder.relative_to(collection.media_root)
        media_root = collection.media_root.resolve()
        if not root.is_dir() or root.is_relative_to(media_root) or media_root.is_relative_to(root):
            raise ValueError('Choose the separate local capture staging root.')
        if staged.exists() or staged.is_symlink():
            other, files, dirs = capture_rename_plan(root, staged, name)
            plans.append((staged, other, files, dirs))
        else:
            # A previously renamed staging copy is also acceptable if its old path is absent.
            if staged.with_name(name).exists():
                raise ValueError('A renamed staging folder already exists. Review it before continuing.')
    old_prefix = folder.relative_to(collection.media_root).as_posix() + '/'
    new_prefix = target.relative_to(collection.media_root).as_posix() + '/'
    paths = {old_prefix + p.as_posix(): new_prefix + q.as_posix() for p, q in mapping.items()}

    def translate(value):
        if value is None:
            return None
        if value in paths:
            return paths[value]
        if value.startswith(old_prefix):
            # Preserve missing historical entries, translating the directory only.
            return new_prefix + value[len(old_prefix):]
        return value

    def edit(data):
        referenced = set(data['images'])
        referenced.update(m['path'] for g in data['groups'].values() for m in g['members'] if m['path'])
        referenced.update(e['image']['path'] for e in data.get('boot_disks', {}).values()
                          if e['image']['kind'] == 'archive')
        referenced.update(p for item in data['images'].values() for p in item.get('catalog_documents', []))
        if any(p.casefold().startswith(new_prefix.casefold()) for p in referenced):
            raise ValueError('The destination capture is already referenced by the catalog.')
        data['images'].setdefault(old, {})
        data['images'] = {translate(p): item for p, item in data['images'].items()}
        for item in data['images'].values():
            if 'catalog_documents' in item:
                item['catalog_documents'] = list(dict.fromkeys(translate(p) for p in item['catalog_documents']))
        for group in data['groups'].values():
            for member in group['members']:
                member['path'] = translate(member['path'])
        for entry in data.get('boot_disks', {}).values():
            if entry['image']['kind'] == 'archive':
                entry['image']['path'] = translate(entry['image']['path'])

    verified = []
    renamed_at = datetime.now(timezone.utc).isoformat()

    def prepare(_directory):
        for before, after, files, dirs in plans:
            original, replacement = _copy_renamed_capture(before, after, files, dirs, label, renamed_at)
            verified.append((before, after, original, replacement))

    def finish():
        try:
            # Validate all copies before deleting any originals. Remove staging first.
            for before, after, original, replacement in verified:
                if _capture_snapshot(before) != original or _capture_snapshot(after) != replacement:
                    raise ValueError('A capture changed during rename: ' + str(before))
            for before, after, original, replacement in reversed(verified):
                for path in sorted(original, key=lambda p: len(p.parts), reverse=True):
                    item = before / path
                    if original[path] is None:
                        item.rmdir()
                    else:
                        item.unlink()
                before.rmdir()
        except (OSError, ValueError) as error:
            return 'Renamed capture is cataloged; cleanup is incomplete. Review old and new folders: ' + str(error)
        return ''

    try:
        snapshot = store.commit(revision, edit, prepare=prepare, finish=finish)
    except (OSError, ValueError) as error:
        if any(after.exists() for _, after, _, _ in plans):
            raise ValueError('Rename interrupted. Original captures were retained; inspect the replacement folders before retrying: ' + str(error)) from error
        raise
    return snapshot, paths


def rename_capture_dialog(app, path):
    from tkinter import filedialog
    if app.session:
        app.error('Close the active emulator before renaming a capture.')
        return
    if reason := app.catalog_edit_error():
        app.error(reason)
        return
    app.remember_note()
    if app.note_drafts:
        app.error('Save open note drafts before renaming a capture.')
        return
    old = app.disk_key(path)
    if old is None:
        app.error('Select an archived disk.')
        return
    collection = app.collection
    folder = path.parent
    # Reprocessed images live under a capture folder that has its own manifest.
    while folder.parent != collection.media_root and folder.name.startswith('reprocess-'):
        folder = folder.parent
    name = simpledialog.askstring('Rename archive', 'Corrected capture folder name:',
                                  initialvalue=folder.name, parent=app.win)
    if not name or name == folder.name:
        return
    # The selected image must be within the capture selected for this operation.
    # rename_capture accepts a representative image directly under the capture root.
    if path.parent != folder:
        representative = next((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in ('.scp', '.img', '.imd', '.ima')), None)
        if representative is None:
            app.error('Select an image in the original capture folder.')
            return
        old = collection.identity(representative)
    try:
        target, mapping, _ = capture_rename_plan(collection.media_root, folder, name)
    except (OSError, ValueError) as error:
        app.error(error)
        return
    staging = None
    if collection.mode == 'shared':
        default = Path.home() / 'floppy-archives'
        if messagebox.askyesno('Coordinate capture staging',
                'Is the local capture staging directory accessible from this computer? '
                'Choose its root to rename both copies together. If not, use DiskArchiving for a coordinated rename.',
                parent=app.win):
            chosen = filedialog.askdirectory(parent=app.win, title='Select local capture staging root',
                                              initialdir=default if default.is_dir() else Path.home(), mustexist=True)
            if not chosen:
                return
            staging = Path(chosen)
        else:
            if not messagebox.askyesno('Rename shared copy only',
                    'Continue only if the old staging capture does not exist, or you will correct it before the next backup. '
                    'Otherwise the old capture will reappear. Continue?', parent=app.win):
                return
    changes = [f'{p.as_posix()} → {q.as_posix()}' for p, q in mapping.items() if p != q]
    if staging is not None:
        staged = staging / folder.relative_to(collection.media_root)
        if staged.exists():
            try:
                _, staged_mapping, _ = capture_rename_plan(staging.resolve(), staged.resolve(), name)
                changes.append('Staging: ' + str(staged))
                changes.extend(f'  {p.as_posix()} → {q.as_posix()}' for p, q in staged_mapping.items() if p != q)
            except (OSError, ValueError) as error:
                app.error(error)
                return
        else:
            if not messagebox.askyesno('Staging capture not found',
                    'No matching old capture was found under the selected staging root. '
                    'Verify that this is the correct root and that no old staging copy will be republished. Continue?',
                    parent=app.win):
                return
            changes.append('No matching old capture found under selected staging root.')
    preview = f'{folder.name} → {target.name}\n' + '\n'.join(changes)
    if not messagebox.askokcancel('Rename entire archive',
            preview + '\n\nCapture labels, checksums and catalog references will be updated. '
            'Original image bytes and capture logs are preserved. Close other Explorer sessions and pause '
            'capture/backup jobs before continuing.', parent=app.win):
        return
    store, revision = app.store, app.catalog_data['revision']
    outcome = []

    def work():
        snapshot, paths = rename_capture(collection, store, old, name, revision, staging_root=staging)
        outcome.append((snapshot.detail, paths))
        return snapshot

    def done():
        detail, paths = outcome[0]
        absolute = {str(collection.media_root / p): str(collection.media_root / q) for p, q in paths.items()}
        for field in ('external_disk_profiles', 'emulator_associations', 'dosbox_startup'):
            values = app.state.get(field, {})
            for before, after in absolute.items():
                if before in values and after not in values:
                    values[after] = values.pop(before)
        if 'recent' in app.state:
            app.state['recent'] = list(dict.fromkeys(absolute.get(p, p) for p in app.state['recent']))
        prefer = Path(absolute.get(str(path), str(target / path.name)))
        app.refresh(prefer=prefer, done=app.save_state)
        if detail:
            messagebox.showwarning('Rename archive', detail, parent=app.win)

    if reason := app.catalog_edit_error():
        app.error(reason)
    elif not app.ordered_catalog_write(work, done):
        app.error('Another catalog operation is saving. Try again after it finishes.')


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

    if app.view.get() == 'Disk list':
        command('Select displayed set', app.select_set, bool(row in app.set_rows or any(row in rows for rows in app.set_rows.values())))
        command('Export selected images…', lambda: __import__('disk_actions').export_images(app), bool(app.selected_disks()))
        menu.add_separator()
    command('Rename archive…', lambda: rename_capture_dialog(app, app.root.joinpath(*paths[0].split('/'))),
            len(paths) == 1, edit=True)
    command('Rename file…', lambda: rename_file_dialog(app, app.root.joinpath(*paths[0].split('/'))),
            len(paths) == 1, edit=True)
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
