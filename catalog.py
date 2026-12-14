"""Read-only archive inventory, checksum verification and portable user metadata."""
import csv, hashlib, html, io, json, re, os
from pathlib import Path, PurePosixPath
from collections import Counter

MEDIA={'.scp','.imd','.img','.ima','.dsk','.td0','.86f'}
FIELDS=('folder','label','created','capture_status','geometry','media','bytes','manifest_notice')

def relative(root,path):
    return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()

def inside(root,name):
    if not isinstance(name,str) or not name or '\\' in name or ':' in name or any(c in name for c in '\r\n\x00'): raise ValueError('Invalid relative path')
    p=PurePosixPath(name)
    if p.is_absolute() or '..' in p.parts: raise ValueError('Path outside archive')
    root=Path(root).resolve(); dest=(root/Path(*p.parts)).resolve()
    if not dest.is_relative_to(root): raise ValueError('Path outside archive')
    return dest

def write_new(root,path,data):
    p=Path(path).expanduser().resolve()
    if p.is_relative_to(Path(root).resolve()): raise ValueError('Choose an output destination outside the archive root')
    with p.open('xb') as f: f.write(data)
    return p

def scan(root,cancel=lambda:False):
    root=Path(root).resolve(); rows=[]; notices=[]
    def err(e): notices.append(str(e))
    for folder,dirs,files in os.walk(root,followlinks=False,onerror=err):
        if cancel(): break
        p=Path(folder); names=[n for n in files if Path(n).suffix.lower() in MEDIA and not (p/n).is_symlink()]
        if not names and 'archive.json' not in files and 'SHA256SUMS' not in files: continue
        count=Counter(Path(n).suffix.lower() for n in names); total=0; warnings=[]
        for n in names:
            try: total+=(p/n).stat().st_size
            except OSError as e: warnings.append(str(e))
        meta={}; m=p/'archive.json'
        if m.is_file():
            try:
                if m.is_symlink() or m.stat().st_size>2_000_000: raise ValueError('Unsafe or oversized manifest')
                meta=json.loads(m.read_text(encoding='utf-8-sig'))
                if not isinstance(meta,dict): raise ValueError('Manifest must be an object')
            except (OSError,ValueError) as e: warnings.append(str(e)); meta={}
        else: warnings.append('No archive.json')
        geo=meta.get('detected_geometry',{}); geo=geo if isinstance(geo,dict) else {}
        g=' × '.join(str(meta.get(k,geo.get(k,'?'))) for k in ('cylinders','heads','sectors_per_track','sector_size')) if geo or 'cylinders' in meta else ''
        rows.append(dict(folder=relative(root,p),label=str(meta.get('label',p.name)),created=str(meta.get('created','')),capture_status=str(meta.get('status','Not recorded')),geometry=g,media='; '.join(f'{k[1:].upper()} {v}' for k,v in sorted(count.items())),bytes=total,manifest_notice='; '.join(warnings)))
    return sorted(rows,key=lambda r:r['folder'].casefold()),notices

HASH=re.compile(r'^([0-9a-fA-F]{64}) [ *](.+)$')
def verify(root,cancel=lambda:False,progress=lambda n:None):
    root=Path(root).resolve(); results=[]; manifests=sorted(root.rglob('SHA256SUMS')); checked=0
    for m in manifests:
        if cancel(): break
        try:
            if m.is_symlink() or not m.resolve().is_relative_to(root) or m.stat().st_size>8_000_000: raise ValueError('Unsafe or oversized checksum manifest')
            lines=m.read_text(encoding='utf-8-sig').splitlines(); seen=set()
        except (OSError,ValueError) as e:
            results.append((str(m),'ERROR',str(e))); continue
        if not lines: results.append((relative(root,m),'ERROR','Empty checksum manifest'))
        for line in lines:
            if cancel(): break
            match=HASH.fullmatch(line)
            if not match:
                results.append((relative(root,m),'ERROR','Malformed checksum entry: '+line[:150])); continue
            expected,name=match.groups()
            try:
                target=inside(m.parent,name)
                if not target.is_relative_to(root): raise ValueError('Path outside archive')
                key=relative(root,target)
                if key in seen: raise ValueError('Duplicate checksum entry')
                seen.add(key)
                if not target.is_file(): results.append((key,'MISSING',expected)); continue
                h=hashlib.sha256()
                with target.open('rb') as f:
                    while chunk:=f.read(1024*1024):
                        if cancel(): return results
                        h.update(chunk)
                actual=h.hexdigest(); results.append((key,'MATCH' if actual==expected.lower() else 'MISMATCH',f'expected {expected.lower()} / actual {actual}'))
            except (OSError,ValueError) as e: results.append((relative(root,m)+': '+name,'ERROR',str(e)))
            checked+=1; progress(checked)
    return results

