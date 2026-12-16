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


# Known raw geometries: reject a mismatched explicit selection as well as Auto.
# 720 KiB is ambiguous (3.5-inch DD or 5.25-inch QD), so accept either family.
def validate_drive_geometry(image, selected, slot):
    path = Path(image)
    if path.suffix.lower() not in ('.img', '.ima'):
        return
    size = path.stat().st_size
    dd525 = {'525_2dd', '525_2qd', '525_2hd', '525_2hd_dualrpm'}
    hd35 = {'35_2hd', '35_2ed', '35_2hd_3mode', '35_2ed_dualrpm'}
    supported = {
        160: dd525 | {'525_1dd'}, 180: dd525 | {'525_1dd'},
        320: dd525, 360: dd525,
        720: hd35 | {'35_2dd', '525_2qd', '525_2hd', '525_2hd_dualrpm'},
        1200: {'525_2hd', '525_2hd_dualrpm'},
        1440: hd35, 2880: {'35_2ed', '35_2ed_dualrpm'},
    }
    allowed = supported.get(size // 1024) if size % 1024 == 0 else None
    if allowed is not None and selected not in allowed:
        raise ValueError(f'Drive {chr(65+slot)}: selected drive {selected} is incompatible with '
                         f'the {size // 1024} KiB image. Select Auto or a compatible drive type '
                         'and configure the corresponding VM hardware/BIOS settings.')


def rewrite(text, updates=None, mounted=None, *, exact=False):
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
        if m and MEDIA.fullmatch(m[1]):
            key, value = m.groups()
            disk = key.casefold().split('_')[1]
            if mounted is None or (value and (str(value).replace('\\', '/').strip('"') in mounted
                    or (not exact and any(str(value).strip('"').endswith('/' + Path(path).name) for path in mounted))
                    or (disk in mounted and (key.casefold().endswith('_writeprot')
                        or (not exact and 'image_history' in key.casefold()))))):
                continue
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

def active_native_vm(vm):
    """Recognize Linux 86Box processes launched with this explicit VM path."""
    proc = Path('/proc')
    if not proc.is_dir():
        return False
    for entry in proc.iterdir():
        if not entry.name.isdecimal():
            continue
        try:
            exe = (entry / 'exe').readlink().name.casefold()
            if '86box' not in exe:
                continue
            command = (entry / 'cmdline').read_bytes().decode(errors='replace').split('\0')
            cwd = (entry / 'cwd').resolve()
            for value in command[1:]:
                path = Path(value)
                if value and (path.is_absolute() or path.name == '86box.cfg'):
                    target = (cwd / path).resolve()
                    if target in (vm, vm / '86box.cfg'):
                        return True
        except (OSError, ValueError):
            continue
    return False


def recover_stale_floppies(cfg, backup):
    """Release an interrupted Linux mount when its private working folder is gone."""
    if not Path('/proc/self/cmdline').is_file() or cfg.is_symlink() or backup.is_symlink():
        return False
    import fcntl

    temp_root = Path(tempfile.gettempdir()).resolve()
    try:
        with backup.open('rb') as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if not os.path.samestat(os.fstat(handle.fileno()), backup.stat()):
                return False
            original = fields(handle.read().decode('utf-8-sig'))
            if not original:
                return False
            current = read_cfg(cfg)
            mounts = set()
            folders = set()
            for key, value in fields(current).items():
                if key[0] != SECTION.casefold() or not MEDIA.fullmatch(key[1]):
                    continue
                path = Path(value.strip('"'))
                if (not path.is_absolute() or path.parent.parent not in {temp_root, Path('/tmp')}
                        or not re.fullmatch(r'floppy-explorer-[a-z0-9_]+', path.parent.name)
                        or not re.fullmatch(r'disk-[1-4]\.[a-z0-9]+', path.name)
                        or value == original.get(key)):
                    continue
                try:
                    path.parent.lstat()
                except FileNotFoundError:
                    folders.add(path.parent)
                    mounts.add(path.as_posix())
                    if key[1].endswith('_fn'):
                        mounts.add(key[1].split('_')[1])
                else:
                    return False
            if len(folders) != 1 or active_native_vm(cfg.parent) or read_cfg(cfg) != current:
                return False
            atomic_write(cfg, rewrite(current, mounted=mounts, exact=True).encode('utf-8'))
            backup.unlink()
            return True
    except (OSError, UnicodeError):
        return False


class FloppyConfig:
    """Write prepared floppy mounts under an exclusive VM backup lock."""
    def __init__(self, vm, copies, selections, check_bpb=False, *, slots=None, strict=False, allow_empty=False):
        vm = Path(vm).resolve()
        self.cfg=vm/'86box.cfg'
        self.backup=self.cfg.with_name('86box.cfg.fae-backup')
        self.active=False
        if active_native_vm(vm):
            raise ValueError('This VM is already running in 86Box. Close it before launching.')
        self.had_config = self.cfg.is_file()
        if self.cfg.is_symlink() or (not self.had_config and (not allow_empty or self.cfg.exists())):
            raise ValueError('Select an existing VM with a regular 86box.cfg file')
        slots = list(range(len(copies))) if slots is None else slots
        if len(slots) != len(copies) or len(set(slots)) != len(slots) or any(i not in (0, 1) for i in slots):
            raise ValueError('Automatic 86Box mounting supports A: and B: only')
        self.mounted = {str(p).replace('\\', '/') for p in copies}
        # The backup is also the lock. Acquire it before reading the current config.
        try:
            handle = self.backup.open('xb')
        except FileExistsError:
            try:
                if not recover_stale_floppies(self.cfg, self.backup):
                    raise FileExistsError(self.backup)
                handle = self.backup.open('xb')
            except FileExistsError:
                raise ValueError(f'The VM is already in use or Explorer could not verify that the backup is stale. Close 86Box and inspect {self.backup}.') from None
        try:
            with handle:
                raw = self.cfg.read_bytes() if self.had_config else b''
                handle.write(raw)
                handle.flush()
                os.fsync(handle.fileno())
            text = raw.decode('utf-8-sig')
            old = fields(text)
            changes = {}
            for slot, path in zip(slots, copies):
                number = f'{slot+1:02d}'
                k = f'fdd_{number}_'
                current = old.get((SECTION.casefold(),k+'type'),'525_2dd')
                if strict and current == 'none':
                    raise ValueError(f'Drive {chr(65+slot)}: is disabled. Configure a compatible floppy drive in 86Box first.')
                selected = drive_for(path, current, selections[slot])
                if strict:
                    validate_drive_geometry(path, selected, slot)
                if strict and selected != current:
                    raise ValueError(f'Drive {chr(65+slot)}: is not compatible with this image and selection. '
                                     'Configure compatible floppy hardware in 86Box, then retry with Auto.')
                changes[k+'type'] = selected
                changes[k+'fn'] = str(path).replace('\\','/') if os.name=='nt' else str(path)
                if any(c in changes[k+'fn'] for c in '\r\n'):
                    raise ValueError('Invalid image path')
                changes[k+'check_bpb'] = '1' if check_bpb else '0'
                changes[k+'turbo'] = '0'
                self.mounted.add(number)
            if self.had_config or copies:
                atomic_write(self.cfg, rewrite(text, changes).encode('utf-8'))
            self.active=True
        except BaseException:
            self.backup.unlink()
            raise

    def finish(self, launched):
        if not self.active:
            return
        if not launched and self.had_config:
            atomic_write(self.cfg, self.backup.read_bytes())
        elif launched and self.cfg.exists():
            atomic_write(self.cfg, rewrite(read_cfg(self.cfg), mounted=self.mounted).encode('utf-8'))
        self.backup.unlink()
        self.active=False
