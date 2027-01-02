"""Revisioned JSON storage with an SMB server-mediated byte-range write lock."""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
import errno
import json
import os
from pathlib import Path
import re
import sys
import threading
from uuid import uuid4

from collections_model import SCHEMA, relative_name, uuid_string
from groups import validate_group
from boot_library import BOOT_SCHEMA, DIRECTORY_SCHEMA, validate_library


CURRENT = 'catalog.json'
LOCK = 'catalog.lock'
REVISION = re.compile(r'catalog\.([0-9]{12,})\.json')
RESERVATION = re.compile(r'catalog\.([0-9]{12,})\.rev')
PENDING = 'A newer revision is reserved but not visible yet'
IMAGE_FIELDS = {'notes', 'favorite', 'filesystem_profiles', 'checksums', 'hashes',
                'catalog_documents', 'research', 'emulator'}
SECTIONS = ('images', 'groups', 'custom_cpm_profiles')
MAX_BYTES = 64 * 1024 * 1024
_PROCESS_LOCK = threading.Lock()


class CatalogConflict(ValueError):
    pass


class CatalogUnavailable(OSError):
    pass


@dataclass
class Snapshot:
    data: dict
    status: str = 'connected'
    detail: str = ''

    @property
    def writable(self):
        return self.status == 'connected'


def empty_catalog(collection_id, name):
    return dict(schema=SCHEMA, collection_id=uuid_string(collection_id), name=name,
                revision=0, **{section: {} for section in SECTIONS})


def validate(data, collection_id=None):
    if (not isinstance(data, dict) or type(data.get('schema')) is not int
            or data['schema'] not in (SCHEMA, BOOT_SCHEMA, DIRECTORY_SCHEMA) or type(data.get('revision')) is not int
            or data['revision'] < 0 or not isinstance(data.get('name'), str)
            or not data['name'].strip()):
        raise ValueError('Unsupported or invalid catalog')
    if data['schema'] >= BOOT_SCHEMA:
        validate_library(data)
        if data['schema'] < DIRECTORY_SCHEMA and any(e['image']['kind'] == 'directory' for e in data['boot_disks'].values()):
            raise ValueError('Directory boot disks require catalog schema 3')
    elif 'boot_disks' in data:
        raise ValueError('Boot disk definitions require catalog schema 2')
    identity = uuid_string(data.get('collection_id'))
    if collection_id is not None and identity != collection_id:
        raise CatalogConflict('The directory contains a different collection UUID')
    for section in SECTIONS:
        if not isinstance(data.get(section), dict):
            raise ValueError('Invalid catalog section: ' + section)
    for path, item in data['images'].items():
        relative_name(path)
        if not isinstance(item, dict):
            raise ValueError('Invalid disk record')
        for key, value in item.items():
            if key == 'favorite' and type(value) is bool:
                continue
            if key == 'catalog_documents' and isinstance(value, list):
                for name in value:
                    relative_name(name)
                continue
            if key in IMAGE_FIELDS - {'favorite', 'catalog_documents'} and isinstance(value, str):
                continue
            raise ValueError('Invalid disk metadata field: ' + key)
    for key, group in data['groups'].items():
        validate_group(key, group)
    from historical import configure_custom_cpm
    configure_custom_cpm(data['custom_cpm_profiles'], apply=False)
    return data


def _mount_field(field):
    return re.sub(r'\\([0-7]{3})', lambda match: chr(int(match[1], 8)), field)


def _check_linux_mount(path, shared, writing=True):
    with open('/proc/self/mountinfo', encoding='utf-8', errors='surrogateescape') as stream:
        mounts = []
        for line in stream:
            before, after = line.rstrip().split(' - ', 1)
            fields = before.split()
            mount = Path(_mount_field(fields[4]))
            if path.is_relative_to(mount):
                mounts.append((len(mount.parts), mount, fields, after.split()))
    if not mounts:
        raise CatalogUnavailable('Cannot verify the catalog mount')
    _, _, fields, filesystem = max(reversed(mounts), key=lambda entry: entry[0])
    if filesystem[0] == 'autofs':
        raise CatalogUnavailable('Catalog automount is unavailable')
    smb = filesystem[0] in ('cifs', 'smb3')
    if shared and not smb:
        raise CatalogUnavailable('Shared catalog requires a mounted SMB directory')
    if smb and not shared:
        raise CatalogUnavailable('Use shared catalog mode for a catalog on SMB')
    options = set(filesystem[2].split(','))
    if shared and 'cache=loose' in options:
        raise CatalogUnavailable('SMB catalog requires coherent caching; cache=loose is unsupported')
    limit = ''
    if shared and 'nobrl' in options:
        limit = 'SMB mount disables server byte-range locks (nobrl)'
        if writing:
            raise CatalogUnavailable(limit)
    return fields[2], limit


