"""Preview and merge v0.12 state and portable metadata without altering sources."""
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import PurePosixPath, PureWindowsPath
from uuid import UUID, uuid5

from boot_library import (BOOT_SCHEMA, DIRECTORY_SCHEMA, enable_library, enable_directory_library,
                          entry_path, validate_library)
from catalog_store import MAX_BYTES, unique_fields, validate
from collections_model import relative_name
from groups import new_group


LEGACY_FIELDS = ('notes', 'filesystem_profiles', 'checksums', 'hashes', 'catalog_documents',
                 'emulator_associations')
PORTABLE = 'floppy-explorer-catalog-v2'
PORTABLE_BOOT = 'floppy-explorer-catalog-v3'
PORTABLE_DIRECTORY = 'floppy-explorer-catalog-v4'


def _absolute(value):
    if not isinstance(value, str):
        raise ValueError('Expected a source path')
    path = PureWindowsPath(value) if '\\' in value or (len(value) > 1 and value[1] == ':') else PurePosixPath(value)
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('Expected an absolute source path without traversal')
    return path


class PathMap:
    def __init__(self, collection, aliases=()):
        self.collection = collection
        self.aliases = [(_absolute(str(collection.media_root)), '')]
        for source, prefix in aliases:
            self.aliases.append((_absolute(source), relative_name(prefix) if prefix else ''))

    def map(self, value):
        source = _absolute(value)
        matching = [(len(root.parts), prefix, source.relative_to(root).as_posix())
                    for root, prefix in self.aliases if source.is_relative_to(root)]
        if not matching:
            raise ValueError('No matching source root')
        depth = max(match[0] for match in matching)
        identities = {relative_name('/'.join(filter(None, (prefix, rest))))
                      for priority, prefix, rest in matching if priority == depth}
        if len(identities) != 1:
            raise ValueError('Source aliases disagree')
        return self.existing(identities.pop())

    def existing(self, name):
        if not self.collection.path(name).is_file():
            raise ValueError('Image or documentation file was not found')
        return name


@dataclass
class Preview:
    data: dict
    added: Counter = field(default_factory=Counter)
    duplicates: list = field(default_factory=list)
    conflicts: list = field(default_factory=list)
    unresolved: list = field(default_factory=list)

    def put(self, destination, key, value, label, category):
        if key not in destination:
            destination[key] = deepcopy(value)
            self.added[category] += len(value) if category == 'catalog_documents' else 1
        elif destination[key] == value:
            self.duplicates.append(label)
        else:
            self.conflicts.append(f'{label}\n  Catalog: {destination[key]!r}\n  Incoming: {value!r}')

    def image(self, name, key, value):
        self.put(self.data['images'].setdefault(name, {}), key, value, f'{name} — {key}', key)

    def group(self, group):
        self.put(self.data['groups'], group['id'], group, 'Group — ' + group['name'], 'groups')

    def report(self):
        labels = {'notes': 'Disk notes', 'favorite': 'Favorites', 'groups': 'Software groups',
                  'filesystem_profiles': 'Filesystem selections', 'custom_cpm_profiles': 'Custom CP/M definitions',
                  'catalog_documents': 'Documentation references', 'checksums': 'Checksum baselines',
                  'hashes': 'Other recorded hashes', 'emulator': 'Logical emulator associations',
                  'research': 'Historical research', 'boot_disks': 'Boot disk definitions'}
        lines = [f'{label}: {self.added[key]}' for key, label in labels.items()]
        for label, items in [('Unresolved', self.unresolved), ('Conflicts', self.conflicts),
                             ('Duplicates', self.duplicates)]:
            lines.extend(['', f'{label}: {len(items)}', *items])
        return '\n'.join(lines)


def _relative_source(root, value):
    return str(_absolute(root).joinpath(*relative_name(value).split('/')))


def _legacy_group(name, package, preview, map_volume):
    key = str(uuid5(UUID(preview.data['collection_id']), 'v1 package:' + name))
    group = new_group(name, group_id=key)
    group['type'] = 'Software package'
    group['expected'] = package['expected']
    members = []
    for number, source in sorted(package['volumes'].items(), key=lambda item: int(item[0])):
        try:
            path = map_volume(source)
        except (OSError, ValueError) as error:
            preview.unresolved.append(f'{name}, volume {number} — {source}: {error}')
            path = None
        members.append(dict(path=path, number=int(number), role=''))
    # Preserve the full source group for a later retry if any assigned volume is unresolved.
    if all(member['path'] is not None for member in members):
        group['members'] = members
        preview.group(group)


