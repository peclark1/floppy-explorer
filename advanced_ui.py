"""Desktop panels for content search, IMD recovery and DOS BACKUP restoration."""
import csv, json, queue, threading, tkinter as tk, tempfile, difflib, re
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from content_index import ContentIndex
from archive_index import Match
from recovery import Capture, Geometry, Media, Recovery
from capture_health import expected_layout
from dos_backup import BackupSet
from historical import open_fs
from health_ui import show_text
from dialog_layout import dialog_layout

def safe_output(app,path,sources=()):
    p=Path(path).expanduser().resolve()
    if p.is_relative_to(app.root.resolve()) or any(p.is_relative_to(Path(s).resolve().parent) for s in sources): raise ValueError('Choose an output outside the archive and source folders')
    return p

def save_report(app,win,obj,sources=()):
    name=filedialog.asksaveasfilename(parent=win,defaultextension='.json',filetypes=[('JSON report','*.json')])
    if name:
        try:
            with safe_output(app,name,sources).open('x',encoding='utf-8') as f: json.dump(obj,f,indent=2)
        except (OSError,ValueError) as exc: messagebox.showerror('Report',str(exc),parent=win)

def new_output(app,win,stem,sources=()):
    name=filedialog.askdirectory(parent=win,title='Choose a parent folder for a new output directory')
    if not name: return None
    base=safe_output(app,Path(name)/stem,sources)
    for i in range(10000):
        p=base if i==0 else base.with_name(f'{base.name}-{i}')
        if not p.exists() and not p.with_name(p.name+'.json').exists(): return p
    raise ValueError('Too many existing outputs')