def portable(root,state):
    output={'schema':'floppy-explorer-catalog-v1','images':{},'packages':{}}
    def rel(s):
        try: return relative(root,s)
        except (OSError,ValueError): return None
    for k in ('notes','filesystem_profiles','checksums','hashes','catalog_documents'):
        for path,val in state.get(k,{}).items():
            r=rel(path)
            if r is not None: output['images'].setdefault(r,{})[k]=val
    for p in state.get('favorites',[]):
        r=rel(p)
        if r is not None: output['images'].setdefault(r,{})['favorite']=True
    for name,pkg in state.get('catalog_packages',{}).items():
        if pkg.get('root')==str(Path(root).resolve()): output['packages'][name]={'expected':pkg['expected'],'volumes':pkg['volumes']}
    return output

def validate_portable(root,obj):
    if not isinstance(obj,dict) or obj.get('schema')!='floppy-explorer-catalog-v1' or not isinstance(obj.get('images'),dict) or not isinstance(obj.get('packages'),dict): raise ValueError('Unsupported metadata document')
    images={}; packages={}
    for name,item in obj['images'].items():
        p=str(inside(root,name));
        if not isinstance(item,dict): raise ValueError('Invalid image record')
        rec={}
        for k,v in item.items():
            if k in ('notes','filesystem_profiles','checksums','hashes') and isinstance(v,str): rec[k]=v
            elif k=='favorite' and isinstance(v,bool): rec[k]=v
            elif k=='catalog_documents' and isinstance(v,list) and all(isinstance(x,str) for x in v):
                for x in v: inside(root,x)
                rec[k]=v
            else: raise ValueError('Invalid metadata field: '+k)
        images[p]=rec
    for name,pkg in obj['packages'].items():
        if not isinstance(name,str) or not name.strip() or not isinstance(pkg,dict): raise ValueError('Invalid package')
        expected=pkg.get('expected'); volumes=pkg.get('volumes')
        if type(expected) is not int or not 1<=expected<=10000 or not isinstance(volumes,dict): raise ValueError('Invalid package volume count')
        for n,p in volumes.items():
            if not n.isdecimal() or str(int(n))!=n or not 1<=int(n)<=expected: raise ValueError('Invalid volume number')
            inside(root,p)
        packages[name]={'root':str(Path(root).resolve()),'expected':expected,'volumes':dict(volumes)}
    return images,packages

def import_metadata(root,state,obj):
    """Merge only absent values; keep local values and report conflicts."""
    images,packages=validate_portable(root,obj); conflicts=[]; count=0
    for p,item in images.items():
        for k,v in item.items():
            if k=='favorite':
                fav=state.setdefault('favorites',[])
                if v and p not in fav: fav.append(p); count+=1
            else:
                d=state.setdefault(k,{})
                if p not in d: d[p]=v; count+=1
                elif d[p]!=v: conflicts.append(f'{p}: {k}')
    local=state.setdefault('catalog_packages',{})
    for name,pkg in packages.items():
        if name not in local: local[name]=pkg; count+=1
        elif local[name]!=pkg: conflicts.append('Package: '+name)
    return count,conflicts

def missing_volumes(root,pkg):
    return [n for n in range(1,pkg['expected']+1) if str(n) not in pkg['volumes'] or not inside(root,pkg['volumes'][str(n)]).is_file()]

def report_bytes(rows,kind):
    if kind=='CSV':
        f=io.StringIO(); w=csv.DictWriter(f,fieldnames=FIELDS); w.writeheader()
        # Prevent spreadsheet formula interpretation of untrusted labels/paths.
        for r in rows: w.writerow({k:("'"+v if isinstance(v,str) and v.lstrip().startswith(('=','+','-','@')) else v) for k,v in r.items()})
        return f.getvalue().encode('utf-8-sig')
    esc=lambda s:html.escape(str(s),quote=True)
    return ('<!doctype html><meta charset="utf-8"><title>Floppy archive inventory</title><style>body{font:15px sans-serif;margin:2em}table{border-collapse:collapse}td,th{border:1px solid #bbb;padding:8px;text-align:left}th{background:#eee}</style><h1>Floppy archive inventory</h1><p>Manifest status is recorded metadata, not independent capture verification.</p><table><thead><tr>'+''.join('<th>'+esc(k)+'</th>' for k in FIELDS)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+esc(r[k])+'</td>' for k in FIELDS)+'</tr>' for r in rows)+'</tbody></table>').encode()
