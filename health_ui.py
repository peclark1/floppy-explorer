"""Tkinter capture health and collection inventory views."""
import queue, threading, tkinter as tk
from tkinter import ttk, filedialog
from pathlib import Path
from collections import Counter
from capture_health import read_imd, matching_imds, raw_hint, inventory, MODES, TYPES, expected_layout, expected_coverage

class HealthPanel:
    def __init__(self,app,frame):
        self.app=app; self.frame=frame; self.image=None; self.report=None; self.paths=[]; self.track_ids={}
        self.summary=tk.StringVar(value='Select a disk image'); self.choice=tk.StringVar()
        ttk.Label(frame,textvariable=self.summary,wraplength=620,justify='left').pack(anchor='w',fill='x',pady=(0,6))
        bar=ttk.Frame(frame); bar.pack(fill='x'); self.combo=ttk.Combobox(bar,textvariable=self.choice,state='readonly'); self.combo.pack(side='left',fill='x',expand=True); self.combo.bind('<<ComboboxSelected>>',lambda e:self.load_choice()); app.btn(bar,'Open IMD…',self.pick); app.btn(bar,'Reload',self.load_choice)
        self.tracks=app.tree(frame,('mode','sectors','missing','crc','deleted'),('Encoding','Sectors','Unavailable','CRC errors','Deleted DAM'),('Track C/H',))
        for col,width in (('#0',75),('mode',115),('sectors',65),('missing',85),('crc',75),('deleted',90)): self.tracks.column(col,width=width,minwidth=45,stretch=True)
        self.tracks.tag_configure('issue',foreground='#a12619'); self.tracks.tag_configure('review',foreground='#8a5900')
        self.tracks.bind('<Double-1>',lambda e:self.sector_detail()); row=ttk.Frame(frame); row.pack(fill='x',pady=5); app.btn(row,'Sector details…',self.sector_detail); app.btn(row,'IMD comment…',self.comment)
        ttk.Label(frame,text='Expected coverage uses declared archive geometry when available. Without it, absent IDs or tracks cannot be ruled out. Deleted-data marks alone are not read errors.',wraplength=620).pack(anchor='w')
    def set_image(self,image):
        self.image=image; self.paths=[]; self.choice.set(''); self.combo.configure(values=[]); self.clear()
        if not image:
            self.summary.set('Select a disk image')
            return
        self.summary.set('Checking capture health…')

        def ready(result):
            if self.image != image:
                return
            exact,self.paths=result
            self.combo.configure(values=[p.name for p in self.paths])
            if len(exact)==1:
                self.choice.set(exact[0].name)
                self.load_choice()
            else:
                message=('Multiple or differently named IMD files: choose the intended capture explicitly.'
                         if self.paths else 'No IMD in this folder; sector health is unknown.')
                self.summary.set(self.hint()+'\n'+message)

        def failed(error):
            if self.image == image:
                self.summary.set(str(error))

        def submit():
            if self.image == image and not self.app.background('health-images',lambda:matching_imds(image),ready,failed):
                self.frame.after(75,submit)
        submit()

    def hint(self):
        if not self.image: return ''
        try:
            size=self.app.inventory_sizes.get(self.image)
            if size is None: return 'IMG unavailable'
            hint=f'IMG: {size:,} bytes; {raw_hint(size)}'
            if self.app.fs and hasattr(self.app.fs,"spt"):
                fs=self.app.fs; n=fs.spt*fs.heads
                if n and fs.total%n==0: hint+=f'\nFAT12 reported/derived layout: {fs.total//n} cylinders × {fs.heads} heads × {fs.spt} × {fs.bps} bytes.'
            return hint
        except OSError: return 'IMG unavailable'
    def clear(self):
        self.report=None; self.active_report=None; self.track_ids.clear(); self.tracks.delete(*self.tracks.get_children())
    def load_choice(self):
        p=next((p for p in self.paths if p.name==self.choice.get()),None)
        if p: self.load(p)
    def pick(self):
        p=filedialog.askopenfilename(parent=self.app.win,initialdir=self.image.parent if self.image else self.app.root,filetypes=[('ImageDisk','*.imd *.IMD'),('All files','*')]);
        if p:
            p=Path(p); self.paths=[x for x in self.paths if x.name!=p.name]+[p]; self.combo.configure(values=[x.name for x in self.paths]); self.choice.set(p.name); self.load(p)
    def load(self,p):
        self.clear()
        image = self.image
        self.active_report = p
        self.summary.set('Reading IMD capture…')

        def still_selected():
            return self.image == image and self.active_report == p

        def received(result):
            r,coverage=result
            if not still_selected():
                return
            self.report=r; state='Incomplete expected layout' if coverage and coverage['good']<coverage['expected'] else r.status; self.summary.set(f'{p.name} — {state}\n{r.geometry}\n{r.sectors:,} recorded sectors • {r.missing:,} unavailable • {r.errors:,} CRC errors • {r.deleted:,} deleted marks.\n{r.available_bytes:,}/{r.nominal_bytes:,} recorded bytes have data (includes CRC-error data).'+('\nLayout: '+'; '.join(r.warnings) if r.warnings else '')+'\n'+self.hint())
            if coverage:
                self.summary.set(self.summary.get()+f"\nExpected coverage (archive.json): {coverage['good']:,}/{coverage['expected']:,} ({coverage['percent']:.1f}%) • {coverage['absent']:,} absent IDs • {len(coverage['missing_tracks'])} missing tracks.")
            else:
                self.summary.set(self.summary.get()+'\nExpected coverage unknown; use IMD recovery with explicit geometry.')
            for t in r.tracks:
                item=self.tracks.insert('','end',text=f'{t.cylinder}/{t.head}',values=(MODES[t.mode],len(t.sectors),t.missing,t.errors,t.deleted),tags=('issue',) if t.missing or t.errors else ('review',) if t.duplicate_ids or not t.sectors else ()); self.track_ids[item]=t
            if coverage:
                for c,h in coverage['missing_tracks']:
                    self.tracks.insert('','end',text=f'{c}/{h}',values=('Not detected',0,'—','—','—'),tags=('issue',))

        def failed(error):
            if still_selected():
                self.summary.set(f'{p.name}: IMD parse/read failure — {error}\n'+self.hint())

        def load_report():
            r=read_imd(p)
            return r,expected_coverage(r,expected_layout(p))

        def submit():
            if still_selected() and not self.app.background('health-report',lambda:load_report(),received,failed):
                self.frame.after(75,submit)
        submit()

    def sector_detail(self):
        sel=self.tracks.selection(); t=self.track_ids.get(sel[0]) if sel else None
        if not t: return
        w=tk.Toplevel(self.app.win); w.title(f'Track {t.cylinder}/{t.head} — sector map'); w.geometry('680x480'); frame=ttk.Frame(w,padding=10); frame.pack(fill='both',expand=True); ttk.Label(frame,text=f'{MODES[t.mode]} • sector IDs in recorded order').pack(anchor='w'); tree=self.app.tree(frame,('c','h','id','size','status'),('ID cylinder','ID head','Sector ID','Bytes','Record status'),('Order',)); tree.column('#0',width=55); tree.column('status',width=220)
        for i,s in enumerate(t.sectors,1): tree.insert('','end',text=str(i),values=(s.cylinder,s.head,s.id,s.size,TYPES[s.kind]))
    def comment(self):
        if not self.report: return
        show_text(self.app.win,'ImageDisk comment',self.report.comment)

