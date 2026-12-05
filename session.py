"""Protected DOSBox session setup, independent of GUI."""
from pathlib import Path
import tempfile, shutil, subprocess

def emulator():
    return shutil.which('dosbox-x') or shutil.which('dosbox') or shutil.which('dosbox-staging')

def exclusive_copy(src,dst):
    with Path(src).open('rb') as inp, Path(dst).open('xb') as out:
        shutil.copyfileobj(inp,out)

class Session:
    def __init__(self, images, b=None, workspace=None, boot=False, cycles='auto', machine='svga_s3', command=None):
        self.command=command or emulator()
        if not self.command: raise ValueError('DOSBox not found. Install: sudo apt install dosbox')
        self.temp=tempfile.TemporaryDirectory(prefix='floppy-explorer-',dir='/tmp')
        self.root=Path(self.temp.name)
        self.copies=[]
        self.sources=list(images)+([b] if b else [])
        try:
            if not images: raise ValueError('Select at least one disk')
            if b and boot: raise ValueError('Use the boot disk queue rather than B: in boot mode.')
            if len(images)>1 and not boot and 'dosbox-x' not in Path(self.command).name and 'staging' not in Path(self.command).name: raise ValueError('For multi-image A: swapping, use DOSBox-X or boot mode; classic DOSBox supports A: and B: separately.')
            for i,src in enumerate(self.sources):
                p=Path(src).resolve(strict=True)
                if p.suffix.lower() not in ('.img','.ima') or not p.is_file() or p.stat().st_size==0: raise ValueError('Invalid floppy image: '+str(p))
                target=self.root/f'disk-{i+1}.img'; shutil.copyfile(p,target); self.copies.append(target)
            a=' '.join(f'"{p}"' for p in self.copies[:len(images)])
            lines=['[dosbox]',f'machine={machine}','[cpu]',f'cycles={cycles}','[autoexec]']
            if boot: lines += [f'boot {a} -l a']
            else:
                # A private symlink gives DOSBox a simple ASCII mount path. Only the dedicated workspace is exposed.
                if workspace:
                    self.workspace=Path(workspace).resolve(); self.workspace.mkdir(parents=True,exist_ok=True)
                    link=self.root/'work-c'; link.symlink_to(self.workspace,target_is_directory=True)
                    lines += [f'mount c "{link}"']
                lines += [f'imgmount a {a} -t floppy -fs fat']
                if b: lines += [f'imgmount b "{self.copies[-1]}" -t floppy -fs fat']
                lines += ['a:','dir']
            self.config=self.root/'explore.conf'; self.config.write_text('\n'.join(lines)+'\n',encoding='ascii')
            self.process=None
        except BaseException:
            self.temp.cleanup(); raise
    def launch(self):
        self.process=subprocess.Popen([self.command,'-conf',str(self.config)],cwd=self.root)
    def cleanup(self):
        self.temp.cleanup()
