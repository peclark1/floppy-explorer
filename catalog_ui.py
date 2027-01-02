"""Archive catalog dialog. All collection files are opened read-only."""
import json, queue, threading
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from collections import Counter
from catalog import scan,verify,write_new,report_bytes
from collection_ui import migration_dialog, recover_catalog
from group_ui import edit_group, delete_group
from groups import natural_key, group_title
from dialog_layout import dialog_layout
from migration import portable_document
from health_ui import show_text

def catalog_dialog(app):
    app.save_note(); root=app.root; w=tk.Toplevel(app.win); w.title('Archive management'); w.transient(app.win); w.grab_set(); frame, bottom=dialog_layout(w)
    status=tk.StringVar(value=str(root)); ttk.Label(frame,textvariable=status,wraplength=1000).pack(anchor='w'); tabs=ttk.Notebook(frame); tabs.pack(fill='both',expand=True,pady=6)
    inv=ttk.Frame(tabs,padding=8); integrity=ttk.Frame(tabs,padding=8); packages=ttk.Frame(tabs,padding=8); docs=ttk.Frame(tabs,padding=8)
    for p,t in ((inv,'Capture inventory'),(integrity,'Integrity'),(packages,'Disk groups'),(docs,'Documentation')): tabs.add(p,text=t)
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
    pt=app.tree(packages,('type','publisher','platform'),('Type','Publisher','Platform'),('Disk group',))
    pt.column('#0',width=340)
    def refresh_packages():
        current_selection = pt.selection()
        pt.delete(*pt.get_children())
        for key, group in sorted(app.catalog_data['groups'].items(), key=lambda item:natural_key(item[1]['name'])):
            pt.insert('', 'end', iid=key, text=group_title(group),
                      values=tuple(group.get(field,'') for field in ('type','publisher','platform')))
        if current_selection and pt.exists(current_selection[0]):
            pt.selection_set(current_selection[0])

    def edit_selected():
        key = selected(pt)
        if key:
            edit_group(app, w, key)

    def delete_selected():
        key = selected(pt)
        if key and app.metadata_writable():
            delete_group(app, key, w)

    bar=ttk.Frame(packages); bar.pack(fill='x',pady=5)
    app.btn(bar,'New group…',lambda:edit_group(app,w))
    app.btn(bar,'View / edit group…',edit_selected)
    app.btn(bar,'Delete group…',delete_selected)
    pt.bind('<Double-1>',lambda e:edit_selected())
    current=app.current
    ttk.Label(docs,text='Documentation and historical research for '+(current.name if current else '(no selected image)'),
              wraplength=900).pack(anchor='w')
    listing=tk.Listbox(docs,height=6); listing.pack(fill='x',pady=5)
    ttk.Label(docs,text='Historical research').pack(anchor='w')
    research=tk.Text(docs,height=6,wrap='word'); research.pack(fill='both',expand=True,pady=5)
    research_base=app.disk_record(current).get('research','')
    research.insert('1.0',research_base)
    def links():
        return app.disk_record(current).get('catalog_documents',[])
    def refresh_docs():
        listing.delete(0,'end')
        for path in links():
            listing.insert('end',path)
    def link_doc():
        if not current or not app.metadata_writable(): return
        path=filedialog.askopenfilename(parent=w,initialdir=current.parent)
        if path:
            try:
                name=app.collection.identity(Path(path))
                if name not in links():
                    app.set_disk_metadata(current,'catalog_documents',links()+[name],done=refresh_docs)
            except (OSError,ValueError) as error: app.error(error)
    def open_doc():
        indices=listing.curselection()
        if indices:
            try: app.open_path(app.collection.path(links()[indices[0]]))
            except (OSError,ValueError) as error: app.error(error)
    def unlink_doc():
        indices=listing.curselection()
        if current and indices:
            updated=list(links()); updated.pop(indices[0])
            app.set_disk_metadata(current,'catalog_documents',updated,done=refresh_docs)
    def save_research():
        nonlocal research_base
        if not current or not app.metadata_writable(): return
        value=research.get('1.0','end-1c')
        saved=app.disk_record(current).get('research','')
        if saved!=research_base and saved!=value:
            if not messagebox.askyesno('Research changed','Replace the latest research with this draft?',parent=w):
                return
        def saved_research():
            nonlocal research_base
            research_base=value
        app.set_disk_metadata(current,'research',value,done=saved_research)
    bar=ttk.Frame(docs); bar.pack(fill='x',pady=5)
    link_button=app.btn(bar,'Link document…',link_doc)
    app.btn(bar,'Open',open_doc)
    unlink_button=app.btn(bar,'Remove link',unlink_doc)
    research_button=app.btn(bar,'Save research',save_research)
    listing.bind('<Double-1>',lambda e:open_doc())
    def update_controls():
        if not w.winfo_exists(): return
        enabled=bool(current and app.metadata_writable())
        research.configure(state='normal' if enabled else 'disabled')
        for button in (link_button,unlink_button,research_button):
            button.state(['!disabled'] if enabled else ['disabled'])
        w.after(300,update_controls)
    update_controls()
    def export_meta():
        if not app.catalog_revision_known and app.catalog_status!='recovery': return
        p=filedialog.asksaveasfilename(parent=w,initialdir=Path.home(),initialfile='floppy-catalog.json',defaultextension='.json')
        if p:
            try:
                write_new(root,p,json.dumps(portable_document(app.catalog_data),indent=2).encode())
                status.set('Portable metadata exported: '+p)
            except (OSError,ValueError) as e: app.error(e)
    def catalog_changed(event=None):
        if w.winfo_exists():
            refresh_packages()
            refresh_docs()
    binding=app.win.bind('<<CatalogChanged>>',catalog_changed,add='+')
    refresh_packages()
    refresh_docs()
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
    for index, (label, command) in enumerate((
            ('Refresh inventory', lambda:start('scan')), ('Stop', cancel.set),
            ('Export metadata…', export_meta), ('Import metadata…', lambda:migration_dialog(app,parent=w)),
            ('Migrate v0.12…', lambda:migration_dialog(app,legacy=True,parent=w)),
            ('Recover catalog…', lambda:recover_catalog(app,w)))):
        ttk.Button(bottom,text=label,command=command).grid(row=index//4,column=index%4,sticky='ew',padx=2,pady=2)
    def close(): cancel.set(); app.win.unbind('<<CatalogChanged>>',binding); w.destroy()
    ttk.Button(bottom,text='Close',command=close).grid(row=1,column=3,sticky='ew',padx=2,pady=2); w.protocol('WM_DELETE_WINDOW',close); start('scan'); w.after(100,drain); return w