def show_text(parent,title,content):
    w=tk.Toplevel(parent); w.title(title); w.geometry('850x480'); frame=ttk.Frame(w); frame.pack(fill='both',expand=True); t=tk.Text(frame,wrap='word'); scroll=ttk.Scrollbar(frame,command=t.yview); t.configure(yscrollcommand=scroll.set); scroll.pack(side='right',fill='y'); t.pack(fill='both',expand=True); t.insert('1.0',content); t.configure(state='disabled'); return w

def collection(app):
    existing=getattr(app,'collection_window',None)
    if existing and existing.winfo_exists(): existing.lift(); return
    w=tk.Toplevel(app.win); app.collection_window=w; w.title('Collection statistics & capture health'); w.geometry('1020x650'); frame=ttk.Frame(w,padding=12); frame.pack(fill='both',expand=True); root=app.root; status=tk.StringVar(value='Scanning archive…'); summary=tk.StringVar(value=str(root)); ttk.Label(frame,textvariable=summary,wraplength=950,justify='left').pack(anchor='w'); ttk.Label(frame,textvariable=status).pack(anchor='w',pady=6); tree=app.tree(frame,('scp','imd','img','health'),('SCP','IMD','IMG/IMA','IMD recorded status'),('Archive folder',)); tree.column('#0',width=330); tree.column('health',width=280)
    for k in ('scp','imd','img'): tree.column(k,width=60,anchor='e')
    row=ttk.Frame(frame); row.pack(fill='x',pady=6); cancel=threading.Event(); events=queue.Queue(); records={}; scan_errors=[]
    def worker():
        try: events.put(('done',inventory(root,cancel.is_set,lambda n:events.put(('progress',n)) if n%25==0 else None)))
        except (OSError,ValueError) as e: events.put(('error',str(e)))
    def report():
        sel=tree.selection()
        if not sel: return
        folder,counts,total,reports=records[sel[0]]; lines=[str(folder),f'{total:,} bytes in media files (stored size, not disk capacity)',f'SCP {counts.get(".scp",0)} | IMD {counts.get(".imd",0)} | IMG/IMA {counts.get(".img",0)+counts.get(".ima",0)}','Presence is per folder, not matched capture sets.','']
        for p,state,missing,crc,deleted,error in reports: lines.append(f'{p.name}: {state}'+(f' — {error}' if error else f' — {missing} unavailable, {crc} CRC errors, {deleted} deleted marks'))
        if not reports: lines.append('No IMD: sector health unknown.')
        show_text(w,'Folder capture report','\n'.join(lines))
    def drain():
        if not w.winfo_exists(): return
        try:
            while True:
                kind,data=events.get_nowait()
                if kind=='progress': status.set(f'Scanned {data:,} media folders…')
                elif kind=='error': status.set(data); stop.configure(state='disabled'); return
                elif kind=='done':
                    rows,errors=data; scan_errors.extend(errors); counts=Counter(); health=Counter(); total=0; complete=0
                    for folder,exts,size,reports in rows:
                        counts.update(exts); total+=size; imgs=exts.get('.img',0)+exts.get('.ima',0); complete+=bool(exts.get('.scp') and exts.get('.imd') and imgs); states=Counter(r[1] for r in reports); health.update(states); label='; '.join(f'{n} {state}' for state,n in states.items()) or 'Unknown (no IMD)'; name=str(folder.relative_to(root)) or '.'; item=tree.insert('','end',text=name,values=(exts.get('.scp',0),exts.get('.imd',0),imgs,label)); records[item]=(folder,exts,size,reports)
                    summary.set(f'{root}\n{len(rows):,} media folders • {counts[".scp"]:,} SCP • {counts[".imd"]:,} IMD • {counts[".img"]+counts[".ima"]:,} IMG/IMA • {total/1024/1024:,.1f} MiB stored\n{complete:,} folders contain all three artifact types (not proof of matched or complete captures).\nIMD files: '+('; '.join(f'{n:,} {state}' for state,n in health.items()) or 'none')); status.set(('Stopped — partial results' if cancel.is_set() else 'Scan finished')+f' • {len(errors)} inventory errors'); stop.configure(state='disabled'); return
        except queue.Empty: pass
        w.after(80,drain)
    def close(): cancel.set(); w.destroy()
    stop=app.btn(row,'Stop',cancel.set); app.btn(row,'Folder report…',report); app.btn(row,'Scan errors…',lambda:show_text(w,'Inventory errors','\n'.join(scan_errors) or 'No inventory errors reported. IMD parse failures appear in folder reports.')); app.btn(row,'Close',close); tree.bind('<Double-1>',lambda e:report()); w.protocol('WM_DELETE_WINDOW',close); threading.Thread(target=worker,daemon=True).start(); w.after(80,drain)
