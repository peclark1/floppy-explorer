"""Collection, migration, group and storage regression tests."""
from dataclasses import replace
import hashlib
import json
import multiprocessing as mp
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from catalog_store import CatalogConflict, CatalogStore, CatalogUnavailable, CURRENT, Snapshot, _directory, _write_lock
from collection_browser import inventory
from collections_model import Collection, relative_name
from groups import group_members, group_title, matching_paths, new_group, validate_group
from migration import legacy_preview, portable_document, portable_preview
from test_explorer import fixture


def _hold_lock(path, ready, stop):
    with _directory(Path(path), False) as directory, _write_lock(directory):
        ready.set()
        stop.wait(15)


def _write_note(path, identity, revision, result):
    try:
        store = CatalogStore(Path(path), 'local', identity)
        snapshot = store.commit(revision, lambda data: data['images'].update({'one.img': {'notes': 'other writer'}}))
        result.put(snapshot.data['revision'])
    except CatalogConflict:
        result.put('conflict')


class CollectionTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(directory).resolve()
        self.media = self.root / 'media'
        self.media.mkdir()
        self.location = self.root / 'catalog'
        self.location.mkdir()
        self.identity = str(uuid4())
        self.collection = Collection(self.identity, 'Collection', self.media, self.location)
        self.store = CatalogStore(self.location, 'local', self.identity)
        self.initial = self.store.create(self.identity, self.collection.name).data

    def disk(self, name):
        path = self.media / name
        path.parent.mkdir(parents=True, exist_ok=True)
        fixture(path)
        return path

    def test_relative_identity_independent_of_mount_root_or_identical_content(self):
        first = self.disk('IBM/one.img')
        other = self.disk('AT/two.img')
        remote_style_root = self.root / 'submount' / 'Hobby' / 'media'
        remote_style_root.mkdir(parents=True)
        second = replace(self.collection, media_root=remote_style_root)
        self.assertEqual(first.read_bytes(), other.read_bytes())
        self.assertNotEqual(self.collection.identity(first), self.collection.identity(other))
        self.assertEqual(self.collection.identity(first), second.identity(remote_style_root / 'IBM/one.img'))
        self.assertEqual(self.collection.id, second.id)
        self.assertEqual(Collection(**second.config()), second)

    def test_rejects_traversal_noncanonical_names_and_symlinks(self):
        for name in ('', '../disk.img', 'a/../disk.img', '/disk.img', 'C:/disk.img',
                     'a\\disk.img', 'a//disk.img', './disk.img', 'CON.img', 'a./disk.img', 'a/'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                relative_name(name)
        outside = self.root / 'real.img'
        fixture(outside)
        alias = self.media / 'alias.img'
        try:
            alias.symlink_to(outside)
        except OSError:
            self.skipTest('Symlink privileges unavailable')
        with self.assertRaises(ValueError):
            self.collection.identity(alias)
        self.assertNotIn(alias, inventory(self.collection, [alias])[1])

    def test_notes_favorite_profiles_documents_package_and_emulator_migration(self):
        image = self.disk('IBM/PC/Disk 1.img')
        doc = self.media / 'IBM' / 'PC' / 'manual.txt'
        doc.touch()
        state = {'root': '/old/IBM', 'notes': {str(image): 'existing research'},
                 'favorites': ['/old/IBM/PC/Disk 1.img'],
                 'filesystem_profiles': {'D:\\captures\\IBM\\PC\\Disk 1.img': 'FAT12'},
                 'catalog_documents': {str(image): ['PC/manual.txt']},
                 'emulator_associations': {str(image): 'DOSBox'},
                 'external_disk_profiles': {str(image): {'exe': '/private/executable'}},
                 'catalog_packages': {'PC': {'root': '/old/IBM', 'expected': 2,
                                             'volumes': {'1': 'PC/Disk 1.img'}}}}
        state_copy = json.dumps(state)
        aliases = [('/old/IBM', 'IBM'), ('D:\\captures', '')]
        report = legacy_preview(self.collection, self.initial, state, aliases)
        self.assertEqual(sum(report.added.values()), 6)
        self.assertEqual(report.unresolved, [])
        self.assertEqual(state_copy, json.dumps(state))
        self.assertNotIn('executable', json.dumps(report.data))
        self.assertEqual(next(iter(report.data['groups'].values()))['expected'], 2)
        again = legacy_preview(self.collection, report.data, state, aliases)
        self.assertEqual(again.data, report.data)
        self.assertEqual(len(again.duplicates), 6)
        state['notes'][str(image)] = 'different'
        state['favorites'].append('/unknown/another.img')
        conflict = legacy_preview(self.collection, report.data, state, aliases)
        self.assertEqual(len(conflict.unresolved), 1)
        self.assertEqual(len(conflict.conflicts), 1)
        self.assertEqual(conflict.data, report.data)

    def test_ambiguous_alias_and_unresolved_group_do_not_misidentify(self):
        self.disk('IBM/disk.img')
        state = {'notes': {'/legacy/disk.img': 'note'},
                 'catalog_packages': {'Old release': {'root': '/legacy', 'expected': 1,
                                                      'volumes': {'1': 'missing.img'}}}}
        report = legacy_preview(self.collection, self.initial, state, [('/legacy', 'IBM'), ('/legacy', 'Alt')])
        self.assertEqual(report.data, self.initial)
        self.assertEqual(len(report.unresolved), 2)

    def test_portable_metadata_retains_membership_order_and_roles(self):
        self.disk('a.img')
        self.disk('b.img')
        group = new_group('Release', ['b.img', 'a.img'])
        group['members'][0].update(number=2, role='Utilities')
        group['members'][1].update(number=1, role='System')
        group.update(expected=3)
        stored = self.store.commit(0, lambda d: d['groups'].update({group['id']: group}))
        document = portable_document(stored.data)
        preview = portable_preview(self.collection, self.initial, document)
        self.assertEqual(preview.data['groups'][group['id']], group)
        self.assertEqual([member['number'] for member in group_members(group)], [2, 1, 3])
        self.assertEqual(group_title(group), 'Release (2/3)')
        self.assertEqual(matching_paths(preview.data['groups'], 'RELE'), {'a.img', 'b.img'})

    def test_group_name_and_capture_label_search_sources(self):
        disk = self.disk('IBM/opaque-id/disk.img')
        (disk.parent / 'archive.json').write_text(json.dumps({'label': 'Control Program Release'}))
        _, _, labels = inventory(self.collection)
        self.assertIn('Control Program Release', labels['IBM/opaque-id/disk.img'])

    def test_v1_portable_package(self):
        self.disk('a.img')
        document = {'schema': 'floppy-explorer-catalog-v1', 'images': {'a.img': {'favorite': True}},
                    'packages': {'Release': {'expected': 2, 'volumes': {'2': 'a.img'}}}}
        report = portable_preview(self.collection, self.initial, document)
        self.assertTrue(report.data['images']['a.img']['favorite'])
        self.assertEqual(next(iter(report.data['groups'].values()))['members'][0]['number'], 2)

    def test_group_edits_ordering_and_removal_leave_originals_unchanged(self):
        one, two = self.disk('1.img'), self.disk('2.img')
        before = {path: hashlib.sha256(path.read_bytes()).digest() for path in (one, two)}
        a, b = new_group('Release', ['1.img', '2.img']), new_group('Collection', ['1.img'])
        self.store.commit(0, lambda data: data['groups'].update({a['id']: a, b['id']: b}))
        a['members'].reverse()
        explicit = dict(path=None, number=3, role='Tools')
        a['members'].append(explicit)
        edited = self.store.commit(1, lambda data: data['groups'].update({a['id']: a}))
        self.assertEqual(edited.data['groups'][a['id']]['members'][-1], explicit)
        a['members'].remove(next(member for member in a['members'] if member['path'] == '1.img'))
        self.store.commit(2, lambda data: data['groups'].update({a['id']: a}))
        remaining = self.store.commit(3, lambda data: data['groups'].pop(a['id']))
        self.assertEqual(remaining.data['groups'], {b['id']: b})
        self.assertEqual(before, {path: hashlib.sha256(path.read_bytes()).digest() for path in before})
        with self.assertRaises(ValueError):
            b['members'].append(b['members'][0])
            validate_group(b['id'], b)

    def test_revision_no_op_conflict_and_previous_revision(self):
        self.assertEqual(self.store.commit(0, lambda _: None).data['revision'], 0)
        self.store.commit(0, lambda data: data['images'].update({'new.img': {'notes': 'new'}}))
        with self.assertRaises(CatalogConflict):
            self.store.commit(0, lambda data: data['images'].clear())
        self.assertEqual(self.store.open().data['revision'], 1)
        self.assertEqual(json.loads((self.location / 'catalog.000000000000.json').read_text()), self.initial)
        with self.assertRaises(CatalogConflict):
            CatalogStore(self.location, 'local', str(uuid4())).open()

    def test_server_reservation_rejects_cached_snapshot_even_after_lock_acquisition(self):
        self.store.commit(0, lambda data: data['images'].update({'a.img': {'notes': 'new'}}))
        with patch('catalog_store._snapshot', return_value=Snapshot(self.initial)):
            with self.assertRaisesRegex(CatalogConflict, 'revision is already reserved'):
                self.store.commit(0, lambda data: data.update(name='stale'))
        self.assertEqual(self.store.open().data['images']['a.img']['notes'], 'new')

    def test_immutable_revision_wins_over_cached_mirror(self):
        mirror = self.location / CURRENT
        old_mirror = mirror.read_bytes()
        self.store.commit(0, lambda data: data.update(name='Published by another computer'))
        mirror.write_bytes(old_mirror)
        snapshot = self.store.open()
        self.assertEqual(snapshot.data['revision'], 1)
        self.assertEqual(snapshot.data['name'], 'Published by another computer')

    def test_interrupted_replace_and_recovery(self):
        real_replace = os.replace
        def interrupted(src, target):
            if Path(target).name == 'catalog.000000000001.json':
                raise OSError('simulated interruption')
            real_replace(src, target)
        with patch('catalog_store.os.replace', side_effect=interrupted), self.assertRaises(OSError):
            self.store.commit(0, lambda data: data.update(name='new'))
        interrupted = self.store.open()
        self.assertEqual(interrupted.data, self.initial)
        self.assertEqual(interrupted.status, 'recovery')
        self.assertFalse(list(self.location.glob('.catalog-*.tmp')))
        restored = self.store.recover(interrupted.data)
        self.store.commit(restored.data['revision'], lambda data: data.update(name='new'))
        (self.location / '.catalog-abandoned.tmp').write_text('partial')
        (self.location / CURRENT).write_text('{partial')
        fallback = self.store.open()
        self.assertEqual(fallback.status, 'recovery')
        self.assertEqual(fallback.data['name'], 'new')
        with self.assertRaises(CatalogConflict):
            self.store.commit(0, lambda data: data.update(name='overwrite'))
        restored = self.store.recover(fallback.data)
        self.assertGreater(restored.data['revision'], fallback.data['revision'])
        self.assertTrue(list(self.location.glob('catalog-damaged-*.json')))
        self.assertEqual(self.store.open().data, restored.data)

    def test_independent_process_lock_and_stale_revision(self):
        ctx = mp.get_context('spawn')
        ready, stop = ctx.Event(), ctx.Event()
        holder = ctx.Process(target=_hold_lock, args=(str(self.location), ready, stop))
        holder.start()
        try:
            self.assertTrue(ready.wait(8))
            with self.assertRaises(CatalogConflict):
                self.store.commit(0, lambda data: data.update(name='blocked'))
        finally:
            stop.set()
            holder.join(8)
            if holder.is_alive():
                holder.terminate()
                holder.join()
        self.assertEqual(holder.exitcode, 0)
        result = ctx.Queue()
        worker = ctx.Process(target=_write_note, args=(str(self.location), self.identity, 0, result))
        worker.start()
        try:
            self.assertEqual(result.get(timeout=8), 1)
        finally:
            worker.join(8)
            if worker.is_alive():
                worker.terminate()
                worker.join()
            result.close()
        with self.assertRaises(CatalogConflict):
            self.store.commit(0, lambda data: data['images'].clear())
        self.assertEqual(self.store.open().data['images']['one.img']['notes'], 'other writer')

    def test_unavailable_share_never_creates_catalog_or_falls_back(self):
        path = self.root / 'missing-mount' / 'catalog'
        store = CatalogStore(path, 'shared', self.identity)
        with self.assertRaises(OSError):
            store.open()
        with self.assertRaises(OSError):
            store.create(self.identity, 'Shared')
        self.assertFalse(path.parent.exists())
        spare = self.root / 'local-under-mount'
        spare.mkdir()
        with self.assertRaises(CatalogUnavailable):
            CatalogStore(spare, 'shared', self.identity).create(self.identity, 'Shared')
        self.assertEqual(list(spare.iterdir()), [])
