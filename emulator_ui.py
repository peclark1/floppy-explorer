"""Saved per-disk emulator associations and launch dialog."""
import json, os
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from emulator_profiles import KINDS, DEFAULTS, ExternalSession, validate_profile
from dialog_layout import dialog_layout

def external_dialog(app):
    if app.session: return
    first=app.current
    if not first:
        selected=filedialog.askopenfilename(parent=app.win,initialdir=app.root,filetypes=[('Disk images','*.img *.ima *.imd *.dsk *.86f *.scp *.td0'),('All files','*')]);
        if not selected: return
        first=Path(selected)
    dlg=tk.Toplevel(app.win); dlg.title('Launch with another emulator'); dlg.transient(app.win); dlg.grab_set()
    frame, footer = dialog_layout(dlg)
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
        if kind.get()=='86Box':
            dlg.destroy(); box86_dialog(app, first=first); return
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
    ttk.Button(footer,text='Launch',command=launch).pack(side='right'); ttk.Button(footer,text='Save profile',command=save).pack(side='right',padx=6); ttk.Button(footer,text='Cancel',command=dlg.destroy).pack(side='right')


def launch_confirmation_enabled(app):
    """Read the explicit machine-local choice, not a possibly stale UI snapshot."""
    preference = getattr(app, 'preference_file', None)
    if preference is not None:
        for path in (preference.with_name('86box-launch-confirmation.json'), preference):
            try:
                value = json.loads(path.read_text(encoding='utf-8'))
                if isinstance(value, dict):
                    choice = value.get('confirm_86box_launch')
                    if type(choice) is bool:
                        return choice
            except (OSError, ValueError):
                pass
    choice = app.state.get('confirm_86box_launch', True)
    return choice if type(choice) is bool else True


