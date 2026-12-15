"""Collection configuration and portable disk identities."""
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import os
import re
from uuid import UUID


SCHEMA = 1


def uuid_string(value):
    if not isinstance(value, str) or str(UUID(value)) != value:
        raise ValueError('Expected a canonical UUID')
    return value


def relative_name(name):
    """Canonical POSIX spelling, portable across SMB clients."""
    if not isinstance(name, str) or not name or name.startswith('/'):
        raise ValueError('Expected a collection-relative path')
    parts = name.split('/')
    for part in parts:
        if (part in ('', '.', '..') or part.rstrip(' .') != part
                or re.search(r'[\\:*?"<>|\x00-\x1f]', part)
                or re.fullmatch(r'CON|PRN|AUX|NUL|(?:COM|LPT)[1-9¹²³]',
                                part.split('.')[0], flags=re.I)):
            raise ValueError('Unsafe collection-relative path: ' + name)
    return PurePosixPath(*parts).as_posix()


def lexical_absolute(path):
    return Path(os.path.abspath(Path(path).expanduser()))


@dataclass(frozen=True)
class Collection:
    id: str
    name: str
    media_root: Path
    catalog_location: Path
    mode: str = 'local'
    schema: int = SCHEMA

    def __post_init__(self):
        uuid_string(self.id)
        if not self.name.strip() or self.mode not in ('local', 'shared') or self.schema != SCHEMA:
            raise ValueError('Invalid collection name, mode or schema')
        for field in ('media_root', 'catalog_location'):
            object.__setattr__(self, field, lexical_absolute(getattr(self, field)))
        if self.catalog_location.is_relative_to(self.media_root):
            raise ValueError('Select a catalog directory outside the media root')

    def config(self):
        return dict(id=self.id, name=self.name, media_root=str(self.media_root),
                    catalog_location=str(self.catalog_location), mode=self.mode, schema=self.schema)

    def path(self, name):
        candidate = self.media_root.joinpath(*relative_name(name).split('/'))
        root = self.media_root.resolve()
        # Reject aliases, including symlinks that land elsewhere inside the collection.
        if candidate.resolve() != root.joinpath(*name.split('/')):
            raise ValueError('Collection path contains a symlink or junction: ' + name)
        return candidate

    def identity(self, path):
        name = relative_name(lexical_absolute(path).relative_to(self.media_root).as_posix())
        self.path(name)
        return name
