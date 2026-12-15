"""Tk controller for collection connections and the disk browser."""
import json
import os
from pathlib import Path
import queue
import threading
from collections import Counter
from uuid import uuid4

from catalog import MEDIA
from catalog_store import CatalogConflict, CatalogStore, check_implicit_local_media, empty_catalog
from collections_model import Collection, lexical_absolute, relative_name
from groups import group_members, group_title, matching_paths, natural_key
from historical import PROFILES, configure_custom_cpm


def inventory(collection, external=()):
    root = collection.media_root
    if not root.is_dir():
        return False, {}, {}
    disks, labels = {}, {}

    def walk_error(error):
        if Path(error.filename) == root:
            raise error

    for folder, _, files in os.walk(root, onerror=walk_error, followlinks=False):
        label = ''
        if 'archive.json' in files:
            manifest = Path(folder) / 'archive.json'
            try:
                collection.identity(manifest)
                with manifest.open('rb') as stream:
                    content = stream.read(2_000_001)
                if len(content) <= 2_000_000:
                    label = str(json.loads(content.decode('utf-8-sig')).get('label', ''))
            except (OSError, ValueError, AttributeError):
                pass
        for name in files:
            path = Path(folder) / name
            if path.suffix.lower() not in MEDIA:
                continue
            try:
                key = collection.identity(path)
                disks[path] = path.stat().st_size
            except (OSError, ValueError):
                continue
            if path.suffix.lower() in ('.img', '.ima'):
                labels[key] = ' '.join((label, path.parent.name, path.stem))
    for path in external:
        try:
            if path.is_relative_to(root):
                collection.identity(path)
            if path.is_file():
                disks[path] = path.stat().st_size
        except (OSError, ValueError):
            pass
    return True, disks, labels


