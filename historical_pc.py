"""Managed, preservation-first 86Box 6.x historical PC configurations.

Hardware identifiers checked against upstream 86Box v6.0 machine/CPU tables.
No firmware, OS binaries or emulator executable are distributed here.
"""
from dataclasses import dataclass, asdict, replace
from pathlib import Path
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from uuid import uuid4

from box86 import DRIVES, FloppyConfig, active_native_vm, atomic_write, validate_drive_geometry
from emulator_profiles import executable

DRIVE_LABELS = {value: key for key, value in DRIVES.items() if value}
DRIVE_LABELS['none'] = 'Disabled'
MODES = ('Clean session', 'Persistent machine', 'Boot archived disk')


@dataclass(frozen=True)
class Hardware:
    id: str
    name: str
    era: str
    machine: str
    cpu: str
    family: str
    hz: int
    multiplier: float
    ram: int                     # KiB as used by 86Box
    video: str
    drives: tuple
    controller: str
    bus: str
    chs: tuple                    # cylinders, heads, sectors
    os_choices: tuple
    ram_options: tuple
    speeds: tuple
    allowed_drives: tuple
    sound: str = 'none'
    notes: str = ''

    @property
    def capacity(self):
        return math.prod(self.chs) * 512

    @property
    def clock(self):
        return f'{self.hz / 1_000_000:.2f}'.rstrip('0').rstrip('.') + ' MHz'


DD = ('525_2dd', 'none')
AT = ('525_2dd', '525_2hd', '35_2dd', '35_2hd', 'none')
PS = ('35_2dd', '35_2hd', 'none')
DOS = ('PC DOS 3.30', 'MS-DOS 3.30', 'MS-DOS 5.0')
PROFILES = {
    'pc': Hardware('pc','IBM PC 5150 (1982)','1981–1983','ibmpc82','8088','8088',4772728,1,256,'cga',
                   ('525_2dd','525_2dd'),'none','none',(0,0,0),('PC DOS 1.10','PC DOS 2.10','CP/M-86'),
                   (64,128,192,256),(4772728,),DD),
    'xt': Hardware('xt','IBM PC XT 5160 (1986)','1983–1986','ibmxt86','8088','8088',4772728,1,640,'cga',
                   ('525_2dd','525_2dd'),'st506_xt','mfm',(306,4,17),('PC DOS 2.10',*DOS,'CP/M-86'),
                   (256,320,384,448,512,576,640),(4772728,),DD),
    'at': Hardware('at','IBM PC AT 5170','1984–1987','ibmat','80286','286',8000000,1,512,'ega',
                   ('525_2hd','525_2dd'),'st506_at','mfm',(615,4,17),DOS+('SCO XENIX 286',),
                   (256,512),(6000000,8000000),('525_2dd','525_2hd','none'),
                   notes='The 86Box IBM AT motherboard supports up to 512 KiB. Configure drive type/CMOS in BIOS if needed.'),
    'ps2-30': Hardware('ps2-30','IBM PS/2 Model 30-286','1988–1990','ibmps2_m30_286','80286','286',10000000,1,1024,'internal',
                   ('35_2hd','35_2dd'),'internal','xta',(615,4,17),DOS,
                   (512,1024,1536,2048,3072,4096),(10000000,),PS,
                   notes='86Box 6.0 provides the 286 variant rather than the original 8086 Model 30. XTA disk/BIOS setup may be required.'),
    'ps2-70': Hardware('ps2-70','IBM PS/2 Model 70 (type 3)','1988–1991','ibmps2_m70_type3','80386DX','i386dx',25000000,1,4096,'internal',
                   ('35_2hd','35_2hd'),'esdi_mca','esdi',(1024,8,63),('PC DOS 4.01','PC DOS 5.0','OS/2 1.x'),
                   (2048,4096,8192,16384),(25000000,),PS,
                   notes='MCA systems may need their matching IBM reference disk and adapter configuration.'),
    '386': Hardware('386','386 compatible (ASUS 386/33)','1989–1992','asus3863364k','80386DX','i386dx',33333333,1,8192,'vga',
                   ('35_2hd','525_2hd'),'ide_isa','ide',(615,16,63),('MS-DOS 5.0','Windows 3.0','Windows 3.1','SCO XENIX 386','OS/2 2.x'),
                   (1024,2048,4096,8192,16384),(16000000,20000000,25000000,33333333),AT),
    '486': Hardware('486','486 compatible (ASUS VL/I-486SV2GX4)','1992–1995','vli486sv2g','486DX2','i486dx2',66666666,2,16384,'et4000ax',
                   ('35_2hd','525_2hd'),'ide_vlb','ide',(1024,16,63),('MS-DOS 6.22','Windows for Workgroups 3.11','OS/2 Warp 3'),
                   (4096,8192,16384,32768,65536),(40000000,50000000,66666666),AT,'sb16'),
    'pentium': Hardware('pentium','Pentium compatible (Intel Plato)','1995–1997','plato','Pentium','pentium_p54c',90000000,1.5,32768,'s3_trio64_pci',
                   ('35_2hd','525_2hd'),'internal','ide',(1024,16,63),('Windows 95','MS-DOS 6.22','OS/2 Warp 4'),
                   (8192,16384,32768,65536),(75000000,90000000),AT,'sb16'),
    'pcjr': Hardware('pcjr','IBM PCjr','1984–1985','ibmpcjr','8088','8088',4772728,1,128,'internal',
                   ('525_2dd','none'),'none','none',(0,0,0),('PC DOS 2.10',),(64,128,256,640),(4772728,),DD,
                   notes='One floppy drive; no hard drive.'),
    'tandy': Hardware('tandy','Tandy 1000 SX','1986–1988','tandy1000sx','8088','8088',7159092,1,640,'internal',
                   ('525_2dd','525_2dd'),'st506_xt','mfm',(306,4,17),('MS-DOS 3.20','MS-DOS 3.30'),
                   (384,512,640),(4772728,7159092),DD),
}


