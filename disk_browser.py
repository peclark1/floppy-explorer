"""Disk-centric presentation; inferred sets never change catalog or archive files."""
from dataclasses import dataclass
from pathlib import Path
import re
from collections import defaultdict
from capture_health import raw_hint

IMAGES = {'.img', '.ima'}
CAPTURES = {'.scp', '.imd'}
SORTS = ('Grouped by title', 'Alphabetical', 'Recently archived', 'Disk format (size)', 'Decoding status')
FILTERS = ('All disks', 'Favorites', 'Recent', 'Without images', 'Needs decoding', 'Incomplete')


def natural(value):
    return tuple((1, int(x)) if x.isdigit() else (0, x.casefold())
                 for x in re.split(r'(\d+)', str(value)))


def stem_key(stem):
    # Only our own derivative suffix is stripped; unrelated variants are not guessed.
    return re.sub(r'\.decoded-[a-z0-9.]+(?:-\d+)?$', '', stem, flags=re.I).casefold()


def set_identity(title):
    # Keep dots and version/platform qualifiers in the prefix. Avoid guessing
    # that an arbitrary trailing number (often a software version) is a disk.
    match = re.search(r'(?:^|[\s_-])(?:disk|disc|volume|vol)[\s_-]*([0-9]+|[a-z])'
                      r'(?:[\s_-]+of[\s_-]+([0-9]+))?(?=$|[\s_-])', title, re.I)
    if not match:
        return title, None, None
    prefix = (title[:match.start()] + ' ' + title[match.end():]).strip(' _-')
    number = match[1]
    return prefix or title, int(number) if number.isdigit() else number.upper(), int(match[2]) if match[2] else None


def normalize(title):
    return re.sub(r'[\s_-]+', ' ', title.casefold()).strip()


@dataclass(frozen=True)
class Disk:
    key: tuple
    title: str
    folder: Path
    files: tuple
    created: float = 0

    @property
    def images(self):
        return tuple(p for p in self.files if p.suffix.lower() in IMAGES)

    @property
    def captures(self):
        return tuple(p for p in self.files if p.suffix.lower() in CAPTURES)

    @property
    def status(self):
        return 'Image available' if self.images else 'Needs decoding' if self.captures else 'Incomplete'

    @property
    def preferred(self):
        return self.images[0] if self.images else None

    def format(self, sizes):
        return raw_hint(sizes[self.preferred]) if self.preferred else 'Unknown'


def disk_inventory(root, sizes, manifests, dates=None):
    dates = dates or {}
    buckets = defaultdict(list)
    for path in sizes:
        # Manifest folders represent individual archived disks. Loose media
        # are paired only by matching basename, never just by folder.
        key = (path.parent, '') if path.parent in manifests else (path.parent, stem_key(path.stem))
        buckets[key].append(path)
    for folder in manifests:
        buckets.setdefault((folder, ''), [])
    rows = []
    for (folder, stem), files in buckets.items():
        files.sort(key=lambda p: ('.decoded-' in p.stem.casefold(), natural(p.name)))
        title = manifests.get(folder) or (folder.name if not stem else files[0].stem.split('.decoded-')[0])
        rows.append(Disk((folder, stem), title, folder, tuple(files),
                         max((dates.get(p, 0) for p in files), default=dates.get(folder, 0))))
    return rows


def infer_sets(disks):
    buckets = defaultdict(list)
    for disk in disks:
        title, number, total = set_identity(disk.title)
        # Similar names without a disk marker stay separate unless identical
        # after normalization; alphabetical sort still places near matches together.
        buckets[normalize(title)].append((disk, title, number, total))
    result = []
    for key, rows in sorted(buckets.items(), key=lambda item: natural(item[0])):
        rows.sort(key=lambda x: (x[2] is None, natural(x[2] or ''), natural(x[0].title), str(x[0].key)))
        totals = {x[3] for x in rows if x[3] is not None}
        numbers = [x[2] for x in rows if isinstance(x[2], int)]
        missing = ()
        if len(totals) <= 1 and numbers and len(numbers) == len(set(numbers)):
            total = next(iter(totals)) if totals else max(numbers)
            if 0 < total <= 10000 and all(1 <= n <= total for n in numbers):
                missing = tuple(n for n in range(1 if totals else min(numbers), total+1) if n not in numbers)
        result.append((rows[0][1], [x[0] for x in rows], missing))
    return result
