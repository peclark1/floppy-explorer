"""External emulator launch with disposable copies; no shell command expansion."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from box86 import FloppyConfig, active_native_vm, vm_directory

KINDS=('MAME','86Box','SIMH','Custom')
DEFAULTS={'MAME':['ibm5170','-flop1','{disk1}'], '86Box':['-P','{session}'], 'SIMH':['{script}'], 'Custom':['{disk1}']}
NAMES={'MAME':('mame',),'86Box':('86Box','86box'),'SIMH':('altairz80','simh-altairz80'),'Custom':()}

def executable(kind,configured=''):
    if configured:
        p=Path(configured).expanduser()
        if p.is_file(): return str(p.resolve())
        return shutil.which(configured)
    return next((p for n in NAMES[kind] if (p:=shutil.which(n))),None)

def validate_profile(p):
    if p.get('kind') not in KINDS: raise ValueError('Unknown emulator type')
    a=p.get('args')
    if not isinstance(a,list) or not all(isinstance(x,str) and '\x00' not in x for x in a): raise ValueError('Arguments must be a JSON array of strings, one argument per element')
    if p['kind']=='SIMH' and not isinstance(p.get('script'),str): raise ValueError('SIMH needs a startup script')
    if p['kind']!='86Box' and not any('{disk1}' in x for x in a) and not (p['kind']=='SIMH' and '{script}' in a and '{disk1}' in p['script']): raise ValueError('Include {disk1} in arguments or SIMH startup script')
    if p['kind']=='86Box' and a!=DEFAULTS['86Box']: raise ValueError('86Box uses the isolated session directory; leave its arguments at the default')
    return p

def substitute(s, values):
    def repl(m):
        k=m.group(1)
        if k not in values: raise ValueError('Unavailable placeholder: '+k)
        return values[k]
    return re.sub(r'\{([A-Za-z0-9_]+)\}',repl,s)

class ExternalSession:
    def __init__(self,images,profile,archive_root=None):
        validate_profile(profile); self.kind=profile['kind']; self.command=executable(self.kind,profile.get('exe',''))
        if not self.command: raise ValueError('Emulator executable not found; install it or choose its executable.')
        self.temp=tempfile.TemporaryDirectory(prefix='floppy-explorer-'); self.root=Path(self.temp.name); self.copies=[]; self.sources=list(images); self.process=None; self.floppy_config=None
        try:
            if not self.sources or len(self.sources)>4: raise ValueError('Select one to four disk images')
            for i,src in enumerate(self.sources):
                p=Path(src).resolve(strict=True)
                if not p.is_file() or p.suffix.lower() not in ('.img','.ima','.imd','.dsk','.86f','.scp','.td0') or p.stat().st_size==0: raise ValueError('Unsupported or empty disk image: '+str(p))
                dest=self.root/f'disk-{i+1}{p.suffix.lower()}'; shutil.copyfile(p,dest); self.copies.append(dest)
            self.vm_root=self.root
            if self.kind=='86Box' and profile.get('vm_dir'):
                self.vm_root=vm_directory(profile['vm_dir'])
                protected=[Path(p).resolve() for p in self.sources]
                if archive_root is not None: protected.append(Path(archive_root).resolve())
                if not self.vm_root.is_dir() or any(self.vm_root==p or self.vm_root.is_relative_to(p) or p.is_relative_to(self.vm_root) for p in protected): raise ValueError('86Box VM directory must be separate from all source images and the archive root')
            values={'session':str(self.root),'script':str(self.root/'startup.ini'), **{f'disk{i+1}':str(p) for i,p in enumerate(self.copies)}}
            if self.kind=='SIMH':
                # Relative disk names avoid SIMH command quoting differences. The process runs here.
                script_values={**values,**{f'disk{i+1}':p.name for i,p in enumerate(self.copies)}}
                (self.root/'startup.ini').write_text(substitute(profile['script'],script_values)+'\n',encoding='utf-8')
            if self.kind=='86Box':
                # A fresh private VM; no imported VM config or disk references.
                # The user configures machine and mounts the copies manually.
                self.hint='Configure a compatible machine, disable Check BPB for non-DOS media, and insert the working copies in the Media menu.'
                if self.vm_root!=self.root: self.hint+=' This is your persistent VM. Its settings and virtual hard disks may change; eject working floppies before exit.'
            else: self.hint='Choose machine, controller, media format and boot settings appropriate to the disk.'
            self.argv=[self.command]+[substitute(x,values) for x in profile['args']]
            if self.kind=='86Box':
                self.argv=[self.command,'-P',str(self.vm_root)]
                if profile.get('global_config'):
                    self.argv.extend(('-O', str(Path(profile['global_config']).expanduser().resolve())))
                if profile.get('no_exit_confirmation'):
                    self.argv.append('-N')
                if profile.get('auto_mount') and self.vm_root == self.root:
                    raise ValueError('Choose an existing configured 86Box VM')
                if self.vm_root != self.root:
                    mounted = self.copies if profile.get('auto_mount') else []
                    self.floppy_config = FloppyConfig(
                        self.vm_root, mounted, profile.get('drive_types', ['Auto', 'Auto']),
                        profile.get('check_bpb', False), slots=profile.get('drive_slots'),
                        strict=profile.get('strict_drives', False), allow_empty=not profile.get('auto_mount'))
            if self.kind=='MAME' and profile.get('workspace'):
                work=Path(profile['workspace']).expanduser().resolve()
                if archive_root is not None:
                    ar=Path(archive_root).resolve()
                    if work.is_relative_to(ar) or ar.is_relative_to(work): raise ValueError('Machine workspace must be separate from the archive root')
                if any(Path(src).resolve().is_relative_to(work) for src in self.sources): raise ValueError('Machine workspace contains source images')
                for option,name in (('-cfg_directory','cfg'),('-nvram_directory','nvram'),('-state_directory','state')):
                    dest=(work/name).resolve()
                    if not dest.is_relative_to(work): raise ValueError('Workspace subdirectory points outside workspace')
                    dest.mkdir(parents=True,exist_ok=True); self.argv += [option,str(dest)]
            if self.kind=='SIMH' and os.name!='nt':
                terminal=shutil.which('gnome-terminal')
                if terminal: self.argv=[terminal,'--wait','--']+self.argv
                elif (terminal:=shutil.which('xterm')): self.argv=[terminal,'-e']+self.argv
                else: raise ValueError('Install gnome-terminal or xterm for interactive SIMH sessions')
        except BaseException:
            self.temp.cleanup(); raise
    def launch(self):
        kwargs={'creationflags':subprocess.CREATE_NEW_CONSOLE} if self.kind=='SIMH' and os.name=='nt' else {}
        if self.floppy_config and active_native_vm(self.vm_root):
            raise ValueError('The selected VM started elsewhere before Explorer could launch it.')
        self.started = time.monotonic()
        self.process = subprocess.Popen(self.argv,cwd=self.root,**kwargs)

    def cleanup(self):
        if self.process is not None and self.process.poll() is None:
            raise ValueError('Close the emulator before removing the working disks.')
        try:
            if self.floppy_config:
                failed = self.process is not None and self.process.returncode != 0
                early = failed and time.monotonic() - self.started < 3
                self.floppy_config.finish(self.process is not None and not early,
                                          interrupted=failed and not early)
        finally:
            self.temp.cleanup()