class CollectionBrowser:
    def begin_background(self):
        self.results = queue.Queue()
        self.jobs = set()
        self.generation = 0
        self.win.after(35, self.drain_background)

    def background(self, lane, work, done, failed=None):
        token = (self.generation, lane)
        if token in self.jobs:
            return False
        self.jobs.add(token)
        results = self.results

        def worker():
            try:
                results.put((token, done, work()))
            except Exception as error:
                results.put((token, failed or self.error, error))

        threading.Thread(target=worker, daemon=True).start()
        return True

    def drain_background(self):
        while True:
            try:
                token, callback, result = self.results.get_nowait()
            except queue.Empty:
                break
            self.jobs.discard(token)
            if token[0] == self.generation:
                callback(result)
        self.win.after(35, self.drain_background)

    def default_collection(self, root):
        root = lexical_absolute(root)
        for record in self.state.get('collections', {}).values():
            if lexical_absolute(record['media_root']) == root:
                return Collection(**record), False
        identity = str(uuid4())
        return Collection(identity, root.name or str(root), root,
                          self.preference_file.parent / 'catalogs' / identity), True

    def use_collection(self, collection, initialize=False, prefer=None):
        self.generation += 1
        self.rendered_view = None
        self.collection = collection
        self.root = collection.media_root
        self.path_text.set(f'{collection.name}  •  {self.root}')
        self.external = [prefer] if prefer and not prefer.is_relative_to(self.root) else []
        self.store = CatalogStore(collection.catalog_location, collection.mode, collection.id)
        self.inventory_sizes = {}
        self.disk_labels = {}
        self.images = []
        self.catalog_data = self.catalog_cache.get(collection.id,
                            empty_catalog(collection.id, collection.name))
        self.catalog_revision_known = collection.id in self.catalog_cache
        self.catalog_status = 'connecting'
        self.catalog_detail = ''
        self.media_available = None
        self.note_id = None
        self.note_dirty = False
        self.show_disk(None)
        self.populate()
        self.state.setdefault('collections', {})[collection.id] = collection.config()
        self.state['active_collection'] = collection.id
        self.save_state()
        self.refresh(prefer)
        if initialize:
            store = self.store

            def create():
                # An upgraded installation with a network root needs explicit shared setup.
                check_implicit_local_media(collection.media_root)
                # Only the application's own local catalog directory is provisioned here.
                check_implicit_local_media(collection.catalog_location)
                collection.catalog_location.mkdir(parents=True, exist_ok=True)
                return store.create(collection.id, collection.name)

            self.background('catalog', create, self.accept_catalog, self.catalog_failed)
        else:
            self.read_catalog()

    def read_catalog(self):
        if any((self.generation, lane) in self.jobs for lane in ('catalog-write', 'catalog-pending')):
            return
        self.background('catalog', self.store.open, self.accept_catalog, self.catalog_failed)

    def accept_catalog(self, snapshot):
        data = snapshot.data
        seen = self.catalog_cache.get(self.collection.id, self.catalog_data)
        if (self.catalog_revision_known and snapshot.status != 'recovery'
                and (data['revision'] < seen['revision'] or
                     (data['revision'] == seen['revision'] and data != seen))):
            self.catalog_failed(CatalogConflict('Catalog revision went backwards or was replaced'))
            return
        changed = self.catalog_data != data
        self.catalog_data = data
        if snapshot.status != 'recovery':
            self.catalog_revision_known = True
            self.catalog_cache[self.collection.id] = data
        self.catalog_status = snapshot.status
        self.catalog_detail = snapshot.detail
        self.update_connection()
        names = configure_custom_cpm(data['custom_cpm_profiles'])
        self.profile_combo.configure(values=tuple(dict.fromkeys(PROFILES + names)))
        if changed:
            self.populate()
            self.update_disk_metadata()
            self.win.event_generate('<<CatalogChanged>>')

    def catalog_failed(self, error):
        if isinstance(error, CatalogConflict):
            self.catalog_status = 'conflicting'
        elif isinstance(error, PermissionError):
            self.catalog_status = 'read-only'
        else:
            self.catalog_status = 'unavailable'
        self.catalog_detail = str(error)
        self.update_connection()

    def update_connection(self):
        media = {None: 'Checking media root', False: 'Media root unavailable', True: 'Media root available'}
        mode = 'Shared catalog' if self.collection.mode == 'shared' else 'Local catalog'
        labels = {'connecting': 'connecting', 'connected': f'connected · revision {self.catalog_data["revision"]}',
                  'recovery': 'recovery copy · read-only', 'read-only': 'read-only',
                  'unavailable': 'unavailable', 'conflicting': 'conflicting'}
        stale = ' · stale metadata (read-only)' if (
            self.catalog_revision_known and self.catalog_status in ('unavailable', 'conflicting')) else ''
        self.connection.set(f'{media[self.media_available]}  |  {mode} {labels[self.catalog_status]}{stale}')
        self.update_metadata_controls()

    def metadata_writable(self):
        return (self.catalog_status == 'connected' and
                not any((self.generation, lane) in self.jobs
                        for lane in ('catalog-write', 'catalog-pending')))

    def update_metadata_controls(self):
        writable = bool(self.note_id and (
            not self.current.is_relative_to(self.root) or self.metadata_writable()))
        self.notes.configure(state='normal' if writable else 'disabled')
        for widget in (self.note_button, self.favorite_button):
            widget.state(['!disabled'] if writable else ['disabled'])
        self.profile_combo.configure(state='readonly' if writable else 'disabled')

    def catalog_edit_error(self):
        if self.metadata_writable():
            return ''
        if self.catalog_status == 'connected':
            return 'Another catalog operation is still saving. Try again after it finishes.'
        return 'Catalog editing is unavailable (' + self.catalog_status + '). ' + self.catalog_detail

    def apply_catalog(self, edit, *, base=None, done=None, prepare=None):
        reason = self.catalog_edit_error()
        if reason:
            self.status.set(reason)
            self.error(reason)
            return False
        store = self.store
        revision = self.catalog_data['revision'] if base is None else base
        return self.ordered_catalog_write(lambda: store.commit(revision, edit, prepare=prepare) if prepare else store.commit(revision, edit), done)

    def ordered_catalog_write(self, work, done=None):
        def success(snapshot):
            self.accept_catalog(snapshot)
            if done:
                done()
        def failed(error):
            self.catalog_failed(error)
            self.error(error)
            self.read_catalog()
        # Serialize with an in-flight poll, so an older read cannot supersede a write.
        generation = self.generation
        pending = (generation, 'catalog-pending')
        if pending in self.jobs or (generation, 'catalog-write') in self.jobs:
            return False
        self.jobs.add(pending)
        self.update_metadata_controls()

        def start():
            if generation != self.generation:
                self.jobs.discard(pending)
                return
            if (generation, 'catalog') in self.jobs:
                self.win.after(50, start)
            else:
                self.jobs.discard(pending)
                self.background('catalog-write', work, success, failed)

        start()
        return True

    def poll_collection(self):
        self.read_catalog()
        collection = self.collection

        def media_checked(available):
            if available != self.media_available:
                self.refresh()

        self.background('probe', collection.media_root.is_dir, media_checked,
                        lambda _: media_checked(False))
        self.win.after(3000, self.poll_collection)

    def refresh(self, prefer=None, done=None):
        collection, external = self.collection, tuple(self.external)

        def scanned(result):
            self.media_available, self.inventory_sizes, self.disk_labels = result
            self.images = [path for path in self.inventory_sizes
                           if path.suffix.lower() in ('.img', '.ima') or path in external]
            self.update_connection()
            self.populate(prefer)
            if done:
                done()

        if not self.background('inventory', lambda: inventory(collection, external),
                               scanned, lambda _: scanned((False, {}, {}))):
            if prefer or done:
                generation = self.generation
                self.win.after(150, lambda: self.refresh(prefer, done)
                               if generation == self.generation else None)

    def disk_key(self, path):
        if path is None or not path.is_relative_to(self.root):
            return None
        try:
            return relative_name(path.relative_to(self.root).as_posix())
        except ValueError:
            return None

    def disk_record(self, path):
        if path is None:
            return {}
        key = self.disk_key(path)
        if key is None:
            legacy = self.legacy_state
            record = {field: legacy.get(field, {}).get(str(path)) for field in
                      ('notes', 'filesystem_profiles', 'checksums', 'catalog_documents')}
            record = {key: value for key, value in record.items() if value is not None}
            record['favorite'] = str(path) in legacy.get('favorites', [])
            return {**record, **self.state.get('external_metadata', {}).get(str(path), {})}
        return self.catalog_data['images'].get(key, {})

    def set_disk_metadata(self, path, key, value, *, base=None, done=None):
        identity = self.disk_key(path)
        if identity is None:
            if path.is_relative_to(self.root):
                return False
            self.state.setdefault('external_metadata', {}).setdefault(str(path), {})[key] = value
            self.save_state()
            self.populate()
            self.update_disk_metadata()
            if done:
                done()
            return True

        def edit(data):
            data['images'].setdefault(identity, {})[key] = value

        return self.apply_catalog(edit, base=base, done=done)

    def selected_disks(self):
        return list(dict.fromkeys(self.archive_ids[item] for item in self.disks.selection()
                                  if item in self.archive_ids))

    def expanded_nodes(self, view=None):
        index = self.state.setdefault('expanded_browser', {}).setdefault(self.collection.id, {})
        return index.setdefault(view or self.view.get(), [])

    def remember_tree(self, event=None):
        if not hasattr(self, 'rendered_view'):
            return
        expanded = set(self.expanded_nodes(self.rendered_view))
        for row, key in self.browser_nodes.items():
            if self.disks.item(row, 'open'):
                expanded.add(key)
            else:
                expanded.discard(key)
        self.expanded_nodes(self.rendered_view)[:] = sorted(expanded)
        self.state['browser_expansion_saved'] = True

    def expand_all(self, expand):
        for row in self.browser_nodes:
            self.disks.item(row, open=expand)
        if not expand:
            self.expanded_nodes()[:] = []
        self.remember_tree()
        self.save_state()

    def double_click_disk(self, event):
        row = self.disks.identify_row(event.y)
        if row in self.browser_nodes:
            self.disks.item(row, open=not self.disks.item(row, 'open'))
            self.remember_tree()
            self.save_state()
            return 'break'
        if row in self.archive_ids and len(self.selected_disks()) == 1:
            self.launch_dialog()

    def populate(self, prefer=None):
        same_view = getattr(self, 'rendered_view', None) == self.view.get()
        old_focus = self.disks.focus()
        old_node = self.browser_nodes.get(old_focus) if same_view else None
        old_group = self.row_groups.get(old_focus)
        xscroll, yscroll = self.disks.xview()[0], self.disks.yview()[0]
        selected = set(self.selected_disks()) if prefer is None else {prefer}
        selected_nodes = {self.browser_nodes[row] for row in self.disks.selection()
                          if same_view and row in self.browser_nodes}
        active = prefer or self.current
        view, mode, query = self.view.get(), self.filter.get(), self.search.get().strip().casefold()
        old_nodes = set(self.expanded_nodes(view))
        self.rendered_view = view
        self.disks.delete(*self.disks.get_children())
        self.archive_ids, self.browser_nodes, self.row_groups = {}, {}, {}
        self.browser_labels = {}
        groups = self.catalog_data['groups']
        hits = matching_paths(groups, query) if query else set()
        recent = self.state.get('recent', [])
        images = sorted(self.images, key=natural_key)
        if mode == 'Recent':
            images = sorted((path for path in images if str(path) in recent),
                            key=lambda path: recent.index(str(path)))

        def visible(path, key, group_match=False):
            if mode == 'Favorites' and not self.disk_record(path).get('favorite'):
                return False
            if mode == 'Recent' and str(path) not in recent:
                return False
            return (not query or group_match or key in hits or
                    query in (key or str(path)).casefold() or
                    query in self.disk_labels.get(key, '').casefold())

        chosen, active_item, first = [], None, None

        def track(row, path, group=None):
            nonlocal active_item, first
            self.archive_ids[row] = path
            first = first or row
            if path in selected and not any(self.archive_ids.get(item) == path for item in chosen):
                chosen.append(row)
            if path == active and (active_item is None or group == old_group):
                active_item = row

        def node(parent, title, key, open_by_default=False):
            nonlocal active_item
            row = self.disks.insert(parent, 'end', text=title, open=key in old_nodes or open_by_default)
            self.browser_nodes[row] = key
            self.browser_labels[row] = title
            if key in selected_nodes:
                chosen.append(row)
            if key == old_node:
                active_item = row
            return row

        def insert_disk(parent, path, title, group=None):
            available = path in self.inventory_sizes
            title = ('★ ' if self.disk_record(path).get('favorite') else '') + title
            value = f'{self.inventory_sizes[path]/1024:g} KiB' if available else 'Unavailable'
            item = self.disks.insert(parent, 'end', text=title, values=(value,),
                                     tags=() if available else ('review',))
            self.browser_labels[item] = f'{title}\n{path}'
            if group:
                self.row_groups[item] = group
            if available:
                track(item, path, group)

        if view == 'Groups':
            grouped = set()
            for key, group in sorted(groups.items(), key=lambda pair: natural_key(pair[1]['name'])):
                group_match = bool(query and query in group['name'].casefold())
                rows = []
                for member in group_members(group):
                    name = member['path']
                    if name is None:
                        if mode == 'All disks' and (not query or group_match):
                            rows.append((member, None))
                        continue
                    grouped.add(name)
                    path = self.root.joinpath(*name.split('/'))
                    if visible(path, name, group_match):
                        rows.append((member, path))
                if not rows and (mode != 'All disks' or (query and not group_match)):
                    continue
                heading = node('', group_title(group), key, group_match)
                self.row_groups[heading] = key
                for member, path in rows:
                    title = path.name if path else 'Missing'
                    if member['role']:
                        title = member['role'] + (f' ({title})' if path else ' — Missing')
                    if member['number'] is not None:
                        title = f'Disk {member["number"]} — {title}'
                    if path:
                        insert_disk(heading, path, title, key)
                    else:
                        item = self.disks.insert(heading, 'end', text=title, tags=('review',))
                        self.row_groups[item] = key
            ungrouped = [p for p in images if self.disk_key(p) not in grouped and visible(p, self.disk_key(p))]
            if ungrouped:
                heading = node('', 'Ungrouped disks', ':ungrouped', not self.state.get('browser_expansion_saved'))
                for path in ungrouped:
                    insert_disk(heading, path, self.disk_key(path) or str(path))
        else:
            folders = {}
            counts = Counter(path.parent for path in self.images)
            paths = [path for path in images if visible(path, self.disk_key(path))]
            ancestor_folders = {parent for path in self.images if path.is_relative_to(self.root)
                                for parent in path.parent.parents if parent.is_relative_to(self.root)}
            for path in paths:
                key = self.disk_key(path)
                parent = ''
                if view == 'Folders' and key:
                    parts = key.split('/')
                    for index, segment in enumerate(parts[:-1], 1):
                        folder = '/'.join(parts[:index])
                        if folder not in folders:
                            heading = node(parent, segment, folder)
                            folders[folder] = heading
                            self.browser_labels[heading] = str(self.root.joinpath(*parts[:index]))
                            if index == len(parts) - 1 and counts[path.parent] == 1:
                                track(heading, path)
                                self.browser_labels[heading] += f'\nDisk image: {path.name}'
                                self.disks.set(heading, 'size', f'{self.inventory_sizes[path]/1024:g} KiB')
                        parent = folders[folder]
                if (parent and self.state.get('compact_capture_folders')
                        and counts[path.parent] == 1 and path.parent not in ancestor_folders):
                    continue
                insert_disk(parent, path, path.name if parent else key or str(path))

        if active_item and not chosen:
            chosen = [active_item]
        if not chosen and first and view != 'Groups':
            chosen = [first]
        if chosen:
            item = active_item if active_item in chosen else chosen[0]
            self.disks.selection_set(chosen)
            self.disks.focus(item)
            self.select_disk()
            if not same_view or prefer is not None or not selected:
                self.disks.see(item)
        elif self.current:
            self.show_disk(None)
        if same_view and prefer is None:
            self.disks.xview_moveto(xscroll)
            self.disks.yview_moveto(yscroll)
        self.status.set(f'{len(set(self.archive_ids.values()))} disks shown / {len(self.images)} browseable images')

    def select_disk(self, event=None):
        selected = self.disks.selection()
        focus = self.disks.focus()
        item = focus if focus in selected else next((x for x in selected if x in self.archive_ids), '')
        disk = self.archive_ids.get(item)
        if disk != self.current:
            self.show_disk(disk)
        count = len(self.selected_disks())
        self.active_disk.set((f'{count} selected · Active disk: {disk.name}' if disk
                              else f'{count} selected · Select an active disk') if count > 1 else '')