def all_profiles(overrides):
    result = dict(PROFILES)
    for identifier, value in overrides.items():
        if identifier in PROFILES or not re.fullmatch(r'[a-f0-9]{32}', identifier):
            continue
        try:
            result[identifier] = custom_profile(identifier, value)
        except (KeyError, TypeError, ValueError):
            continue
    return result


def custom_profile(identifier, value):
    base = PROFILES[value['base']]
    name = value['name'].strip()
    ram, hz = int(value['ram']), int(value['hz'])
    drives = tuple(value['drives'])
    if not name or len(name) > 120 or any(c in name for c in '\r\n') or ram not in base.ram_options or hz not in base.speeds:
        raise ValueError('Choose a supported name, CPU speed and RAM configuration.')
    if len(drives) != 2 or drives[0] == 'none' or any(d not in base.allowed_drives for d in drives):
        raise ValueError('Choose compatible floppy drives; A: cannot be disabled.')
    if base.id == 'pcjr' and drives[1] != 'none':
        raise ValueError('PCjr supports only one floppy drive.')
    video = value.get('video', base.video)
    if video not in video_options(base):
        raise ValueError('Choose a supported video adapter.')
    return replace(base, id=identifier, name=name, ram=ram, hz=hz, drives=drives, video=video)


def video_options(base):
    if base.video == 'internal':
        return ('internal',)
    if base.id in ('pc', 'xt'):
        return ('cga','mda')
    if base.id == 'at':
        return ('ega','cga','mda','vga')
    return tuple(dict.fromkeys((base.video,'vga','ega','cga')))


def safe_root(root, protected):
    root = Path(root).expanduser().resolve()
    for path in protected:
        if path is None:
            continue
        path = Path(path).expanduser().resolve()
        if root.is_relative_to(path) or path.is_relative_to(root):
            raise ValueError('Historical PC storage must be separate from the archive, boot library and source images.')
    root.mkdir(parents=True, exist_ok=True)
    return root


def raw_master(path, hw):
    path = Path(path).expanduser()
    if not hw.capacity:
        raise ValueError('This hardware profile has no hard disk.')
    if path.is_symlink() or path.suffix.casefold() not in ('.img','.raw','.hdd') or not path.is_file():
        raise ValueError('Choose a full, regular raw HDD image (IMG/RAW/HDD). VHD/overlay images are not supported.')
    if path.stat().st_size != hw.capacity:
        raise ValueError(f'This profile expects {hw.capacity:,} bytes with CHS {hw.chs}. Choose a matching image.')
    return path.resolve()


def config_text(hw, disk=None):
    """Generate only known 86Box settings. Nothing points to archive/master media."""
    if disk and not hw.capacity:
        raise ValueError('The selected hardware lacks a hard disk controller.')
    config = [
        '[Machine]', f'machine = {hw.machine}', f'cpu_family = {hw.family}',
        f'cpu_speed = {hw.hz}', f'cpu_multi = {hw.multiplier}', f'mem_size = {hw.ram}',
        f'cpu_use_dynarec = {int(hw.family.startswith(("i486", "pentium")))}', 'time_sync = disabled',
        '', '[Video]', f'gfxcard = {hw.video}', '', '[Sound]', f'sndcard = {hw.sound}',
        '', '[Storage controllers]', f'hdc_1 = {hw.controller if disk else "none"}',
        '', '[Floppy and CD-ROM drives]',
        f'fdd_01_type = {hw.drives[0]}', f'fdd_02_type = {hw.drives[1]}',
        'fdd_03_type = none', 'fdd_04_type = none', 'fdd_01_check_bpb = 0', 'fdd_02_check_bpb = 0',
    ]
    if disk:
        disk = Path(disk).resolve()
        if any(c in str(disk) for c in '\r\n'):
            raise ValueError('Invalid hard disk filename.')
        c,h,s = hw.chs
        config += ['', '[Hard disks]', f'hdd_01_parameters = {s}, {h}, {c}, 0, {hw.bus}',
                   'hdd_01_ide_channel = 0:0', 'hdd_01_mfm_channel = 0',
                   'hdd_01_xta_channel = 0', 'hdd_01_esdi_channel = 0',
                   f'hdd_01_fn = {disk.as_posix()}']
    return '\n'.join(config)+'\n'


