"""86Box 6.0 VM discovery and narrowly scoped floppy configuration edits."""
import os
from pathlib import Path
import re
import tempfile

DRIVES={'Keep configured drive':None,'Auto':None,'5.25" 180 KB':'525_1dd','5.25" 360 KB':'525_2dd','5.25" 720 KB':'525_2qd','5.25" 1.2 MB':'525_2hd','3.5" 720 KB':'35_2dd','3.5" 1.44 MB':'35_2hd','3.5" 2.88 MB':'35_2ed'}
SECTION='Floppy and CD-ROM drives'
KEY=re.compile(r'^\s*([^=;#]+?)\s*=\s*(.*?)\s*$')
HEADER=re.compile(r'^\s*\[(.*?)\]\s*$')
MEDIA=re.compile(r'fdd_\d\d_(?:fn|writeprot|image_history_\d\d|host_device)$',re.I)

def vm_directory(path):
    p=Path(path).expanduser().resolve(strict=True)
    if p.is_file() and p.name.lower()=='86box.cfg': p=p.parent
    if not p.is_dir(): raise ValueError('Choose the folder containing 86box.cfg')
    return p

def discover_vms(roots=None):
    if roots is None:
        home=Path.home(); data=Path(os.environ.get('XDG_DATA_HOME',home/'.local/share'))
        roots=[data/'86Box/Virtual Machines', home/'86Box VMs',home/'Library/86Box/Virtual Machines']
    result=set()
    for root in roots:
        root=Path(root)
        if not root.is_dir(): continue
        for cfg in root.rglob('86box.cfg'):
            if cfg.is_file(): result.add(cfg.parent.resolve())
    return sorted(result,key=lambda p:(p.name.casefold(),str(p)))

def read_cfg(p):
    # 86Box uses UTF-8, sometimes a BOM. Do not silently replace undecodable text.
    return p.read_bytes().decode('utf-8-sig')

def fields(text):
    result={}; section=''
    for line in text.splitlines():
        h=HEADER.match(line)
        if h: section=h[1].casefold(); continue
        m=KEY.match(line)
        if m: result[(section,m[1].casefold())]=m[2]
    return result

def drive_for(image,current,selection='Auto'):
    if selection not in DRIVES: raise ValueError('Unknown floppy drive selection')
    if selection=='Keep configured drive':
        if current=='none': raise ValueError('Selected drive is disabled; choose a drive type')
        return current
    if selection!='Auto': return DRIVES[selection]
    p=Path(image)
    if p.suffix.lower() not in ('.img','.ima'):
        if current=='none': raise ValueError('Non-raw image: choose a compatible drive type explicitly')
        return current
    size=p.stat().st_size
    if size in (160*1024,180*1024,320*1024,360*1024):
        if current in ('525_2dd','525_2qd','525_2hd','525_2hd_dualrpm'): return current
        return '525_2dd'
    if size==720*1024:
        if current in ('35_2dd','35_2hd','35_2ed','35_2ed_dualrpm','525_2qd','525_2hd','525_2hd_dualrpm'): return current
        raise ValueError('720 KB may be 5.25-inch or 3.5-inch media. Select the appropriate drive type explicitly.')
    if size==1200*1024: return current if current in ('525_2hd','525_2hd_dualrpm') else '525_2hd'
    if size==1440*1024: return current if current in ('35_2hd','35_2ed','35_2hd_3mode','35_2ed_dualrpm') else '35_2hd'
    if size==2880*1024: return current if current in ('35_2ed','35_2ed_dualrpm') else '35_2ed'
    if current=='none': raise ValueError('Unknown image geometry; choose a drive type explicitly')
    return current

def rewrite(text, updates=None):
    """Strip all floppy media paths/history, optionally replace specified keys. Leave other sections alone."""
    updates=dict(updates or {}); section=''; out=[]; inserted=False
    def insert():
        nonlocal inserted
        if not inserted:
            out.extend(f'{k} = {v}' for k,v in updates.items()); inserted=True
    for line in text.splitlines():
        h=HEADER.match(line)
        if h:
            if section==SECTION.casefold(): insert()
            section=h[1].casefold(); out.append(line); continue
        m=KEY.match(line)
        if m and MEDIA.fullmatch(m[1]): continue  # also remove legacy section paths
        if section==SECTION.casefold() and m and m[1].casefold() in updates: continue
        out.append(line)
    if section==SECTION.casefold(): insert()
    if not inserted and updates: out.extend(['',f'[{SECTION}]']); insert()
    return '\n'.join(out)+'\n'

def atomic_write(path, data):
    fd, name=tempfile.mkstemp(prefix='.fae-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(data); f.flush(); os.fsync(f.fileno())
        os.replace(name,path)
    finally:
        if os.path.exists(name): os.unlink(name)

class FloppyConfig:
    """Modify a stopped, dedicated VM. Backup remains if interrupted; never copy hard disks."""
    def __init__(self, vm, copies, selections, check_bpb=False):
        self.cfg=Path(vm)/'86box.cfg'; self.backup=self.cfg.with_name('86box.cfg.fae-backup'); self.active=False
        if not self.cfg.is_file() or self.cfg.is_symlink(): raise ValueError('Select an existing VM with a regular 86box.cfg file')
        if len(copies)>2: raise ValueError('Automatic 86Box mounting supports A: and B: only')
        raw=self.cfg.read_bytes(); text=raw.decode('utf-8-sig'); old=fields(text); changes={}
        for i,p in enumerate(copies,1):
            k=f'fdd_{i:02d}_'; current=old.get((SECTION.casefold(),k+'type'),'525_2dd')
            changes[k+'type']=drive_for(p,current,selections[i-1]); changes[k+'fn']=str(p).replace('\\','/') if os.name=='nt' else str(p)
            if any(c in changes[k+'fn'] for c in '\r\n'): raise ValueError('Invalid image path')
            changes[k+'check_bpb']='1' if check_bpb else '0'; changes[k+'turbo']='0'
        # Exclusive backup doubles as an inter-explorer session lock. No stale auto overwrite.
        try:
            with self.backup.open('xb') as f: f.write(raw)
        except FileExistsError: raise ValueError(f'VM is already in use or an earlier session was interrupted. Close 86Box and inspect {self.backup} before removing the backup.')
        try:
            atomic_write(self.cfg,rewrite(text,changes).encode('utf-8')); self.active=True
        except BaseException:
            self.backup.unlink(); raise
    def finish(self, launched):
        if not self.active: return
        if not launched: atomic_write(self.cfg,self.backup.read_bytes())
        else: atomic_write(self.cfg,rewrite(read_cfg(self.cfg)).encode('utf-8'))
        self.backup.unlink(); self.active=False
