"""Saved per-disk emulator associations and launch dialog."""
import json, os
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from emulator_profiles import KINDS, DEFAULTS, ExternalSession, validate_profile

def external_dialog(app):
    if app.session: return
    first=app.current
    if not first:
        selected=filedialog.askopenfilename(parent=app.win,initialdir=app.root,filetypes=[('Disk images','*.img *.ima *.imd *.dsk *.86f *.scp *.td0'),('All files','*')]);
        if not selected: return
        first=Path(selected)
    dlg=tk.Toplevel(app.win); dlg.title('Launch with another emulator'); dlg.transient(app.win); dlg.grab_set(); dlg.geometry('790x740')
    frame=ttk.Frame(dlg,padding=14); frame.pack(fill='both',expand=True)
    key=str(first); profiles=app.state.setdefault('external_profiles',{}); per_disk=app.state.setdefault('external_disk_profiles',{}); saved=app.state.setdefault('emulator_associations',{}).get(key,app.disk_record(first).get('emulator','MAME'))
    if saved=='86Box': saved='MAME'
    kind=tk.StringVar(value=saved if saved in KINDS else 'MAME'); exe=tk.StringVar(); args=tk.StringVar(); preserve=tk.BooleanVar(value=True); vm_dir=tk.StringVar()
    row=ttk.Frame(frame); row.pack(fill='x'); ttk.Label(row,text='Emulator:').pack(side='left'); combo=ttk.Combobox(row,textvariable=kind,values=KINDS,state='readonly'); combo.pack(side='left',padx=8)
    ttk.Label(frame,text='Executable (blank = search PATH)').pack(anchor='w',pady=(10,0)); row=ttk.Frame(frame); row.pack(fill='x'); ttk.Entry(row,textvariable=exe).pack(side='left',fill='x',expand=True)
    def choose():
        p=filedialog.askopenfilename(parent=dlg,title='Choose emulator executable')
        if p: exe.set(p)
    app.btn(row,'Browse…',choose)
    ttk.Label(frame,text='Arguments as a JSON array (one string per argument):').pack(anchor='w',pady=(10,0)); ttk.Entry(frame,textvariable=args).pack(fill='x')
    ttk.Label(frame,text='86Box VM directory (optional; existing separate VM, blank = disposable VM):').pack(anchor='w',pady=(8,0)); vmrow=ttk.Frame(frame); vmrow.pack(fill='x'); ttk.Entry(vmrow,textvariable=vm_dir).pack(side='left',fill='x',expand=True)
    def choose_vm():
        p=filedialog.askdirectory(parent=dlg,title='Choose a separate 86Box VM directory')
        if p: vm_dir.set(p)
    app.btn(vmrow,'Browse…',choose_vm)
    ttk.Label(frame,text='SIMH startup commands (only used for SIMH):').pack(anchor='w',pady=(10,0)); script=tk.Text(frame,height=5,wrap='none'); script.pack(fill='x')
    hint=tk.StringVar(); ttk.Label(frame,textvariable=hint,wraplength=720).pack(anchor='w',pady=6)
    def load(*_):
        if kind.get()=='86Box' and app.current:
            dlg.destroy(); box86_dialog(app); return
        p=per_disk.get(key,{}).get(kind.get(),profiles.get(kind.get(),{})); vm_dir.set(p.get('vm_dir','')); exe.set(p.get('exe','')); args.set(json.dumps(p.get('args',DEFAULTS[kind.get()]))); script.delete('1.0','end'); script.insert('1.0',p.get('script','set cpu z80\nattach dsk0 {disk1}\n; boot dsk0'))
        hint.set({'MAME':'Example IBM AT machine only. Choose the correct machine, media switch, ROM path and controller. MAME ROMs are not included.', '86Box':'Starts a fresh isolated VM. Configure machine and insert the working disk copies manually; disable Check BPB for non-DOS disks. ROMs are not included. With a blank VM directory, settings and virtual disks are discarded. Choose a dedicated existing VM folder for persistent XENIX installations; never mount archive originals there.', 'SIMH':'Example AltairZ80 commands only; choose the correct simulator/controller and disk format. Uncomment boot only when appropriate. Uses an interactive terminal.', 'Custom':'Use a trusted foreground executable, not a shell or detached launcher. Do not add original archive paths to custom arguments.'}[kind.get()])
    combo.bind('<<ComboboxSelected>>',load); load()
    ttk.Label(frame,text='Working images (up to four; add an IMD or other disk format if supported by the emulator):').pack(anchor='w'); listing=tk.Listbox(frame,height=4); listing.pack(fill='x'); images=[first]; listing.insert('end',str(first))
    def add(replace=False):
        p=filedialog.askopenfilename(parent=dlg,initialdir=first.parent,filetypes=[('Disk images','*.img *.ima *.imd *.dsk *.86f *.scp *.td0'),('All files','*')]);
        if not p: return
        if replace: images[0]=Path(p); listing.delete(0); listing.insert(0,p)
        elif len(images)<4: images.append(Path(p)); listing.insert('end',p)
    def remove():
        s=listing.curselection()
        if s and s[0]>0: images.pop(s[0]); listing.delete(s[0])
    row=ttk.Frame(frame); row.pack(fill='x',pady=4); app.btn(row,'Replace disk 1…',lambda:add(True)); app.btn(row,'Add disk…',add); app.btn(row,'Remove',remove)
    ttk.Label(frame,text='Placeholders: {disk1} … {disk4}, {session}, {script}. Only copies are passed by the launcher. Emulators and custom scripts are not sandboxed.',wraplength=720).pack(anchor='w',pady=6)
    ttk.Checkbutton(frame,text='Offer to save modified working disk images when emulator exits',variable=preserve).pack(anchor='w')
    def launch():
        session=None
        try:
            p=validate_profile({'kind':kind.get(),'exe':exe.get().strip(),'args':json.loads(args.get()),'script':script.get('1.0','end-1c'),'vm_dir':vm_dir.get().strip()})
            session=ExternalSession(images,p,app.root)
            if kind.get()=='86Box':
                dlg.clipboard_clear(); dlg.clipboard_append(str(session.root)); dlg.update_idletasks()
                messagebox.showinfo('Working disks',session.hint+'\n\n'+ '\n'.join(map(str,session.copies))+'\n\nWorking directory copied to clipboard. Mount these copies, not original images. Exit 86Box to remove the temporary copies.',parent=dlg)
            app.before=[app.digest_file(x) for x in session.copies] if preserve.get() else []
            session.launch(); app.session=session; app.preserve=preserve.get(); profiles[kind.get()]=p; per_disk.setdefault(key,{})[kind.get()]=p; app.state.setdefault('emulator_associations',{})[key]=kind.get(); app.remember_emulator(first,kind.get())
            app.save_state(); app.status.set(kind.get()+' running — close it to return here'); app.win.after(400,app.poll); dlg.destroy()
        except (OSError,ValueError) as e:
            if session: session.cleanup()
            messagebox.showerror('Launch failed',str(e),parent=dlg)
    # Remember a profile without running it.
    def save():
        try:
            p=validate_profile({'kind':kind.get(),'exe':exe.get().strip(),'args':json.loads(args.get()),'script':script.get('1.0','end-1c'),'vm_dir':vm_dir.get().strip()}); profiles[kind.get()]=p; per_disk.setdefault(key,{})[kind.get()]=p; app.state.setdefault('emulator_associations',{})[key]=kind.get(); app.remember_emulator(first,kind.get()); app.save_state(); dlg.destroy()
        except ValueError as e: messagebox.showerror('Profile',str(e),parent=dlg)
    ttk.Button(frame,text='Launch',command=launch).pack(side='right'); ttk.Button(frame,text='Save profile',command=save).pack(side='right',padx=6); ttk.Button(frame,text='Cancel',command=dlg.destroy).pack(side='right')

