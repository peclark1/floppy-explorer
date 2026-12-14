"""Read-only collection search; the disposable SQLite index lives outside archives."""
from dataclasses import dataclass
from pathlib import Path
import fnmatch
import sqlite3
from historical import open_fs, profile_signature
from fat12 import FAT12


@dataclass(frozen=True)
class Match:
    image: Path
    path: str
    size: int


@dataclass(frozen=True)
class Scan:
    matches: tuple
    error: str = ''
    cached: bool = False
    warning: str = ''


def matches(path, query):
    query = query.strip().casefold().replace('\\', '/')
    path = path.casefold()
    target = path if '/' in query else path.rsplit('/', 1)[-1]
    return fnmatch.fnmatchcase(target, query) if any(c in query for c in '*?[') else query in target


class ArchiveIndex:
    def __init__(self, db):
        db = Path(db)
        db.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(db, timeout=10)
        self.conn.execute('PRAGMA foreign_keys=ON')
        self.conn.executescript('''
            CREATE TABLE IF NOT EXISTS disks (
                image TEXT PRIMARY KEY, signature TEXT NOT NULL,
                error TEXT NOT NULL, warning TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS files (
                image TEXT NOT NULL REFERENCES disks(image) ON DELETE CASCADE,
                path TEXT NOT NULL, size INTEGER NOT NULL);
            CREATE INDEX IF NOT EXISTS files_image ON files(image);
        ''')

    def __enter__(self): return self
    def __exit__(self, *args): self.conn.close()

    @staticmethod
    def signature(p):
        s = p.stat()
        return ':'.join(map(str, (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)))

    def scan(self, image, query, rebuild=False, profile='Auto'):
        p = Path(image)
        key = str(p.absolute())
        try:
            signature = self.signature(p)+':fs-v5:'+profile_signature(profile)
        except OSError as exc:
            return Scan((), str(exc))
        old = self.conn.execute('SELECT signature,error,warning FROM disks WHERE image=?', (key,)).fetchone()
        cached = bool(old and old[0] == signature and not rebuild)
        if cached:
            error, warning = old[1:]
        else:
            error = warning = ''
            entries = []
            try:
                fs = open_fs(p,profile)
                entries = [(e.path,e.size) for e in fs.walk() if not e.directory]
                warning = fs.warning
            except OSError as exc:
                # Transient I/O errors are not cached.
                return Scan((), str(exc))
            except ValueError as exc:
                error = str(exc)
            try:
                if self.signature(p)+':fs-v5:'+profile_signature(profile) != signature:
                    return Scan((), 'Image changed during indexing; search again')
            except OSError as exc:
                return Scan((), str(exc))
            with self.conn:
                self.conn.execute('DELETE FROM disks WHERE image=?', (key,))
                self.conn.execute('INSERT INTO disks VALUES (?,?,?,?)', (key,signature,error,warning))
                self.conn.executemany('INSERT INTO files VALUES (?,?,?)', ((key,name,size) for name,size in entries))
        if error: return Scan((), error, cached)
        rows = self.conn.execute('SELECT path,size FROM files WHERE image=? ORDER BY path COLLATE NOCASE', (key,))
        return Scan(tuple(Match(p,name,size) for name,size in rows if matches(name,query)), '', cached, warning)
