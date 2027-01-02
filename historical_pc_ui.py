"""Era-oriented launcher for managed 86Box machines."""
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from uuid import uuid4

from boot_library import entry_path
from dialog_layout import dialog_layout, show_modal
from emulator_ui import launch_confirmation_enabled
from historical_pc import (PROFILES, MODES, DRIVE_LABELS, all_profiles, custom_profile,
    video_options, safe_root, raw_master, hardware_record, mounts_for, find_machines,
    new_machine, HistoricalSession, snapshot_machine)


STARTUPS = ('Boot selected disk', 'Boot from library', 'Boot installed hard disk')


def recommend(images):
    if not images:
        return '386'
    name = str(images[0]).casefold()
    for keyword, profile in [('pcjr','pcjr'), ('tandy','tandy'), ('windows 95','pentium'),
                             ('windows-95','pentium'), ('warp','486'), ('xenix','386')]:
        if keyword in name:
            return profile
    try:
        size = Path(images[0]).stat().st_size
        if size in (160*1024,180*1024,320*1024,360*1024): return 'xt'
        if size == 1200*1024: return 'at'
    except OSError:
        pass
    return '386'


def historical_pc_dialog(app, storage_root):
    if app.session:
        app.status.set('Close the running emulator first.')
        return
    images = list(dict.fromkeys(app.selected_disks() or ([app.current] if app.current else [])))
    images = [Path(p) for p in images]
    collection = app.collection
    protected = [app.root, collection.catalog_location, collection.boot_directory, *images]
    try:
        base = safe_root(storage_root, protected)
        if any((base/name).is_symlink() for name in ('machines','templates')):
            raise ValueError('Managed storage subdirectories must not be symbolic links.')
        machines = safe_root(base/'machines', protected)
        templates = safe_root(base/'templates', protected)
    except (ValueError, OSError) as error:
        app.error(error)
        return
    overrides = app.state.setdefault('historical_pc_profiles', {})
    operating = app.state.setdefault('historical_pc_os', {})
    associations = app.state.setdefault('historical_pc_associations', {}).setdefault(collection.id,{})
    settings = app.state.setdefault('historical_pc_settings', {})
    legacy = app.state.get('external_profiles', {}).get('86Box', {})
    association = associations.get(app.disk_key(images[0]) or str(images[0]), {}) if images else {}
    profiles = all_profiles(overrides)

    win = tk.Toplevel(app.win)
    win.title('Run historical PC — 86Box')
    body, footer = dialog_layout(win)
    form = ttk.Frame(body)
    form.pack(fill='x')
    form.columnconfigure(1, weight=1)

    def row(label, var, values, index, command=None):
        ttk.Label(form,text=label).grid(row=index,column=0,sticky='w',pady=4)
        field=ttk.Combobox(form,textvariable=var,values=values,state='readonly',width=37)
        field.grid(row=index,column=1,sticky='ew',padx=8,pady=4)
        if command: field.bind('<<ComboboxSelected>>',lambda _: command())
        return field

    chosen = tk.StringVar(win)
    os_name = tk.StringVar(win)
    mode = tk.StringVar(win,value=association.get('mode','Boot archived disk' if images else 'Persistent machine'))
    startup = tk.StringVar(win,value=association.get('startup','Boot selected disk' if images else 'Boot from library'))
    boot = tk.StringVar(win)
    master = tk.StringVar(win)
    machine = tk.StringVar(win)
    details = tk.StringVar(win)
    summary = tk.StringVar(win)
    exe = tk.StringVar(win,value=settings.get('exe',legacy.get('exe','')))
    preserve = tk.BooleanVar(win,value=True)
    profile_labels = {}
    machine_labels = {}
    boot_labels = {'(None)':None}
    for identifier, entry in sorted(app.catalog_data.get('boot_disks',{}).items(),key=lambda x:x[1]['name'].casefold()):
        if not entry['compatible'] or any(v=='86Box' or '(86Box)' in v for v in entry['compatible']):
            boot_labels[f"{entry['name']} · {entry['status']} ({identifier[:8]})"] = identifier
    seed = None

    ttk.Label(body,textvariable=summary,wraplength=570).pack(anchor='w',pady=(8,4))
    profile_field = row('Historical hardware',chosen,(),0,lambda: profile_changed())
    ttk.Button(form,text='Duplicate / customize…',command=lambda: customize()).grid(row=0,column=2,sticky='ew')
    ttk.Label(form,textvariable=details,wraplength=480,justify='left').grid(row=1,column=1,columnspan=2,sticky='w',padx=8)
    os_field=row('Operating system',os_name,(),2,lambda: load_os())
    ttk.Button(form,text='Add OS…',command=lambda: add_os()).grid(row=2,column=2,sticky='ew')
    row('Session',mode,MODES,3,lambda: refresh_mode())
    startup_field=row('Startup',startup,STARTUPS,4,lambda: refresh_mode())
    boot_field=row('Boot library',boot,tuple(boot_labels),5)
    ttk.Label(form,text='Raw HDD template').grid(row=6,column=0,sticky='w')
    ttk.Entry(form,textvariable=master,state='readonly').grid(row=6,column=1,sticky='ew',padx=8,pady=4)
    template_actions=ttk.Frame(form); template_actions.grid(row=6,column=2,sticky='ew')
    ttk.Button(template_actions,text='Choose…',command=lambda: choose_master()).pack(side='left')
    ttk.Button(template_actions,text='Clear',command=lambda: clear_master()).pack(side='left')
    ttk.Button(form,text='Save OS template',command=lambda: save_os()).grid(row=7,column=1,sticky='w',padx=8,pady=3)
    machine_field=row('Persistent machine',machine,(),8)
    ttk.Button(form,text='Create…',command=lambda: create_machine()).grid(row=8,column=2,sticky='ew')
    ttk.Button(form,text='Snapshot machine as OS template…',command=lambda: snapshot()).grid(row=9,column=1,columnspan=2,sticky='w',padx=8,pady=3)
    ttk.Label(form,text='86Box executable').grid(row=10,column=0,sticky='w')
    ttk.Entry(form,textvariable=exe).grid(row=10,column=1,sticky='ew',padx=8)
    ttk.Button(form,text='Browse…',command=lambda: browse_exe()).grid(row=10,column=2,sticky='ew')
    ttk.Checkbutton(form,text='Offer to save modified floppy copies on exit',variable=preserve).grid(row=11,column=1,columnspan=2,sticky='w',padx=8,pady=6)
    ttk.Label(body,text='Select the correct era and OS. Install your own OS from the boot library, or use a matching raw HDD template. Extra selected floppies are copied into a private swap queue. Original archive and boot-library images are never mounted directly.',wraplength=570,justify='left').pack(anchor='w',pady=6)

    def hw():
        return profiles[profile_labels[chosen.get()]]

    def os_records():
        return operating.setdefault(hw().id,{})

    def current_record():
        return os_records().get(os_name.get(),{})

    def machine_list(preferred=None):
        machine_labels.clear()
        for identifier, record in sorted(find_machines(machines).items(),key=lambda a:a[1]['name'].casefold()):
            if record.get('hardware')==hardware_record(hw()) and record.get('os')==os_name.get():
                machine_labels[f"{record['name']} ({identifier[:8]})"]=identifier
        machine_field.configure(values=list(machine_labels))
        machine.set(next((label for label,key in machine_labels.items() if key==preferred),''))
        if not machine.get() and machine_labels: machine.set(next(iter(machine_labels)))

    def refresh_mode():
        direct = mode.get() == 'Boot archived disk'
        if direct: startup.set('Boot selected disk')
        startup_field.configure(state='disabled' if direct else 'readonly')
        boot_field.configure(state='readonly')
        summary.set(f'{len(images)} selected floppy image(s) · ' + {
            'Clean session':'Discards HDD and BIOS changes at exit.',
            'Persistent machine':'Retains your installed OS, applications and BIOS settings.',
            'Boot archived disk':'Boots a disposable copy of the selected floppy.'}.get(mode.get(),''))

    def refresh_profiles(identifier):
        profile_labels.clear()
        for key, item in profiles.items():
            profile_labels[f'{item.name} · {item.era} ({key[:8]})' if key not in PROFILES else f'{item.name} · {item.era}']=key
        profile_field.configure(values=list(profile_labels))
        chosen.set(next(label for label,key in profile_labels.items() if key==identifier))

    def profile_changed(preferred_os=None):
        item=hw()
        details.set(f'{item.cpu} · {item.clock} · {item.ram:,} KiB RAM · {item.video.upper()}\n'
                    f'A: {DRIVE_LABELS[item.drives[0]]} · B: {DRIVE_LABELS[item.drives[1]]}\n'
                    f'{item.capacity/(1024*1024):.1f} MiB HDD' + (f' · {item.notes}' if item.notes else ''))
        options=tuple(dict.fromkeys((*item.os_choices,*os_records())))
        os_field.configure(values=options)
        os_name.set(preferred_os if preferred_os in options else options[0])
        load_os()

    def load_os():
        nonlocal seed
        rec=current_record()
        boot_id=rec.get('boot_disks',{}).get(collection.id)
        if not boot_id:
            boot_id=next((key for key,entry in app.catalog_data.get('boot_disks',{}).items()
                          if key in boot_labels.values() and entry.get('os','').casefold()==os_name.get().casefold()),None)
        if association.get('hardware')==hw().id and association.get('os')==os_name.get():
            boot_id=association.get('boot_disk') or boot_id
        boot.set(next((label for label,key in boot_labels.items() if key==boot_id),'(None)'))
        master.set(rec.get('master',''))
        seed=rec.get('seed')
        machine_list(association.get('machine'))
        refresh_mode()

    def report(error):
        messagebox.showerror('Historical PC',str(error),parent=win)

    def validate_master():
        return raw_master(master.get(),hw()) if master.get() else None

    def choose_master():
        nonlocal seed
        path=filedialog.askopenfilename(parent=win,title='Select a raw HDD template',filetypes=[('Raw HDD','*.img *.raw *.hdd'),('All files','*')])
        if path:
            try:
                p=raw_master(path,hw())
                if p.is_relative_to(machines):
                    raise ValueError('Snapshot a stopped persistent machine instead of using its live disk.')
                master.set(str(p)); seed=None
            except (ValueError,OSError) as error: report(error)

    def clear_master():
        nonlocal seed
        master.set(''); seed=None

    def save_os(notify=True):
        try:
            path=validate_master()
            if path and path.is_relative_to(machines):
                raise ValueError('A live persistent disk cannot be used as a template.')
            rec=current_record().copy()
            rec.setdefault('boot_disks',{})[collection.id]=boot_labels.get(boot.get())
            rec.update(master=str(path) if path else '',seed=seed)
            os_records()[os_name.get()]=rec
            app.save_state()
            if notify: messagebox.showinfo('OS template','Template and boot-library choice saved on this computer.',parent=win)
            return True
        except (ValueError,OSError) as error:
            report(error)
            return False

    def add_os():
        name=simpledialog.askstring('Operating system','Name of operating system / version:',parent=win)
        if name and name.strip():
            name=name.strip()
            os_records().setdefault(name,{})
            profile_changed(name)
            app.save_state()

    def browse_exe():
        path=filedialog.askopenfilename(parent=win,title='Choose the 86Box executable')
        if path: exe.set(path)

    def create_machine():
        name=simpledialog.askstring('Persistent machine','Name for your new PC:',initialvalue=f'{hw().name} — {os_name.get()}',parent=win)
        if not name: return
        try:
            path=validate_master()
            if path and path.is_relative_to(machines): raise ValueError('Use a snapshot, not a live machine disk.')
            identifier=new_machine(machines,hw(),os_name.get(),name,path,seed)
            machine_list(identifier)
            mode.set('Persistent machine')
            startup.set('Boot installed hard disk' if path else ('Boot from library' if boot_labels.get(boot.get()) else 'Boot selected disk'))
            refresh_mode()
            app.status.set(f'Created persistent machine: {name}')
        except (ValueError,OSError) as error: report(error)

    def snapshot():
        nonlocal seed
        try:
            identifier=machine_labels.get(machine.get())
            if not identifier: raise ValueError('Select the stopped persistent machine to snapshot.')
            if not messagebox.askyesno('Snapshot OS template','Copy the current hard disk and BIOS settings as a new reusable template? Existing templates and machines are retained.',parent=win): return
            target=snapshot_machine(machines,hw(),identifier,templates)
            master.set(str(target/'system.img')); seed=str(target)
            save_os()
        except (ValueError,OSError) as error: report(error)

    def customize():
        selected=hw()
        template=PROFILES[overrides[selected.id]['base']] if selected.id in overrides else selected
        dlg=tk.Toplevel(win); dlg.title('Duplicate hardware profile')
        panel,buttons=dialog_layout(dlg)
        fields=[('Name',selected.name+' (custom)',()),('CPU speed (Hz)',str(selected.hz),tuple(map(str,template.speeds))),
                ('RAM (KiB)',str(selected.ram),tuple(map(str,template.ram_options))),
                ('Video',selected.video,video_options(template)),
                ('Drive A:',selected.drives[0],tuple(d for d in template.allowed_drives if d!='none')),
                ('Drive B:',selected.drives[1],template.allowed_drives)]
        variables=[]
        for label,value,options in fields:
            ttk.Label(panel,text=label).pack(anchor='w')
            var=tk.StringVar(dlg,value=value); variables.append(var)
            control=ttk.Combobox(panel,textvariable=var,values=options,state='readonly') if options else ttk.Entry(panel,textvariable=var)
            control.pack(fill='x',pady=(0,5))
        def finish():
            name,hz,ram,video,a,b=[v.get() for v in variables]
            identifier=uuid4().hex
            record=dict(base=template.id,name=name,hz=int(hz),ram=int(ram),video=video,drives=[a,b])
            try:
                profiles[identifier]=custom_profile(identifier,record)
                overrides[identifier]=record
                refresh_profiles(identifier); profile_changed(); app.save_state()
                close()
            except (ValueError,KeyError) as error: messagebox.showerror('Hardware profile',str(error),parent=dlg)
        def close():
            dlg.destroy(); win.grab_set()
        ttk.Button(buttons,text='Save new profile',command=finish).pack(side='right')
        ttk.Button(buttons,text='Cancel',command=close).pack(side='right',padx=5)
        dlg.protocol('WM_DELETE_WINDOW',close)
        show_modal(dlg,win)

    def launch():
        session=None
        try:
            if app.session: raise ValueError('Another emulator is running.')
            item=hw()
            method='Boot selected disk' if mode.get()=='Boot archived disk' else startup.get()
            persistent=machine_labels.get(machine.get()) if mode.get()=='Persistent machine' else None
            if mode.get()=='Persistent machine' and not persistent:
                raise ValueError('Create or select a persistent machine first.')
            path=validate_master() if mode.get()=='Clean session' else None
            if path and path.is_relative_to(machines): raise ValueError('Use a stopped-machine snapshot instead of a live disk.')
            boot_path=None
            if method=='Boot from library':
                key=boot_labels.get(boot.get())
                if not key: raise ValueError('Choose an OS boot floppy from the library.')
                boot_path=entry_path(collection,app.catalog_data['boot_disks'][key])
            if method=='Boot installed hard disk' and not (item.capacity and (persistent or path)):
                raise ValueError('Choose a persistent machine or a clean session with an installed HDD template.')
            sources,mounted=mounts_for(item,images,boot_path,'Boot archived disk' if method=='Boot selected disk' else method)
            safe_root(machines,[*protected,boot_path,path])
            if launch_confirmation_enabled(app):
                description='Archive floppies are copied. ' + ('This persistent machine will retain HDD and BIOS changes.' if persistent else 'The temporary machine will be discarded when 86Box exits.')
                if not messagebox.askokcancel('Start 86Box',description,parent=win): return
            session=HistoricalSession(item,sources,mounted,machines,persistent=persistent,master=path,
                                      seed=seed if path else None,exe=exe.get().strip(),
                                      global_config=legacy.get('global_config',''),
                                      no_exit=legacy.get('no_exit_confirmation',False))
            app.before=[app.digest_file(p) for p in session.copies] if preserve.get() else []
            session.launch()
        except (ValueError,OSError) as error:
            if session:
                try: session.cleanup()
                except (ValueError,OSError) as cleanup: error=ValueError(f'{error}\nCleanup: {cleanup}')
            report(error); return
        app.session=session; app.preserve=preserve.get()
        settings['exe']=exe.get().strip()
        for p in images:
            associations[app.disk_key(p) or str(p)]=dict(hardware=item.id,os=os_name.get(),mode=mode.get(),startup=method,machine=persistent,boot_disk=boot_labels.get(boot.get()))
        recent=app.state.setdefault('recent',[])
        for p in reversed(images):
            if str(p) in recent: recent.remove(str(p))
            recent.insert(0,str(p))
        del recent[50:]
        app.save_state()
        app.status.set(f'86Box running — {len(mounted)} of {len(sources)} floppies mounted. Use Open floppy queue for disk swaps.')
        win.destroy()
        app.win.after(400,app.poll)

    refresh_profiles(association.get('hardware') if association.get('hardware') in profiles else recommend(images))
    profile_changed(association.get('os'))
    ttk.Button(footer,text='Run 86Box',command=launch).pack(side='right')
    ttk.Button(footer,text='Cancel',command=win.destroy).pack(side='right',padx=6)
    show_modal(win,app.win)
    return win


def open_floppy_queue(app):
    queue=getattr(app.session,'queue_dir',None)
    if queue is None:
        app.status.set('Start a historical PC session to open its floppy queue.')
        return
    app.open_path(queue)
