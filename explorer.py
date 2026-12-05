#!/usr/bin/env python3
"""Floppy Archive Explorer: a separate, preservation-first desktop utility."""
import argparse, hashlib, json, os, shutil, subprocess, tempfile, tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from fat12 import FAT12
from session import Session, emulator, exclusive_copy

HOME=Path.home()
DEFAULT=HOME/'floppy-archives'/'IBM'
STATE=Path(os.environ.get('XDG_CONFIG_HOME',HOME/'.config'))/'floppy-archive-explorer'/'state.json'
WORK=Path(os.environ.get('XDG_DATA_HOME',HOME/'.local/share'))/'floppy-archive-explorer'/'dosbox-c'

def load_state():
    try: return json.loads(STATE.read_text())
    except (OSError,ValueError): return {}

def digest(p):
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def discover(root):
    return sorted((p for p in root.rglob('*') if p.is_file() and p.suffix.lower() in ('.img','.ima')),key=lambda p:str(p).casefold()) if root.is_dir() else []

class App:
    def __init__(self, win, root=None, initial=None):
        self.win=win; self.state=load_state(); self.root=Path(root or self.state.get('root',DEFAULT)).expanduser().resolve(); self.external=[]; self.images=[]; self.current=None; self.fs=None; self.entries=[]; self.session=None; self.note_id=None; self.note_dirty=False; self.archive_ids={}; self.file_ids={}
        self.search=tk.StringVar(); self.filter=tk.StringVar(value='All disks'); self.status=tk.StringVar(value='Ready'); self.path_text=tk.StringVar(value=str(self.root)); self.details=tk.StringVar(); self.fav_text=tk.StringVar(value='☆ Favorite'); self.save_changes=tk.BooleanVar(value=False)
        win.title('Floppy Archive Explorer'); win.geometry('1180x760'); win.minsize(850,560); win.protocol('WM_DELETE_WINDOW',self.close)
        style=ttk.Style(win); style.configure('Title.TLabel',font=('TkDefaultFont',17,'bold')); style.configure('Sub.TLabel',font=('TkDefaultFont',11,'bold')); style.configure('Treeview',rowheight=26)
        top=ttk.Frame(win,padding=(14,10)); top.pack(fill='x'); ttk.Label(top,text='Floppy Archive Explorer',style='Title.TLabel').pack(side='left'); ttk.Label(top,text='Read-only archive browsing • disposable DOSBox images').pack(side='right')
        bar=ttk.Frame(win,padding=(14,0,14,10)); bar.pack(fill='x'); ttk.Label(bar,text='Archive:').pack(side='left'); ttk.Entry(bar,textvariable=self.path_text,state='readonly').pack(side='left',fill='x',expand=True,padx=6); self.btn(bar,'Change root',self.choose_root); self.btn(bar,'Open IMG…',self.open_image); self.btn(bar,'Refresh',self.refresh)
        panes=ttk.Panedwindow(win,orient='horizontal'); panes.pack(fill='both',expand=True,padx=14)
        left=ttk.Frame(panes,padding=(0,0,8,0)); right=ttk.Frame(panes,padding=(8,0,0,0)); panes.add(left,weight=1); panes.add(right,weight=2)
        ttk.Label(left,text='Archived disk images',style='Sub.TLabel').pack(anchor='w'); q=ttk.Frame(left); q.pack(fill='x',pady=6); ttk.Entry(q,textvariable=self.search).pack(side='left',fill='x',expand=True); combo=ttk.Combobox(q,textvariable=self.filter,values=('All disks','Favorites','Recent'),state='readonly',width=11); combo.pack(side='left',padx=(5,0)); combo.bind('<<ComboboxSelected>>',lambda e:self.populate()); self.search.trace_add('write',lambda *_:self.populate())
        self.disks=self.tree(left,('size',),('Size',),('Disk / image',)); self.disks.column('#0',width=280); self.disks.column('size',width=80,anchor='e'); self.disks.bind('<<TreeviewSelect>>',self.select_disk); self.disks.bind('<Double-1>',lambda e:self.launch_dialog() if self.disks.identify_row(e.y) else None)
        a=ttk.Frame(left); a.pack(fill='x',pady=6); ttk.Button(a,textvariable=self.fav_text,command=self.favorite).pack(side='left'); self.btn(a,'Open folder',self.open_folder)
        ttk.Label(right,textvariable=self.details,wraplength=650,justify='left').pack(anchor='w',fill='x',pady=(0,8))
        actions=ttk.Frame(right); actions.pack(fill='x',pady=(0,7)); self.btn(actions,'Launch DOSBox…',self.launch_dialog); self.btn(actions,'Quick launch',self.quick); self.btn(actions,'SHA-256',self.checksum); self.btn(actions,'C: workspace',lambda:self.open_path(WORK,create=True))
        tabs=ttk.Notebook(right); tabs.pack(fill='both',expand=True); contents=ttk.Frame(tabs,padding=8); notes=ttk.Frame(tabs,padding=8); tabs.add(contents,text='Disk contents'); tabs.add(notes,text='Archive notes')
        self.preview_status=tk.StringVar(value='Select a disk to browse'); ttk.Label(contents,textvariable=self.preview_status,wraplength=640).pack(anchor='w',pady=(0,6)); self.files=self.tree(contents,('size','type'),('Bytes','Type'),('Filename',)); self.files.column('#0',width=290); self.files.column('size',width=100,anchor='e'); self.files.column('type',width=80); self.files.bind('<Double-1>',lambda e:self.preview())
        f=ttk.Frame(contents); f.pack(fill='x',pady=(6,0)); self.btn(f,'View text',lambda:self.preview('text')); self.btn(f,'View hex',lambda:self.preview('hex')); self.btn(f,'Extract selected',lambda:self.extract(False)); self.btn(f,'Extract all',lambda:self.extract(True))
        ttk.Label(notes,text='Notes are stored separately from the archive.').pack(anchor='w'); self.notes=tk.Text(notes,wrap='word',undo=True,height=10); self.notes.pack(fill='both',expand=True,pady=6); self.notes.bind('<<Modified>>',self.note_changed); ttk.Button(notes,text='Save notes',command=self.save_note).pack(anchor='e')
        foot=ttk.Frame(win,padding=(14,8)); foot.pack(fill='x'); ttk.Label(foot,textvariable=self.status).pack(side='left'); ttk.Label(foot,text='Original images are never mounted in DOSBox').pack(side='right')
        if initial: self.external.append(Path(initial).expanduser().resolve())
        self.refresh(prefer=Path(initial).expanduser().resolve() if initial else None)
        win.bind('<F5>',lambda e:self.refresh()); win.bind('<Control-f>',lambda e:q.winfo_children()[0].focus_set())
    def btn(self,parent,text,cmd):
        b=ttk.Button(parent,text=text,command=cmd); b.pack(side='left',padx=(0,5)); return b
    def tree(self,parent,columns,headers,first):
        frame=ttk.Frame(parent); frame.pack(fill='both',expand=True); tree=ttk.Treeview(frame,columns=columns,selectmode='browse'); tree.heading('#0',text=first[0]);
        for c,h in zip(columns,headers): tree.heading(c,text=h)
        scroll=ttk.Scrollbar(frame,orient='vertical',command=tree.yview); tree.configure(yscrollcommand=scroll.set); scroll.pack(side='right',fill='y'); tree.pack(side='left',fill='both',expand=True); return tree
    def save_state(self):
        self.state['root']=str(self.root)
        try:
            STATE.parent.mkdir(parents=True,exist_ok=True); tmp=STATE.with_suffix('.tmp'); tmp.write_text(json.dumps(self.state,indent=2)); tmp.replace(STATE)
        except OSError as e: self.status.set('Could not save preferences: '+str(e))
    def note_changed(self,event=None):
        if self.notes.edit_modified(): self.note_dirty=True; self.notes.edit_modified(False)
    def save_note(self):
        if self.note_id:
            value=self.notes.get('1.0','end-1c'); notes=self.state.setdefault('notes',{})
            if value!=notes.get(self.note_id,''):
                notes[self.note_id]=value; self.save_state()
            self.note_dirty=False
    def choose_root(self):
        p=filedialog.askdirectory(initialdir=self.root if self.root.exists() else HOME,parent=self.win)
        if p: self.root=Path(p).resolve(); self.path_text.set(str(self.root)); self.save_state(); self.refresh()
    def open_image(self):
        p=self.pick();
        if p: self.external.append(p); self.search.set(''); self.filter.set('All disks'); self.refresh(prefer=p)
    def pick(self):
        p=filedialog.askopenfilename(parent=self.win,initialdir=self.current.parent if self.current else (self.root if self.root.exists() else HOME),filetypes=[('Floppy images','*.img *.ima *.IMG *.IMA'),('All files','*')]); return Path(p).resolve() if p else None
    def refresh(self,prefer=None):
        try:
            self.images=list(dict.fromkeys(discover(self.root)+[p for p in self.external if p.is_file()])); self.populate(prefer)
            selected=self.disks.selection()
            if selected: self.show_disk(self.archive_ids[selected[0]])
        except OSError as e: self.error(e)
    def populate(self,prefer=None):
        if not hasattr(self,'disks'): return
        prefer=prefer or self.current; self.disks.delete(*self.disks.get_children()); self.archive_ids={}; fav=self.state.get('favorites',[]); recent=self.state.get('recent',[]); query=self.search.get().casefold(); mode=self.filter.get(); images=self.images
        if mode=='Recent': images=sorted((p for p in images if str(p) in recent),key=lambda p:recent.index(str(p)))
        for p in images:
            name=str(p.relative_to(self.root)) if p.is_relative_to(self.root) else str(p)
            if query not in name.casefold() or (mode=='Favorites' and str(p) not in fav): continue
            try: size=p.stat().st_size
            except OSError: continue
            item=self.disks.insert('','end',text=('★ ' if str(p) in fav else '')+name,values=(f'{size/1024:g} KiB',)); self.archive_ids[item]=p
            if p==prefer: self.disks.selection_set(item); self.disks.see(item)
        if not self.disks.selection() and self.disks.get_children(): self.disks.selection_set(self.disks.get_children()[0])
        if not self.disks.selection(): self.show_disk(None)
        self.status.set(f'{len(self.archive_ids)} shown / {len(self.images)} images discovered')
    def select_disk(self,event=None):
        sel=self.disks.selection(); p=self.archive_ids.get(sel[0]) if sel else None
        if p!=self.current: self.show_disk(p)
    def show_disk(self,p):
        self.save_note(); self.current=p; self.fs=None; self.entries=[]; self.file_ids={}; self.files.delete(*self.files.get_children()); self.note_id=str(p) if p else None; self.notes.delete('1.0','end'); self.notes.insert('1.0',self.state.get('notes',{}).get(self.note_id,'')); self.notes.edit_modified(False); self.note_dirty=False
        self.fav_text.set('★ Favorite' if str(p) in self.state.get('favorites',[]) else '☆ Favorite')
        if not p: self.details.set('No disk selected'); self.preview_status.set('Select a disk image'); return
        try:
            siblings=list(p.parent.iterdir()); formats='  '.join(f'{ext.upper()}: {sum(x.is_file() and x.suffix.lower()=="."+ext for x in siblings)}' for ext in ('scp','imd','img','ima')); info=f'{p.name}  •  {p.stat().st_size:,} bytes\nFiles in archive folder: {formats}'
            self.fs=FAT12(p); self.entries=list(self.fs.walk()); parents={'':''}
            for e in self.entries:
                parent=e.path.rpartition('/')[0]; item=self.files.insert(parents[parent],'end',text=e.name,values=('' if e.directory else f'{e.size:,}','Folder' if e.directory else 'File')); self.file_ids[item]=e
                if e.directory: parents[e.path]=item
            self.details.set(info+f'\nFAT12 • {self.fs.heads} heads • {self.fs.spt} sectors/track'+(f' • Volume: {self.fs.label}' if self.fs.label else ''))
            self.preview_status.set(f'{sum(not e.directory for e in self.entries)} files'+(' • WARNING: FAT copies differ; preview uses first FAT' if self.fs.fat_mismatch else ''))
        except (OSError,ValueError) as e:
            self.fs=None; self.entries=[]; self.files.delete(*self.files.get_children()); self.file_ids={}; self.details.set(locals().get('info',str(p))); self.preview_status.set('Preview unavailable: '+str(e)+'. The disk can still be tried in DOSBox.')
    def selected_file(self):
        s=self.files.selection(); return self.file_ids.get(s[0]) if s else None
    def preview(self,mode=None):
        e=self.selected_file()
        if not e or e.directory or not self.fs: return
        try: data=self.fs.read(e); sample=data[:65536]; mode=mode or ('hex' if b'\0' in sample else 'text'); content=sample.decode('cp437',errors='replace').replace('\r\n','\n').replace('\r','\n') if mode=='text' else '\n'.join(f'{i:06X}  '+ ' '.join(f'{v:02X}' for v in sample[i:i+16]).ljust(47)+'  '+''.join(chr(v) if 32<=v<127 else '.' for v in sample[i:i+16]) for i in range(0,len(sample),16)); w=tk.Toplevel(self.win); w.title(e.path+' — '+mode); w.geometry('850x580'); ttk.Label(w,text=f'{e.size:,} bytes'+(' — preview limited to first 64 KiB' if len(data)>len(sample) else '')).pack(anchor='w'); t=tk.Text(w,wrap='none',font='TkFixedFont'); sy=ttk.Scrollbar(w,command=t.yview); sx=ttk.Scrollbar(w,orient='horizontal',command=t.xview); t.configure(yscrollcommand=sy.set,xscrollcommand=sx.set); sx.pack(side='bottom',fill='x'); sy.pack(side='right',fill='y'); t.pack(fill='both',expand=True); t.insert('1.0',content); t.configure(state='disabled')
        except (OSError,ValueError) as exc: self.error(exc)
    def extract(self,all_files):
        if not self.fs: return
        e=self.selected_file(); entries=self.entries if all_files else ([x for x in self.entries if x.path==e.path or x.path.startswith(e.path+'/')] if e else [])
        if not entries: return
        parent=filedialog.askdirectory(parent=self.win,initialdir=HOME,title='Choose parent for new extraction folder')
        if not parent: return
        dest=None
        try:
            dest=Path(tempfile.mkdtemp(prefix=self.current.stem+'-extracted-',dir=parent)); self.fs.extract(entries,dest); self.status.set('Extracted to '+str(dest)); self.open_path(dest)
        except (OSError,ValueError) as exc: self.error(str(exc)+(f'\nPartial extraction retained at {dest}' if dest else ''))
    def favorite(self):
        if not self.current: return
        fav=self.state.setdefault('favorites',[]); key=str(self.current); fav.remove(key) if key in fav else fav.append(key); self.save_state(); self.fav_text.set('★ Favorite' if key in fav else '☆ Favorite'); self.populate()
    def open_path(self,p,create=False):
        try:
            if create: p.mkdir(parents=True,exist_ok=True)
            subprocess.Popen(['xdg-open',str(p)])
        except OSError as e: self.error(e)
    def open_folder(self):
        if self.current: self.open_path(self.current.parent)
    def checksum(self):
        if not self.current: return
        try:
            result=digest(self.current); key=str(self.current); old=self.state.setdefault('checksums',{}).get(key); msg='First local baseline saved' if not old else ('Matches saved baseline' if result==old else 'WARNING: differs from saved baseline');
            if not old: self.state['checksums'][key]=result; self.save_state()
            messagebox.showinfo('SHA-256',msg+'\n\n'+result,parent=self.win)
        except OSError as e: self.error(e)
    def quick(self):
        if self.current: self.start([self.current],None,False,False,'auto','svga_s3',False)
    def launch_dialog(self):
        if not self.current or self.session: return
        win=tk.Toplevel(self.win); win.title('Configure DOSBox session'); win.transient(self.win); win.grab_set(); win.geometry('660x490'); frame=ttk.Frame(win,padding=14); frame.pack(fill='both',expand=True); images=[self.current]; b=[None]; boot=tk.BooleanVar(); workspace=tk.BooleanVar(value=True); preserve=tk.BooleanVar(); cycles=tk.StringVar(value='auto'); machine=tk.StringVar(value='svga_s3'); btext=tk.StringVar(value='None')
        ttk.Label(frame,text='Drive A: / boot disk queue',style='Sub.TLabel').pack(anchor='w'); queue=tk.Listbox(frame,height=5); queue.pack(fill='x',pady=5); queue.insert('end',str(self.current)); buttons=ttk.Frame(frame); buttons.pack(fill='x')
        def add():
            p=self.pick()
            if p: images.append(p); queue.insert('end',str(p))
        def remove():
            s=queue.curselection()
            if s and s[0]>0: images.pop(s[0]); queue.delete(s[0])
        self.btn(buttons,'Add swap disk…',add); self.btn(buttons,'Remove',remove)
        row=ttk.Frame(frame); row.pack(fill='x',pady=8); ttk.Label(row,text='Drive B:').pack(side='left'); ttk.Label(row,textvariable=btext).pack(side='left',fill='x',expand=True)
        def set_b():
            p=self.pick()
            if p: b[0]=p; btext.set(p.name)
        def clear_b(): b[0]=None; btext.set('None')
        self.btn(row,'Choose…',set_b); self.btn(row,'Clear',clear_b)
        ttk.Checkbutton(frame,text='Boot from A: (no host-folder C: in boot mode)',variable=boot).pack(anchor='w'); ttk.Checkbutton(frame,text='Mount dedicated persistent C: workspace (normal mode)',variable=workspace).pack(anchor='w'); ttk.Checkbutton(frame,text='Offer to save changed working images when DOSBox closes',variable=preserve).pack(anchor='w')
        row=ttk.Frame(frame); row.pack(fill='x',pady=10); ttk.Label(row,text='CPU cycles:').pack(side='left'); ttk.Combobox(row,textvariable=cycles,values=('auto','max','300','1000','3000','10000','30000'),state='readonly',width=10).pack(side='left',padx=6); ttk.Label(row,text='Machine:').pack(side='left'); ttk.Combobox(row,textvariable=machine,values=('svga_s3','vgaonly','ega','cga','hercules','tandy','pcjr'),state='readonly',width=12).pack(side='left',padx=6)
        ttk.Label(frame,text='Ctrl+F4 swaps queued disks in supported emulators. Classic DOSBox: use A:/B: or boot queue. Originals are copied, never mounted. C: is writable; use only disposable or backed-up files there.',wraplength=600).pack(anchor='w',pady=6)
        def go():
            if self.start(images,b[0],boot.get(),workspace.get(),cycles.get(),machine.get(),preserve.get()): win.destroy()
        ttk.Button(frame,text='Launch DOSBox',command=go).pack(side='right'); ttk.Button(frame,text='Cancel',command=win.destroy).pack(side='right',padx=6)
    def start(self,images,b,boot,workspace,cycles,machine,preserve):
        if self.session: self.status.set('A DOSBox session is already running'); return False
        s=None
        try:
            # Never mount an archive directory as C:, even if the archive root was changed.
            if workspace and (WORK.resolve().is_relative_to(self.root) or self.root.is_relative_to(WORK.resolve()) or any(Path(p).resolve().is_relative_to(WORK.resolve()) for p in images+([b] if b else []))): raise ValueError('C: workspace overlaps an archive location; disable C: for this session')
            s=Session(images,b,WORK if workspace else None,boot,cycles,machine); self.before=[digest(p) for p in s.copies] if preserve else []; s.launch(); self.session=s; self.preserve=preserve; recent=self.state.setdefault('recent',[])
            for p in reversed(s.sources):
                key=str(p)
                if key in recent: recent.remove(key)
                recent.insert(0,key)
            del recent[50:]; self.save_state(); self.status.set('DOSBox running — close DOSBox to return here'); self.win.after(400,self.poll); return True
        except (OSError,ValueError) as e:
            if s: s.cleanup()
            self.error(e); return False
    def poll(self):
        s=self.session
        if not s: return
        code=s.process.poll()
        if code is None: self.win.after(400,self.poll); return
        try:
            if self.preserve:
                for src,p,old in zip(s.sources,s.copies,self.before):
                    if digest(p)==old: continue
                    target=filedialog.asksaveasfilename(parent=self.win,initialdir=HOME,initialfile=Path(src).stem+'-working.img',defaultextension='.img',title='Save modified working copy (Cancel to discard)')
                    if target:
                        try:
                            target=Path(target).resolve();
                            if target.is_relative_to(self.root): raise ValueError('Save working copies outside the archive root')
                            exclusive_copy(p,target)
                        except (OSError,ValueError) as e: self.error(e)
        except OSError as e: self.error(e)
        finally: s.cleanup(); self.session=None; self.status.set(f'DOSBox exited ({code}); temporary images removed'); self.win.lift()
    def error(self,e): messagebox.showerror('Floppy Archive Explorer',str(e),parent=self.win)
    def close(self):
        if self.session: messagebox.showinfo('DOSBox running','Exit DOSBox first so its temporary copies can be cleaned up.',parent=self.win); return
        self.save_note(); self.save_state(); self.win.destroy()

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('image',nargs='?'); p.add_argument('--root'); a=p.parse_args(); win=tk.Tk(); App(win,a.root,a.image); win.mainloop()
if __name__=='__main__': main()