def copy_or_blank(hw, output, master=None):
    if not hw.capacity:
        if master: raise ValueError('This machine does not have a hard disk.')
        return None
    output = Path(output)
    if master:
        master = raw_master(master, hw)
        with master.open('rb') as src, output.open('xb') as dst:
            shutil.copyfileobj(src, dst)
    else:
        with output.open('xb') as dst:
            dst.truncate(hw.capacity)
    return output


def hardware_record(hw):
    return json.loads(json.dumps(asdict(hw)))


def compatible_disk(path, drive, slot):
    if drive == 'none':
        raise ValueError('The selected profile does not have this drive.')
    validate_drive_geometry(path, drive, slot)


def mounts_for(hw, archive, boot=None, mode='Boot archived disk'):
    """Return copied-source order and physical mount slots. Extra disks stay in the private queue."""
    images = list(dict.fromkeys(Path(p) for p in archive))
    if boot:
        boot = Path(boot)
        images = [boot] + [p for p in images if p != boot]
    mounted = []
    if boot or mode == 'Boot archived disk':
        if not images: raise ValueError('Select a boot disk.')
        compatible_disk(images[0], hw.drives[0], 0)
        mounted.append((0,0))
        if len(images)>1 and hw.drives[1]!='none':
            try:
                compatible_disk(images[1], hw.drives[1], 1)
                mounted.append((1,1))
            except ValueError:
                pass  # extra media available to swap manually
    elif images:
        # Boot HDD with archive data in B when possible, preventing accidental floppy boot.
        try:
            compatible_disk(images[0], hw.drives[1], 1)
            mounted.append((0,1))
        except ValueError:
            pass  # boot the HDD; mount from the private queue after boot
    return images, mounted


def find_machines(root):
    result = {}
    root = Path(root)
    if not root.is_dir():
        return result
    for folder in root.iterdir():
        if folder.is_symlink() or not folder.is_dir() or not re.fullmatch(r'[a-f0-9]{32}', folder.name):
            continue
        marker = folder/'machine.json'
        try:
            if marker.is_symlink() or marker.stat().st_size > 100_000:
                continue
            data = json.loads(marker.read_text())
            if data['id'] == folder.name and isinstance(data['name'],str):
                result[folder.name] = data
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return result


def new_machine(root, hw, os_name, name, master=None, seed=None):
    if not name.strip() or any(c in name for c in '\r\n'):
        raise ValueError('Enter a machine name.')
    identifier = uuid4().hex
    folder = root/identifier
    folder.mkdir()
    try:
        disk=copy_or_blank(hw,folder/'system.img',master)
        if seed: copy_nvr(Path(seed),folder)
        (folder/'86box.cfg').write_text(config_text(hw,disk),encoding='utf-8')
        data=dict(id=identifier,name=name.strip(),os=os_name,hardware=hardware_record(hw))
        (folder/'machine.json').write_text(json.dumps(data,indent=2),encoding='utf-8')
        return identifier
    except BaseException:
        shutil.rmtree(folder)
        raise


