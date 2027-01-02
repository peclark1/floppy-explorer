#!/usr/bin/env python3
"""Floppy Archive Explorer: a separate, preservation-first desktop utility."""
import argparse, hashlib, json, os, shutil, subprocess, tempfile, tkinter as tk
import queue, threading, sqlite3
from uuid import uuid4
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
from historical import open_fs, PROFILES, configure_custom_cpm
from archive_index import ArchiveIndex
from health_ui import HealthPanel, collection
from session import Session, emulator, exclusive_copy
from emulator_ui import external_dialog, box86_dialog
from advanced_ui import advanced, recovery_dialog, backup_dialog
from catalog_ui import catalog_dialog
from machine_ui import machine_dialog
from collection_browser import CollectionBrowser, inventory
from collections_model import Collection, lexical_absolute
from appearance import Appearance, MODES, configure_treeview_rows
from disk_browser import SORTS, FILTERS
from disk_actions import decode_dialog, export_images
from dialog_layout import dialog_layout
from file_export import export_selection, open_drag_window, stage_drag

from platform_support import locations, open_host_path
HOME=Path.home()
DEFAULT,STATE,INDEX,WORK=locations()

def load_state(path=STATE):
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}

def digest(p):
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def discover(root):
    return sorted((Path(folder) / name for folder, _, files in os.walk(root, followlinks=False)
                   for name in files if Path(name).suffix.lower() in ('.img', '.ima')
                   and not (Path(folder) / name).is_symlink()
                   and (Path(folder) / name).resolve().is_relative_to(root.resolve())),
                  key=lambda path: str(path).casefold())