def check_implicit_local_media(path):
    resolved = path.resolve()
    if sys.platform.startswith('linux'):
        _check_linux_mount(resolved, False)
    elif os.name == 'nt':
        _check_windows_mount(resolved, False)


def _check_windows_mount(path, shared):
    import ctypes
    remote = ctypes.windll.kernel32.GetDriveTypeW(str(path.anchor)) == 4
    if shared != remote:
        raise CatalogUnavailable('Catalog mode must match the local drive or SMB mapping')


@contextmanager
def _directory(path, shared, *, writing=True, read_limits=None):
    # Resolving/statting the configured directory triggers systemd automount.
    resolved = path.resolve(strict=True)
    if not resolved.is_dir():
        raise CatalogUnavailable('Catalog location is not a directory')
    if sys.platform.startswith('linux'):
        device, limit = _check_linux_mount(resolved, shared, writing)
        if limit and read_limits is not None:
            read_limits.append(limit)
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        fd = os.open(resolved, flags)
        try:
            real_device = os.fstat(fd).st_dev
            if device != f'{os.major(real_device)}:{os.minor(real_device)}':
                raise CatalogUnavailable('Catalog mount changed while it was being opened')
            # Writes stay on this device even if the mount is detached mid-operation.
            yield Path('/proc/self/fd') / str(fd)
        finally:
            os.close(fd)
    else:
        if os.name == 'nt':
            _check_windows_mount(resolved, shared)
        elif shared:
            raise CatalogUnavailable('Shared catalog mounting is unsupported on this platform')
        yield resolved


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON field: ' + key)
        result[key] = value
    return result


def _read(directory, name, identity):
    path = directory / name
    if path.is_symlink() or not path.is_file():
        if not path.exists() and not path.is_symlink():
            raise FileNotFoundError(path)
        raise ValueError('Unsafe catalog file: ' + name)
    with path.open('rb') as stream:
        payload = stream.read(MAX_BYTES + 1)
    if len(payload) > MAX_BYTES:
        raise ValueError('Catalog exceeds the size limit')
    return validate(json.loads(payload, object_pairs_hook=unique_fields), identity)


def _revision_name(revision):
    return f'catalog.{revision:012d}.json'


def _reservation_name(revision):
    return f'catalog.{revision:012d}.rev'


def _reserve(directory, revision):
    # SMB CREATE with exclusive disposition checks the server namespace even if
    # this client still holds a stale cached version of catalog.json.
    target = directory / _reservation_name(revision)
    try:
        fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o660)
    except FileExistsError as error:
        raise CatalogConflict('A newer catalog revision is already reserved. Refresh and retry.') from error
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    _sync_directory(directory)


def _sync_directory(directory):
    if os.name == 'nt':
        return
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        try:
            os.fsync(fd)
        except OSError as error:
            if error.errno not in (errno.EINVAL, errno.ENOTSUP, errno.EBADF):
                raise
    finally:
        os.close(fd)


def _replace(directory, name, data):
    temporary = directory / ('.catalog-' + uuid4().hex + '.tmp')
    payload = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False).encode('utf-8') + b'\n'
    if len(payload) > MAX_BYTES:
        raise ValueError('Catalog exceeds the size limit')
    try:
        with temporary.open('xb') as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, directory / name)
        _sync_directory(directory)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def _write_lock(directory):
    # POSIX record locks are process-scoped, so also serialize writers within a process.
    with _PROCESS_LOCK:
        target = directory / LOCK
        if target.is_symlink():
            raise ValueError('Unsafe catalog lock file')
        flags = os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
        fd = os.open(target, flags, 0o660)
        try:
            try:
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB, 1)
            except OSError as error:
                if error.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise CatalogConflict('Another Explorer is writing. Retry after refreshing.') from error
                raise
            yield
        finally:
            os.close(fd)


def _latest_revision(directory, identity):
    names = [entry.name for entry in directory.iterdir() if REVISION.fullmatch(entry.name)]
    for name in sorted(names, key=lambda item: int(REVISION.fullmatch(item)[1]), reverse=True):
        try:
            data = _read(directory, name, identity)
            if name == _revision_name(data['revision']):
                return data
        except CatalogConflict:
            raise
        except (FileNotFoundError, ValueError):
            continue
    return None