def advanced(app,index_path):
    if getattr(app,'advanced_window',None) and app.advanced_window.winfo_exists(): app.advanced_window.lift(); return
    w=tk.Toplevel(app.win); app.advanced_window=w; w.title('Content search and duplicates'); w.geometry('1180x650'); frame=ttk.Frame(w,padding=12); frame.pack(fill='both',expand=True)
    w.minsize(820,480)
    mode=tk.StringVar(value='Files'); term=tk.StringVar(); pattern=tk.StringVar(); low=tk.StringVar(); high=tk.StringVar(); fs=tk.StringVar(); force=tk.BooleanVar(); status=tk.StringVar(value='Enter a filename or wildcard and click Search / scan to index the collection.')
    hint=tk.StringVar(); a=ttk.Frame(frame); a.pack(fill='x'); ttk.Label(a,text='Search mode:').pack(side='left'); chooser=ttk.Combobox(a,textvariable=mode,values=('Files','Content','Duplicate files','Duplicate disks'),state='readonly',width=17); chooser.pack(side='left',padx=(4,12)); ttk.Label(a,textvariable=hint).pack(side='left',fill='x',expand=True); ttk.Checkbutton(a,text='Rebuild index on next scan',variable=force).pack(side='right')
    b=ttk.Frame(frame); b.pack(fill='x',pady=(8,3)); ttk.Label(b,text='Filename/path:').pack(side='left'); name_entry=ttk.Entry(b,textvariable=pattern); name_entry.pack(side='left',fill='x',expand=True,padx=(4,12)); ttk.Label(b,text='File contents:').pack(side='left'); text_entry=ttk.Entry(b,textvariable=term); text_entry.pack(side='left',fill='x',expand=True,padx=(4,0))
    c=ttk.Frame(frame); c.pack(fill='x',pady=3); filters=[]
    for label,var,width in [('Min bytes',low,10),('Max bytes',high,10),('Filesystem contains',fs,20)]:
        ttk.Label(c,text=label).pack(side='left'); entry=ttk.Entry(c,textvariable=var,width=width); entry.pack(side='left',padx=(4,10)); filters.append(entry)
    ttk.Label(frame,textvariable=status,wraplength=1100).pack(anchor='w',pady=5)
    tree=app.tree(frame,('disk','size','sha','note'),('Disk image (relative path)','Bytes','SHA-256','Match / format'),('File path',)); tree.configure(selectmode='extended')
    for col,width,anchor in [('#0',180,'w'),('disk',310,'w'),('size',85,'e'),('sha',130,'w'),('note',320,'w')]: tree.column(col,width=width,anchor=anchor,minwidth=60)
    # The shared tree helper provides a vertical scrollbar; add horizontal scrolling here.
    holder=tree.master; vertical=next(x for x in holder.winfo_children() if isinstance(x,ttk.Scrollbar)); tree.pack_forget(); vertical.pack_forget(); holder.rowconfigure(0,weight=1); holder.columnconfigure(0,weight=1); tree.grid(row=0,column=0,sticky='nsew'); vertical.grid(row=0,column=1,sticky='ns'); sx=ttk.Scrollbar(holder,orient='horizontal',command=tree.xview); tree.configure(xscrollcommand=sx.set); sx.grid(row=1,column=0,sticky='ew')
    detail=ttk.LabelFrame(frame,text='Selected result — full path, hash and highlighted match'); detail.pack(fill='x',pady=(5,0)); excerpt=tk.Text(detail,height=3,wrap='word',font='TkDefaultFont',state='disabled'); excerpt.pack(fill='x'); excerpt.tag_configure('match',background='#ffe08a',foreground='#222222')
    bar=ttk.Frame(frame); bar.pack(fill='x',pady=6); events=queue.Queue(maxsize=128); stop=threading.Event(); rows={}; reports=[]; running=[False]; worker=[None]; snapshot=[None]; stats=[(0,0)]; display_root=[app.root.resolve()]; pending=[None]; sort_state=[None,False]; active_query=['']; changed=[False]; last_options=[None]; scan_success=[False]
    def relative(image):
        try: return str(Path(image).relative_to(display_root[0]))
        except ValueError: return str(image)
    def options():
        m=mode.get()
        if m=='Duplicate disks': return m,'','',0,2**63-1,''
        mn=int(low.get() or 0); mx=int(high.get() or 2**63-1)
        if not 0<=mn<=mx<=2**63-1: raise ValueError('Invalid byte range')
        if m=='Content' and not term.get().strip(): raise ValueError('Enter text to search for')
        return m,term.get() if m=='Content' else '',pattern.get(),mn,mx,fs.get()
    def sync_mode(*_):
        m=mode.get(); text_entry.configure(state='normal' if m=='Content' else 'disabled')
        for entry in [name_entry,*filters]: entry.configure(state='disabled' if m=='Duplicate disks' else 'normal')
        hint.set({'Files':'Find names or paths, e.g. AUTOEXEC.BAT or *.BAS','Content':'Find literal text inside files (case-insensitive CP437)','Duplicate files':'Group byte-identical files by SHA-256','Duplicate disks':'Group byte-identical disk images by SHA-256'}[m])
    def send(x):
        while not stop.is_set():
            try: events.put(x,timeout=.1); return
            except queue.Full: pass
    def work(images,profiles,opts,scan_root,scan,rebuild):
        valid=[]
        try:
            if Path(index_path).resolve().is_relative_to(scan_root): raise ValueError('Cache must be outside the archive')
            with ContentIndex(index_path) as db:
                if scan:
                    for i,p in enumerate(images):
                        if stop.is_set(): return
                        try:
                            _,report=db.scan(p,profiles.get(str(p),'Auto'),rebuild,stop.is_set)
                            if stop.is_set(): return
                            valid.append(p)
                            if report: send(('report',f'{p}: {report}'))
                        except (OSError,ValueError) as exc: send(('report',f'{p}: {exc}'))
                        send(('status',f'Checked {i+1}/{len(images)} images'))
                    send(('snapshot',tuple(valid),scan_root))
                else: valid=list(images)
                send(('stats',db.counts(valid)))
                for row in db.results(valid,*opts,stop.is_set): send(('row',row))
                send(('complete',))
        except Exception as exc: send(('report',str(exc))); send(('failed',))
    def show_detail(event=None):
        excerpt.configure(state='normal'); excerpt.delete('1.0','end'); sel=tree.selection()
        if sel and sel[0] in rows:
            image,path,size,sha,note=rows[sel[0]]; excerpt.insert('end',f'{image}  |  {path or Path(image).name}  |  {size:,} bytes\nSHA-256: {sha}\n'); start=excerpt.index('end-1c'); excerpt.insert('end',note)
            q=active_query[0].casefold()
            if q:
                for match in re.finditer(re.escape(q),note,flags=re.IGNORECASE): excerpt.tag_add('match',f'{start}+{match.start()}c',f'{start}+{match.end()}c')
        excerpt.configure(state='disabled')
    def sort_rows(col=None,toggle=True):
        if col is not None:
            sort_state[1]=not sort_state[1] if sort_state[0]==col and toggle else False; sort_state[0]=col
        col=sort_state[0]
        if col is None: return
        def key(i):
            image,path,size,sha,note=rows[i]
            return {'#0':(path or Path(image).name).casefold(),'disk':relative(image).casefold(),'size':size,'sha':sha,'note':note.casefold()}[col]
        for n,i in enumerate(sorted(rows,key=key,reverse=sort_state[1])): tree.move(i,'',n)
        for c,label in headings.items(): tree.heading(c,text=label+(' ▼' if sort_state[1] else ' ▲') if c==col else label)
    headings={c:tree.heading(c,'text') for c in ('#0','disk','size','sha','note')}
    for col in headings: tree.heading(col,command=lambda c=col:sort_rows(c))
    def drain():
        if not w.winfo_exists(): return
        for _ in range(250):
            try: e=events.get_nowait()
            except queue.Empty: break
            if e[0]=='row':
                image,path,size,sha,note=e[1]
                if len(rows)<20000:
                    item=tree.insert('','end',text=path or Path(image).name,values=(relative(image),size,sha,note)); rows[item]=e[1]
                else: stop.set(); reports.append('20,000 result limit reached; narrow search.'); break
            elif e[0]=='report': reports.append(e[1])
            elif e[0]=='status': status.set(e[1])
            elif e[0]=='snapshot': snapshot[0]=e[1:]; display_root[0]=e[2]; scan_success[0]=True
            elif e[0]=='stats': stats[0]=e[1]
            elif e[0]=='failed': scan_success[0]=False
        if worker[0].is_alive() or (not stop.is_set() and not events.empty()): w.after(30,drain); return
        running[0]=False; startbtn.configure(state='normal'); sort_rows(); show_detail()
        disks,files=stats[0]; status.set(f'{"Stopped / partial" if stop.is_set() else "Finished" if scan_success[0] else "Scan failed"}: {len(rows):,} matching {"disk images" if last_options[0][0]=="Duplicate disks" else "files"} • {files:,} indexed files • {disks:,} images checked • {len(reports)} scan notices. Hashes reflect available image bytes, not capture health.')
        if changed[0]: schedule()
    def start(scan=True):
        if running[0]: return
        try: opts=options()
        except ValueError as exc:
            if scan: messagebox.showerror('Search',str(exc),parent=w)
            else: status.set(str(exc)); rows.clear(); tree.delete(*tree.get_children()); show_detail()
            return
        if not scan and (snapshot[0] is None or app.root.resolve()!=snapshot[0][1]): status.set('Archive changed or not indexed yet. Click Search / scan.'); return
        while not events.empty(): events.get_nowait()
        stop.clear(); rows.clear(); tree.delete(*tree.get_children()); show_detail(); running[0]=True; changed[0]=False; last_options[0]=opts; active_query[0]=opts[1]; startbtn.configure(state='disabled')
        if scan:
            reports.clear(); stats[0]=(0,0); snapshot[0]=None; scan_success[0]=False; images=list(dict.fromkeys(app.images)); root=app.root.resolve(); display_root[0]=root; status.set('Checking images and updating index…')
        else: images,root=snapshot[0]; status.set('Filtering cached index (no image reads)…')
        rebuild=force.get() if scan else False
        if scan: force.set(False)
        worker[0]=threading.Thread(target=work,args=(images,app.filesystem_profiles(),opts,root,scan,rebuild),daemon=True); worker[0].start(); w.after(30,drain)
    def live():
        pending[0]=None
        if running[0]: changed[0]=True; return
        changed[0]=False
        if snapshot[0] is not None: start(False)
    def schedule(*_):
        if pending[0] is not None: w.after_cancel(pending[0])
        pending[0]=w.after(350,live)
    def clear_filters():
        for var in (term,pattern,low,high,fs): var.set('')
        force.set(False)
    def reveal(preview=False):
        sel=tree.selection()
        if sel and sel[0] in rows:
            image,path,size,*_=rows[sel[0]]
            if path:
                app.reveal_match(Match(Path(image),path,size),preview)
            else: app.search.set(''); app.filter.set('All disks'); app.refresh(prefer=Path(image)); app.win.lift()
    def strings():
        try:
            sel=tree.selection()
            if len(sel)!=1 or not rows[sel[0]][1]: raise ValueError('Select one file row')
            image,path,size,sha,_=rows[sel[0]]; reader=open_fs(image,app.disk_record(Path(image)).get('filesystem_profiles','Auto')); entry=next(e for e in reader.walk() if e.path==path and not e.directory); data=reader.read(entry)
            import hashlib
            if hashlib.sha256(data).hexdigest()!=sha: raise ValueError('File changed since scan')
            output=[]; total=0
            for m in re.finditer(rb'[ -~]{4,}',data):
                line=f'{m.start():08X}  '+m.group().decode('ascii')[:4096]+'\n'; total+=len(line)
                if total>200000: output.append('[Display limit reached]'); break
                output.append(line)
            show_text(w,'Printable ASCII strings — '+path,''.join(output) or 'No printable ASCII runs of four or more characters')
        except (OSError,ValueError,StopIteration) as exc: messagebox.showerror('Strings',str(exc),parent=w)
    def compare():
        try:
            sel=tree.selection()
            if len(sel)!=2 or not all(rows[i][1] for i in sel): raise ValueError('Select exactly two file rows (Ctrl-click)')
            data=[]
            for i in sel:
                image,path,size,sha,_=rows[i]; reader=open_fs(image,app.disk_record(Path(image)).get('filesystem_profiles','Auto')); entry=next(e for e in reader.walk() if e.path==path and not e.directory); b=reader.read(entry)
                import hashlib
                if hashlib.sha256(b).hexdigest()!=sha: raise ValueError('File changed since scan')
                data.append(b)
            x,y=data; diff=sum(a!=b for a,b in zip(x,y))+abs(len(x)-len(y)); text=f'Lengths: {len(x):,} / {len(y):,}\nDiffering byte positions (including length difference): {diff:,}\n'
            if max(len(x),len(y))<=128*1024 and b'\0' not in x+y: text+='\n'+''.join(difflib.unified_diff(x.decode('cp437').splitlines(True),y.decode('cp437').splitlines(True),fromfile='First',tofile='Second'))[:200000]
            show_text(w,'File comparison',text)
        except (OSError,ValueError,StopIteration) as exc: messagebox.showerror('Compare',str(exc),parent=w)
    def export():
        name=filedialog.asksaveasfilename(parent=w,defaultextension='.csv',filetypes=[('CSV','*.csv')]);
        if name:
            try:
                with safe_output(app,name).open('x',encoding='utf-8-sig',newline='') as f:
                    writer=csv.writer(f); writer.writerow(('image','path','bytes','sha256','note')); writer.writerows(rows[i] for i in tree.get_children())
            except (OSError,ValueError) as exc: messagebox.showerror('Export',str(exc),parent=w)
    startbtn=app.btn(bar,'Search / scan',start); app.btn(bar,'Stop',stop.set); app.btn(bar,'Clear filters',clear_filters); app.btn(bar,'Go to file',reveal); app.btn(bar,'Preview file',lambda:reveal(True)); app.btn(bar,'Strings',strings); app.btn(bar,'Compare two files',compare); app.btn(bar,'Export CSV',export); app.btn(bar,'Scan report',lambda:show_text(w,'Scan report','\n'.join(reports) or 'No scan notices'))
    tree.bind('<<TreeviewSelect>>',show_detail); tree.bind('<Double-1>',lambda e:reveal(True) if tree.identify_row(e.y) else None)
    for var in (mode,term,pattern,low,high,fs): var.trace_add('write',schedule)
    mode.trace_add('write',sync_mode); sync_mode(); name_entry.focus_set()
    def close():
        stop.set()
        if pending[0] is not None: w.after_cancel(pending[0])
        w.destroy()
    w.protocol('WM_DELETE_WINDOW',close)

