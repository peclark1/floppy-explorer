"""Shared boot-disk definitions and immutable master images."""
import hashlib
import os
from pathlib import Path
import re
import stat
from uuid import UUID, uuid4, uuid5

from collections_model import relative_name, uuid_string

BOOT_SCHEMA = 2
DIRECTORY_SCHEMA = 3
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
        if not isinstance(image, dict) or image.get('kind') not in ('archive', 'imported', 'directory'):
            raise ValueError('Invalid boot disk image reference')
        path = relative_name(image.get('path'))
        suffix = Path(path).suffix.lower()
        if suffix not in FORMATS or (image['kind'] == 'imported' and path != identifier + suffix):
            raise ValueError('Invalid boot disk image filename')
        if image['kind'] == 'directory' and '/' in path:
            raise ValueError('Directory boot disks must use a single filename')
        digest = entry.get('sha256', '')
        if not isinstance(digest, str) or (digest and not re.fullmatch('[0-9a-f]{64}', digest)):
            raise ValueError('Invalid boot disk SHA-256')
        if image['kind'] == 'directory' and not digest:
            raise ValueError('Directory boot disks require a SHA-256 baseline')


def enable_library(data):
    if data['schema'] < BOOT_SCHEMA:
        data['schema'] = BOOT_SCHEMA
        data['boot_disks'] = {}


def enable_directory_library(data):
    enable_library(data)
    data['schema'] = DIRECTORY_SCHEMA


# Geometry is inferred from standard raw image lengths, not a bootability test.
RAW_GEOMETRIES = {
    160: ('40 cylinders × 1 head × 8 sectors × 512 bytes', '5.25" 180 KB'),
    180: ('40 cylinders × 1 head × 9 sectors × 512 bytes', '5.25" 180 KB'),
    320: ('40 cylinders × 2 heads × 8 sectors × 512 bytes', '5.25" 360 KB'),
    360: ('40 cylinders × 2 heads × 9 sectors × 512 bytes', '5.25" 360 KB'),
    720: ('80 cylinders × 2 heads × 9 sectors × 512 bytes', '3.5" 720 KB'),
    1200: ('80 cylinders × 2 heads × 15 sectors × 512 bytes', '5.25" 1.2 MB'),
    1440: ('80 cylinders × 2 heads × 18 sectors × 512 bytes', '3.5" 1.44 MB'),
    2880: ('80 cylinders × 2 heads × 36 sectors × 512 bytes', '3.5" 2.88 MB'),
}


def directory_master(collection, filename):
    root = collection.boot_directory
    if root is None:
        raise ValueError('Choose the boot disk directory on this computer in Boot disks…')
    if relative_name(filename) != filename or '/' in filename:
        raise ValueError('Invalid boot disk directory filename')
    if root.is_symlink() or not root.is_dir():
        raise ValueError('Boot disk directory is unavailable: ' + str(root))
    path = root / filename
    if path.is_symlink() or path.resolve() != root.resolve() / filename:
        raise ValueError('Boot disk directory images cannot be symbolic links')
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_IMAGE:
        raise ValueError('Choose a nonempty supported floppy image no larger than 64 MiB')
    return path


def discover_directory(collection, entries):
    """Return only new entries. Do not replace edited metadata or trusted hashes."""
    root = collection.boot_directory
    if root is None or root.is_symlink() or not root.is_dir():
        raise ValueError('Choose an available boot disk directory first.')
    known = {entry['image']['path'].casefold() for entry in entries.values()
             if entry['image']['kind'] == 'directory'}
    additions, skipped = {}, []
    for path in sorted(root.iterdir(), key=lambda p: p.name.casefold()):
        if path.suffix.lower() not in FORMATS or path.name.casefold() in known:
            continue
        try:
            source = directory_master(collection, path.name)
            identifier = str(uuid5(UUID(collection.id), 'boot-directory:' + path.name.casefold()))
            if identifier in entries or identifier in additions:
                raise ValueError('Duplicate boot disk identity')
            entry = new_boot_disk(source.stem, 'directory', source.name, identifier)
            entry['sha256'] = image_digest(source)
            size = source.stat().st_size
            if source.suffix.lower() in ('.img', '.ima', '.dsk') and size % 1024 == 0:
                geometry = RAW_GEOMETRIES.get(size // 1024)
                if geometry:
                    entry['geometry'] = geometry[0] + ' (inferred from size)'
                    entry['drive_type'] = geometry[1]
            match = re.fullmatch(r'(?:ms[-_ ]?)?dos[-_ ]?(\d+(?:\.\d+)?)(?:[-_ ].*)?', source.stem, re.I)
            if match:
                entry.update(os='DOS', version=match[1], platform='IBM PC compatible',
                             architecture='x86', compatible=['DOSBox', 'DOSBox-X', '86Box', 'MAME'])
                entry['name'] = 'DOS ' + match[1] + (' — 5.25"' if size == 1200 * 1024 else '')
            validate_library({'boot_disks': {identifier: entry}})
            additions[identifier] = entry
            known.add(source.name.casefold())
        except (OSError, ValueError) as error:
            skipped.append(f'{path.name}: {error}')
    return additions, skipped


def preferred_boot_id(entries, saved=None):
    if saved in entries:
        return saved
    return next((key for key, entry in entries.items()
                 if entry['image']['kind'] == 'directory'
                 and entry['image']['path'].casefold() == 'dos6.22.img'), None)


def image_digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def entry_path(collection, entry, *, verify=True):
    validate_library({'boot_disks': {entry['id']: entry}})
    image = entry['image']
    if image['kind'] == 'archive':
        path = collection.path(image['path'])
    elif image['kind'] == 'directory':
        path = directory_master(collection, image['path'])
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
