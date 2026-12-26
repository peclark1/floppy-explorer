"""Explicit geometry, sector provenance, conservative FAT12/TAR recovery."""
from dataclasses import dataclass
from pathlib import Path
import hashlib, tarfile, os, json, shutil, subprocess, tempfile
from collections import Counter, defaultdict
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

@dataclass(frozen=True)
class Capture:
    path: Path
    format: str = 'logical IMD'
    step: int = 1

    def __post_init__(self):
        if self.format not in ('logical IMD', 'physical IMD', 'SCP') or self.step not in (1,2):
            raise ValueError('Invalid capture type or physical step')
        if self.format == 'logical IMD' and self.step != 1:
            raise ValueError('Logical IMD must not be stepped again')


def file_digest(path):
    with Path(path).open('rb') as stream:
        h=hashlib.sha256()
        for chunk in iter(lambda:stream.read(1024*1024),b''): h.update(chunk)
        return h.hexdigest()


def decode_capture(source, geometry, target, gw=None):
    """Offline only: decode all physical positions, including intervening tracks."""
    executable=gw or shutil.which('gw') or shutil.which(str(Path.home()/'.local/bin/gw'))
    if not executable:
        raise ValueError('Greaseweazle gw not found; convert the SCP to a physical IMD first or install gw')
    last=geometry.cylinders*source.step-1
    if last>255: raise ValueError('Physical cylinder range exceeds IMD limits')
    command=[str(executable),'convert','--format=ibm.scan',
             f'--tracks=c=0-{last}:h=0-{geometry.heads-1}','--no-clobber',
             str(Path(source.path).resolve()),str(target)]
    try:
        result=subprocess.run(command,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                              text=True,errors='replace',timeout=300)
    except subprocess.TimeoutExpired as exc:
        raise ValueError('Offline SCP decode timed out') from exc
    if result.returncode or not target.is_file():
        raise ValueError('SCP conversion failed: '+result.stdout[-3000:])
    return {'decoder_command':command,'decoder_output':result.stdout,
            'decoded_sha256':file_digest(target)}


