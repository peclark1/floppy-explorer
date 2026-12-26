"""Read-only ImageDisk analysis and archive inventory. No inferred missing sectors."""
from dataclasses import dataclass, field
from pathlib import Path
from collections import Counter
import os, struct

MODES = ('FM 500 kbps','FM 300 kbps','FM 250 kbps','MFM 500 kbps','MFM 300 kbps','MFM 250 kbps')
TYPES = ('Unavailable','Normal','Normal compressed','Deleted DAM','Deleted DAM compressed','CRC error','CRC error compressed','Deleted DAM + CRC error','Deleted DAM + CRC error compressed')
MAX_IMD = 64 * 1024 * 1024
EXTS = {'.scp','.imd','.img','.ima'}

class IMDError(ValueError): pass

@dataclass(frozen=True)
class Sector:
    cylinder: int
    head: int
    id: int
    size: int
    kind: int
    data: bytes | None = field(default=None, repr=False, compare=False)

@dataclass(frozen=True)
class Track:
    cylinder: int
    head: int
    mode: int
    sectors: tuple
    @property
    def counts(self): return Counter(s.kind for s in self.sectors)
    @property
    def missing(self): return self.counts[0]
    @property
    def errors(self): return sum(self.counts[k] for k in (5,6,7,8))
    @property
    def deleted(self): return sum(self.counts[k] for k in (3,4,7,8))
    @property
    def duplicate_ids(self):
        return len(self.sectors)-len({(s.cylinder,s.head,s.id) for s in self.sectors})

@dataclass(frozen=True)
class IMD:
    comment: str
    tracks: tuple
    @property
    def counts(self): return Counter(s.kind for t in self.tracks for s in t.sectors)
    @property
    def missing(self): return self.counts[0]
    @property
    def errors(self): return sum(self.counts[k] for k in (5,6,7,8))
    @property
    def deleted(self): return sum(self.counts[k] for k in (3,4,7,8))
    @property
    def sectors(self): return sum(len(t.sectors) for t in self.tracks)
    @property
    def nominal_bytes(self): return sum(s.size for t in self.tracks for s in t.sectors)
    @property
    def available_bytes(self): return sum(s.size for t in self.tracks for s in t.sectors if s.kind)
    @property
    def warnings(self):
        coords=[(t.cylinder,t.head) for t in self.tracks]; warnings=[]
        if len(coords)!=len(set(coords)): warnings.append('Repeated track coordinates')
        if any(t.duplicate_ids for t in self.tracks): warnings.append('Repeated sector CHR IDs')
        if any(not t.sectors for t in self.tracks): warnings.append('Empty track records')
        if any(s.cylinder!=t.cylinder or s.head!=t.head for t in self.tracks for s in t.sectors): warnings.append('Sector IDs differ from track coordinates (may be intentional)')
        if len({(len(t.sectors),tuple(sorted(s.size for s in t.sectors))) for t in self.tracks})>1: warnings.append('Mixed track layouts (may be intentional)')
        return warnings
    @property
    def status(self):
        if self.missing or self.errors: return 'Recorded read issues'
        if self.warnings or not self.sectors: return 'Review layout'
        return 'No recorded read errors'
    @property
    def geometry(self):
        cyl=sorted({t.cylinder for t in self.tracks}); heads=sorted({t.head for t in self.tracks}); counts=sorted({len(t.sectors) for t in self.tracks}); sizes=sorted({s.size for t in self.tracks for s in t.sectors}); modes=sorted({t.mode for t in self.tracks})
        return f'{len(self.tracks)} track records; {len(cyl)} distinct cylinders ({cyl[0]}–{cyl[-1]}); heads {", ".join(map(str,heads))}; sectors/track {", ".join(map(str,counts))}; sector bytes {", ".join(map(str,sizes)) or "none"}; {", ".join(MODES[m] for m in modes)}'

def read_imd(path, payload=False):
    path=Path(path)
    with path.open('rb') as f: data=f.read(MAX_IMD+1)
    if len(data)>MAX_IMD: raise IMDError('IMD exceeds 64 MiB safety limit')
    if not data.startswith(b'IMD '): raise IMDError('Missing IMD signature')
    end=data.find(b'\x1a')
    if end<0: raise IMDError('Missing IMD comment terminator')
    pos=end+1; tracks=[]
    def take(n):
        nonlocal pos
        if pos+n>len(data): raise IMDError(f'Truncated record at byte {pos}')
        b=data[pos:pos+n]; pos+=n; return b
    while pos<len(data):
        mode,cyl,flags,n,code=take(5)
        if mode>5 or flags&0x3e: raise IMDError(f'Invalid track mode/head at byte {pos-5}')
        if len(tracks)>=4096: raise IMDError('Excessive track count')
        head=flags&1; ids=take(n); cs=take(n) if flags&128 else [cyl]*n; hs=take(n) if flags&64 else [head]*n
        if code==255: sizes=struct.unpack('<'+'H'*n,take(2*n))
        elif code<=6: sizes=[128<<code]*n
        else: raise IMDError(f'Unsupported sector size code {code}')
        sectors=[]
        for c,h,r,size in zip(cs,hs,ids,sizes):
            if not size: raise IMDError('Zero-length sector')
            kind=take(1)[0]
            if kind>8: raise IMDError(f'Unknown sector record type {kind}')
            raw=take(size if kind%2 else 1) if kind else None
            sectors.append(Sector(c,h,r,size,kind, (raw if kind%2 else raw*size) if payload and kind else None))
        tracks.append(Track(cyl,head,mode,tuple(sectors)))
    if not tracks: raise IMDError('No track records')
    return IMD(data[:end].decode('ascii',errors='replace'),tuple(tracks))