def recovery_dialog(app):
    w=tk.Toplevel(app.win); w.title('Disk recovery / compare captures'); f, footer=dialog_layout(w)
    sources=[]; state={'media':None,'recovery':None,'busy':False}
    status=tk.StringVar(value='Add captures of the SAME physical disk. Confirm the expected layout before analyzing.')
    bar=ttk.Frame(f); bar.pack(fill='x')
    step=tk.StringVar(value='2')
    ttk.Label(bar,text='Physical step:').pack(side='left')
    ttk.Combobox(bar,textvariable=step,values=('1','2'),state='readonly',width=3).pack(side='left',padx=(2,8))
    pathlist=tk.Listbox(f,height=4,selectmode='extended'); pathlist.pack(fill='x',pady=4)
    def invalidate(*args):
        if state['busy']: return
        state.update(media=None,recovery=None)
        records.clear(); tree.delete(*tree.get_children())
        sync_buttons()
    def add(fmt):
        patterns='*.scp *.SCP' if fmt=='SCP' else '*.imd *.IMD'
        chosen=filedialog.askopenfilenames(parent=w,initialdir=sources[-1].path.parent if sources else app.current.parent if app.current else app.root,filetypes=[(fmt,patterns)])
        if not chosen: return
        for name in chosen:
            path=Path(name)
            if any(x.path.resolve()==path.resolve() for x in sources): continue
            source=Capture(path,fmt,1 if fmt=='logical IMD' else int(step.get()))
            sources.append(source); pathlist.insert('end',f'{fmt} (step {source.step}): {path}')
        invalidate()
        status.set('Confirm expected geometry and analyze. Physical step is saved per source when added.')
    def remove():
        for i in reversed(pathlist.curselection()):
            sources.pop(i); pathlist.delete(i)
        invalidate()
    add_buttons=[app.btn(bar,'Add logical IMD…',lambda:add('logical IMD')),
                 app.btn(bar,'Add physical IMD…',lambda:add('physical IMD')),
                 app.btn(bar,'Add SCP…',lambda:add('SCP')),app.btn(bar,'Remove',remove)]
    ttk.Label(f,text='Logical IMD: already normalized; physical IMD/SCP: select the actual read step (2 on a 360 KB disk read with an 80-cylinder drive).',wraplength=850).pack(anchor='w')
    g=ttk.Frame(f); g.pack(fill='x',pady=6); vals=[tk.StringVar(value=str(x)) for x in (80,2,9,512,1)]
    fields=[]
    for label,v in zip(('Cylinders','Heads','Sectors/track','Bytes/sector','First ID'),vals):
        ttk.Label(g,text=label).pack(side='left'); fields.append(ttk.Entry(g,textvariable=v,width=5)); fields[-1].pack(side='left',padx=(2,8))
    def manifest():
        for s in sources:
            layout=expected_layout(s.path) if s.format=='logical IMD' else None
            if layout:
                c,h,size,ids=layout; ids=sorted(ids)
                if ids==list(range(ids[0],ids[0]+len(ids))):
                    for var,value in zip(vals,(c,h,len(ids),size,ids[0])): var.set(str(value))
                    status.set('Loaded geometry declared by archive.json; confirm it matches the disk.'); return
        status.set('No usable logical-capture archive.json geometry; enter the expected layout manually.')
    add_buttons.append(app.btn(g,'Use manifest',manifest))
    options=ttk.Frame(f); options.pack(fill='x')
    kind=tk.StringVar(value='FAT12')
    ttk.Label(options,text='View:').pack(side='left')
    chooser=ttk.Combobox(options,textvariable=kind,values=('FAT12','TAR','Sector coverage'),state='readonly',width=18); chooser.pack(side='left')
    ttk.Label(f,textvariable=status,wraplength=950,justify='left').pack(anchor='w',pady=6)
    tree=app.tree(f,('size','status','note'),('Bytes / sectors','Data status','Notes'),('Recovered path / track',))
    tree.column('#0',width=220); tree.column('size',width=100); tree.column('status',width=170); tree.column('note',width=360); tree.configure(selectmode='extended',height=10)
    records={}
    def sync_buttons():
        busy=state['busy']; media=state['media']; r=state['recovery']
        for b in add_buttons+[analyze_button]: b.configure(state='disabled' if busy else 'normal')
        for field in fields: field.configure(state='disabled' if busy else 'normal')
        chooser.configure(state='disabled' if busy else 'readonly')
        for b in (report_button,save_button): b.configure(state='normal' if media and not busy else 'disabled')
        image_button.configure(state='normal' if media and not busy and media.summary()['complete_img_allowed'] else 'disabled')
        for b in extract_buttons: b.configure(state='normal' if r and not busy else 'disabled')
    def analyze():
        if state['busy']: return
        invalidate()
        try:
            if not sources: raise ValueError('Add at least one capture first')
            geometry=Geometry(*(int(v.get()) for v in vals)); selected=list(sources); fs=kind.get()
            if not messagebox.askyesno('Confirm geometry and disk identity',
                f'{geometry.cylinders} cylinders × {geometry.heads} heads × {geometry.sectors} sectors × {geometry.size} bytes.\\n'
                'Confirm this is the expected geometry and all sources are from the SAME physical disk. Good-sector conflicts are withheld.',parent=w): return
        except (OSError,ValueError) as exc:
            status.set(str(exc)); return
        state['busy']=True; sync_buttons(); status.set('Analyzing captures offline… SCP decoding may take several minutes.')
        events=queue.Queue()
        def worker():
            try:
                m=Media(selected,geometry); r=None; note=''
                if fs!='Sector coverage':
                    try: r=Recovery(m,fs)
                    except (OSError,ValueError) as exc: note=str(exc)
                events.put((m,r,note))
            except Exception as exc: events.put((None,None,str(exc)))
        def poll():
            if not w.winfo_exists(): return
            try: m,r,note=events.get_nowait()
            except queue.Empty: w.after(100,poll); return
            state.update(busy=False,media=m,recovery=r); sync_buttons()
            if not m: status.set('Cannot analyze: '+note); return
            if r:
                for x in r.files:
                    item=tree.insert('','end',text=x.path,values=(x.size,'Available' if x.intact else 'Incomplete',x.note or f'{len(x.bad)} affected sectors')); records[item]=x
            else:
                for t in m.report()['tracks']:
                    tree.insert('','end',text=f"{t['cylinder']}/{t['head']}",values=(f"{t['good']}/{t['expected']}",'Complete' if t['good']==t['expected'] else 'Incomplete',str(t['status_counts'])))
            c=m.summary()
            status.set(f"{c['good_sectors']:,}/{c['expected_sectors']:,} recorded-good sectors ({c['recovery_percent']:.1f}%) • "
                       f"{c['absent_sectors']} absent • {c['unavailable_sectors']} unavailable • {c['crc_error_sectors']} CRC errors • "
                       f"{c['conflicting_sectors']} conflicts • {c['deleted_mark_sectors']} deleted marks • {c['layout_anomalies']} layout anomalies. "
                       + ('Complete logical IMG available.' if c['complete_img_allowed'] else 'Complete IMG withheld.')
                       + (f'\\nFilesystem recovery unavailable: {note}' if note else '')
                       + (f'\\n{len(r.files)} entries; {sum(x.intact for x in r.files)} with available data.' if r else ''))
        threading.Thread(target=worker,daemon=True).start(); w.after(100,poll)
    def report():
        r=state['recovery']; m=state['media']
        return r.report() if r else m.report()
    def source_paths(): return [s.path for s in sources]
    def extract(selected=False):
        r=state['recovery']
        if not r: return
        names={records[i].path for i in tree.selection()} if selected else None
        if selected and not names: return
        if any(x.intact and x.note.startswith('Resynchronized') and (names is None or x.path in names) for x in r.files) and not messagebox.askyesno('Provisional TAR files','Some files have checksum-valid headers after a gap, but their membership in the original archive is uncertain. Include these candidates in the output?',parent=w): return
        try:
            p=new_output(app,w,'imd-recovery',source_paths())
            if p:
                n=r.export(p,names)
                with p.with_name(p.name+'.json').open('x',encoding='utf-8') as out: json.dump(r.report(),out,indent=2)
                status.set(f'Extracted {n} files to {p}. Incomplete files withheld; JSON report saved alongside.')
        except (OSError,ValueError) as exc: messagebox.showerror('Recovery',str(exc),parent=w)
    def export_img():
        if not state['media']: return
        try:
            p=new_output(app,w,'recovered-disk',source_paths())
            if p:
                image=state['media'].export_image(p)
                status.set(f'Complete reconstructed logical image: {image}. Provenance saved alongside.')
        except (OSError,ValueError) as exc: messagebox.showerror('Recovery',str(exc),parent=w)
    controls=ttk.Frame(footer); controls.pack(fill='x')
    analyze_button=app.btn(controls,'Analyze',analyze)
    report_button=app.btn(controls,'View report',lambda:show_text(w,'Recovery report',json.dumps({k:v for k,v in report().items() if k!='sector_provenance'},indent=2)))
    save_button=app.btn(controls,'Save JSON report',lambda:save_report(app,w,report(),source_paths()))
    image_button=app.btn(controls,'Save complete IMG…',export_img)
    extract_row=ttk.Frame(footer); extract_row.pack(fill='x',pady=(4,0))
    extract_buttons=[app.btn(extract_row,'Extract selected intact',lambda:extract(True)),app.btn(extract_row,'Extract all intact',extract)]
    for v in vals+[kind]: v.trace_add('write',invalidate)
    sync_buttons()

