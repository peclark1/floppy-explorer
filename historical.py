"""Bounded, read-only historical floppy readers; no host mounts or execution."""
from dataclasses import dataclass
from pathlib import Path
import os
from platform_support import validate_windows_paths
from collections import defaultdict
import math
import tarfile
from fat12 import Entry, FAT12

class FormatError(ValueError): pass

def image_bytes(path):
    p=Path(path)
    if p.stat().st_size>32*1024*1024: raise FormatError('Image exceeds 32 MiB preview limit')
    return p.read_bytes()

def safe_name(s):
    if not s or s in ('.','..') or any(c in s for c in '/\\\x00') or any(ord(c)<32 or ord(c)==127 for c in s):
        raise FormatError('Unsafe or damaged filename')
    return s

class Reader:
    warning=''
    fat_mismatch=False
    label=''
    def extract(self,entries,destination):
        root=Path(destination).resolve()
        entries=list(entries)
        if os.name=='nt': validate_windows_paths(e.path for e in entries)
        for e in entries:
            target=root.joinpath(*e.path.split('/'))
            if not target.resolve().is_relative_to(root): raise FormatError('Unsafe extraction path')
            if e.directory: target.mkdir(parents=True,exist_ok=True)
            else:
                data=self.read(e); target.parent.mkdir(parents=True,exist_ok=True)
                with target.open('xb') as f: f.write(data)
    def walk(self): return iter(self.catalog)

@dataclass(frozen=True)
class CPMProfile:
    tracks:int; sectors:int; sector_size:int; boot:int; block:int; entries:int; skew:int=1
    @property
    def size(self): return self.tracks*self.sectors*self.sector_size

# Tracks mean flattened logical tracks (one surface track each), not cylinders.
# Linear profiles assume sectors and tracks have already been placed in CP/M logical order.
CPM_PROFILES={
    'CP/M IBM 3740 (logical order)': CPMProfile(77,26,128,2,1024,64),
    'CP/M IBM 3740 (sector-ID order, skew 6)': CPMProfile(77,26,128,2,1024,64,6),
    'CP/M-86 IBM PC 160K (logical order)': CPMProfile(40,8,512,1,1024,64),
    'CP/M-86 IBM PC 320K (logical order)': CPMProfile(80,8,512,2,2048,64),
    'CP/M Kaypro II (logical order)': CPMProfile(40,10,512,1,1024,64),
    'CP/M Kaypro IV (logical order)': CPMProfile(80,10,512,1,2048,64),
    'CP/M Amstrad CPC system (logical order)': CPMProfile(40,9,512,2,1024,64),
    'CP/M Amstrad CPC data (logical order)': CPMProfile(40,9,512,0,1024,64),
}

# Custom profiles are opt-in; loaded once per app start from preferences.
BUILTIN_CPM_PROFILES=dict(CPM_PROFILES)

def configure_custom_cpm(items, apply=True):
    if not isinstance(items,dict): raise FormatError('Custom profiles must be a JSON object')
    new={}
    fields=('tracks','sectors','sector_size','boot','block','entries','skew')
    for name,values in items.items():
        if not isinstance(name,str) or not name.strip() or len(name)>100 or not isinstance(values,dict): raise FormatError('Invalid custom CP/M profile name or object')
        key='CP/M custom: '+name.strip()
        if key in new: raise FormatError('Duplicate custom profile name')
        vals={**{'skew':1},**values}
        if set(vals)!=set(fields) or any(type(vals[k]) is not int for k in fields): raise FormatError('Profile needs integer tracks, sectors, sector_size, boot, block, entries and optional skew')
        p=CPMProfile(**vals)
        if not (1<=p.tracks<=320 and 1<=p.sectors<=64 and p.sector_size in (128,256,512,1024,2048,4096) and 0<=p.boot<p.tracks and p.block in (1024,2048,4096,8192,16384) and 1<=p.entries<=4096 and 1<=p.skew<=p.sectors and p.size<=32*1024*1024): raise FormatError('Custom CP/M geometry or allocation values outside supported limits: '+name)
        count=(p.size-p.boot*p.sectors*p.sector_size)//p.block
        slots=16 if count<=256 else 8
        if not math.ceil(p.entries*32/p.block)<count<=65536 or p.block*slots<16384: raise FormatError('Invalid CP/M allocation layout: '+name)
        new[key]=p
    if apply:
        # Keep imported references usable. Build the replacement before updating.
        CPM_PROFILES.update({**BUILTIN_CPM_PROFILES, **new})
        for obsolete in tuple(CPM_PROFILES.keys() - BUILTIN_CPM_PROFILES.keys() - new.keys()):
            CPM_PROFILES.pop(obsolete, None)
    return tuple(BUILTIN_CPM_PROFILES)+tuple(new)