class HistoricalSession:
    """Own a private floppy queue and temporary VM or an explicitly selected managed machine."""
    def __init__(self, hw, sources, mounted, root, *, persistent=None, master=None, seed=None,
                 exe='', global_config='', no_exit=False):
        self.command=executable('86Box',exe)
        if not self.command:
            raise ValueError('86Box executable not found. Configure it in Historical PC Profiles.')
        self.temp=tempfile.TemporaryDirectory(prefix='floppy-explorer-')
        self.root=Path(self.temp.name)
        self.sources=list(sources)
        self.copies=[]
        self.process=None
        self.floppy_config=None
        self.lock=None
        self.generated=False
        try:
            self.vm_root=self.root/'vm' if persistent is None else Path(root)/persistent
            if persistent is not None:
                if not re.fullmatch(r'[a-f0-9]{32}', persistent) or self.vm_root.is_symlink():
                    raise ValueError('Invalid managed machine identity.')
                record=find_machines(root).get(persistent)
                if not record or record['hardware'] != hardware_record(hw):
                    raise ValueError('This persistent machine has a different hardware configuration. Select its original profile.')
                if active_native_vm(self.vm_root) or (self.vm_root/'86box.cfg.fae-backup').exists():
                    raise ValueError('The persistent machine is running or has an interrupted mount.')
                for child in ('86box.cfg','system.img','nvr'):
                    if (self.vm_root/child).is_symlink():
                        raise ValueError('Managed VM files must not be symbolic links.')
                lock=self.vm_root/'.historical-pc.lock'
                with lock.open('x') as handle:
                    handle.write(str(os.getpid()))
                self.lock=lock
                disk=self.vm_root/'system.img' if hw.capacity else None
                if disk:
                    raw_master(disk,hw)
                    if disk.stat().st_nlink != 1:
                        raise ValueError('Managed HDD must not be a hard link.')
            else:
                self.vm_root.mkdir()
                disk=copy_or_blank(hw,self.vm_root/'system.img',master)
                if seed:
                    copy_nvr(Path(seed),self.vm_root)
            # Copy all selected floppies (not just A/B), leaving extra disks available for swaps.
            queue=self.root/'Floppy queue'
            self.queue_dir=queue
            queue.mkdir()
            for i,p in enumerate(self.sources,1):
                p=Path(p)
                if p.resolve().is_relative_to(Path(root).resolve()):
                    raise ValueError('Persistent machine files cannot be mounted as archive floppies.')
                if not p.is_file() or p.suffix.lower() not in ('.img','.ima','.imd','.scp','.dsk','.td0','.86f') or not p.stat().st_size:
                    raise ValueError('Unsupported or empty floppy: '+str(p))
                dest=queue/f'{i:03d}-{p.name}'
                shutil.copyfile(p,dest)
                self.copies.append(dest)
            # A regenerated config uses only the managed disk and private floppy paths.
            atomic_write(self.vm_root/'86box.cfg',config_text(hw,disk).encode())
            self.floppy_config=FloppyConfig(self.vm_root,[self.copies[i] for i,_ in mounted],
                ['Keep configured drive']*2,False,slots=[s for _,s in mounted],strict=True)
            self.argv=[self.command,'-P',str(self.vm_root)]
            if global_config: self.argv+=['-O',str(Path(global_config).expanduser().resolve())]
            if no_exit: self.argv.append('-N')
        except BaseException:
            self.cleanup()
            raise

    def launch(self):
        if active_native_vm(self.vm_root):
            raise ValueError('This machine is already running.')
        self.process=subprocess.Popen(self.argv,cwd=self.vm_root)

    def cleanup(self):
        if self.process is not None and self.process.poll() is None:
            raise ValueError('Close 86Box before removing temporary images.')
        try:
            if self.floppy_config:
                self.floppy_config.finish(self.process is not None)
        finally:
            if self.lock: self.lock.unlink(missing_ok=True)
            self.temp.cleanup()


def copy_nvr(source, destination):
    """Copy optional BIOS settings only. Never clone arbitrary external media references."""
    nvr=source/'nvr'
    if not nvr.exists(): return
    if nvr.is_symlink() or not nvr.is_dir():
        raise ValueError('NVR directory must be regular.')
    target=destination/'nvr'
    target.mkdir()
    for p in nvr.iterdir():
        if p.is_symlink() or not p.is_file() or p.stat().st_size > 16*1024*1024:
            raise ValueError('Unexpected NVR file: '+p.name)
        shutil.copyfile(p,target/p.name)


def snapshot_machine(root, hw, identifier, template_root):
    """Make a private frozen raw HDD + optional BIOS settings from a stopped managed VM."""
    record=find_machines(root).get(identifier)
    if not record or record['hardware']!=hardware_record(hw) or not hw.capacity:
        raise ValueError('Choose a matching managed machine with a hard disk.')
    source=root/identifier
    if active_native_vm(source) or (source/'.historical-pc.lock').exists() or (source/'86box.cfg.fae-backup').exists():
        raise ValueError('Close the machine before taking a template snapshot.')
    # Coordinate with managed sessions; never steal a lock.
    lock=source/'.historical-pc.lock'
    with lock.open('x') as handle: handle.write(str(os.getpid()))
    target=None
    try:
        template_root.mkdir(parents=True,exist_ok=True)
        target=template_root/uuid4().hex
        target.mkdir()
        copy_or_blank(hw,target/'system.img',source/'system.img')
        copy_nvr(source,target)
        return target
    except BaseException:
        if target: shutil.rmtree(target,ignore_errors=True)
        raise
    finally:
        lock.unlink(missing_ok=True)