def backup_dialog(app):
    w=tk.Toplevel(app.win); w.title('DOS BACKUP restoration (2.x–3.2x)'); f, footer=dialog_layout(w); state=[None]; sources=[]; status=tk.StringVar(value='Select IMG files from ONE backup set. Internal volume numbers, dates and file-part headers are used; never filenames alone.'); ttk.Label(f,textvariable=status,wraplength=850).pack(anchor='w',pady=8)
    tree=app.tree(f,('size','status'),('Available bytes','Status'),('Original DOS path',)); tree.column('#0',width=390); bar=footer
    def choose():
        p=filedialog.askopenfilenames(parent=w,initialdir=app.current.parent if app.current else app.root,filetypes=[('Disk images','*.img *.ima *.IMG *.IMA')]);
        if not p: return
        if len(p)>1 and not messagebox.askyesno('Backup set','Confirm these images belong to the same backup set. Matching date and sequence alone cannot prove this.',parent=w): return
        state[0]=None; sources[:]=p; tree.delete(*tree.get_children())
        try:
            b=BackupSet(p); state[0]=b
            for path,n,s in b.files: tree.insert('','end',text=path,values=(n,s))
            status.set(f'Internal volume numbers: {", ".join(str(v[0]) for v in b.volumes)} • Date: {b.volumes[0][2]} • Missing: {b.missing or "none before highest supplied"} • {len(b.complete)} complete files • See report for warnings.')
        except (OSError,ValueError) as exc: status.set(str(exc)); messagebox.showerror('Backup',str(exc),parent=w)
    def extract():
        if not state[0]: return
        try:
            p=new_output(app,w,'dos-backup-restored',sources)
            if p:
                n=state[0].export(p)
                with p.with_name(p.name+'.json').open('x',encoding='utf-8') as out: json.dump(state[0].report(),out,indent=2)
                status.set(f'Restored {n} files to {p}; JSON report saved alongside.')
        except (OSError,ValueError) as exc: messagebox.showerror('Restore',str(exc),parent=w)
    app.btn(bar,'Select backup images…',choose); app.btn(bar,'Restore complete files',extract); app.btn(bar,'View report',lambda:show_text(w,'Backup report',json.dumps(state[0].report(),indent=2)) if state[0] else None); app.btn(bar,'Save JSON report',lambda:save_report(app,w,state[0].report(),sources) if state[0] else None)
