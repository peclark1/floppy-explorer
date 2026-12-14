"""Read-only FAT12 floppy reader. Never opens an image for writing."""
from dataclasses import dataclass
from pathlib import Path
import os
from platform_support import validate_windows_paths
import struct

class FATError(ValueError): pass

@dataclass(frozen=True)
class Entry:
    name: str
    path: str
    directory: bool
    cluster: int
    size: int
    attr: int

class FAT12:
    def __init__(self, path):
        if isinstance(path, (bytes, bytearray)):
            if len(path)>32*1024*1024: raise FATError('Image too large for floppy preview')
            self.data = bytes(path)
        else:
            path = Path(path)
            if path.stat().st_size > 32 * 1024 * 1024:
                raise FATError('Image too large for floppy preview')
            self.data = path.read_bytes()
        b = self.data
        if len(b) < 512: raise FATError('Image too short')
        u16 = lambda i: struct.unpack_from('<H', b, i)[0]
        self.bps, self.spc, reserved, copies, roots, total, media, fatsz, spt, heads = struct.unpack_from('<HBHBHHBHHH', b, 11)
        if not total: total = struct.unpack_from('<I', b, 32)[0]
        # DOS 1.x disks may have no BPB; only accept known sizes with matching FAT media bytes.
        if not self._valid(reserved, copies, roots, total, media, fatsz):
            layouts = {163840:(1,64,320,0xFE,1,8,1),184320:(1,64,360,0xFC,2,9,1),327680:(2,112,640,0xFF,1,8,2),368640:(2,112,720,0xFD,2,9,2)}
            layout = layouts.get(len(b))
            if not layout: raise FATError('No supported FAT12 boot parameter block')
            self.spc, roots, total, media, fatsz, spt, heads = layout
            self.bps, reserved, copies = 512, 1, 2
            if not self._valid(reserved,copies,roots,total,media,fatsz): raise FATError('No supported FAT12 filesystem found')
        self.total, self.spt, self.heads = total, spt, heads
        self.fat = b[reserved*self.bps:(reserved+fatsz)*self.bps]
        self.fat_mismatch = any(self.fat != b[(reserved+i*fatsz)*self.bps:(reserved+(i+1)*fatsz)*self.bps] for i in range(1,copies))
        self.root_start = (reserved+copies*fatsz)*self.bps
        self.root_len = roots*32
        self.data_start = self.root_start + ((self.root_len+self.bps-1)//self.bps)*self.bps
        self.cluster_size = self.bps*self.spc
        self.clusters = (total*self.bps-self.data_start)//self.cluster_size
        self.label = ''
    def _valid(self,res,copies,roots,total,media,fatsz):
        if not (self.bps in (128,256,512,1024,2048,4096) and self.spc in (1,2,4,8,16,32,64,128) and 1<=res<=64 and 1<=copies<=4 and roots and total and fatsz and 0xF0<=media<=0xFF): return False
        start = res*self.bps
        sectors = total-res-copies*fatsz-(roots*32+self.bps-1)//self.bps
        clusters = sectors//self.spc
        return (total*self.bps<=len(self.data) and 0<clusters<4085 and (clusters+2)*3<=fatsz*self.bps*2 and self.data[start:start+3]==bytes((media,255,255)))
    def chain(self, c):
        seen=set()
        while 2<=c<self.clusters+2 and c not in seen:
            seen.add(c)
            off=self.data_start+(c-2)*self.cluster_size
            yield self.data[off:off+self.cluster_size]
            pos=c+c//2
            v=int.from_bytes(self.fat[pos:pos+2],'little')
            c=(v>>4 if c&1 else v&0xFFF)
            if c>=0xFF8: return
        raise FATError('Invalid, damaged or cyclic FAT cluster chain')
    def entries(self, directory=None):
        raw=b''.join(self.chain(directory.cluster)) if directory else self.data[self.root_start:self.root_start+self.root_len]
        prefix=directory.path+'/' if directory else ''
        for i in range(0,len(raw)-31,32):
            e=raw[i:i+32]; attr=e[11]
            if e[0]==0: break
            if e[0]==0xE5 or attr==0x0F: continue
            namebytes=bytes([0xE5 if e[0]==5 else e[0]])+e[1:11]
            if attr&8:
                if not directory: self.label=namebytes.decode('cp437').strip()
                continue
            stem=namebytes[:8].decode('cp437').rstrip(' '); ext=namebytes[8:].decode('cp437').rstrip(' ')
            if stem in ('.','..'): continue
            name=stem+('.'+ext if ext else '')
            if not name or any(x in name for x in ('/','\\','\x00')) or name in ('.','..'): raise FATError('Unsafe or corrupt directory entry')
            yield Entry(name,prefix+name,bool(attr&16),int.from_bytes(e[26:28],'little'),int.from_bytes(e[28:32],'little'),attr)
    def walk(self):
        visited=set()
        def recurse(directory=None,depth=0):
            if depth>64: raise FATError('Directory nesting too deep')
            for e in self.entries(directory):
                yield e
                if e.directory:
                    if e.cluster in visited: raise FATError('Cross-linked or cyclic directory')
                    visited.add(e.cluster)
                    yield from recurse(e,depth+1)
        yield from recurse()
    def read(self,e):
        if e.directory: raise FATError('Cannot read a directory as a file')
        if not e.size: return b''
        if e.size>len(self.data): raise FATError('Invalid file size')
        result=bytearray()
        for block in self.chain(e.cluster):
            result.extend(block)
            if len(result)>=e.size: return bytes(result[:e.size])
        raise FATError('File cluster chain is shorter than recorded file size')
    def extract(self, entries, destination):
        # Caller creates a fresh private extraction folder; never overwrite files.
        root=Path(destination).resolve()
        entries=list(entries)
        if os.name=='nt': validate_windows_paths(e.path for e in entries)
        for e in entries:
            target=root.joinpath(*e.path.split('/'))
            if not target.resolve().is_relative_to(root): raise FATError('Unsafe extraction path')
            if e.directory: target.mkdir(parents=True,exist_ok=True)
            else:
                data=self.read(e)
                target.parent.mkdir(parents=True,exist_ok=True)
                with target.open('xb') as f: f.write(data)
