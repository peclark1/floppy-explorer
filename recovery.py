"""Explicit geometry, sector provenance, conservative FAT12/TAR recovery."""
from dataclasses import dataclass
from pathlib import Path
import hashlib, tarfile, os
from capture_health import read_imd, RAW_HINTS
from fat12 import FAT12
from historical import safe_name
from platform_support import validate_windows_paths

@dataclass(frozen=True)
class Geometry:
    cylinders:int; heads:int; sectors:int; size:int=512; first:int=1
    def __post_init__(self):
        if not (1<=self.cylinders<=256 and 1<=self.heads<=2 and 1<=self.sectors<=64 and self.size in (128,256,512,1024,2048,4096,8192) and 0<=self.first<=255 and self.first+self.sectors<=256 and self.length<=32*1024*1024): raise ValueError('Invalid or excessive geometry')
    @property
    def length(self): return self.cylinders*self.heads*self.sectors*self.size
    def coord(self,i): return i//(self.heads*self.sectors),i//self.sectors%self.heads,i%self.sectors+self.first
    def index(self,c,h,r):
        if not (0<=c<self.cylinders and 0<=h<self.heads and self.first<=r<self.first+self.sectors): raise ValueError(f'Sector outside selected geometry: {c}/{h}/{r}')
        return (c*self.heads+h)*self.sectors+r-self.first

