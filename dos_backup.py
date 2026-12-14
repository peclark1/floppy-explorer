"""DOS 2.x–3.2x BACKUPID volumes, explicitly selected as one set.
Source: https://www.ibiblio.org/pub/micro/pc-stuff/freedos/files/dos/restore/brtecdoc.htm
No restore into original drive paths; no unsupported version guesses.
"""
from dataclasses import dataclass
from collections import defaultdict
from pathlib import Path
from datetime import date
import hashlib, os
from fat12 import FAT12
from historical import safe_name
from platform_support import validate_windows_paths

@dataclass(frozen=True)
class Part:
    path:str; volume:int; sequence:int; last:bool; data:bytes; source:str

class BackupSet:
    def __init__(self,images):
        self.volumes=[]; self.parts=defaultdict(list); self.complete={}; self.notes=[]; self.sources=[]; self.files=[]
        dates=set(); numbers=set()
        for image in images:
            image=Path(image); f=FAT12(image)
            if f.fat_mismatch: raise ValueError(f'{image}: FAT copies differ')
            self.sources.append(dict(path=str(image),sha256=hashlib.sha256(f.data).hexdigest()))
            entries=[e for e in f.walk() if not e.directory]; marker=[e for e in entries if e.path.upper()=='BACKUPID.@@@']
            if len(marker)!=1: raise ValueError(f'{image}: no unique BACKUPID.@@@ at root')
            b=f.read(marker[0]); seq=int.from_bytes(b[1:3],'little')
            if len(b)!=128 or b[0] not in (0,255) or not seq: raise ValueError('Invalid backup control record')
            dt=date(int.from_bytes(b[3:5],'little'),b[6],b[5]).isoformat(); dates.add((dt,b[7:11]));
            if seq in numbers: raise ValueError('Duplicate internal volume number. Select only disks from one backup set.')
            numbers.add(seq); self.volumes.append((seq,b[0]==255,dt,str(image)))
            for e in entries:
                if e in marker: continue
                try:
                    raw=f.read(e)
                    if len(raw)<128 or raw[0] not in (0,255): raise ValueError('Unknown file header')
                    part=int.from_bytes(raw[1:3],'little'); header=raw[5:83].split(b'\0',1)[0]
                    if not part or not header or raw[83] not in (len(header),len(header)+1): raise ValueError('Invalid sequence or pathname length')
                    path=header.decode('cp437').replace('\\','/')
                    if not path.startswith('/'): raise ValueError('Missing root path')
                    path='/'.join(safe_name(x) for x in path.lstrip('/').split('/'))
                    if ':' in path: raise ValueError('Drive designator not allowed')
                    if path.rsplit('/',1)[-1].casefold()!=e.name.casefold(): raise ValueError('Original filename differs from FAT entry')
                    self.parts[path.casefold()].append(Part(path,seq,part,raw[0]==255,raw[128:],str(image)))
                except ValueError as exc: self.notes.append(f'{image.name}/{e.path}: {exc}')
        if not numbers: raise ValueError('No volumes selected')
        if len(dates)!=1: raise ValueError('Backup dates/time fields differ; select a single set')
        self.volumes.sort(); finals=[n for n,last,*_ in self.volumes if last]
        if len(finals)>1 or finals and finals[0]!=max(numbers): raise ValueError('Conflicting final volume flags')
        self.missing=sorted(set(range(1,max(numbers)+1))-numbers)
        if self.missing or not finals: self.notes.append('Backup set is incomplete or final volume not supplied; only independently complete files are restored.')
        for parts in self.parts.values():
            parts.sort(key=lambda x:x.sequence); path=parts[0].path; seqs=[p.sequence for p in parts]; vols=[p.volume for p in parts]
            ok=(seqs==list(range(1,len(parts)+1)) and all(not p.last for p in parts[:-1]) and parts[-1].last and (len(parts)==1 or vols==list(range(vols[0],vols[0]+len(parts)))))
            if ok: self.complete[path]=b''.join(p.data for p in parts)
            self.files.append((path,sum(len(p.data) for p in parts),'Complete' if ok else 'Incomplete / conflicting parts'))
    def report(self):
        return {'sources':self.sources,'volumes':self.volumes,'missing_volumes':self.missing,'notes':self.notes,'files':[dict(path=p,available_bytes=n,status=s,parts=[dict(volume=x.volume,sequence=x.sequence,last=x.last,source=x.source,sha256=hashlib.sha256(x.data).hexdigest()) for x in self.parts[p.casefold()]]) for p,n,s in self.files]}
    def export(self,dest):
        dest=Path(dest)
        if os.name=='nt': validate_windows_paths(self.complete)
        dest.mkdir(exist_ok=False); root=dest.resolve()
        for path,data in self.complete.items():
            p=root.joinpath(*path.split('/'))
            if not p.resolve().is_relative_to(root): raise ValueError('Unsafe path')
            p.parent.mkdir(parents=True,exist_ok=True)
            with p.open('xb') as f: f.write(data)
        return len(self.complete)
