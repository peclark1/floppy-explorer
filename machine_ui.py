"""Simple machine profiles and multi-disk launch UI."""
import tkinter as tk
from tkinter import ttk,filedialog,messagebox
from pathlib import Path
from machine_profiles import MACHINES,recommend,build_profile
from groups import group_title, natural_key
from boot_ui import library_picker
from dialog_layout import dialog_layout
from emulator_profiles import ExternalSession
from emulator_ui import box86_dialog

def machine_dialog(app):
    if app.session or not app.current: return
    w=tk.Toplevel(app.win); w.title('Historical machine profiles'); w.transient(app.win); w.grab_set(); frame, footer=dialog_layout(w)
    source=app.current; state=app.state.setdefault('machine_templates',{}); saved=state.get(str(source),{})
    ttk.Label(frame,text=recommend(source,getattr(app.fs,'format_name','')),wraplength=800).pack(anchor='w',pady=5)
    row=ttk.Frame(frame); row.pack(fill='x'); app.btn(row,'Use existing 86Box VM…',lambda:(w.destroy(),box86_dialog(app)))
    ttk.Label(frame,text='Machine template').pack(anchor='w'); choice=tk.StringVar(value=saved.get('name','Altos 586 (MAME, experimental)' if 'xenix' in str(source).casefold() else next(iter(MACHINES)))); combo=ttk.Combobox(frame,textvariable=choice,values=list(MACHINES),state='readonly'); combo.pack(fill='x'); note=tk.StringVar(); ttk.Label(frame,textvariable=note,wraplength=800).pack(anchor='w',pady=5)
    exe=tk.StringVar(value=saved.get('exe','')); rom=tk.StringVar(value=saved.get('rompath','')); workspace=tk.StringVar(value=saved.get('workspace','')); boot=tk.BooleanVar(value=saved.get('boot',False)); preserve=tk.BooleanVar(value=True)
    def field(label,var,directory=False):
        ttk.Label(frame,text=label).pack(anchor='w'); r=ttk.Frame(frame); r.pack(fill='x',pady=(0,4)); entry=ttk.Entry(r,textvariable=var); entry.pack(side='left',fill='x',expand=True)
        def browse():
            p=(filedialog.askdirectory if directory else filedialog.askopenfilename)(parent=w)
            if p: var.set(p)
        b=app.btn(r,'Browse…',browse); return entry,b
    field('Emulator executable (blank = PATH)',exe); rom_widgets=field('MAME ROM directory (optional; required if not on configured ROM path)',rom,True); ws_widgets=field('MAME persistent settings / NVRAM directory (optional, outside archive)',workspace,True)
    library = tk.BooleanVar(w, value=saved.get('library', False))
    ttk.Checkbutton(frame, text='Boot from library in drive 1', variable=library).pack(anchor='w')
    pickers = {}
    for kind in ('MAME', 'SIMH'):
        pickers[kind] = library_picker(app, frame, kind, saved.get('boot_disk'))
    boot_box=ttk.Checkbutton(frame,text='SIMH: issue boot command automatically (only for a compatible system disk)',variable=boot); boot_box.pack(anchor='w'); ttk.Checkbutton(frame,text='Offer to save modified floppy copies',variable=preserve).pack(anchor='w')
    ttk.Label(frame,text='Disk images in drive order (first image is the startup disk)').pack(anchor='w'); listing=tk.Listbox(frame,height=4); listing.pack(fill='both',expand=True); images=[source]; listing.insert('end',str(source))
    def update(*_):
        kind,target,n,help=MACHINES[choice.get()]; note.set(f'{help} Maximum {n} image(s).'); stateval='normal' if kind=='MAME' else 'disabled'
        for a in rom_widgets+ws_widgets: a.configure(state=stateval)
        boot_box.configure(state='normal' if kind=='SIMH' else 'disabled')
        for field, _ in pickers.values():
            field.pack_forget()
        pickers[kind][0].pack(fill='x', before=boot_box)
    combo.bind('<<ComboboxSelected>>',update); update()
    def add():
        if len(images)>=MACHINES[choice.get()][2]: return messagebox.showinfo('Machine profile','Maximum disk count reached.',parent=w)
        p=filedialog.askopenfilename(parent=w,initialdir=source.parent,filetypes=[('Disk images','*.img *.ima *.imd *.dsk *.td0 *.scp *.86f'),('All files','*')])
        if p: images.append(Path(p)); listing.insert('end',p)
    def remove():
        s=listing.curselection()
        if s and s[0]>0: images.pop(s[0]); listing.delete(s[0])
    def add_package():
        available=app.catalog_data['groups']
        if not available: return messagebox.showinfo('Packages','Create a software package in Archive management first.',parent=w)
        names=sorted(available,key=lambda key:natural_key(available[key]['name'])); q=tk.Toplevel(w); q.title('Choose package'); q.transient(w); q.grab_set(); lst=tk.Listbox(q,width=55,height=9); lst.pack(fill='both',expand=True,padx=8,pady=8)
        for n in names: lst.insert('end',group_title(available[n]))
        def select():
            sel=lst.curselection()
            if not sel: return
            pkg=available[names[sel[0]]]
            try:
                candidates=[app.collection.path(member['path']) for member in pkg['members'] if member['path']]
                candidates=[p for p in candidates if p!=source and p not in images and p.is_file()]
                limit=MACHINES[choice.get()][2]-len(images)
                if limit<1: raise ValueError('No free drives for this machine profile')
                if len(candidates)>limit: messagebox.showinfo('Package disks',f'Only the first {limit} additional available volumes will be assigned. For later disks, create separate working copies before swapping media; never mount originals.',parent=q)
                for p in candidates[:limit]: images.append(p); listing.insert('end',str(p))
                q.destroy(); w.grab_set()
            except ValueError as e: messagebox.showerror('Package disks',str(e),parent=q)
        ttk.Button(q,text='Add available volumes',command=select).pack(pady=5); q.protocol('WM_DELETE_WINDOW',lambda:(q.destroy(),w.grab_set()))
    row=ttk.Frame(frame); row.pack(fill='x'); app.btn(row,'Add disk…',add); app.btn(row,'Add package volumes…',add_package); app.btn(row,'Remove',remove)
    def launch(run=True):
        sess=None
        try:
            kind,target,_,_=MACHINES[choice.get()]
            identifier = None
            drives = list(images)
            if library.get():
                identifier, entry, master = pickers[kind][1]()
                if kind == 'SIMH' and choice.get() not in entry['compatible']:
                    raise ValueError('For SIMH, list the exact AltairZ80 controller profile in the boot disk’s compatible profiles.')
                drives.insert(0, master)
            p=build_profile(choice.get(),len(drives),exe.get().strip(),rom.get().strip(),workspace.get().strip(),
                            boot.get() or library.get())
            if run:
                sess=ExternalSession(drives,p,app.root); app.before=[app.digest_file(x) for x in sess.copies] if preserve.get() else []; sess.launch(); app.session=sess; app.preserve=preserve.get()
            state[str(source)]={'name':choice.get(),'exe':exe.get(),'rompath':rom.get(),'workspace':workspace.get(),'boot':boot.get(),'library':library.get(),'boot_disk':identifier}; app.save_state()
            if run: app.status.set(p['kind']+' running — close it to return here'); app.win.after(400,app.poll)
            w.destroy()
        except (OSError,ValueError) as e:
            if sess: sess.cleanup()
            messagebox.showerror('Machine profile',str(e),parent=w)
    row=footer; app.btn(row,'Launch',launch); app.btn(row,'Save profile',lambda:launch(False)); app.btn(row,'Cancel',w.destroy); return w