class Media:
    def __init__(self,paths,geometry,gw=None):
        self.geometry=geometry; self.sources=[]; self.data=bytearray(geometry.length)
        self.status=[]; self.provenance=[]; self.observations=[]; self.deleted=[]; self.variants={}
        maps=[]
        for entry in paths:
            source=entry if isinstance(entry,Capture) else Capture(Path(entry))
            p=Path(source.path)
            before=file_digest(p)
            info={'path':str(p),'sha256':before,'format':source.format,'step':source.step}
            if source.format=='SCP':
                with tempfile.TemporaryDirectory(prefix='fae-decode-') as tmp:
                    decoded=Path(tmp)/'scan.imd'
                    info.update(decode_capture(source,geometry,decoded,gw))
                    imd=read_imd(decoded,payload=True)
            else:
                imd=read_imd(p,payload=True)
            if before!=file_digest(p): raise ValueError('Capture changed while reading')
            mapping=defaultdict(list); tracks=set(); anomalies=[]
            for t in imd.tracks:
                if (t.cylinder,t.head) in tracks or not (0<=t.cylinder<geometry.cylinders*source.step and 0<=t.head<geometry.heads):
                    raise ValueError('Repeated or out-of-range track; check geometry and capture type')
                tracks.add((t.cylinder,t.head)); ids=set()
                for sector in t.sectors:
                    try:
                        if sector.size!=geometry.size or (sector.cylinder,sector.head)!=(t.cylinder//source.step,t.head):
                            raise ValueError('Mixed sizes or unexpected CH maps: check physical step or use normalized logical IMD')
                        i=geometry.index(sector.cylinder,sector.head,sector.id)
                    except ValueError:
                        if source.format=='logical IMD' or sector.kind in (1,2,3,4): raise
                        anomalies.append({'track':[t.cylinder,t.head],'chr':[sector.cylinder,sector.head,sector.id],
                                          'kind':sector.kind,'reason':'unusable record outside expected geometry'})
                        continue
                    if i in ids:
                        if source.format=='logical IMD': raise ValueError('Duplicate sector ID within track; cannot map safely')
                        anomalies.append({'track':[t.cylinder,t.head],'chr':[sector.cylinder,sector.head,sector.id],
                                          'kind':sector.kind,'reason':'duplicate ID within physical track'})
                    ids.add(i)
                    mapping[i].append((sector,t.cylinder,t.head))
            good={i for i,items in mapping.items() if any(s.kind in (1,2,3,4) for s,_,_ in items)}
            info['anomalies']=anomalies
            info['recorded_sectors']=len(mapping)
            info['good_sectors']=sum(len({(s.data,s.kind in (3,4)) for s,_,_ in mapping[i] if s.kind in (1,2,3,4)})==1 for i in good)
            info['expected_sectors']=geometry.length//geometry.size
            info['recovery_percent']=100*info['good_sectors']/info['expected_sectors']
            self.sources.append(info); maps.append(mapping)
        if not maps: raise ValueError('Select at least one capture')
        self.absent=0; self.unavailable=0
        for i in range(geometry.length//geometry.size):
            candidates=[(n,s,c,h) for n,m in enumerate(maps) for s,c,h in m.get(i,()) if s.kind in (1,2,3,4)]
            values={(s.data,s.kind in (3,4)) for _,s,_,_ in candidates}
            self.provenance.append(sorted({n for n,_,_,_ in candidates}))
            self.observations.append([dict(source=n,track=[c,h],kind=s.kind) for n,s,c,h in candidates])
            if len(values)==1:
                self.status.append('recorded-good')
                data,deleted=next(iter(values))
                self.data[i*geometry.size:(i+1)*geometry.size]=data
                if deleted: self.deleted.append(i)
            elif len(values)>1:
                self.status.append('conflict')
                self.variants[i]=[{'source':n,'physical_track':[c,h],'sha256':hashlib.sha256(s.data).hexdigest(),'deleted':s.kind in (3,4)} for n,s,c,h in candidates]
            elif any(s.kind>=5 for m in maps for s,_,_ in m.get(i,())):
                self.status.append('CRC error')
            else:
                self.status.append('missing/unavailable')
                if any(i in m for m in maps): self.unavailable+=1
                else: self.absent+=1

    def summary(self):
        counts=Counter(self.status)
        expected=len(self.status); good=counts['recorded-good']
        return {'expected_sectors':expected,'good_sectors':good,'recovery_percent':100*good/expected,
                'absent_sectors':self.absent,'unavailable_sectors':self.unavailable,
                'crc_error_sectors':counts['CRC error'],'conflicting_sectors':counts['conflict'],
                'deleted_mark_sectors':len(self.deleted),
                'layout_anomalies':sum(len(s['anomalies']) for s in self.sources),
                'complete_img_allowed':good==expected and not self.deleted and not any(s['anomalies'] for s in self.sources)}

    def report(self):
        g=self.geometry
        tracks=[]
        for c in range(g.cylinders):
            for h in range(g.heads):
                i=g.index(c,h,g.first)
                counts=Counter(self.status[i:i+g.sectors])
                tracks.append({'cylinder':c,'head':h,'expected':g.sectors,'good':counts['recorded-good'],
                               'status_counts':dict(counts)})
        return {'geometry':vars(g),'sources':self.sources,'coverage':self.summary(),
                'sector_counts':dict(Counter(self.status)),'tracks':tracks,
                'sector_provenance':[{'chr':g.coord(i),'status':s,'sources':self.provenance[i],'observations':self.observations[i],
                                      **({'variants':self.variants[i]} if i in self.variants else {}),
                                      **({'deleted':True} if i in self.deleted else {})}
                                     for i,s in enumerate(self.status)]}

    def export_image(self,dest):
        """A new directory with a complete logical image and its provenance; never zero-fill."""
        if not self.summary()['complete_img_allowed']:
            raise ValueError('Complete IMG withheld: missing, CRC-error, conflicting or deleted-mark sectors, or layout anomalies')
        dest=Path(dest)
        if any(dest.resolve().is_relative_to(Path(s['path']).resolve().parent) for s in self.sources):
            raise ValueError('Choose an output outside source folders')
        dest.mkdir(exist_ok=False)
        image=dest/'recovered.img'
        report=self.report()
        report['image_sha256']=hashlib.sha256(self.data).hexdigest()
        try:
            with image.open('xb') as out: out.write(self.data)
            with (dest/'recovery.json').open('x',encoding='utf-8') as out: json.dump(report,out,indent=2)
        except Exception:
            # Only remove files created in this newly allocated directory.
            image.unlink(missing_ok=True)
            (dest/'recovery.json').unlink(missing_ok=True)
            dest.rmdir()
            raise
        return image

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
        m=self.media
        return dict(m.report(),filesystem=self.kind,notes=self.notes,files=[dict(path=f.path,size=f.size,status='Recorded data available' if f.intact else 'Incomplete',note=f.note,missing_sectors=[{'chr':m.geometry.coord(i),'status':m.status[i]} for i in f.bad],ranges=f.ranges) for f in self.files])