# Same byte count can represent multiple historical layouts. Never identify format from size alone.
RAW_HINTS={160:(40,1,8),180:(40,1,9),320:(40,2,8),360:(40,2,9),720:(80,2,9),1200:(80,2,15),1440:(80,2,18),2880:(80,2,36)}
def raw_hint(size):
    g=RAW_HINTS.get(size//1024) if size%1024==0 else None
    return f'{g[0]} cylinders × {g[1]} heads × {g[2]} × 512 bytes (common PC size, not verified)' if g else 'No common PC size match; geometry unknown'

def matching_imds(image):
    """Exact stem only; other files are candidates, not asserted companions."""
    p=Path(image); all_imds=sorted(x for x in p.parent.iterdir() if x.is_file() and x.suffix.lower()=='.imd')
    return [x for x in all_imds if x.stem.casefold()==p.stem.casefold()],all_imds

def inventory(root,cancel=lambda:False,progress=lambda n:None):
    """Group by directory, including raw-only folders. Never follow directory symlinks."""
    root=Path(root); rows=[]; scan_errors=[]
    def error(e): scan_errors.append(str(e))
    if not root.is_dir(): raise OSError(f'Archive root unavailable: {root}')
    for directory,dirs,files in os.walk(root,onerror=error,followlinks=False):
        if cancel(): break
        dirs.sort(); paths=[Path(directory)/name for name in sorted(files) if Path(name).suffix.lower() in EXTS]; counts=Counter(); total=0; reports=[]
        for p in paths:
            if cancel(): break
            ext=p.suffix.lower(); counts[ext]+=1
            try:
                total+=p.stat().st_size
                if ext=='.imd':
                    report=read_imd(p)
                    coverage=expected_coverage(report,expected_layout(p))
                    state=report.status
                    if coverage and coverage['good']<coverage['expected']:
                        state='Incomplete expected layout'
                    reports.append((p,state,report.missing,report.errors,report.deleted,None))
            except (OSError,ValueError) as e:
                if ext=='.imd': reports.append((p,'Parse/read failure',0,0,0,str(e)))
                else: scan_errors.append(f'{p}: {e}')
        if counts: rows.append((Path(directory),dict(counts),total,reports)); progress(len(rows))
    return rows,scan_errors

def expected_layout(path):
    """Read declared capture geometry, never infer absent tracks from the IMD.

    Only the logical read artifact is associated with this archive manifest;
    probe/physical-scan files require explicit geometry and step.
    """
    import json, re
    p=Path(path)
    if not re.search(r'-read\d+\.imd$',p.name,re.I): return None
    try:
        meta=p.with_name('archive.json')
        if meta.stat().st_size>1024*1024: return None
        m=json.loads(meta.read_text(encoding='utf-8'))
        detected=m.get('detected_geometry',{})
        c=m.get('cylinders',detected.get('cylinders'))
        h=m.get('heads',detected.get('heads'))
        layouts=m.get('track_layouts',[])
        if len(layouts)==1:
            size=layouts[0]['sector_size']; ids=tuple(layouts[0]['sector_ids'])
        elif not layouts:
            size=m['sector_size']; count=m['sectors_per_track']
            if type(count)!=int or not 1<=count<=64: return None
            ids=tuple(range(1,count+1))
        else: return None
        if type(c)!=int or type(h)!=int or type(size)!=int or not (1<=c<=256 and 1<=h<=2 and 0<size<=8192 and 1<=len(ids)<=64):
            return None
        if len(set(ids))!=len(ids) or any(type(i)!=int or not 0<=i<=255 for i in ids): return None
        return c,h,size,ids
    except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError):
        return None


def expected_coverage(imd, layout):
    """Coverage for a uniform declared logical layout, or None if inconsistent."""
    if layout is None: return None
    c,h,size,ids=layout
    expected={(i,j,r) for i in range(c) for j in range(h) for r in ids}
    recorded={}; tracks=set()
    for t in imd.tracks:
        if (t.cylinder,t.head) in tracks or not (0<=t.cylinder<c and 0<=t.head<h):
            return None
        tracks.add((t.cylinder,t.head))
        for s in t.sectors:
            k=(s.cylinder,s.head,s.id)
            if k not in expected or k in recorded or s.size!=size or k[:2]!=(t.cylinder,t.head):
                return None
            recorded[k]=s.kind
    good=sum(k in (1,2,3,4) for k in recorded.values())
    return {'expected':len(expected),'good':good,'percent':100*good/len(expected),
            'absent':len(expected)-len(recorded),'missing_tracks':sorted({(i,j) for i in range(c) for j in range(h)}-tracks),
            'unavailable':sum(k==0 for k in recorded.values()),'crc':sum(k>=5 for k in recorded.values())}