def save_launch_confirmation(app, enabled):
    """Only an explicit settings save may replace this preference."""
    from uuid import uuid4
    if type(enabled) is not bool:
        raise ValueError('Expected a boolean confirmation preference.')
    path = app.preference_file.with_name('86box-launch-confirmation.json')
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name('.86box-confirm-' + uuid4().hex + '.tmp')
    try:
        with temporary.open('x', encoding='utf-8') as stream:
            json.dump({'confirm_86box_launch': enabled}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    app.state['confirm_86box_launch'] = enabled


# The everyday 86Box workflow is deliberately separate from advanced launch arguments.
def box86_start(app, images, profile, preserve=True, parent=None):
    if app.session: return False
    if launch_confirmation_enabled(app) and not messagebox.askokcancel(
            'Start 86Box', 'Confirm the VM is closed elsewhere. Its virtual hard disks will remain writable.',
            parent=parent or app.win):
        return False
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


def box86_dialog(app, quick=False, *, first=None):
    from boot_library import assignment, entry_path, preferred_boot_id
    from boot_ui import library_picker
    from box86 import discover_vms, vm_directory, DRIVES, fields, read_cfg, drive_for, SECTION
    first = first or app.current
    if app.session or not first:
        return
    key = str(first)
    profiles = app.state.setdefault('external_profiles', {})
    per_disk = app.state.setdefault('external_disk_profiles', {})
    saved = per_disk.get(key, {}).get('86Box', profiles.get('86Box', {}))

    def boot_path(identifier):
        entry = app.catalog_data.get('boot_disks', {}).get(identifier)
        if not entry:
            raise ValueError('Select a boot image in the 86Box launch dialog.')
        if entry['compatible'] and '86Box' not in entry['compatible']:
            raise ValueError('The selected boot image is not marked compatible with 86Box.')
        return entry_path(app.collection, entry)

    def launch_slots(drives, profile, parent):
        slots = [i for i, disk in enumerate(drives) if disk is not None]
        launch = dict(profile, drive_slots=slots)
        return box86_start(app, [drives[i] for i in slots], launch, profile.get('preserve', True), parent)

    if quick and saved.get('auto_mount'):
        try:
            method = saved.get('startup', 'Boot selected disk')
            identifier = preferred_boot_id(app.catalog_data.get('boot_disks', {}),
                saved.get('boot_disk') or app.state.get('default_boot_disks', {}).get(app.collection.id))
            master = boot_path(identifier) if method == 'Boot from library' else None
            other = None
            if saved.get('additional_disk'):
                other = app.collection.path(saved['additional_disk'])
            drives = assignment(method, first, master, other,
                                swap=saved.get('swap', False), disk_in_b=saved.get('disk_in_b', True))
            return launch_slots(drives, saved, app.win)
        except (OSError, ValueError) as error:
            messagebox.showerror('86Box quick launch', str(error), parent=app.win)

    dlg = tk.Toplevel(app.win)
    dlg.title('Launch in 86Box')
    dlg.transient(app.win)
    dlg.grab_set()
    frame, footer = dialog_layout(dlg)
    machines = discover_vms()
    mapping = {}
    vm = tk.StringVar(dlg)
    exe = tk.StringVar(dlg, value=saved.get('exe', ''))
    globals_path = tk.StringVar(dlg, value=saved.get('global_config', ''))
    preserve = tk.BooleanVar(dlg, value=saved.get('preserve', True))
    bpb = tk.BooleanVar(dlg, value=saved.get('check_bpb', False))
    no_exit = tk.BooleanVar(dlg, value=saved.get('no_exit_confirmation', False))
    method = tk.StringVar(dlg, value=saved.get('startup', 'Boot selected disk'))
    swap = tk.BooleanVar(dlg, value=saved.get('swap', False))
    disk_in_b = tk.BooleanVar(dlg, value=saved.get('disk_in_b', True))
    labels = [tk.StringVar(dlg), tk.StringVar(dlg)]
    types = [tk.StringVar(dlg, value=value) for value in saved.get('drive_types', ['Auto', 'Auto'])[:2]]
    while len(types) < 2:
        types.append(tk.StringVar(dlg, value='Auto'))
    status = tk.StringVar(dlg)
    archive = first
    other = None
    if saved.get('additional_disk'):
        try:
            other = app.collection.path(saved['additional_disk'])
        except (OSError, ValueError):
            pass

    def reload():
        mapping.clear()
        for path in machines:
            label = path.name if path.name not in mapping else str(path)
            mapping[label] = path
        combo.configure(values=list(mapping))

    def select_path(path):
        path = vm_directory(path)
        if not (path / '86box.cfg').is_file():
            raise ValueError('No 86box.cfg in this folder')
        if path not in machines:
            machines.append(path)
        reload()
        vm.set(next(label for label, value in mapping.items() if value == path))

    ttk.Label(frame, text='Virtual machine').pack(anchor='w')
    row = ttk.Frame(frame)
    row.pack(fill='x', pady=4)
    combo = ttk.Combobox(row, textvariable=vm, state='readonly')
    combo.pack(side='left', fill='x', expand=True)

    def browse():
        path = filedialog.askopenfilename(parent=dlg, title='Choose 86box.cfg',
                                          filetypes=[('86Box configuration', '86box.cfg'), ('All files', '*')])
        if path:
            try:
                select_path(path)
                update()
            except (OSError, ValueError) as error:
                messagebox.showerror('86Box VM', str(error), parent=dlg)

    app.btn(row, 'Browse…', browse)
    ttk.Label(frame, text='Startup method').pack(anchor='w')
    startup = ttk.Combobox(frame, textvariable=method, state='readonly', width=32,
                           values=('Boot selected disk', 'Boot from library', 'Boot installed hard disk'))
    startup.pack(anchor='w')
    picker, selection = library_picker(app, frame, '86Box', saved.get('boot_disk'))
    picker.pack(fill='x', pady=5)

    def choose(which):
        nonlocal archive, other
        path = app.pick()
        if path:
            if which == 'archive':
                archive = path
            else:
                other = path
            update()

    def clear():
        nonlocal other
        other = None
        update()

    row = ttk.Frame(frame)
    row.pack(fill='x', pady=4)
    app.btn(row, 'Choose archive disk…', lambda: choose('archive'))
    app.btn(row, 'Choose additional disk…', lambda: choose('other'))
    app.btn(row, 'Clear additional', clear)
    ttk.Checkbutton(frame, text='Swap A: and B:', variable=swap, command=lambda: update()).pack(anchor='w')
    ttk.Checkbutton(frame, text='Put archive disk in B: when booting a hard disk',
                    variable=disk_in_b, command=lambda: update()).pack(anchor='w')
    for index, letter in enumerate(('A:', 'B:')):
        row = ttk.Frame(frame)
        row.pack(fill='x', pady=4)
        ttk.Label(row, text=letter, width=3).pack(side='left')
        ttk.Entry(row, textvariable=labels[index], state='readonly').pack(side='left', fill='x', expand=True)
        field = ttk.Combobox(row, textvariable=types[index], values=list(DRIVES), state='readonly', width=22)
        field.pack(side='right', padx=5)
        field.bind('<<ComboboxSelected>>', lambda _: update())

    def assignments():
        identifier, entry, master = selection() if method.get() == 'Boot from library' else (None, None, None)
        drives = assignment(method.get(), archive, master, other, swap=swap.get(), disk_in_b=disk_in_b.get())
        return identifier, entry, drives

    def update():
        library = method.get() == 'Boot from library'
        picker.configure(state='readonly' if library else 'disabled')
        try:
            _, _, drives = assignments()
        except (OSError, ValueError) as error:
            for label in labels:
                label.set('')
            status.set(str(error))
            return
        for label, disk in zip(labels, drives):
            label.set(disk.name if disk else 'Empty')
        if vm.get() not in mapping:
            status.set('Choose an existing virtual machine.')
            return
        try:
            config = fields(read_cfg(mapping[vm.get()] / '86box.cfg'))
            result = []
            for index, disk in enumerate(drives):
                if disk is None:
                    continue
                configured = config.get((SECTION.casefold(), f'fdd_{index+1:02d}_type'),
                                        '525_2dd')
                selected = drive_for(disk, configured, types[index].get())
                result.append(f'{chr(65+index)}: {selected}' + (' (drive change)' if selected != configured else ''))
            status.set(' · '.join(result))
        except (OSError, ValueError) as error:
            status.set(str(error))

    picker.bind('<<ComboboxSelected>>', lambda _: update())
    startup.bind('<<ComboboxSelected>>', lambda _: update())
    combo.bind('<<ComboboxSelected>>', lambda _: update())
    reload()
    try:
        if saved.get('vm_dir'):
            select_path(saved['vm_dir'])
        elif machines:
            select_path(machines[0])
    except (OSError, ValueError):
        pass
    ttk.Label(frame, textvariable=status, wraplength=700).pack(anchor='w')
    ttk.Label(frame, text='Set boot order in the VM BIOS. Explorer inserts working floppies and leaves '
              'installed virtual hard disks in place.', wraplength=700).pack(anchor='w', pady=5)
    ttk.Checkbutton(frame, text='Check DOS boot-sector BPB', variable=bpb).pack(anchor='w')
    ttk.Checkbutton(frame, text='Offer to save modified working copies', variable=preserve).pack(anchor='w')
    advanced = ttk.Frame(frame)
    shown = tk.BooleanVar(dlg)

    def toggle():
        if shown.get():
            advanced.pack(fill='x', after=advanced_toggle)
        else:
            advanced.pack_forget()

    advanced_toggle = ttk.Checkbutton(frame, text='Advanced settings', variable=shown, command=toggle)
    advanced_toggle.pack(anchor='w')
    for label, variable in (('86Box executable (blank = PATH)', exe),
                            ('86Box 6 global configuration (blank = emulator default)', globals_path)):
        ttk.Label(advanced, text=label).pack(anchor='w')
        ttk.Entry(advanced, textvariable=variable, width=55).pack(fill='x')
    ttk.Checkbutton(advanced, text='Skip the emulator’s quit confirmation (86Box -N)',
                    variable=no_exit).pack(anchor='w')
    ttk.Label(advanced, text='To save the preference inside 86Box 6.0, turn off the quit prompt '
              'in its Preferences window and press OK.', wraplength=650).pack(anchor='w', pady=4)

    def go(run):
        try:
            if vm.get() not in mapping:
                raise ValueError('Select an existing VM')
            identifier, entry, drives = assignments()
            additional = app.disk_key(other)
            profile = dict(kind='86Box', args=DEFAULTS['86Box'], vm_dir=str(mapping[vm.get()]),
                           exe=exe.get().strip(), auto_mount=True,
                           drive_types=[value.get() for value in types], check_bpb=bpb.get(),
                           preserve=preserve.get(), startup=method.get(), boot_disk=identifier,
                           swap=swap.get(), disk_in_b=disk_in_b.get(),
                           strict_drives=method.get() == 'Boot from library',
                           additional_disk=additional, global_config=globals_path.get().strip(),
                           no_exit_confirmation=no_exit.get())
            if entry and entry.get('drive_type'):
                slot = 1 if swap.get() else 0
                if profile['drive_types'][slot] == 'Auto':
                    profile['drive_types'][slot] = entry['drive_type']
            if run and not launch_slots(drives, profile, dlg):
                return
            profiles['86Box'] = profile
            per_disk.setdefault(key, {})['86Box'] = profile
            app.state.setdefault('emulator_associations', {})[key] = '86Box'
            app.save_state()
            dlg.destroy()
        except (OSError, ValueError) as error:
            messagebox.showerror('86Box', str(error), parent=dlg)

    ttk.Button(footer, text='Launch 86Box', command=lambda: go(True)).pack(side='right')
    ttk.Button(footer, text='Save profile', command=lambda: go(False)).pack(side='right', padx=6)
    ttk.Button(footer, text='Cancel', command=dlg.destroy).pack(side='right')
    update()
    return dlg
