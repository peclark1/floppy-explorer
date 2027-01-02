"""Protected DOSBox session setup, independent of GUI."""
from pathlib import Path
import os, tempfile, shutil, subprocess
from platform_support import find_emulator

def emulator(configured=None):
    return find_emulator(configured)

def exclusive_copy(src,dst):
    with Path(src).open('rb') as inp, Path(dst).open('xb') as out:
        shutil.copyfileobj(inp,out)

class Session:
    def __init__(self, images, b=None, workspace=None, boot=False, cycles='auto', machine='svga_s3', command=None):
        self.command=command or emulator()
        if not self.command: raise ValueError('DOSBox not found. Install DOSBox or choose its executable in Emulator settings.')
        self.temp=tempfile.TemporaryDirectory(prefix='floppy-explorer-',dir='/tmp' if os.name!='nt' else None)
        self.root=Path(self.temp.name)
        self.copies=[]
        self.sources=list(images)+([b] if b else [])
        try:
            if not images: raise ValueError('Select at least one disk')
            if b and boot and len(images) != 1:
                raise ValueError('Use one boot image when assigning a separate BIOS drive B:')
            if len(images)>1 and not boot and 'dosbox-x' not in Path(self.command).name.lower() and 'staging' not in Path(self.command).name.lower(): raise ValueError('For multi-image A: swapping, use DOSBox-X or boot mode; classic DOSBox supports A: and B: separately.')
            for i,src in enumerate(self.sources):
                p=Path(src).resolve(strict=True)
                if p.suffix.lower() not in ('.img','.ima') or not p.is_file() or p.stat().st_size==0: raise ValueError('Invalid floppy image: '+str(p))
                target=self.root/f'disk-{i+1}.img'; shutil.copyfile(p,target); self.copies.append(target)
            a=' '.join(f'"{p}"' for p in self.copies[:len(images)])
            lines=['[dosbox]',f'machine={machine}','[cpu]',f'cycles={cycles}','[autoexec]']
            if boot:
                if b and 'dosbox-x' in Path(self.command).name.casefold():
                    lines.extend((f'imgmount a {a} -t floppy',
                                  f'imgmount b "{self.copies[-1]}" -t floppy', 'boot a:'))
                elif b:
                    # Numeric slots expose raw images to the booted guest's BIOS.
                    lines.extend((f'imgmount 0 {a} -t floppy -fs none',
                                  f'imgmount 1 "{self.copies[-1]}" -t floppy -fs none',
                                  'boot -l a'))
                else:
                    lines.append(f'boot {a} -l a')
            else:
                # A private symlink gives DOSBox a simple ASCII mount path. Only the dedicated workspace is exposed.
                if workspace:
                    self.workspace=Path(workspace).resolve(); self.workspace.mkdir(parents=True,exist_ok=True)
                    if os.name=='nt':
                        link=self.workspace  # Windows symlinks may require elevation; no link needed.
                    else:
                        link=self.root/'work-c'; link.symlink_to(self.workspace,target_is_directory=True)
                    lines += [f'mount c "{link}"']
                lines += [f'imgmount a {a} -t floppy -fs fat']
                if b: lines += [f'imgmount b "{self.copies[-1]}" -t floppy -fs fat']
                lines += ['a:','dir']
            self.config=self.root/'explore.conf'
            try: self.config.write_text('\n'.join(lines)+'\n',encoding='mbcs' if os.name=='nt' else 'ascii',errors='strict')
            except UnicodeEncodeError as exc: raise ValueError('DOSBox cannot encode this session path. Choose an ASCII-only temporary/workspace path or a compatible system code page.') from exc
            self.process=None
        except BaseException:
            self.temp.cleanup(); raise
    def launch(self):
        self.process=subprocess.Popen([self.command,'-conf',str(self.config)],cwd=self.root)
    def cleanup(self):
        self.temp.cleanup()
