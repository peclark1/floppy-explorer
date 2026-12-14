"""Historical emulator templates; recommendations are hints, never bootability claims."""
from pathlib import Path
import re

MACHINES={
 'IBM PC 5150 (MAME)':('MAME','ibm5150',2,'Early DOS and PC boot disks; verify installed floppy options.'),
 'IBM XT 5160 (MAME)':('MAME','ibm5160',2,'Early DOS/XT software; verify installed floppy options.'),
 'IBM AT 5170 (MAME)':('MAME','ibm5170',2,'AT hardware; choose compatible controller/drive slots in MAME.'),
 'Altos 586 (MAME, experimental)':('MAME','altos586',1,'Preliminary driver: MAME status notes say only diagnostics boots. XENIX boot not verified; ROMs and disk layout must match.'),
 'AltairZ80 MITS 88-DISK (SIMH)':('SIMH','dsk',4,'Only compatible AltairZ80 DSK images, not arbitrary CP/M disks. Boot requires a compatible system image.'),
 'AltairZ80 HDSK (SIMH)':('SIMH','hdsk',4,'SIMH hard-disk controller images; not arbitrary raw floppies. Boot requires compatible guest software.'),
}

def recommend(path,format_name=''):
    f=format_name.casefold(); name=str(path).casefold(); hints=[]
    if 'xenix' in f or 'xenix' in name or 'altos' in name or 'worknet' in name:
        hints.append('Possible Altos or other XENIX machine: verify original target hardware. Altos 586 MAME profile is experimental.')
    if 'tar' in f: hints.append('TAR is data media, not normally a boot disk; use an installed matching operating system.')
    if 'fat12' in f: hints.append('DOSBox for DOS programs; 86Box or a compatible MAME PC for hardware-dependent or bootable images.')
    if 'cp/m' in f: hints.append('CP/M requires matching machine, controller and disk layout. SIMH AltairZ80 is only for compatible images.')
    if not hints: hints.append('Filesystem alone does not identify the original machine. Choose a verified hardware profile.')
    return ' '.join(hints)

def build_profile(name,n,exe='',rompath='',workspace='',boot=False):
    if name not in MACHINES: raise ValueError('Choose a machine profile')
    kind,target,limit,_=MACHINES[name]
    if not 1<=n<=limit: raise ValueError(f'This profile accepts 1–{limit} images')
    p={'kind':kind,'exe':exe,'machine_template':name}
    if kind=='MAME':
        p['args']=[target]+[v for i in range(1,n+1) for v in (f'-flop{i}',f'{{disk{i}}}')]
        if rompath: p['args']+=['-rompath',str(Path(rompath).expanduser().resolve())]
        if workspace: p['workspace']=str(Path(workspace).expanduser().resolve())
    else:
        p['args']=['{script}']; p['script']='set cpu z80\n'+'\n'.join(f'attach {target}{i} {{disk{i+1}}}' for i in range(n))+(f'\nboot {target}0' if boot else '')
    return p
