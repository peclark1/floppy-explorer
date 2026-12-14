"""Disposable, incremental read-only content catalog. No archive mutations."""
import sqlite3, hashlib, re, fnmatch
from pathlib import Path
from historical import open_fs, profile_signature
from archive_index import ArchiveIndex, matches

class ContentIndex:
    def __init__(self, path):
        path=Path(path); path.parent.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(path,timeout=10)
        self.db.executescript('''PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS disk(image TEXT PRIMARY KEY, sig TEXT, sha TEXT, format TEXT, report TEXT);
        CREATE TABLE IF NOT EXISTS file(image TEXT REFERENCES disk(image) ON DELETE CASCADE, path TEXT, size INTEGER, sha TEXT, text TEXT, PRIMARY KEY(image,path));
        CREATE INDEX IF NOT EXISTS hash_idx ON file(sha);''')
    def __enter__(self): return self
    def __exit__(self,*args): self.db.close()
    def scan(self,p,profile='Auto',force=False,cancel=lambda:False):
        p=Path(p); key=str(p.resolve()); sig=ArchiveIndex.signature(p)+':v1:'+profile_signature(profile)
        old=self.db.execute('SELECT sig,report FROM disk WHERE image=?',(key,)).fetchone()
        if old and old[0]==sig and not force: return True,old[1]
        if p.stat().st_size>32*1024*1024: raise ValueError('Image exceeds 32 MiB limit')
        with p.open('rb') as f: sha=hashlib.file_digest(f,'sha256').hexdigest()
        rows=[]; report=[]; fmt='Unknown'
        try:
            fs=open_fs(p,profile); fmt=fs.format_name
            if fs.warning: report.append(fs.warning)
            for e in fs.walk():
                if cancel(): return False,'Canceled'
                if e.directory: continue
                try:
                    data=fs.read(e)
                    if len(data)!=e.size: raise ValueError('Unexpected file length')
                    # Keep printable DOS text and ASCII strings searchable; control bytes delimit strings.
                    text=''.join(c if c.isprintable() or c in '\r\n\t' else '\x00' for c in data.decode('cp437')).casefold()
                    rows.append((key,e.path,len(data),hashlib.sha256(data).hexdigest(),text))
                except (OSError,ValueError) as exc: report.append(f'{e.path}: {exc}')
        except (OSError,ValueError) as exc: report.append(str(exc))
        if cancel(): return False,'Canceled'
        if ArchiveIndex.signature(p)+':v1:'+profile_signature(profile)!=sig: raise ValueError('Image changed during scan')
        with self.db:
            self.db.execute('DELETE FROM disk WHERE image=?',(key,))
            self.db.execute('INSERT INTO disk VALUES(?,?,?,?,?)',(key,sig,sha,fmt,'\n'.join(report)))
            self.db.executemany('INSERT INTO file VALUES(?,?,?,?,?)',rows)
        return False,'\n'.join(report)
    def counts(self,images):
        self.scope(images)
        return (self.db.execute('SELECT COUNT(*) FROM disk JOIN scope USING(image)').fetchone()[0],self.db.execute('SELECT COUNT(*) FROM file JOIN scope USING(image)').fetchone()[0])
    def scope(self,images):
        self.db.execute('CREATE TEMP TABLE IF NOT EXISTS scope(image TEXT PRIMARY KEY)'); self.db.execute('DELETE FROM scope')
        self.db.executemany('INSERT OR IGNORE INTO scope VALUES(?)',((str(Path(p).resolve()),) for p in images))
    def results(self,images,mode='Content',query='',pattern='',minimum=0,maximum=2**63-1,filesystem='',cancel=lambda:False):
        # Temporary scope prevents stale or other-collection entries from appearing.
        self.scope(images)
        if mode=='Duplicate disks':
            rows=self.db.execute('SELECT d.image,d.sha,d.sig FROM disk d JOIN scope s USING(image) WHERE d.sha IN (SELECT sha FROM disk JOIN scope USING(image) GROUP BY sha HAVING COUNT(*)>1) ORDER BY d.sha,d.image')
            for image,sha,sig in rows:
                if cancel(): return
                yield (image,'',int(sig.split(':')[2]),sha,'Identical image bytes')
            return
        sql='SELECT f.image,f.path,f.size,f.sha,f.text,d.format FROM file f JOIN scope s USING(image) JOIN disk d USING(image) WHERE f.size BETWEEN ? AND ?'
        if mode=='Duplicate files': sql+=' AND f.sha IN (SELECT sha FROM file JOIN scope USING(image) GROUP BY sha HAVING COUNT(*)>1)'
        sql+=' ORDER BY '+('f.sha,f.image,f.path' if mode=='Duplicate files' else 'f.image,f.path')
        q=query.casefold()
        for image,path,size,sha,body,fmt in self.db.execute(sql,(minimum,maximum)):
            if cancel(): return
            if pattern and not matches(path,pattern) or filesystem and filesystem.casefold() not in fmt.casefold(): continue
            if mode=='Content':
                at=body.find(q)
                if at<0: continue
                note=body[max(0,at-35):at+len(q)+60].replace('\x00',' ').replace('\n',' ').replace('\r',' ')
            else: note=fmt
            yield image,path,size,sha,note