# The everyday 86Box workflow is deliberately separate from advanced launch arguments.
def box86_start(app, images, profile, preserve=True, parent=None):
    if app.session: return False
    session=None
    try:
        session=ExternalSession(images,profile,app.root)
        app.before=[app.digest_file(p) for p in session.copies] if preserve else []
        session.launch()
    except (OSError,ValueError) as e:
        if session:
            try: session.cleanup()
            except OSError as cleanup_error: e=ValueError(f'{e}\nCleanup: {cleanup_error}')
        messagebox.showerror('86Box launch failed',str(e),parent=parent or app.win); return False
    app.session=session; app.preserve=preserve
    recent=app.state.setdefault('recent',[])
    for p in reversed(images):
        key=str(p)
        if key in recent: recent.remove(key)
        recent.insert(0,key)
    del recent[50:]
    app.save_state(); app.status.set('86Box running — close it to return here'); app.win.after(400,app.poll)
    return True


def box86_dialog(app, quick=False):
    from box86 import discover_vms, vm_directory, DRIVES, fields, read_cfg, drive_for, SECTION
    if app.session or not app.current: return
    first=app.current; key=str(first)
    profiles=app.state.setdefault('external_profiles',{}); per_disk=app.state.setdefault('external_disk_profiles',{})
    saved=per_disk.get(key,{}).get('86Box',profiles.get('86Box',{}))
    if quick and per_disk.get(key,{}).get('86Box',{}).get('auto_mount'):
        p=dict(per_disk[key]['86Box'])
        if messagebox.askokcancel('Start 86Box',f"Start {Path(p['vm_dir']).name} with {first.name} in drive A:?\n\nClose any other instance of this VM first. Only a working copy will be inserted.",parent=app.win):
            box86_start(app,[first],p,p.get('preserve',True))
        return
    dlg=tk.Toplevel(app.win); dlg.title('Launch in 86Box'); dlg.transient(app.win); dlg.grab_set(); dlg.geometry('760x510'); dlg.minsize(680,490)
    frame=ttk.Frame(dlg,padding=14); frame.pack(fill='both',expand=True)
    machines=discover_vms(); vm=tk.StringVar(); exe=tk.StringVar(value=saved.get('exe','')); preserve=tk.BooleanVar(value=saved.get('preserve',True)); bpb=tk.BooleanVar(value=saved.get('check_bpb',False)); types=[tk.StringVar(value=x) for x in saved.get('drive_types',['Auto','Auto'])[:2]]
    while len(types)<2: types.append(tk.StringVar(value='Auto'))
    images=[first,None]; labels=[tk.StringVar(value=str(first)),tk.StringVar(value='No disk')]; status=tk.StringVar()
    mapping={}
    def reload():
        mapping.clear()
        for path in machines:
            label=path.name
            if label in mapping: label=str(path)
            mapping[label]=path
        combo.configure(values=list(mapping))
    ttk.Label(frame,text='Virtual machine',style='Sub.TLabel').pack(anchor='w'); row=ttk.Frame(frame); row.pack(fill='x',pady=5); combo=ttk.Combobox(row,textvariable=vm,state='readonly'); combo.pack(side='left',fill='x',expand=True)
    def select_path(path):
        p=vm_directory(path)
        if not (p/'86box.cfg').is_file(): raise ValueError('No 86box.cfg in this folder')
        if p not in machines: machines.append(p)
        reload(); vm.set(next(k for k,v in mapping.items() if v==p)); update_status()
    def browse():
        p=filedialog.askopenfilename(parent=dlg,title='Choose 86box.cfg',initialdir=Path.home(),filetypes=[('86Box configuration','86box.cfg'),('All files','*')])
        if p:
            try: select_path(p)
            except (OSError,ValueError) as e: messagebox.showerror('VM',str(e),parent=dlg)
    app.btn(row,'Browse…',browse)
    ttk.Label(frame,text='Drive A: (startup disk)',style='Sub.TLabel').pack(anchor='w',pady=(10,0))
    def choose_disk(i):
        p=filedialog.askopenfilename(parent=dlg,initialdir=first.parent,filetypes=[('Floppy images','*.img *.ima *.imd *.dsk *.86f *.scp *.td0'),('All files','*')])
        if p: images[i]=Path(p); labels[i].set(p); update_status()
    for i in range(2):
        if i: ttk.Label(frame,text='Drive B: (optional)',style='Sub.TLabel').pack(anchor='w',pady=(12,0))
        row=ttk.Frame(frame); row.pack(fill='x',pady=3); ttk.Entry(row,textvariable=labels[i],state='readonly').pack(side='left',fill='x',expand=True); app.btn(row,'Choose…',lambda i=i:choose_disk(i))
        if i:
            def clear(): images[1]=None; labels[1].set('No disk'); update_status()
            app.btn(row,'Clear',clear)
        row=ttk.Frame(frame); row.pack(fill='x'); ttk.Label(row,text='Drive type:').pack(side='left'); c=ttk.Combobox(row,textvariable=types[i],values=list(DRIVES),state='readonly',width=25); c.pack(side='left',padx=5); c.bind('<<ComboboxSelected>>',lambda _:update_status())
    def update_status(*_):
        try:
            if vm.get() not in mapping: status.set('Choose an existing virtual machine. Create one in 86Box Manager if necessary.'); return
            data=fields(read_cfg(mapping[vm.get()]/'86box.cfg')); result=[]
            for i,p in enumerate(images,1):
                if p is None: continue
                current=data.get((SECTION.casefold(),f'fdd_{i:02d}_type'),'525_2dd'); selected=drive_for(p,current,types[i-1].get()); result.append(f'{chr(64+i)}: {next((n for n,t in DRIVES.items() if t==selected),selected)}'+(' (drive change; check guest BIOS)' if current!=selected else ''))
            status.set(' • '.join(result))
        except (OSError,ValueError) as e: status.set(str(e))
    reload(); combo.bind('<<ComboboxSelected>>',update_status)
    try:
        if saved.get('vm_dir'): select_path(saved['vm_dir'])
        elif machines: select_path(machines[0])
    except (OSError,ValueError): pass
    if not vm.get() and machines: vm.set(next(iter(mapping)))
    update_status(); ttk.Label(frame,textvariable=status,wraplength=710).pack(anchor='w',pady=5)
    ttk.Checkbutton(frame,text='Check DOS boot-sector BPB (usually leave off for non-DOS disks)',variable=bpb).pack(anchor='w'); ttk.Checkbutton(frame,text='Offer to save modified working copies when 86Box closes',variable=preserve).pack(anchor='w')
    advanced=ttk.Frame(frame); shown=tk.BooleanVar(value=False)
    def toggle():
        if shown.get(): advanced.pack(fill='x',after=advanced_toggle)
        else: advanced.pack_forget()
    advanced_toggle=ttk.Checkbutton(frame,text='Advanced: emulator executable',variable=shown,command=toggle); advanced_toggle.pack(anchor='w')
    ttk.Entry(advanced,textvariable=exe).pack(side='left',fill='x',expand=True)
    def pick_exe():
        p=filedialog.askopenfilename(parent=dlg,title='Choose 86Box executable')
        if p: exe.set(p)
    app.btn(advanced,'Browse…',pick_exe)
    ttk.Label(frame,text='Close any other instance of this VM first. Startup mounts disposable floppy copies; normal exit ejects them. VM settings and virtual hard disks are persistent. Boot order is controlled by the VM BIOS.',wraplength=700).pack(anchor='w',pady=8)
    bottom=ttk.Frame(frame); bottom.pack(side='bottom',fill='x')
    def profile():
        if vm.get() not in mapping: raise ValueError('Select an existing VM')
        return {'kind':'86Box','args':DEFAULTS['86Box'],'vm_dir':str(mapping[vm.get()]),'exe':exe.get().strip(),'auto_mount':True,'drive_types':[t.get() for t in types],'check_bpb':bpb.get(),'preserve':preserve.get()}
    def remember(p):
        profiles['86Box']=p; per_disk.setdefault(key,{})['86Box']=p; app.state.setdefault('emulator_associations',{})[key]='86Box'; app.save_state()
    def go(run):
        try:
            p=profile()
            if run and not messagebox.askokcancel('Start VM','Confirm that this VM is not running elsewhere. Its saved floppy mounts will be replaced, and its virtual hard disks will remain writable.',parent=dlg): return
            if not run or box86_start(app,[x for x in images if x is not None],p,preserve.get(),dlg): remember(p); dlg.destroy()
        except (OSError,ValueError) as e: messagebox.showerror('86Box',str(e),parent=dlg)
    ttk.Button(bottom,text='Launch 86Box',command=lambda:go(True)).pack(side='right'); ttk.Button(bottom,text='Save profile',command=lambda:go(False)).pack(side='right',padx=6); ttk.Button(bottom,text='Cancel',command=dlg.destroy).pack(side='right')
