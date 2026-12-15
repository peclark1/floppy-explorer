"""Shared boot-disk definitions and immutable master images."""
import hashlib
import os
from pathlib import Path
import re
import stat
from uuid import uuid4

from collections_model import relative_name, uuid_string

BOOT_SCHEMA = 2
DIRECTORY = 'Boot Disks'
FORMATS = ('.img', '.ima', '.imd', '.dsk', '.86f', '.td0', '.scp')
FIELDS = ('name', 'os', 'version', 'platform', 'architecture', 'geometry', 'drive_type', 'notes')
STATUSES = ('Unverified', 'Known good', 'Failed')
MAX_IMAGE = 64 * 1024 * 1024


def new_boot_disk(name, kind, path, identifier=None):
    return dict(id=identifier or str(uuid4()), name=name, image=dict(kind=kind, path=path),
                compatible=[], status='Unverified')


def validate_library(data):
    entries = data.get('boot_disks')
    if not isinstance(entries, dict):
        raise ValueError('Invalid boot disk library')
    for identifier, entry in entries.items():
        if (not isinstance(entry, dict) or entry.get('id') != uuid_string(identifier)
                or any(not isinstance(entry.get(field, ''), str) for field in FIELDS)
                or not entry.get('name', '').strip() or entry.get('status') not in STATUSES
                or not isinstance(entry.get('compatible'), list)
                or not all(isinstance(value, str) and value.strip() for value in entry['compatible'])):
            raise ValueError('Invalid boot disk definition')
        image = entry.get('image')
        if not isinstance(image, dict) or image.get('kind') not in ('archive', 'imported'):
            raise ValueError('Invalid boot disk image reference')
        path = relative_name(image.get('path'))
        suffix = Path(path).suffix.lower()
        if suffix not in FORMATS or (image['kind'] == 'imported' and path != identifier + suffix):
            raise ValueError('Invalid boot disk image filename')
        digest = entry.get('sha256', '')
        if not isinstance(digest, str) or (digest and not re.fullmatch('[0-9a-f]{64}', digest)):
            raise ValueError('Invalid boot disk SHA-256')


def enable_library(data):
    if data['schema'] < BOOT_SCHEMA:
        data['schema'] = BOOT_SCHEMA
        data['boot_disks'] = {}


def image_digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def entry_path(collection, entry, *, verify=True):
    validate_library({'boot_disks': {entry['id']: entry}})
    image = entry['image']
    if image['kind'] == 'archive':
        path = collection.path(image['path'])
    else:
        directory = collection.catalog_location / DIRECTORY
        path = directory / image['path']
        if directory.is_symlink() or path.is_symlink():
            raise ValueError('Boot disk masters cannot be symbolic links')
    if not path.is_file():
        raise ValueError('Boot disk master is unavailable: ' + image['path'])
    if verify and entry.get('sha256') and image_digest(path) != entry['sha256']:
        raise ValueError('Boot disk master does not match its verified checksum')
    return path


def import_master(directory, source, entry):
    """Copy an explicitly selected image while the catalog writer holds the lock."""
    validate_library({'boot_disks': {entry['id']: entry}})
    if entry['image']['kind'] != 'imported':
        raise ValueError('Only imported disks have catalog-side master files')
    root = directory / DIRECTORY
    if root.is_symlink():
        raise ValueError('Boot Disks cannot be a symbolic link')
    root.mkdir(exist_ok=True)
    target = root / entry['image']['path']
    temporary = root / ('.import-' + uuid4().hex)
    digest = hashlib.sha256()
    try:
        with Path(source).open('rb') as inp, temporary.open('xb') as out:
            size = os.fstat(inp.fileno())
            if not stat.S_ISREG(size.st_mode) or not 0 < size.st_size <= MAX_IMAGE:
                raise ValueError('Choose a nonempty floppy image no larger than 64 MiB')
            remaining = size.st_size
            while remaining and (chunk := inp.read(min(1024 * 1024, remaining))):
                digest.update(chunk)
                out.write(chunk)
                remaining -= len(chunk)
            if remaining or inp.read(1) or digest.hexdigest() != entry['sha256']:
                raise ValueError('The source changed during the boot disk import')
            out.flush()
            os.fsync(out.fileno())
        if target.exists() or target.is_symlink():
            raise ValueError('A boot disk master already exists for this identifier')
        if os.name != 'nt':
            os.chmod(temporary, 0o444)
        os.replace(temporary, target)
        from catalog_store import _sync_directory
        _sync_directory(root)
    finally:
        temporary.unlink(missing_ok=True)


def assignment(method, archive, boot=None, other=None, *, swap=False, disk_in_b=False):
    if method == 'Boot from library':
        if boot is None:
            raise ValueError('Select a boot disk from the library')
        drives = (boot, other or archive)
    elif method == 'Boot installed hard disk':
        drives = (other, archive) if disk_in_b else (archive, other)
    else:
        drives = (archive, other)
    return drives[::-1] if swap else drives