def legacy_preview(collection, current, state, aliases=()):
    if not isinstance(state, dict) or 'schema' in state:
        raise ValueError('Expected an Explorer v0.12 state file')
    paths = PathMap(collection, aliases)
    preview = Preview(deepcopy(current))
    for field in LEGACY_FIELDS:
        for source, value in state.get(field, {}).items():
            try:
                name = paths.map(source)
                if field == 'catalog_documents':
                    if not value:
                        continue
                    mapped = []
                    for reference in value:
                        try:
                            mapped.append(paths.map(_relative_source(state['root'], reference)))
                        except (KeyError, ValueError, OSError) as error:
                            preview.unresolved.append(f'{source}, documentation {reference}: {error}')
                    if len(mapped) != len(value):
                        continue
                    value = mapped
                preview.image(name, 'emulator' if field == 'emulator_associations' else field, value)
            except (ValueError, OSError) as error:
                preview.unresolved.append(f'{source} — {field}: {error}')
    for source in state.get('favorites', []):
        try:
            preview.image(paths.map(source), 'favorite', True)
        except (ValueError, OSError) as error:
            preview.unresolved.append(f'{source} — favorite: {error}')
    for name, package in state.get('catalog_packages', {}).items():
        _legacy_group(name, package, preview,
                      lambda source: paths.map(_relative_source(package['root'], source)))
    for name, profile in state.get('custom_cpm_profiles', {}).items():
        preview.put(preview.data['custom_cpm_profiles'], name, profile,
                    'CP/M definition — ' + name, 'custom_cpm_profiles')
    validate(preview.data, collection.id)
    return preview


def portable_document(data):
    document = dict(schema=PORTABLE, **{section: data[section]
                    for section in ('images', 'groups', 'custom_cpm_profiles')})
    if data['schema'] >= BOOT_SCHEMA:
        document.update(schema=PORTABLE_DIRECTORY if data['schema'] >= DIRECTORY_SCHEMA else PORTABLE_BOOT,
                        boot_disks=data['boot_disks'])
    return document


def portable_preview(collection, current, document):
    paths = PathMap(collection)
    preview = Preview(deepcopy(current))
    schema = document.get('schema') if isinstance(document, dict) else None
    if schema not in ('floppy-explorer-catalog-v1', PORTABLE, PORTABLE_BOOT, PORTABLE_DIRECTORY):
        raise ValueError('Unsupported portable metadata format')
    for name, record in document['images'].items():
        try:
            paths.existing(name)
        except (ValueError, OSError) as error:
            preview.unresolved.append(f'{name}: {error}')
            continue
        for key, value in record.items():
            if key == 'catalog_documents':
                try:
                    for reference in value:
                        paths.existing(reference)
                except (ValueError, OSError) as error:
                    preview.unresolved.append(f'{name} — documentation: {error}')
                    continue
            preview.image(name, key, value)
    if schema in (PORTABLE, PORTABLE_BOOT, PORTABLE_DIRECTORY):
        from groups import validate_group
        for key, group in document['groups'].items():
            validate_group(key, group)
            for member in group['members']:
                if member['path'] is not None:
                    try:
                        paths.existing(member['path'])
                    except (ValueError, OSError) as error:
                        preview.unresolved.append(f'{group["name"]} — {member["path"]}: {error}')
                        break
            else:
                preview.group(group)
        for name, profile in document['custom_cpm_profiles'].items():
            preview.put(preview.data['custom_cpm_profiles'], name, profile,
                        'CP/M definition — ' + name, 'custom_cpm_profiles')
    else:
        for name, package in document['packages'].items():
            _legacy_group(name, package, preview, paths.existing)
    if schema in (PORTABLE_BOOT, PORTABLE_DIRECTORY):
        validate_library(document)
        for identifier, entry in document['boot_disks'].items():
            try:
                entry_path(collection, entry)
            except (OSError, ValueError) as error:
                preview.unresolved.append(f'Boot disk {entry["name"]}: {error}')
                continue
            if entry['image']['kind'] == 'directory':
                if schema != PORTABLE_DIRECTORY:
                    raise ValueError('Directory boot disks require portable format v4')
                enable_directory_library(preview.data)
            else:
                enable_library(preview.data)
            preview.put(preview.data['boot_disks'], identifier, entry, entry['name'], 'boot_disks')
    validate(preview.data, collection.id)
    return preview


def read_document(path):
    import json
    with path.open('rb') as stream:
        content = stream.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise ValueError('Metadata file exceeds the size limit')
    return json.loads(content.decode('utf-8-sig'), object_pairs_hook=unique_fields)