def profile_signature(profile):
    return profile+':'+repr(CPM_PROFILES.get(profile))


def skew_order(n,step):
    result=[]; pos=0
    for _ in range(n):
        while pos in result: pos=(pos+1)%n
        result.append(pos); pos=(pos+step)%n
    return result

class CPM(Reader):
    def __init__(self,path,profile,definition=None):
        self.format_name=profile; p=definition or CPM_PROFILES[profile]; raw=image_bytes(path)
        if len(raw)!=p.size: raise FormatError(f'Profile expects {p.size:,} bytes, got {len(raw):,}')
        order=skew_order(p.sectors,p.skew); track=p.sectors*p.sector_size
        if p.skew!=1:
            raw=b''.join(raw[t+s*p.sector_size:t+(s+1)*p.sector_size] for t in range(0,len(raw),track) for s in order)
        self.data=raw[p.boot*track:]; self.block=p.block; count=len(self.data)//p.block
        reserved=math.ceil(p.entries*32/p.block); slots=16 if count<=256 else 8; exm=p.block*slots//16384-1
        if exm<0: raise FormatError('Unsupported CP/M extent layout')
        groups=defaultdict(dict); used=set()
        for i in range(p.entries):
            d=self.data[i*32:i*32+32]; user=d[0]
            if user==0xe5: continue
            if user>15: raise FormatError('Unsupported CP/M directory status or incorrect profile (CP/M 3 metadata is not supported)')
            name=bytes(c&127 for c in d[1:12]); stem=name[:8].rstrip(b' '); ext=name[8:].rstrip(b' ')
            if not stem or any(c<33 or c>126 or chr(c) in '<>.,;:=?*[]/\\' for c in stem+ext): raise FormatError('Invalid CP/M filename; check profile')
            name=safe_name((stem+(b'.'+ext if ext else b'')).decode('ascii'))
            if d[12]&0xe0 or d[14]&0xc0 or d[15]>128: raise FormatError('Invalid CP/M extent metadata')
            extent=((d[14]&63)<<5)|(d[12]&31); base=extent&~exm
            records=(extent&exm)*128+d[15]; length=records*128
            pointers=[int.from_bytes(d[16+j:16+j+(16//slots)],'little') for j in range(0,16,16//slots)]
            need=math.ceil(length/p.block)
            if need>slots or any(pointers[need:]): raise FormatError('Invalid CP/M allocation vector; check profile')
            blocks=pointers[:need]
            if any(b<reserved or b>=count or b in used for b in blocks) or len(set(blocks))!=len(blocks): raise FormatError('Invalid or shared CP/M blocks; check profile')
            used.update(blocks); key=(user,name)
            if base in groups[key]: raise FormatError('Duplicate CP/M extent')
            groups[key][base]=(blocks,length)
        self.catalog=[]; self.parts={}; users=set()
        for (user,name),extents in sorted(groups.items()):
            u=f'USER{user:02d}'
            if user not in users: self.catalog.append(Entry(u,u,True,0,0,0)); users.add(user)
            bases=sorted(extents)
            if bases!=list(range(0,bases[-1]+1,exm+1)) or any(extents[b][1]!=(exm+1)*16384 for b in bases[:-1]): raise FormatError('Missing or short intermediate CP/M extent (sparse files unsupported)')
            parts=[extents[b] for b in bases]; size=sum(n for _,n in parts); key=u+'/'+name
            self.parts[key]=parts; self.catalog.append(Entry(name,key,False,0,size,0))
        self.warning='Explicit CP/M profile; sector/track ordering must match. File lengths are 128-byte records (padding retained).'
        if not groups: self.warning+=' Empty directory is not proof of format.'
    def read(self,e):
        if e.directory: raise FormatError('Cannot read directory')
        return b''.join(b''.join(self.data[b*self.block:(b+1)*self.block] for b in blocks)[:n] for blocks,n in self.parts[e.path])

class Pascal(Reader):
    def __init__(self,path,endian=None):
        self.data=image_bytes(path); candidates=[]
        for order in ([endian] if endian else ['little','big']):
            try: candidates.append(self.parse(order))
            except FormatError: pass
        if len(candidates)!=1: raise FormatError('No unique valid UCSD Pascal volume in logical block order')
        self.label,self.catalog,self.ranges,order=candidates[0]; self.format_name='UCSD p-System / Pascal ('+order+' endian)'
        self.warning='Logical 512-byte blocks; UCSD text files are shown/extracted as raw encoded bytes.'
    def parse(self,order):
        b=self.data; h=b[1024:1050]; u=lambda a,i:int.from_bytes(a[i:i+2],order)
        if len(h)!=26 or len(b)%512 or u(h,0)!=0 or u(h,2)!=6 or u(h,4)!=0 or not 1<=h[6]<=7 or u(h,14)!=len(b)//512 or u(h,16)>77: raise FormatError('Invalid Pascal header')
        def name(d,maxlen):
            if not 1<=d[6]<=maxlen: raise FormatError('Invalid Pascal name length')
            s=d[7:7+d[6]].decode('ascii',errors='replace')
            if any(not 33<=ord(c)<=126 for c in s): raise FormatError('Invalid Pascal name')
            return safe_name(s)
        label=name(h,7); entries=[]; ranges={}; end=6
        for i in range(u(h,16)):
            d=b[1050+i*26:1076+i*26]; start,stop,kind=u(d,0),u(d,2),u(d,4); last=u(d,22); n=name(d,15)
            if not end<=start<=stop<=len(b)//512 or not 0<=last<=512 or kind&0xf>8 or n.casefold() in {k.casefold() for k in ranges} or (start==stop and last): raise FormatError('Invalid Pascal directory extent')
            size=(stop-start-1)*512+last if stop>start else 0
            ranges[n]=(start*512,size); entries.append(Entry(n,n,False,start,size,kind)); end=stop
        return label,entries,ranges,order
    def read(self,e):
        start,size=self.ranges[e.path]; return self.data[start:start+size]

class Xenix(Reader):
    """Classic XENIX 1K and early word-swapped V7-style 512-byte volumes."""
    def __init__(self,path,legacy=False):
        self.data=image_bytes(path); b=self.data; self.legacy=legacy
        self.block=512 if legacy else 1024
        if not legacy and (len(b)<4096 or int.from_bytes(b[2040:2044],'little')!=0x2b5544 or int.from_bytes(b[2044:2048],'little')!=2): raise FormatError('No supported little-endian XENIX 1K superblock')
        self.first=int.from_bytes(b[self.block:self.block+2],'little'); self.total=self.long(b[self.block+2:self.block+6])
        if not 2<self.first<self.total<=len(b)//self.block: raise FormatError('Invalid XENIX volume bounds')
        if legacy:
            if len(b)%512 or not 0<=int.from_bytes(b[518:520],'little')<=50: raise FormatError('Invalid early Unix superblock free-list count')
            if int.from_bytes(b[720:722],'little')>100: raise FormatError('Invalid early Unix superblock inode cache count')
            free_count=int.from_bytes(b[518:520],'little')
            free=[self.long(b[i:i+4]) for i in range(520,520+4*free_count,4)]
            if any(p and not self.first<=p<self.total for p in free): raise FormatError('Invalid early Unix superblock free-list address')
        self.format_name='Early XENIX / V7-style (512-byte blocks, word-swapped)' if legacy else 'XENIX (1024-byte blocks)'; self.catalog=[]; self.skipped=0; visited={2}; paths=set()
        def walk(ino,prefix='',depth=0,parent_ino=2):
            if depth>64: raise FormatError('XENIX directory depth limit')
            mode,size,_=self.inode(ino)
            if mode&0xf000!=0x4000 or size%16: raise FormatError('Invalid XENIX directory')
            raw=self.inode_data(ino); dot=parent=False
            for i in range(0,len(raw),16):
                d=raw[i:i+16]; child=int.from_bytes(d[:2],'little')
                if not child: continue
                n=d[2:].split(b'\0',1)[0].decode('cp437')
                if n=='.': dot=child==ino; continue
                if n=='..': parent=child==parent_ino; continue
                n=safe_name(n); path=prefix+n
                if path in paths or len(paths)>=100000: raise FormatError('Duplicate path or directory limit')
                paths.add(path); mode,size,_=self.inode(child); typ=mode&0xf000
                if typ not in (0x4000,0x8000) or (not self.legacy and typ==0x8000 and mode&0x200): self.skipped+=1; continue
                isdir=typ==0x4000; self.catalog.append(Entry(n,path,isdir,child,0 if isdir else size,mode))
                if isdir:
                    if child in visited: raise FormatError('Cyclic or shared XENIX directory')
                    visited.add(child); walk(child,path+'/',depth+1,ino)
            if not dot or not parent: raise FormatError('Missing XENIX dot entries')
        walk(2)
        if self.legacy:
            # No magic in this variant: require a coherent directory and all regular-file block maps.
            if not self.catalog: raise FormatError('Empty early Unix volume cannot be identified reliably')
            for e in self.catalog:
                if not e.directory: self.read(e)
        self.warning=('Early XENIX layout inferred from validated superblock, directory and file maps; ' if self.legacy else 'Experimental classic XENIX reader; ')+'special files skipped: '+str(self.skipped)
    def long(self,b):
        return int.from_bytes(b[2:4]+b[:2] if self.legacy else b,'little')
    def addr(self,b):
        return int.from_bytes(b[1:]+b[:1] if self.legacy else b,'little')
    def inode(self,n):
        if not 1<=n<=(self.first-2)*(self.block//64): raise FormatError('XENIX inode out of range')
        i=2*self.block+(n-1)*64; d=self.data[i:i+64]; mode=int.from_bytes(d[:2],'little'); size=self.long(d[8:12])
        if not mode or size>32*1024*1024: raise FormatError('Invalid XENIX inode')
        return mode,size,[self.addr(d[j:j+3]) for j in range(12,51,3)]
    def zone(self,n):
        if not self.first<=n<self.total: raise FormatError('XENIX data block out of range')
        return self.data[n*self.block:(n+1)*self.block]
    def inode_data(self,n):
        _,size,ptr=self.inode(n); needed=math.ceil(size/self.block); out=[]; seen=set()
        def visit(p,level):
            if len(out)>=needed: return
            if not p:
                out.extend([bytes(self.block)]*min(needed-len(out),(self.block//4)**level)); return
            if p in seen: raise FormatError('Repeated/cyclic XENIX block')
            seen.add(p); raw=self.zone(p)
            if not level: out.append(raw); return
            for i in range(0,self.block,4):
                if len(out)>=needed: break
                visit(self.long(raw[i:i+4]),level-1)
        for i,p in enumerate(ptr): visit(p,max(0,i-9))
        if len(out)!=needed: raise FormatError('Incomplete XENIX file')
        return b''.join(out)[:size]
    def read(self,e):
        if e.directory: raise FormatError('Cannot read directory')
        return self.inode_data(e.cluster)

class Xenix512(Xenix):
    def __init__(self,path): super().__init__(path,legacy=True)

class TarDisk(Reader):
    """Traditional uncompressed tar stream, including pre-ustar XENIX hard links.

    Parse each header with stdlib checksum validation. Normally require two end
    blocks, but allow complete records filling a 720 KiB floppy exactly, with
    an explicit warning that the archive end is unconfirmed. Never create links/devices.
    """
    def __init__(self,path):
        self.data=image_bytes(path); self.catalog=[]; self.parts={}; nodes={}; links={}; skipped=0; pos=0; headers=0; absolute_paths=0; boundary_end=False
        def norm(name,dir=False):
            nonlocal absolute_paths
            # Old XENIX installers store absolute Unix paths. Treat them as
            # paths relative to the virtual disk root, never the host root.
            if name.startswith('/'):
                absolute_paths+=1; name=name.lstrip('/')
            while name.startswith('./'): name=name[2:]
            if dir: name=name.rstrip('/')
            if not name or name=='.':
                if dir: return ''
                raise FormatError('Empty TAR path')
            return '/'.join(safe_name(part) for part in name.split('/'))
        def add_dir(name):
            if not name: return
            if name in nodes:
                if nodes[name]!= 'dir': raise FormatError('TAR file/directory collision')
                return
            add_dir(name.rpartition('/')[0]); nodes[name]='dir'
            self.catalog.append(Entry(name.rsplit('/',1)[-1],name,True,0,0,0))
        while True:
            # Observed on Horizon disk 1 of 2: the last padded payload ends
            # exactly at the 720 KiB media boundary. Do not imply the logical
            # archive is complete, or accept arbitrary short/truncated files.
            if pos==len(self.data)==720*1024 and headers:
                boundary_end=True; break
            header=self.data[pos:pos+512]
            if header==bytes(512):
                if self.data[pos+512:pos+1024]!=bytes(512) or not headers: raise FormatError('Incomplete or empty TAR stream')
                break
            if len(header)!=512 or headers>=100000: raise FormatError('Truncated or excessive TAR headers')
            try: m=tarfile.TarInfo.frombuf(header,encoding='cp437',errors='strict')
            except (tarfile.HeaderError,UnicodeError,ValueError) as e: raise FormatError('Invalid TAR header or checksum') from e
            headers+=1; pos+=512
            if m.size<0 or m.size>len(self.data): raise FormatError('Invalid TAR size')
            # Limit support to traditional headers; extension records may change names/size.
            if m.type not in (tarfile.REGTYPE,tarfile.AREGTYPE,tarfile.DIRTYPE,tarfile.LNKTYPE,tarfile.SYMTYPE,tarfile.CHRTYPE,tarfile.BLKTYPE,tarfile.FIFOTYPE): raise FormatError('Unsupported TAR record type')
            name=norm(m.name,m.isdir()); parent=name.rpartition('/')[0]
            if len(name.split('/'))>64: raise FormatError('TAR directory depth limit')
            if m.isdir():
                if m.size: raise FormatError('Unexpected TAR directory data')
                add_dir(name); continue
            if name in nodes: raise FormatError('Duplicate TAR path')
            add_dir(parent); nodes[name]='file'
            if m.isreg():
                if pos+((m.size+511)//512)*512>len(self.data): raise FormatError('Truncated TAR payload')
                self.parts[name]=(pos,m.size); pos+=((m.size+511)//512)*512
            elif m.islnk():
                # Historical XENIX tar records contain the target file size but no payload.
                links[name]=(norm(m.linkname),m.size)
            else:
                if m.size: raise FormatError('Unsupported TAR special-record payload')
                skipped+=1; continue
            self.catalog.append(Entry(name.rsplit('/',1)[-1],name,False,0,m.size,m.mode))
        def resolve(name,seen):
            if name in self.parts: return self.parts[name]
            if name in seen or len(seen)>64 or name not in links: raise FormatError('Unresolved or cyclic TAR hard link')
            target,size=links[name]; result=resolve(target,seen|{name})
            if size not in (0,result[1]): raise FormatError('TAR hard link size mismatch')
            self.parts[name]=result; return result
        for name in links: resolve(name,set())
        self.catalog=[Entry(e.name,e.path,False,0,self.parts[e.path][1],e.attr) if not e.directory else e for e in self.catalog]
        if not self.parts: raise FormatError('No regular files in TAR stream')
        self.format_name='Traditional TAR archive (raw floppy)'
        end_note=('Validated TAR records up to full 720 KiB media boundary; no end marker; archive may continue on another disk.' if boundary_end else 'Validated TAR headers and end marker; trailing floppy slack ignored.')
        self.warning=f'{end_note} {len(links)} hard links copied as regular files; {skipped} special entries skipped.'
        if absolute_paths: self.warning+=f' {absolute_paths} absolute member/link paths mapped to virtual disk root.'
    def read(self,e):
        if e.directory: raise FormatError('Cannot read directory')
        start,size=self.parts[e.path]; return self.data[start:start+size]

PROFILES=('Auto','FAT12','UCSD Pascal','XENIX 1K','Early XENIX 512','Traditional TAR',*CPM_PROFILES)

def open_fs(path,profile='Auto'):
    cpm_profile = CPM_PROFILES.get(profile)
    if cpm_profile is not None: return CPM(path,profile,cpm_profile)
    if profile=='UCSD Pascal': return Pascal(path)
    if profile=='XENIX 1K': return Xenix(path)
    if profile=='Early XENIX 512': return Xenix512(path)
    if profile=='Traditional TAR': return TarDisk(path)
    if profile not in ('Auto','FAT12'): raise FormatError('Unknown filesystem profile')
    candidates=[]
    for cls in ((FAT12,) if profile=='FAT12' else (FAT12,Pascal,Xenix,Xenix512,TarDisk)):
        try:
            f=cls(path)
            if cls is FAT12:
                f.format_name=f'FAT12 • {f.heads} heads • {f.spt} sectors/track'; f.warning='FAT copies differ; using first FAT' if f.fat_mismatch else ''
            candidates.append(f)
        except ValueError:
            if profile=='FAT12': raise
    if len(candidates)==1: return candidates[0]
    if len(candidates)>1: raise FormatError('Multiple plausible filesystems; select a profile explicitly')
    size=Path(path).stat().st_size; hints=[k for k,p in CPM_PROFILES.copy().items() if p.size==size]
    raise FormatError('Unsupported or damaged filesystem. Select a known CP/M profile if appropriate'+ ('; size matches '+', '.join(hints) if hints else ''))