def _snapshot(directory, identity):
    latest = _latest_revision(directory, identity)
    try:
        data = _read(directory, CURRENT, identity)
    except CatalogConflict:
        raise
    except (FileNotFoundError, ValueError) as error:
        if latest is None:
            raise
        return Snapshot(latest, 'recovery', str(error))
    if latest is not None:
        if latest['revision'] == data['revision'] and latest != data:
            raise CatalogConflict('The catalog differs from its retained revision')
        if latest['revision'] > data['revision']:
            data = latest
    if (directory / _reservation_name(data['revision'] + 1)).exists():
        return Snapshot(data, 'recovery', PENDING)
    status = 'connected' if os.access(directory, os.W_OK) and (
        not (directory / LOCK).exists() or os.access(directory / LOCK, os.W_OK)) else 'read-only'
    return Snapshot(data, status)


def _publish(directory, data):
    # The immutable revision is the commit point. Other SMB clients can open its
    # new name even when they still have a cached handle to the convenience copy.
    _replace(directory, _revision_name(data['revision']), data)
    try:
        _replace(directory, CURRENT, data)
    except OSError as error:
        return Snapshot(data, 'connected', 'Revision published; catalog.json update failed: ' + str(error))
    return Snapshot(data)


class CatalogStore:
    def __init__(self, path, mode, identity=None):
        self.path = Path(path)
        self.shared = mode == 'shared'
        self.identity = identity

    def open(self):
        limits = []
        with _directory(self.path, self.shared, writing=False, read_limits=limits) as directory:
            snapshot = _snapshot(directory, self.identity)
            if limits and snapshot.status != 'recovery':
                snapshot.status = 'read-only'
                snapshot.detail = limits[0]
            return snapshot

    def create(self, identity, name):
        data = validate(empty_catalog(identity, name), self.identity)
        with _directory(self.path, self.shared) as directory, _write_lock(directory):
            if (directory / CURRENT).exists() or any(
                    REVISION.fullmatch(p.name) or RESERVATION.fullmatch(p.name) for p in directory.iterdir()):
                raise CatalogConflict('A catalog already exists in this directory')
            return _publish(directory, data)

    def commit(self, expected_revision, edit, *, prepare=None, finish=None):
        with _directory(self.path, self.shared) as directory, _write_lock(directory):
            snapshot = _snapshot(directory, self.identity)
            current = snapshot.data
            if not snapshot.writable:
                raise CatalogConflict('Catalog is ' + snapshot.status)
            if current['revision'] != expected_revision:
                raise CatalogConflict('The catalog revision changed. Review the latest values and retry.')
            updated = deepcopy(current)
            edit(updated)
            if updated == current:
                return snapshot
            if updated['schema'] < current['schema']:
                raise CatalogConflict('Catalog schema cannot be downgraded')
            updated['revision'] = current['revision'] + 1
            validate(updated, current['collection_id'])
            backup = _revision_name(current['revision'])
            try:
                existing = _read(directory, backup, current['collection_id'])
            except FileNotFoundError:
                _replace(directory, backup, current)
            else:
                if existing != current:
                    raise CatalogConflict('Stored revision history differs from the current catalog')
            if prepare:
                prepare(directory)
            _reserve(directory, updated['revision'])
            result = _publish(directory, updated)
            if finish:
                # Run post-publication cleanup while the writer lock is still held.
                detail = finish()
                if detail:
                    result.detail = '; '.join(filter(None, (result.detail, detail)))
            return result

    def recover(self, reviewed):
        """Restore a reviewed fallback revision, preserving the failed file for diagnosis."""
        with _directory(self.path, self.shared) as directory, _write_lock(directory):
            snapshot = _snapshot(directory, self.identity)
            if snapshot.status != 'recovery' or snapshot.data != reviewed:
                raise CatalogConflict('Recovery candidate changed. Review the latest catalog.')
            if self.shared and snapshot.detail == PENDING:
                raise CatalogConflict('Wait for the reserved revision to become visible. If it stays pending, '
                                      'review the latest files directly on the server before recovering.')
            try:
                os.replace(directory / CURRENT, directory / ('catalog-damaged-' + uuid4().hex + '.json'))
            except FileNotFoundError:
                pass
            # Reuse neither an existing history number nor the likely failed next revision.
            revisions = [int(match[1]) for p in directory.iterdir()
                         if (match := REVISION.fullmatch(p.name) or RESERVATION.fullmatch(p.name))]
            data = deepcopy(reviewed)
            data['revision'] = max([reviewed['revision'] + 1, *revisions]) + 1
            _reserve(directory, data['revision'])
            return _publish(directory, data)