class App(CollectionBrowser):
    def __init__(self, win, root=None, initial=None):
        self.win = win
        self.preference_file = STATE.with_name('preferences-v013.json')
        self.legacy_state = load_state(STATE)
        self.state = load_state(self.preference_file) if self.preference_file.exists() else {
            key: value for key, value in self.legacy_state.items() if key not in
            {'notes', 'favorites', 'filesystem_profiles', 'checksums', 'hashes',
             'catalog_packages', 'catalog_documents', 'custom_cpm_profiles'}
        }
        self.root = lexical_absolute(root or self.state.get('root', DEFAULT))
        self.external = []
        self.images = []
        self.current = self.fs = self.session = self.note_id = None
        self.entries = []
        self.archive_ids, self.file_ids, self.browser_nodes, self.row_groups = {}, {}, {}, {}
        self.catalog_cache = {}
        self.note_drafts = {}
        self.pending_reveal = None
        self.note_dirty = False
        self.note_base = ''
        self.profile_names = PROFILES
        self.begin_background()
        self.connection = tk.StringVar()
        self.active_disk = tk.StringVar()
        # Upgrade the old folder-first default to the disk-centric browser.
        self.view = tk.StringVar(value=self.state.get('disk_browser_view', 'Disk list'))
        self.sort = tk.StringVar(value=self.state.get('disk_sort', SORTS[0]))
        if self.sort.get() not in SORTS: self.sort.set(SORTS[0])
        self.search=tk.StringVar(); self.filter=tk.StringVar(value='All disks'); self.status=tk.StringVar(value='Ready'); self.path_text=tk.StringVar(value=str(self.root)); self.details=tk.StringVar(); self.fav_text=tk.StringVar(value='☆ Favorite'); self.save_changes=tk.BooleanVar(value=False)
        win.title('Floppy Archive Explorer 0.13.1'); win.geometry(self.state.get('geometry','1180x760')); win.minsize(850,560); win.protocol('WM_DELETE_WINDOW',self.close)
        self.appearance = Appearance(win, self.state.get('appearance', 'System'))
        top=ttk.Frame(win,padding=(14,10)); top.pack(fill='x'); ttk.Label(top,text='Floppy Archive Explorer',style='Title.TLabel').pack(side='left'); ttk.Button(top,text='Emulator settings…',command=self.emulator_settings).pack(side='right',padx=(10,0)); self.theme_choice = tk.StringVar(win, value=self.appearance.mode)
        theme=ttk.Combobox(top,textvariable=self.theme_choice,values=MODES,state='readonly',width=8)
        theme.pack(side='right',padx=6)
        ttk.Label(top,text='Appearance').pack(side='right')
        theme.bind('<<ComboboxSelected>>',lambda _:self.change_appearance())
        bar=ttk.Frame(win,padding=(14,0,14,10)); bar.pack(fill='x'); ttk.Label(bar,text='Archive:').pack(side='left'); ttk.Entry(bar,textvariable=self.path_text,state='readonly').pack(side='left',fill='x',expand=True,padx=6); self.btn(bar,'Collections…',self.choose_root); self.btn(bar,'Open IMG…',self.open_image); self.btn(bar,'Refresh',self.refresh_all); self.btn(bar,'Find files…',self.find_files); self.btn(bar,'Archive management…',lambda:catalog_dialog(self))
        panes=ttk.Panedwindow(win,orient='horizontal'); self.panes=panes; panes.pack(fill='both',expand=True,padx=14)
        left=ttk.Frame(panes,padding=(0,0,8,0)); right=ttk.Frame(panes,padding=(8,0,0,0)); panes.add(left,weight=2); panes.add(right,weight=3)
        viewbar=ttk.Frame(left); viewbar.pack(fill='x')
        ttk.Label(viewbar,text='Disk browser',style='Sub.TLabel').pack(side='left')
        view_selector=ttk.Combobox(viewbar,textvariable=self.view,values=('Disk list','Folders','Groups','All disks'),state='readonly',width=11)
        view_selector.pack(side='right'); view_selector.bind('<<ComboboxSelected>>',lambda _:self.change_view())
        sortbar=ttk.Frame(left); sortbar.pack(fill='x',pady=(4,0))
        ttk.Label(sortbar,text='Sort:').pack(side='left')
        sorter=ttk.Combobox(sortbar,textvariable=self.sort,values=SORTS,state='readonly',width=20)
        sorter.pack(side='left',fill='x',expand=True,padx=4)
        sorter.bind('<<ComboboxSelected>>',lambda _:self.change_sort())
        self.btn(sortbar,'Select set',self.select_set)
        q=ttk.Frame(left); q.pack(fill='x',pady=6); ttk.Entry(q,textvariable=self.search).pack(side='left',fill='x',expand=True); combo=ttk.Combobox(q,textvariable=self.filter,values=FILTERS,state='readonly',width=15); combo.pack(side='left',padx=(5,0)); combo.bind('<<ComboboxSelected>>',lambda e:self.populate()); self.search.trace_add('write',lambda *_:self.populate())
        self.disks=self.tree(left,('status','size'),('Image status','Size'),('Archived disk',),horizontal=True); self.disks.column('#0',width=290,minwidth=160,stretch=False); self.disks.column('status',width=145,minwidth=100); self.disks.column('size',width=72,anchor='e',stretch=False); self.disks.configure(selectmode='extended')
        sizes=self.state.get('browser_dimensions',{})
        if not isinstance(sizes, dict):
            sizes = {}
        self._saved_pane = sizes.get('pane')
        self._pane_ready = False
        self.disks.column('#0',width=sizes.get('name',410),stretch=False)
        self.disks.column('size',width=sizes.get('size',80),anchor='e',stretch=False)
        self.disks.configure(selectmode='extended')
        self.disks.bind('<<TreeviewSelect>>',self.select_disk)
        self.disks.bind('<Double-1>',self.disk_double_click)
        self.disks.bind('<Button-3>',self.browser_menu); self.disks.bind('<Shift-F10>',self.browser_menu)
        self.disks.bind('<<TreeviewOpen>>',self.disk_expansion_event)
        self.disks.bind('<<TreeviewClose>>',self.disk_expansion_event)
        self.disks.bind('<ButtonRelease-1>',lambda event:self.win.after_idle(self.save_state),add='+')
        self.panes.bind('<ButtonRelease-1>',lambda event:self.win.after_idle(self.finish_pane_resize),add='+')
        self.panes.bind('<Configure>',lambda event:self.win.after_idle(self.restore_pane),add='+')
        self.panes.bind('<Map>',lambda event:self.win.after_idle(self.restore_pane),add='+')
        self.win.after_idle(self.restore_pane)
        self.disks.bind('<Motion>',self.disk_tooltip)
        self.disks.bind('<Leave>',self.dismiss_disk_tooltip)
        ttk.Label(left,textvariable=self.active_disk,wraplength=350).pack(anchor='w')
        a=ttk.Frame(left); a.pack(fill='x',pady=6); self.favorite_button=ttk.Button(a,textvariable=self.fav_text,command=self.favorite); self.favorite_button.pack(side='left'); self.btn(a,'Open folder',self.open_folder); self.btn(a,'Collection stats…',lambda:collection(self))
        extras=ttk.Frame(left); extras.pack(fill='x',pady=(0,6)); self.btn(extras,'Content search…',lambda:advanced(self,INDEX.with_name('content-index-v1.sqlite3'))); self.btn(extras,'IMD recovery…',lambda:recovery_dialog(self)); self.btn(extras,'DOS BACKUP…',lambda:backup_dialog(self))
        self.archive_panel=ttk.LabelFrame(right,text='Archived disk',padding=8)
        self.archive_panel.pack(fill='x',pady=(0,8))
        self.archive_summary=tk.StringVar()
        ttk.Label(self.archive_panel,textvariable=self.archive_summary,wraplength=640).pack(anchor='w',fill='x')
        imagebar=ttk.Frame(self.archive_panel); imagebar.pack(fill='x',pady=(4,0))
        ttk.Label(imagebar,text='Image:').pack(side='left')
        self.image_choice=tk.StringVar()
        self.image_combo=ttk.Combobox(imagebar,textvariable=self.image_choice,state='disabled')
        self.image_combo.pack(side='left',fill='x',expand=True,padx=5)
        self.image_combo.bind('<<ComboboxSelected>>',self.choose_archive_image)
        self.decode_button=self.btn(imagebar,'Re-decode…',self.decode_archive)
        self.artifacts_button=self.btn(imagebar,'Archive files…',self.archive_files)
        self.export_button=self.btn(imagebar,'Export selected…',lambda:export_images(self))
        ttk.Label(right,textvariable=self.details,wraplength=650,justify='left').pack(anchor='w',fill='x',pady=(0,8))
        from historical_pc_ui import historical_pc_dialog, open_floppy_queue
        historical=ttk.Frame(right); historical.pack(fill="x",pady=(0,7)); self.btn(historical,"Run historical PC…",lambda:historical_pc_dialog(self,WORK.parent/"historical-pcs")); self.btn(historical,"Open floppy queue",lambda:open_floppy_queue(self))
        actions=ttk.Frame(right); actions.pack(fill='x',pady=(0,7)); self.btn(actions,'Launch DOSBox…',self.launch_dialog); self.btn(actions,'Quick launch',self.quick); self.btn(actions,'SHA-256',self.checksum); self.btn(actions,'C: workspace',lambda:self.open_path(WORK,create=True))
        emulators=ttk.Frame(right); emulators.pack(fill='x',pady=(0,7)); self.btn(emulators,'86Box…',lambda:box86_dialog(self)); self.btn(emulators,'86Box quick',lambda:box86_dialog(self,quick=True)); self.btn(emulators,'Other emulator…',lambda:external_dialog(self)); self.btn(emulators,'Machine profiles…',lambda:machine_dialog(self)); self.btn(emulators,'Boot disks…',self.open_boot_library)
        tabs=ttk.Notebook(right); self.tabs=tabs; tabs.pack(fill='both',expand=True); contents=ttk.Frame(tabs,padding=8); notes=ttk.Frame(tabs,padding=8); tabs.add(contents,text='Disk contents'); self.contents_tab=contents; tabs.add(notes,text='Archive notes'); health=ttk.Frame(tabs,padding=8); tabs.add(health,text='Capture health'); self.health_tab=health; self.health=HealthPanel(self,health); self.health_dirty=True; tabs.bind('<<NotebookTabChanged>>',self.health_selected)
        profilebar=ttk.Frame(contents); profilebar.pack(fill='x',pady=(0,6)); ttk.Label(profilebar,text='Filesystem profile:').pack(side='left'); self.profile=tk.StringVar(value='Auto'); self.profile_combo=ttk.Combobox(profilebar,textvariable=self.profile,values=self.profile_names,state='readonly',width=39); self.profile_combo.pack(side='left',fill='x',expand=True,padx=5); self.profile_combo.bind('<<ComboboxSelected>>',self.change_profile); self.btn(profilebar,'Custom…',self.custom_profiles); self.preview_status=tk.StringVar(value='Select a disk to browse'); ttk.Label(contents,textvariable=self.preview_status,wraplength=640).pack(anchor='w',pady=(0,6)); self.files=self.tree(contents,('size','type'),('Bytes','Type'),('Filename',)); self.files.column('#0',width=290); self.files.column('size',width=100,anchor='e'); self.files.column('type',width=80); self.files.bind('<Double-1>',lambda e:self.preview())
        self.files.configure(selectmode='extended')
        preview_actions = ttk.Frame(contents)
        preview_actions.pack(fill='x', pady=(6, 0))
        self.btn(preview_actions, 'View text', lambda: self.preview('text'))
        self.btn(preview_actions, 'View hex', lambda: self.preview('hex'))
        export_actions = ttk.Frame(contents)
        export_actions.pack(fill='x', pady=(4, 0))
        self.btn(export_actions, 'Extract selected', lambda: self.extract(False))
        self.btn(export_actions, 'Extract all', lambda: self.extract(True))
        self.btn(export_actions, 'Drag selected…', self.drag_selected)
        ttk.Label(notes,text='Notes are stored separately from the archive.').pack(anchor='w'); self.notes=tk.Text(notes,wrap='word',undo=True,height=10); self.notes.pack(fill='both',expand=True,pady=6); self.notes.bind('<<Modified>>',self.note_changed); self.note_button=ttk.Button(notes,text='Save notes',command=self.save_note); self.note_button.pack(anchor='e')
        foot=ttk.Frame(win,padding=(14,8)); foot.pack(fill='x')
        connection_line=ttk.Frame(foot); connection_line.pack(fill='x')
        ttk.Label(connection_line,textvariable=self.connection).pack(side='left')
        ttk.Button(connection_line,text='Connection details…',command=self.connection_details).pack(side='right')
        ttk.Label(foot,textvariable=self.status).pack(anchor='w')
        selected = self.state.get('collections', {}).get(self.state.get('active_collection'))
        if selected and root is None:
            collection, create = Collection(**selected), False
        else:
            collection, create = self.default_collection(self.root)
        last = self.state.get('last_image')
        prefer = lexical_absolute(initial) if initial else lexical_absolute(last) if last else None
        if not initial and prefer and not prefer.is_relative_to(collection.media_root):
            prefer = None
        self.use_collection(collection, create, prefer)
        win.after(3000,self.poll_collection)
        win.bind('<Control-Shift-B>',lambda e:box86_dialog(self,quick=True))
        win.bind('<Control-Shift-F>',lambda e:self.find_files())
        win.bind('<F5>',lambda e:self.refresh_all())
        win.bind('<Control-f>',lambda e:q.winfo_children()[0].focus_set())

    def change_appearance(self):
        self.appearance.set(self.theme_choice.get())
        self.state['appearance'] = self.appearance.mode
        self.save_state()

    def connection_details(self):
        messagebox.showinfo('Collection connection', self.connection.get(), parent=self.win,
                            detail=str(self.collection.catalog_location) +
                            ('\n\n' + self.catalog_detail if self.catalog_detail else ''))

    def remember_emulator(self, path, kind):
        if self.disk_key(path) and self.metadata_writable() and self.disk_record(path).get('emulator') != kind:
            self.set_disk_metadata(path, 'emulator', kind)

    def refresh_all(self):
        self.read_catalog()
        self.refresh()

    def change_view(self):
        self.state['disk_browser_view'] = self.view.get()
        self.state['browser_view'] = self.view.get()
        if self.view.get() != 'Disk list' and self.filter.get() not in FILTERS[:3]:
            self.filter.set('All disks')
        self.save_state()
        self.populate()

    def change_sort(self):
        self.state['disk_sort'] = self.sort.get()
        self.save_state()
        self.populate()

    def update_archive_panel(self, disk):
        if not hasattr(self, 'archive_panel'):
            return
        if self.view.get() != 'Disk list':
            self.archive_panel.pack_forget()
            return
        if not self.archive_panel.winfo_manager():
            self.archive_panel.pack(fill='x',pady=(0,8),before=self.archive_panel.master.winfo_children()[1])
        self.archive_summary.set(f'{disk.title}  •  {disk.status}  •  {len(disk.files)} media files' if disk else 'Select an archived disk')
        self.image_combo.configure(values=[p.name for p in disk.images] if disk else (),
                                   state='readonly' if disk and disk.images else 'disabled')
        selected = self.archive_ids.get(self.disks.focus())
        self.image_choice.set(selected.name if disk and selected in disk.images else '')
        if disk and selected in disk.images:
            from capture_health import raw_hint
            self.archive_summary.set(self.archive_summary.get() + '\n' + raw_hint(self.inventory_sizes[selected]))
        self.decode_button.state(['!disabled'] if disk and disk.captures else ['disabled'])
        self.artifacts_button.state(['!disabled'] if disk else ['disabled'])
        self.export_button.state(['!disabled'] if self.selected_disks() else ['disabled'])

    def choose_archive_image(self, event=None):
        disk = self.active_archive
        if disk:
            path = next((p for p in disk.images if p.name == self.image_choice.get()), None)
            row = self.disks.focus()
            if path and row in self.disk_rows:
                self.archive_ids[row] = path
                self.disks.set(row, 'size', f'{self.inventory_sizes[path]/1024:g} KiB')
                self.show_disk(path)
                self.update_archive_panel(disk)

    def disk_double_click(self, event):
        row = self.disks.identify_row(event.y)
        if self.view.get() != 'Disk list':
            return self.double_click_disk(event)
        if row in self.set_rows:
            self.disks.focus(row)
            self.select_set()
        elif row in self.disk_rows:
            self.disks.selection_set(row)
            self.disks.focus(row)
            self.select_disk()
            if self.current:
                self.tabs.select(self.contents_tab)
            elif self.active_archive.captures:
                self.decode_archive()
        return 'break'

    def decode_archive(self):
        if self.active_archive and self.active_archive.captures:
            decode_dialog(self, self.active_archive)

    def archive_files(self):
        if self.active_archive:
            from health_ui import show_text
            d = self.active_archive
            show_text(self.win, 'Archive files', str(d.folder) + '\n\n' +
                      '\n'.join(f'{p.name}  •  {self.inventory_sizes[p]:,} bytes' for p in d.files))

    def restore_pane(self):
        # Wait for a mapped layout before consuming the saved sash position.
        width = self.panes.winfo_width()
        if not self.panes.winfo_ismapped() or width < 600:
            return
        low, high = 260, width - 320
        current = self.panes.sashpos(0)
        if not self._pane_ready:
            location = self._saved_pane
            if type(location) is not int or location < low or location > high:
                location = round(width * .40)
            self._pane_ready = True
        else:
            location = current
        location = max(low, min(location, high))
        if current != location:
            self.panes.sashpos(0, location)

    def finish_pane_resize(self):
        self.restore_pane()
        self.save_state()

    def disk_expansion_event(self, event=None):
        def remember():
            self.remember_tree()
            self.save_state()
        self.win.after_idle(remember)

    def disk_tooltip(self, event):
        row = self.disks.identify_row(event.y)
        if row == getattr(self, '_tip_row', None):
            return
        self.dismiss_disk_tooltip()
        text = getattr(self, 'browser_labels', {}).get(row)
        if not text:
            return
        self._tip_row = row
        def show():
            self._tip_timer = None
            if self.disks.exists(row):
                self._tip = tk.Toplevel(self.win)
                self._tip.overrideredirect(True)
                self._tip.geometry(f'+{event.x_root + 12}+{event.y_root + 20}')
                ttk.Label(self._tip, text=text, padding=7, wraplength=650, relief='solid').pack()
        self._tip_timer = self.win.after(550, show)

    def dismiss_disk_tooltip(self, event=None):
        self._tip_row = None
        if getattr(self, '_tip_timer', None):
            self.win.after_cancel(self._tip_timer)
            self._tip_timer = None
        if getattr(self, '_tip', None):
            self._tip.destroy()
            self._tip = None

    def browser_menu(self, event):
        from group_ui import browser_menu
        return browser_menu(self, event)

    @staticmethod
    def digest_file(p): return digest(p)
    def btn(self,parent,text,cmd):
        b=ttk.Button(parent,text=text,command=cmd); b.pack(side='left',padx=(0,5)); return b
    def tree(self,parent,columns,headers,first,horizontal=False):
        frame=ttk.Frame(parent); frame.pack(fill='both',expand=True); tree=ttk.Treeview(frame,columns=columns,selectmode='browse'); tree.heading('#0',text=first[0]);
        for c,h in zip(columns,headers): tree.heading(c,text=h)
        if horizontal:
            across=ttk.Scrollbar(frame,orient='horizontal',command=tree.xview)
            across.pack(side='bottom',fill='x')
            tree.configure(xscrollcommand=across.set)
        scroll=ttk.Scrollbar(frame,orient='vertical',command=tree.yview); tree.configure(yscrollcommand=scroll.set); scroll.pack(side='right',fill='y'); tree.pack(side='left',fill='both',expand=True); return tree
    def save_state(self):
        self.state['root'] = str(self.root)
        self.state['geometry'] = self.win.geometry()
        if getattr(self, '_pane_ready', False) and self.panes.winfo_width() >= 600:
            self.restore_pane()
            self.state['browser_dimensions'] = dict(name=self.disks.column('#0','width'),
                size=self.disks.column('size','width'),pane=self.panes.sashpos(0))
        if self.current:
            self.state['last_image'] = str(self.current)
        temp = self.preference_file.with_name('.preferences-' + uuid4().hex + '.tmp')
        try:
            self.preference_file.parent.mkdir(parents=True, exist_ok=True)
            with temp.open('x', encoding='utf-8') as output:
                json.dump(self.state, output, indent=2)
            temp.replace(self.preference_file)
        except OSError as error:
            self.status.set('Could not save preferences: ' + str(error))
        finally:
            temp.unlink(missing_ok=True)

    def note_changed(self, event=None):
        if self.notes.edit_modified():
            self.note_dirty = True
            self.notes.edit_modified(False)

    def remember_note(self):
        if self.note_id and self.note_dirty:
            self.note_drafts[self.note_id] = (self.notes.get('1.0', 'end-1c'), self.note_base)

    def save_note(self):
        self.remember_note()
        draft = self.note_drafts.get(self.note_id)
        if draft is None:
            return
        path, note_id = self.current, self.note_id
        value, original = draft
        current = self.disk_record(path).get('notes', '')
        if current != original and current != value:
            if not messagebox.askyesno('Conflicting disk note',
                    'The saved note changed in another Explorer. Replace it with your draft?',
                    detail='Saved note:\n' + current, parent=self.win):
                return

        def saved():
            if self.note_drafts.get(note_id) == draft:
                self.note_drafts.pop(note_id, None)
            if self.note_id == note_id and self.notes.get('1.0', 'end-1c') == value:
                self.note_dirty = False
                self.note_base = value
                self.update_disk_metadata()

        self.set_disk_metadata(path, 'notes', value, done=saved)

    def choose_root(self):
        from collection_ui import collection_settings
        collection_settings(self)

    def open_image(self):
        path = self.pick()
        if path:
            self.external.append(path)
            self.search.set('')
            self.filter.set('All disks')
            if self.view.get() == 'Groups':
                self.view.set('All disks')
            self.refresh(prefer=path)

    def pick(self):
        path = filedialog.askopenfilename(parent=self.win,
            initialdir=self.current.parent if self.current else self.root if self.media_available else HOME,
            filetypes=[('Floppy images','*.img *.ima *.IMG *.IMA'),('All files','*')])
        return lexical_absolute(path) if path else None

    def change_profile(self, event=None):
        if self.current:
            path = self.current
            self.set_disk_metadata(path, 'filesystem_profiles', self.profile.get(),
                                   done=lambda: self.load_disk(path) if path == self.current else None)

    def update_disk_metadata(self):
        record = self.disk_record(self.current)
        if not self.note_dirty and self.note_id not in self.note_drafts:
            self.note_base = record.get('notes', '')
            self.notes.configure(state='normal')
            self.notes.delete('1.0','end')
            self.notes.insert('1.0', self.note_base)
            self.notes.edit_modified(False)
        self.fav_text.set('★ Favorite' if record.get('favorite') else '☆ Favorite')
        profile = record.get('filesystem_profiles', 'Auto')
        if profile != self.profile.get() and self.current:
            self.profile.set(profile)
            self.load_disk(self.current)
        self.update_metadata_controls()

    def show_disk(self, path):
        previous = self.current
        self.remember_note()
        if previous is not None and previous != path and self.note_id in self.note_drafts:
            _, base = self.note_drafts[self.note_id]
            editable = previous.is_relative_to(self.root) and self.metadata_writable()
            if editable and self.disk_record(previous).get('notes', '') == base:
                self.save_note()
        self.current = path
        self.note_id = (self.collection.id, path) if path else None
        self.note_dirty = False
        self.profile.set(self.disk_record(path).get('filesystem_profiles', 'Auto'))
        self.update_disk_metadata()
        if self.note_id in self.note_drafts:
            value, self.note_base = self.note_drafts[self.note_id]
            self.notes.configure(state='normal')
            self.notes.delete('1.0', 'end')
            self.notes.insert('1.0', value)
            self.notes.edit_modified(False)
            self.note_dirty = True
            self.update_metadata_controls()
        self.load_disk(path)

    def load_disk(self, path):
        token = uuid4()
        self.preview_token = token
        self.fs = None
        self.entries = []
        self.file_ids = {}
        self.files.delete(*self.files.get_children())
        self.health_dirty = True
        if path is None:
            self.details.set('No disk selected')
            self.preview_status.set('Select a disk image')
            self.health_selected()
            return
        profile = self.profile.get()
        self.details.set(f'{path.name}  •  {self.inventory_sizes.get(path, 0):,} bytes')
        self.preview_status.set('Reading filesystem…')
        collection = self.collection

        def read():
            if path.is_relative_to(collection.media_root):
                collection.identity(path)
            reader = open_fs(path, profile)
            return reader, list(reader.walk())

        def failed(error):
            if self.preview_token == token:
                self.preview_status.set('Preview unavailable: ' + str(error))
                self.health_selected()
                if self.pending_reveal and self.pending_reveal.image == path:
                    self.pending_reveal = None
                    self.status.set('Search result could not be opened: ' + str(error))

        def loaded(result):
            if self.preview_token != token:
                return
            self.fs, self.entries = result
            parents = {'': ''}
            for entry in self.entries:
                parent = entry.path.rpartition('/')[0]
                item = self.files.insert(parents[parent], 'end', text=entry.name,
                    values=('' if entry.directory else f'{entry.size:,}', 'Folder' if entry.directory else 'File'))
                self.file_ids[item] = entry
                if entry.directory:
                    parents[entry.path] = item
            label = f' • Volume: {self.fs.label}' if self.fs.label else ''
            self.details.set(self.details.get() + '\n' + self.fs.format_name + label)
            self.preview_status.set(f'{sum(not entry.directory for entry in self.entries)} files' +
                                    (' • ' + self.fs.warning if self.fs.warning else ''))
            self.health_selected()
            if self.pending_reveal and self.pending_reveal.image == path:
                self.reveal_entry(self.pending_reveal)

        generation = self.generation

        def submit():
            if self.preview_token == token and generation == self.generation:
                if not self.background('disk', read, loaded, failed):
                    self.win.after(75, submit)
        submit()

    def health_selected(self,event=None):
        if self.health_dirty and self.tabs.select()==str(self.health_tab):
            self.health_dirty=False
            self.health.set_image(self.current)

    def reveal_match(self, match, preview=False):
        if not match.image.is_relative_to(self.root) and match.image not in self.external:
            self.error('This result belongs to a different collection. Search the current collection again.')
            return
        self.external.append(match.image)
        self.pending_reveal = match
        self.pending_reveal_preview = preview
        self.search.set('')
        self.filter.set('All disks')
        if self.view.get() == 'Groups':
            self.view.set('All disks')
        self.refresh(prefer=match.image, done=lambda: self.reveal_entry(match)
                     if self.current == match.image and self.fs else None)

    def reveal_entry(self, match):
        if self.pending_reveal is not match:
            return
        self.pending_reveal = None
        for item, entry in self.file_ids.items():
            if entry.path == match.path:
                self.tabs.select(self.contents_tab)
                self.files.selection_set(item)
                self.files.focus(item)
                self.files.see(item)
                self.win.lift()
                if self.pending_reveal_preview:
                    self.preview()
                return
        self.error('File no longer exists in this image. Run search again.')

    def filesystem_profiles(self):
        return {str(self.root.joinpath(*key.split('/'))): record['filesystem_profiles']
                for key, record in self.catalog_data['images'].items()
                if 'filesystem_profiles' in record} | {
                    str(path): self.disk_record(path).get('filesystem_profiles', 'Auto')
                    for path in self.external if not path.is_relative_to(self.root)}
    def find_files(self):
        if getattr(self,'search_window',None) and self.search_window.winfo_exists(): self.search_window.lift(); return
        win=tk.Toplevel(self.win); self.search_window=win; win.title('Find files across archive'); win.geometry('930x560'); win.minsize(650,400)
        frame=ttk.Frame(win,padding=12); frame.pack(fill='both',expand=True)
        ttk.Label(frame,text='Search supported disk filesystems',style='Sub.TLabel').pack(anchor='w')
        ttk.Label(frame,text='Case-insensitive filename, wildcard (*.BAS), or path (SUBDIR/*.DAT). All images in the current archive root are searched.').pack(anchor='w',pady=(4,8))
        bar=ttk.Frame(frame); bar.pack(fill='x'); term=tk.StringVar(value=self.state.get('last_file_search','')); field=ttk.Entry(bar,textvariable=term); field.pack(side='left',fill='x',expand=True,padx=(0,6)); rebuild=tk.BooleanVar(); ttk.Checkbutton(bar,text='Rebuild index',variable=rebuild).pack(side='left');
        progress=tk.StringVar(value='Enter a filename or pattern.'); ttk.Label(frame,textvariable=progress,wraplength=850).pack(anchor='w',pady=8)
        result=self.tree(frame,('image','size'),('Disk image','Bytes'),('File path',)); result.column('#0',width=240); result.column('image',width=420); result.column('size',width=90,anchor='e')
        bottom=ttk.Frame(frame); bottom.pack(fill='x',pady=8); records={}; errors=[]; events=queue.Queue(maxsize=64); cancel=threading.Event(); running=[False]; summary=[0,0,0,0,0]; root=self.root; external=tuple(self.external); limit=10000
        def send(event):
            while not cancel.is_set():
                try: events.put(event,timeout=.1); return
                except queue.Full: pass
        def worker(query,force,profiles):
            try:
                # Refuse a user-configured cache that overlaps the archive tree.
                if INDEX.resolve().is_relative_to(root): raise ValueError('Index cache must be outside archive root; change XDG_CACHE_HOME.')
                images=list(dict.fromkeys(discover(root)+[p for p in external if p.is_file()]))
                send(('total',len(images)))
                with ArchiveIndex(INDEX) as index:
                    for image in images:
                        if cancel.is_set(): break
                        scan=index.scan(image,query,force,profile=profiles.get(str(image),'Auto'))
                        send(('scan',image,scan))
            except (OSError,ValueError,sqlite3.Error) as exc: send(('error',str(exc)))
            finally:
                # Cancellation must still notify the UI, even if the queue filled.
                while True:
                    try: events.put(('done',),timeout=.1); break
                    except queue.Full:
                        if cancel.is_set() and not running[0]: break
        def drain():
            if not win.winfo_exists(): return
            for _ in range(20):
                try: event=events.get_nowait()
                except queue.Empty: break
                kind=event[0]
                if kind=='total': summary[0]=event[1]
                elif kind=='scan':
                    _,image,scan=event; summary[1]+=1; summary[2]+=int(scan.cached); summary[3]+=int(bool(scan.error)); summary[4]+=len(scan.matches)
                    if scan.error or scan.warning: errors.append(f'{image}: {scan.error or scan.warning}')
                    label=str(image.relative_to(root)) if image.is_relative_to(root) else str(image)
                    for match in scan.matches[:max(0,limit-len(records))]:
                        item=result.insert('','end',text=match.path,values=(label,f'{match.size:,}')); records[item]=match
                elif kind=='error': errors.append(event[1]); summary[3]+=1
                elif kind=='done':
                    running[0]=False; start_btn.configure(state='normal'); stop_btn.configure(state='disabled'); field.configure(state='normal'); warning_btn.configure(state='normal' if errors else 'disabled')
                total,done,cached,skipped,hits=summary
                prefix=('Searching' if running[0] else 'Stopped' if cancel.is_set() else 'Finished')
                progress.set(f'{prefix}: {done}/{total} images • {cached} cached • {skipped} skipped/errors • {hits:,} matches'+(f' (first {limit:,} displayed)' if hits>limit else '')+(' • See scan report' if errors else ''))
            if running[0]: win.after(60,drain)
        def start():
            query=term.get().strip()
            if running[0] or not query: return
            result.delete(*result.get_children()); records.clear(); errors.clear(); summary[:]=[0,0,0,0,0]; cancel.clear(); running[0]=True
            self.state['last_file_search']=query; self.save_state(); start_btn.configure(state='disabled'); stop_btn.configure(state='normal'); field.configure(state='disabled'); warning_btn.configure(state='disabled'); progress.set('Discovering disk images…')
            threading.Thread(target=worker,args=(query,rebuild.get(),self.filesystem_profiles()),daemon=True).start(); win.after(60,drain)
        def reveal(preview=False):
            sel=result.selection()
            if sel:
                self.reveal_match(records[sel[0]], preview)
        def report():
            w=tk.Toplevel(win); w.title('Search scan report'); w.geometry('800x420'); t=tk.Text(w,wrap='word'); t.pack(fill='both',expand=True); t.insert('1.0','\n'.join(errors)); t.configure(state='disabled')
        def close():
            cancel.set(); running[0]=False; win.destroy()
        start_btn=self.btn(bar,'Search',start); stop_btn=self.btn(bar,'Stop',cancel.set); stop_btn.configure(state='disabled'); self.btn(bottom,'Go to file',reveal); self.btn(bottom,'Preview file',lambda:reveal(True)); warning_btn=self.btn(bottom,'Scan report',report); warning_btn.configure(state='disabled'); self.btn(bottom,'Close',close)
        field.bind('<Return>',lambda e:start()); result.bind('<Double-1>',lambda e:reveal() if result.identify_row(e.y) else None); win.protocol('WM_DELETE_WINDOW',close); field.focus_set()
    def selected_file(self):
        s=self.files.selection(); return self.file_ids.get(s[0]) if s else None
    def preview(self,mode=None):
        e=self.selected_file()
        if not e or e.directory or not self.fs: return
        try: data=self.fs.read(e); sample=data[:65536]; mode=mode or ('hex' if b'\0' in sample else 'text'); content=sample.decode('cp437',errors='replace').replace('\r\n','\n').replace('\r','\n') if mode=='text' else '\n'.join(f'{i:06X}  '+ ' '.join(f'{v:02X}' for v in sample[i:i+16]).ljust(47)+'  '+''.join(chr(v) if 32<=v<127 else '.' for v in sample[i:i+16]) for i in range(0,len(sample),16)); w=tk.Toplevel(self.win); w.title(e.path+' — '+mode); w.geometry('850x580'); ttk.Label(w,text=f'{e.size:,} bytes'+(' — preview limited to first 64 KiB' if len(data)>len(sample) else '')).pack(anchor='w'); t=tk.Text(w,wrap='none',font='TkFixedFont'); sy=ttk.Scrollbar(w,command=t.yview); sx=ttk.Scrollbar(w,orient='horizontal',command=t.xview); t.configure(yscrollcommand=sy.set,xscrollcommand=sx.set); sx.pack(side='bottom',fill='x'); sy.pack(side='right',fill='y'); t.pack(fill='both',expand=True); t.insert('1.0',content); t.configure(state='disabled')
        except (OSError,ValueError) as exc: self.error(exc)
    def export_selection(self):
        selected = [self.file_ids[row] for row in self.files.selection() if row in self.file_ids]
        return export_selection(self.entries, selected)

    def drag_selected(self):
        if not self.fs:
            return
        roots, entries = self.export_selection()
        if not roots:
            return
        batch = None
        try:
            batch, paths = stage_drag(self.fs, roots, entries, INDEX.parent / 'drag-exports', self.root)
            open_drag_window(batch, paths)
        except (OSError, ValueError) as error:
            if batch is not None:
                shutil.rmtree(batch, ignore_errors=True)
            self.error(error)

    def extract(self,all_files):
        if not self.fs: return
        if all_files:
            entries = self.entries
        else:
            _, entries = self.export_selection()
        if not entries: return
        parent=filedialog.askdirectory(parent=self.win,initialdir=HOME,title='Choose parent for new extraction folder')
        if not parent: return
        dest=None
        try:
            if Path(parent).resolve().is_relative_to(self.root.resolve()):
                raise ValueError('Choose a destination outside the archive root')
            dest=Path(tempfile.mkdtemp(prefix=self.current.stem+'-extracted-',dir=parent)); self.fs.extract(entries,dest); self.status.set('Extracted to '+str(dest)); self.open_path(dest)
        except (OSError,ValueError) as exc: self.error(str(exc)+(f'\nPartial extraction retained at {dest}' if dest else ''))
    def favorite(self):
        if self.current:
            self.set_disk_metadata(self.current, 'favorite', not self.disk_record(self.current).get('favorite'))
    def open_path(self,p,create=False):
        try:
            if create:
                if p.resolve().is_relative_to(self.root.resolve()) or self.root.resolve().is_relative_to(p.resolve()):
                    raise ValueError('Workspace overlaps the archive root')
                p.mkdir(parents=True,exist_ok=True)
            open_host_path(p)
        except (OSError, ValueError) as e: self.error(e)
    def open_folder(self):
        if self.current: self.open_path(self.current.parent)
        elif self.active_archive: self.open_path(self.active_archive.folder)
    def checksum(self):
        if not self.current:
            return
        path = self.current
        def checked(result):
            old = self.disk_record(path).get('checksums')
            if old:
                msg = 'Matches saved baseline' if result == old else 'WARNING: differs from saved baseline'
            elif self.set_disk_metadata(path, 'checksums', result):
                msg = 'Saving first baseline'
            else:
                msg = 'SHA-256 calculated. Catalog baseline unavailable.'
            messagebox.showinfo('SHA-256', msg + '\n\n' + result, parent=self.win)
        self.background('checksum', lambda: digest(path), checked)

    def custom_profiles(self):
        dlg=tk.Toplevel(self.win); dlg.title('Custom CP/M filesystem profiles'); dlg.transient(self.win); dlg.grab_set(); frame, footer=dialog_layout(dlg)
        ttk.Label(frame,text='JSON object of named CP/M profiles. Tracks are flattened surface tracks; boot is reserved tracks; skew is sector interleave. Only use documented geometry.',wraplength=680).pack(anchor='w')
        editor=tk.Text(frame,height=12); editor.pack(fill='both',expand=True,pady=8); editor.insert('1.0',json.dumps(self.catalog_data['custom_cpm_profiles'],indent=2))
        ttk.Label(frame,text='Example values: {"tracks": 77, "sectors": 26, "sector_size": 128, "boot": 2, "block": 1024, "entries": 64, "skew": 1}',wraplength=680).pack(anchor='w')
        revision = self.catalog_data['revision']
        def save():
            try:
                values=json.loads(editor.get('1.0','end-1c'))
                # Validate without changing the active profile dictionary during search.
                configure_custom_cpm(values,apply=False)
                self.apply_catalog(lambda data:data.update(custom_cpm_profiles=values),
                                   base=revision, done=lambda: dlg.destroy() if dlg.winfo_exists() else None)
            except ValueError as e: messagebox.showerror('Invalid profile',str(e),parent=dlg)
        ttk.Button(footer,text='Save',command=save).pack(side='right'); ttk.Button(footer,text='Cancel',command=dlg.destroy).pack(side='right',padx=6)
    def open_boot_library(self):
        from boot_ui import boot_library_dialog
        return boot_library_dialog(self)

    def emulator_settings(self):
        from emulator_ui import launch_confirmation_enabled, save_launch_confirmation
        current = self.state.get('emulator')
        dlg = tk.Toplevel(self.win)
        dlg.title('Emulator settings')
        dlg.transient(self.win)
        frame, footer = dialog_layout(dlg)
        value = tk.StringVar(dlg, value=current or '')
        confirm = tk.BooleanVar(dlg, value=launch_confirmation_enabled(self))
        compact = tk.BooleanVar(dlg, value=self.state.get('compact_capture_folders', False))
        quick_method = tk.StringVar(dlg, value=self.state.get('dosbox_quick_method', 'Mount without booting'))
        ttk.Label(frame, text='DOSBox executable (blank = automatic detection)').pack(anchor='w')
        row = ttk.Frame(frame)
        row.pack(fill='x', pady=8)
        ttk.Entry(row, textvariable=value, width=60).pack(side='left', fill='x', expand=True)

        def browse():
            selected = filedialog.askopenfilename(parent=dlg, title='Choose DOSBox executable')
            if selected:
                value.set(selected)

        self.btn(row, 'Browse…', browse)
        ttk.Checkbutton(frame, text='Confirm before launching an 86Box virtual machine',
                        variable=confirm).pack(anchor='w', pady=4)
        ttk.Checkbutton(frame, text='Show single-image capture folders without a child row',
                        variable=compact).pack(anchor='w', pady=4)
        ttk.Label(frame, text='DOSBox Quick launch method').pack(anchor='w', pady=(8, 0))
        ttk.Combobox(frame, textvariable=quick_method, state='readonly', width=32,
                     values=('Mount without booting', 'Boot selected disk', 'Boot from library')).pack(anchor='w')
        self.btn(frame, 'Boot Disk Library…', self.open_boot_library)

        def save():
            path = value.get().strip()
            if path and not emulator(path):
                messagebox.showerror('Invalid executable', 'Choose an existing DOSBox executable.', parent=dlg)
                return
            if path:
                self.state['emulator'] = str(Path(path).resolve())
            else:
                self.state.pop('emulator', None)
            try:
                save_launch_confirmation(self, confirm.get())
            except (OSError, ValueError) as error:
                messagebox.showerror('Could not save 86Box preference', str(error), parent=dlg)
                return
            self.state['compact_capture_folders'] = compact.get()
            self.state['dosbox_quick_method'] = quick_method.get()
            self.save_state()
            self.populate()
            dlg.destroy()

        ttk.Button(footer, text='Save', command=save).pack(side='right')
        ttk.Button(footer, text='Cancel', command=dlg.destroy).pack(side='right', padx=6)
        return dlg

    def quick(self):
        if not self.current:
            return
        from boot_library import entry_path, preferred_boot_id
        method = self.state.get('dosbox_quick_method', 'Mount without booting')
        if method == 'Boot from library':
            entries = self.catalog_data.get('boot_disks', {})
            key = preferred_boot_id(entries, self.state.get('default_boot_disks', {}).get(self.collection.id))
            entry = entries.get(key)
            if not entry:
                self.launch_dialog()
                return
            try:
                boot = entry_path(self.collection, entry)
            except (OSError, ValueError) as error:
                self.error(error)
                return
            self.start([boot], self.current, True, False, 'auto', 'svga_s3', False)
        else:
            self.start([self.current], None, method == 'Boot selected disk', False, 'auto', 'svga_s3', False)

    def launch_dialog(self):
        if not self.current or self.session:
            return
        from boot_library import assignment
        from boot_ui import library_picker
        win = tk.Toplevel(self.win)
        win.title('Configure DOSBox session')
        win.transient(self.win)
        frame, footer = dialog_layout(win)
        selected = self.selected_disks()
        source = selected[0] if selected else self.current
        saved = self.state.get('dosbox_startup', {})
        method = tk.StringVar(win, value=saved.get('method', self.state.get('dosbox_quick_method', 'Mount without booting')))
        ttk.Label(frame, text='Startup method').pack(anchor='w')
        methods = ttk.Combobox(frame, textvariable=method, state='readonly', width=32,
                               values=('Mount without booting', 'Boot selected disk', 'Boot from library'))
        methods.pack(anchor='w')
        chooser, selection = library_picker(self, frame, 'DOSBox', saved.get('boot_disk'))
        chooser.pack(fill='x', pady=5)
        images = selected or [source]
        other = None
        swap = tk.BooleanVar(win)
        workspace = tk.BooleanVar(win, value=True)
        preserve = tk.BooleanVar(win)
        cycles = tk.StringVar(win, value='auto')
        machine = tk.StringVar(win, value='svga_s3')
        labels = tk.StringVar(win)
        ttk.Label(frame, textvariable=labels, wraplength=620).pack(anchor='w', pady=5)
        listing = tk.Listbox(frame, height=3)
        listing.pack(fill='x', pady=5)

        def update(*_):
            library = method.get() == 'Boot from library'
            chooser.configure(state='readonly' if library else 'disabled')
            drive_a = chooser.get() or 'Choose a library boot disk' if library else source.name
            drive_b = other.name if other else source.name if library else 'Empty'
            if swap.get():
                drive_a, drive_b = drive_b, drive_a
            labels.set(f'A: {drive_a}\nB: {drive_b}')
            listing.delete(0, 'end')
            for disk in images[1:]:
                listing.insert('end', disk.name)

        def add():
            path = self.pick()
            if path:
                images.append(path)
                update()

        def remove():
            if listing.curselection():
                images.pop(listing.curselection()[0] + 1)
                update()

        def choose_b(clear=False):
            nonlocal other
            path = self.pick() if not clear else None
            if path or clear:
                other = path
                update()

        row = ttk.Frame(frame)
        row.pack(fill='x')
        self.btn(row, 'Add swap disk…', add)
        self.btn(row, 'Remove swap disk', remove)
        self.btn(row, 'Choose additional disk…', choose_b)
        self.btn(row, 'Clear additional disk', lambda: choose_b(True))
        ttk.Checkbutton(frame, text='Swap A: and B:', variable=swap, command=update).pack(anchor='w')
        ttk.Checkbutton(frame, text='Mount local C: workspace when using internal DOS', variable=workspace).pack(anchor='w')
        ttk.Checkbutton(frame, text='Offer to save modified working images on exit', variable=preserve).pack(anchor='w')
        row=ttk.Frame(frame); row.pack(fill='x',pady=8)
        ttk.Label(row,text='CPU cycles').pack(side='left')
        ttk.Combobox(row,textvariable=cycles,values=('auto','max','300','1000','3000','10000','30000'),state='readonly',width=10).pack(side='left',padx=6)
        ttk.Label(row,text='Machine').pack(side='left')
        ttk.Combobox(row,textvariable=machine,values=('svga_s3','vgaonly','ega','cga','hercules','tandy','pcjr'),state='readonly',width=12).pack(side='left',padx=6)
        ttk.Label(frame, text='The guest boots from A: when booting. A separate B: uses a BIOS floppy slot. '
                  'Original images stay outside the emulator.', wraplength=620).pack(anchor='w')
        methods.bind('<<ComboboxSelected>>', update)
        chooser.bind('<<ComboboxSelected>>', update)
        update()

        def go():
            startup = method.get()
            booting = startup != 'Mount without booting'
            try:
                key, _, master = selection() if startup == 'Boot from library' else (None, None, None)
                a, b = assignment(startup, source, master, other, swap=swap.get())
                if not a:
                    raise ValueError('Drive A: needs an image. Choose another disk or undo the swap.')
                if len(images) > 1 and (master is not None or swap.get() or (booting and b)):
                    raise ValueError('Remove the swap queue to use a library boot disk, an A/B swap, or BIOS drive B:.')
                if self.start([a, *images[1:]], b, booting, workspace.get() and not booting,
                              cycles.get(), machine.get(), preserve.get()):
                    self.state['dosbox_startup'] = dict(method=startup, boot_disk=key)
                    self.save_state()
                    win.destroy()
            except (OSError, ValueError) as error:
                self.error(error)

        ttk.Button(footer,text='Launch DOSBox',command=go).pack(side='right')
        ttk.Button(footer,text='Cancel',command=win.destroy).pack(side='right',padx=6)
        return win

    def start(self,images,b,boot,workspace,cycles,machine,preserve):
        if self.session: self.status.set('An emulator session is already running'); return False
        s=None
        try:
            # Never mount an archive directory as C:, even if the archive root was changed.
            if workspace and (WORK.resolve().is_relative_to(self.root) or self.root.is_relative_to(WORK.resolve()) or any(Path(p).resolve().is_relative_to(WORK.resolve()) for p in images+([b] if b else []))): raise ValueError('C: workspace overlaps an archive location; disable C: for this session')
            cmd=emulator(self.state.get('emulator'))
            if not cmd: raise ValueError('DOSBox not found. Install DOSBox or DOSBox-X and choose its executable in Emulator settings.')
            s=Session(images,b,WORK if workspace else None,boot,cycles,machine,command=cmd); self.before=[digest(p) for p in s.copies] if preserve else []; s.launch(); self.session=s; self.preserve=preserve; recent=self.state.setdefault('recent',[])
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
                    target=filedialog.asksaveasfilename(parent=self.win,initialdir=HOME,initialfile=Path(src).stem+'-working'+Path(src).suffix,defaultextension=Path(src).suffix,title='Save modified working copy (Cancel to discard)')
                    if target:
                        try:
                            target=Path(target).resolve();
                            if target.is_relative_to(self.root): raise ValueError('Save working copies outside the archive root')
                            exclusive_copy(p,target)
                        except (OSError,ValueError) as e: self.error(e)
        except OSError as e: self.error(e)
        finally:
            try:
                s.cleanup(); self.status.set(f'Emulator exited ({code}); temporary images removed')
            except (OSError,ValueError) as e:
                self.status.set('Emulator exited; VM cleanup needs attention'); self.error(e)
            self.session=None; self.win.lift()
    def error(self,e): messagebox.showerror('Floppy Archive Explorer',str(e),parent=self.win)
    def close(self):
        if self.session: messagebox.showinfo('Emulator running','Exit the emulator first so its temporary copies can be cleaned up.',parent=self.win); return
        self.remember_note()
        if any(lane == 'decode' for _, lane in self.jobs):
            self.status.set('Wait for the decode to finish'); return
        if any((self.generation, lane) in self.jobs for lane in ('catalog-write', 'catalog-pending')):
            self.status.set('Wait for the catalog write to finish')
            return
        if self.note_drafts and not messagebox.askyesno('Unsaved notes',
                'Discard unsaved note drafts and close?', parent=self.win):
            return
        self.save_state()
        for callback in self.win.tk.splitlist(self.win.tk.call('after', 'info')):
            self.win.after_cancel(callback)
        self.win.destroy()

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('image',nargs='?'); p.add_argument('--root'); a=p.parse_args(); win=tk.Tk(); App(win,a.root,a.image); win.mainloop()
if __name__=='__main__': main()