class Media:
    def __init__(self,paths,geometry):
        self.geometry=geometry; self.sources=[]; self.data=bytearray(geometry.length); self.status=[]; self.provenance=[]
        maps=[]
        for p in paths:
            p=Path(p)
            if p.stat().st_size>64*1024*1024: raise ValueError('IMD exceeds 64 MiB limit')
            before=hashlib.sha256(p.read_bytes()).hexdigest(); imd=read_imd(p,payload=True); after=hashlib.sha256(p.read_bytes()).hexdigest()
            if before!=after: raise ValueError('Capture changed while reading')
            self.sources.append({'path':str(p),'sha256':before}); mapping={}; tracks=set()
            for t in imd.tracks:
                if (t.cylinder,t.head) in tracks or not (0<=t.cylinder<geometry.cylinders and 0<=t.head<geometry.heads): raise ValueError('Repeated or out-of-range track; use normalized logical IMD')
                tracks.add((t.cylinder,t.head))
                for s in t.sectors:
                    if s.size!=geometry.size or (s.cylinder,s.head)!=(t.cylinder,t.head): raise ValueError('Mixed sizes or alternate CH maps: unsupported for recovery')
                    i=geometry.index(s.cylinder,s.head,s.id)
                    if i in mapping: raise ValueError('Duplicate sector ID; cannot map safely')
                    mapping[i]=s
            maps.append(mapping)
        if not maps: raise ValueError('Select at least one IMD')
        for i in range(geometry.length//geometry.size):
            candidates=[(n,m[i].data) for n,m in enumerate(maps) if i in m and m[i].kind in (1,2,3,4)]
            values={b for _,b in candidates}; self.provenance.append([n for n,_ in candidates])
            if len(values)==1:
                self.status.append('recorded-good'); self.data[i*geometry.size:(i+1)*geometry.size]=next(iter(values))
            elif len(values)>1: self.status.append('conflict')
            elif any(i in m and m[i].kind>=5 for m in maps): self.status.append('CRC error')
            else: self.status.append('missing/unavailable')
    def bad(self,start,length):
        if start<0 or length<0 or start+length>len(self.data): raise ValueError('Range outside geometry')
        if not length: return []
        return [i for i in range(start//self.geometry.size,(start+length-1)//self.geometry.size+1) if self.status[i]!='recorded-good']
    def get(self,start,length): return bytes(self.data[start:start+length])

@dataclass
class Recovered:
    path:str; size:int; ranges:list; bad:list; note:str=''
    @property
    def intact(self): return not self.bad and sum(n for _,n in self.ranges)==self.size and not self.note.startswith('Unresolved')

class Recovery:
    def __init__(self,media,kind):
        self.media=media; self.files=[]; self.notes=[]; self.kind=kind
        if kind=='FAT12': self.fat()
        elif kind=='TAR': self.tar()
        else: raise ValueError('Unsupported recovery filesystem')
    def add(self,path,size,ranges,note=''):
        bad=sorted({i for start,n in ranges for i in self.media.bad(start,n)})
        self.files.append(Recovered(path,size,ranges,bad,note))
    def fat(self):
        m=self.media
        if m.bad(0,512): raise ValueError('Boot sector unavailable; FAT geometry cannot be trusted')
        # In-memory projection for the BPB parser; unknown sectors are never exported as zeros.
        f=FAT12(m.data)
        if f.bps!=m.geometry.size or f.total*f.bps!=m.geometry.length or f.spt!=m.geometry.sectors or f.heads!=m.geometry.heads: raise ValueError('FAT geometry differs from chosen layout')
        # Refuse questionable allocation metadata rather than guessing from a missing FAT.
        if m.bad(f.bps,f.root_start-f.bps) or f.fat_mismatch: raise ValueError('FAT area missing or FAT copies differ; allocation cannot be trusted')
        visited=set(); seenpaths=set(); dir_starts=set()
        def chain(c,limit=None):
            seen=set(); out=[]
            while 2<=c<f.clusters+2 and c not in seen:
                seen.add(c); off=f.data_start+(c-2)*f.cluster_size; n=f.cluster_size if limit is None else min(limit,f.cluster_size); out.append((off,n))
                pos=c+c//2; v=int.from_bytes(f.fat[pos:pos+2],'little'); c=v>>4 if c&1 else v&4095
                if limit is not None:
                    limit-=n
                    if not limit: return out,c>=0xff8
                if c>=0xff8: return out,limit is None
            return out,False
        def directory(ranges,prefix='',depth=0):
            if depth>64: self.notes.append('Directory depth limit'); return
            for off,n in ranges:
                for pos in range(off,off+n-31,32):
                    if m.bad(pos,32): self.notes.append(f'{prefix or "/"}: directory stops at unavailable entry offset {pos}'); return
                    e=m.get(pos,32); attr=e[11]
                    if e[0]==0: return
                    if e[0]==0xe5 or attr&8 or attr==15: continue
                    stem=e[:8].decode('cp437').rstrip(' '); ext=e[8:11].decode('cp437').rstrip(' ')
                    if stem in ('.','..'): continue
                    try: name=safe_name(stem+('.'+ext if ext else ''))
                    except ValueError: self.notes.append('Invalid directory name skipped'); continue
                    path=prefix+name; c=int.from_bytes(e[26:28],'little'); size=int.from_bytes(e[28:32],'little')
                    if path.casefold() in seenpaths: self.notes.append(f'Duplicate path: {path}'); continue
                    seenpaths.add(path.casefold())
                    if attr&16:
                        if c in visited: self.notes.append(f'Cross-linked directory: {path}'); continue
                        visited.add(c); blocks,ok=chain(c)
                        if ok:
                            dir_starts.update(start for start,_ in blocks); directory(blocks,path+'/',depth+1)
                        else: self.notes.append(f'Unresolved directory chain: {path}')
                    elif size<=m.geometry.length:
                        blocks,ok=chain(c,size) if size else ([],True); self.add(path,size,blocks,'' if ok else 'Unresolved allocation chain')
                    else: self.notes.append(f'Invalid size: {path}')
        directory([(f.root_start,f.root_len)])
        # Cross-linked allocation is ambiguous; withhold both affected files.
        owners={}
        for item in self.files:
            for start,n in item.ranges:
                if start in dir_starts: item.note='Unresolved allocation overlaps directory'
                if start in owners:
                    item.note=owners[start].note='Unresolved cross-linked allocation'
                else: owners[start]=item
    def tar(self):
        m=self.media; pos=0; headers=0; resync=False; seen=set()
        while pos+512<=len(m.data):
            if m.bad(pos,512): resync=True; pos+=512; continue
            h=m.get(pos,512)
            if h==bytes(512):
                if not resync and headers and pos+1024<=len(m.data) and not m.bad(pos+512,512) and m.get(pos+512,512)==bytes(512): break
                pos+=512; continue
            try:
                t=tarfile.TarInfo.frombuf(h,encoding='cp437',errors='strict')
                if t.type not in (tarfile.REGTYPE,tarfile.AREGTYPE,tarfile.DIRTYPE,tarfile.LNKTYPE,tarfile.SYMTYPE,tarfile.CHRTYPE,tarfile.BLKTYPE,tarfile.FIFOTYPE): raise ValueError('Unsupported TAR extension')
                name=t.name.lstrip('/'); name=name[2:] if name.startswith('./') else name; name=name.rstrip('/') if t.isdir() else name
                name='/'.join(safe_name(x) for x in name.split('/'))
                if t.size<0 or t.size>len(m.data): raise ValueError('Bad size')
            except (tarfile.HeaderError,UnicodeError,ValueError): resync=True; pos+=512; continue
            headers+=1; start=pos+512; payload=t.size if t.isreg() else 0; end=start+((payload+511)//512)*512
            if end>len(m.data):
                self.notes.append(f'{name}: declared payload crosses media boundary'); break
            if t.isreg():
                if name in seen: self.notes.append(f'Duplicate TAR path skipped: {name}')
                else: self.add(name,t.size,[(start,t.size)],'Resynchronized header; archive membership provisional' if resync else ''); seen.add(name)
            elif not t.isdir(): self.notes.append(f'{name}: link/special entry not extracted')
            pos=end
        if not headers: raise ValueError('No checksum-valid TAR headers found')
        if resync: self.notes.append('TAR scan resynchronized after a gap or invalid header; later paths are candidates, not confirmed archive membership.')
    def export(self,dest,selected=None):
        dest=Path(dest); files=[f for f in self.files if f.intact and (selected is None or f.path in selected)]
        if os.name=='nt': validate_windows_paths(f.path for f in files)
        dest.mkdir(exist_ok=False,parents=False); root=dest.resolve()
        for f in files:
            p=root.joinpath(*f.path.split('/'))
            if not p.resolve().is_relative_to(root): raise ValueError('Unsafe output path')
            p.parent.mkdir(parents=True,exist_ok=True)
            with p.open('xb') as out:
                for start,n in f.ranges: out.write(self.media.get(start,n))
        return len(files)
    def report(self):
        from collections import Counter
        m=self.media
        return {'filesystem':self.kind,'geometry':vars(m.geometry),'sources':m.sources,'sector_counts':dict(Counter(m.status)), 'notes':self.notes,'files':[dict(path=f.path,size=f.size,status='Recorded data available' if f.intact else 'Incomplete',note=f.note,missing_sectors=[{'chr':m.geometry.coord(i),'status':m.status[i]} for i in f.bad],ranges=f.ranges) for f in self.files], 'sector_provenance':[{'chr':m.geometry.coord(i),'status':s,'sources':m.provenance[i]} for i,s in enumerate(m.status)]}
