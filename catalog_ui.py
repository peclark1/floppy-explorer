"""Archive catalog dialog. All collection files are opened read-only."""
import json, queue, threading
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from collections import Counter
from catalog import scan,verify,portable,import_metadata,relative,inside,write_new,report_bytes,missing_volumes
from health_ui import show_text

def catalog_dialog(app):
    app.save_note(); root=app.root; w=tk.Toplevel(app.win); w.title('Archive management'); w.transient(app.win); w.grab_set(); w.geometry('1100x720'); frame=ttk.Frame(w,padding=10); frame.pack(fill='both',expand=True)
    status=tk.StringVar(value=str(root)); ttk.Label(frame,textvariable=status,wraplength=1000).pack(anchor='w'); tabs=ttk.Notebook(frame); tabs.pack(fill='both',expand=True,pady=6)
    inv=ttk.Frame(tabs,padding=8); integrity=ttk.Frame(tabs,padding=8); packages=ttk.Frame(tabs,padding=8); docs=ttk.Frame(tabs,padding=8)
    for p,t in ((inv,'Capture inventory'),(integrity,'Integrity'),(packages,'Software packages'),(docs,'Documentation')): tabs.add(p,text=t)
    tree=app.tree(inv,('label','status','geometry','media','bytes'),('Label','Recorded capture status','C/H/S/B','Media files','Bytes'),('Folder',)); tree.column('#0',width=200); tree.column('status',width=240); tree.column('label',width=170); tree.column('geometry',width=120); tree.column('media',width=120); tree.column('bytes',width=100,anchor='e')
    rows=[]; errors=[]; checkrows=[]; events=queue.Queue(); cancel=threading.Event(); busy=False
    def selected(tree):
        s=tree.selection(); return s[0] if s else None
    def export(kind):
        if not rows: return
        p=filedialog.asksaveasfilename(parent=w,initialdir=Path.home(),initialfile='floppy-archive-inventory.'+kind.lower(),defaultextension='.'+kind.lower())
        if p:
            try: write_new(root,p,report_bytes(rows,kind)); status.set('Report saved: '+p)
            except (OSError,ValueError) as e: app.error(e)
    def details():
        i=selected(tree)
        if i is not None:
            r=rows[int(i)]; show_text(w,'Archive record','\n'.join(f'{k}: {v}' for k,v in r.items()))
    bar=ttk.Frame(inv); bar.pack(fill='x',pady=5); app.btn(bar,'Export CSV',lambda:export('CSV')); app.btn(bar,'Export HTML',lambda:export('HTML')); app.btn(bar,'Folder details',details); app.btn(bar,'Scan notices',lambda:show_text(w,'Scan notices','\n'.join(errors+[r['folder']+': '+r['manifest_notice'] for r in rows if r['manifest_notice']]) or 'None')); tree.bind('<Double-1>',lambda e:details())
    ttk.Label(integrity,text='Verify existing SHA256SUMS manifests. A match confirms recorded bytes, not capture completeness. Unlisted files are not verified.',wraplength=900).pack(anchor='w')
    checks=app.tree(integrity,('status','detail'),('Status','Details'),('File',)); checks.column('#0',width=320); checks.column('status',width=100); checks.column('detail',width=480)
    def check_export():
        p=filedialog.asksaveasfilename(parent=w,initialdir=Path.home(),initialfile='integrity-report.json',defaultextension='.json')
        if p:
            try: write_new(root,p,json.dumps({'results':checkrows,'scope':'listed SHA256SUMS entries only'},indent=2).encode()); status.set('Integrity report saved: '+p)
            except (OSError,ValueError) as e: app.error(e)
    bar=ttk.Frame(integrity); bar.pack(fill='x',pady=5); app.btn(bar,'Verify SHA256SUMS',lambda:start('verify')); app.btn(bar,'Export results',check_export)
    ttk.Label(packages,text='Assign logical volume numbers yourself. A missing assignment or missing image is reported; disk labels alone are not evidence of sequence.',wraplength=950).pack(anchor='w')
    pt=app.tree(packages,('expected','assigned','missing'),('Expected','Assigned','Missing / unavailable'),('Software package',)); pt.column('#0',width=260); pt.column('missing',width=390)
    def pkgs(): return app.state.setdefault('catalog_packages',{})
    def refresh_packages():
        pt.delete(*pt.get_children())
        for name,p in sorted(pkgs().items()):
            if p.get('root')!=str(root): continue
            try: missing=missing_volumes(root,p); label=', '.join(map(str,missing[:30]))+(' …' if len(missing)>30 else '') or 'None'
            except ValueError: label='Invalid path'
            pt.insert('','end',iid=name,text=name,values=(p['expected'],len(p['volumes']),label))
    def add_pkg():
        name=simpledialog.askstring('Package','Software package name:',parent=w)
        if not name or not name.strip(): return
        name=name.strip()
        if name in pkgs(): return messagebox.showerror('Package','Name already exists (possibly in another archive root).',parent=w)
        n=simpledialog.askinteger('Package','Expected number of volumes:',minvalue=1,maxvalue=10000,parent=w)
        if n: pkgs()[name]={'root':str(root),'expected':n,'volumes':{}}; app.save_state(); refresh_packages()
    def assign():
        name=selected(pt)
        if not name: return
        pkg=pkgs()[name]; n=simpledialog.askinteger('Volume','Volume number:',minvalue=1,maxvalue=pkg['expected'],parent=w)
        if n is None: return
        p=filedialog.askopenfilename(parent=w,initialdir=app.current.parent if app.current else root,filetypes=[('Disk image','*.img *.ima *.imd *.scp'),('All files','*')])
        if not p: return
        try:
            r=relative(root,p); old=pkg['volumes'].get(str(n))
            if old and not messagebox.askyesno('Replace volume',f'Replace {old}?',parent=w): return
            pkg['volumes'][str(n)]=r; app.save_state(); refresh_packages()
        except ValueError as e: app.error(e)
    def view_pkg():
        name=selected(pt)
        if name:
            p=pkgs()[name]; show_text(w,name,'\n'.join(f'{n}: {p["volumes"].get(str(n),"UNASSIGNED")}' for n in range(1,p['expected']+1)))
    def remove_pkg():
        name=selected(pt)
        if name and messagebox.askyesno('Remove package','Remove grouping only? Archive files will not change.',parent=w): del pkgs()[name]; app.save_state(); refresh_packages()
    bar=ttk.Frame(packages); bar.pack(fill='x',pady=5); app.btn(bar,'New package',add_pkg); app.btn(bar,'Assign volume…',assign); app.btn(bar,'View volumes',view_pkg); app.btn(bar,'Remove grouping',remove_pkg); pt.bind('<Double-1>',lambda e:view_pkg()); refresh_packages()
    current=app.current; key=str(current) if current else None
    ttk.Label(docs,text='Documentation links for '+(current.name if current else '(no selected image)')+'\nChoose existing label photos or scanned manuals inside the archive root. The explorer stores relative links, not copies, and never edits the documents.',wraplength=900).pack(anchor='w')
    listing=tk.Listbox(docs); listing.pack(fill='both',expand=True,pady=5)
    def links(): return app.state.setdefault('catalog_documents',{}).setdefault(key,[]) if key else []
    def refresh_docs():
        listing.delete(0,'end')
        for p in links(): listing.insert('end',p)
    def link_doc():
        if not key: return
        p=filedialog.askopenfilename(parent=w,initialdir=current.parent,filetypes=[('Documents and images','*.pdf *.png *.jpg *.jpeg *.tif *.tiff *.webp *.txt'),('All files','*')])
        if p:
            try:
                r=relative(root,p)
                if r not in links(): links().append(r); app.save_state(); refresh_docs()
            except ValueError: app.error('Documentation must already reside under the archive root to remain portable.')
    def open_doc():
        s=listing.curselection()
        if s:
            try: app.open_path(inside(root,links()[s[0]]))
            except ValueError as e: app.error(e)
    def unlink_doc():
        s=listing.curselection()
        if s: links().pop(s[0]); app.save_state(); refresh_docs()
    bar=ttk.Frame(docs); bar.pack(fill='x'); app.btn(bar,'Link document…',link_doc); app.btn(bar,'Open',open_doc); app.btn(bar,'Remove link',unlink_doc); refresh_docs(); listing.bind('<Double-1>',lambda e:open_doc())
    def export_meta():
        app.save_note(); p=filedialog.asksaveasfilename(parent=w,initialdir=Path.home(),initialfile='floppy-catalog.json',defaultextension='.json')
        if p:
            try: write_new(root,p,json.dumps(portable(root,app.state),indent=2).encode()); status.set('Portable metadata exported: '+p)
            except (OSError,ValueError) as e: app.error(e)
    def import_meta():
        p=filedialog.askopenfilename(parent=w,filetypes=[('Catalog JSON','*.json')])
        if p:
            try:
                if Path(p).stat().st_size>32_000_000: raise ValueError('Metadata file too large')
                app.save_note(); n,conflicts=import_metadata(root,app.state,json.loads(Path(p).read_text(encoding='utf-8-sig'))); app.save_state(); app.note_id=None; app.refresh(prefer=app.current); refresh_packages(); refresh_docs(); show_text(w,'Metadata import',f'{n} values added; {len(conflicts)} conflicts retained locally.\n'+'\n'.join(conflicts))
            except (OSError,ValueError) as e: app.error(e)
    def start(kind):
        nonlocal busy
        if busy: return
        busy=True; cancel.clear(); status.set('Scanning…' if kind=='scan' else 'Verifying recorded checksums…')
        def worker():
            try: events.put((kind,scan(root,cancel.is_set) if kind=='scan' else verify(root,cancel.is_set,lambda n:events.put(('progress',n)))))
            except Exception as e: events.put(('error',str(e)))
        threading.Thread(target=worker,daemon=True).start()
    def drain():
        nonlocal busy
        if not w.winfo_exists(): return
        try:
            while True:
                kind,data=events.get_nowait()
                if kind=='progress': status.set(f'Checked {data} manifest entries…'); continue
                busy=False
                if kind=='error': status.set(data)
                elif kind=='scan':
                    rows[:],errors[:]=data; tree.delete(*tree.get_children())
                    for i,r in enumerate(rows): tree.insert('','end',iid=str(i),text=r['folder'],values=tuple(r[k] for k in ('label','capture_status','geometry','media','bytes')))
                    status.set(f'{len(rows)} archive folders • {sum(r["bytes"] for r in rows):,} media bytes'+(' • partial scan' if cancel.is_set() else ''))
                elif kind=='verify':
                    checkrows[:]=data; checks.delete(*checks.get_children()); counts=Counter(r[1] for r in data)
                    for p,s,d in data: checks.insert('','end',text=p,values=(s,d))
                    status.set(('Partial verification • ' if cancel.is_set() else '')+(' • '.join(f'{v} {k}' for k,v in counts.items()) or 'No recorded checksums found'))
        except queue.Empty: pass
        w.after(100,drain)
    bottom=ttk.Frame(frame); bottom.pack(fill='x'); app.btn(bottom,'Refresh inventory',lambda:start('scan')); app.btn(bottom,'Stop',cancel.set); app.btn(bottom,'Export metadata…',export_meta); app.btn(bottom,'Import metadata…',import_meta)
    def close(): cancel.set(); w.destroy()
    app.btn(bottom,'Close',close); w.protocol('WM_DELETE_WINDOW',close); start('scan'); w.after(100,drain); return w
