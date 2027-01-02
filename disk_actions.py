"""Explicit derivative creation and export. Never overwrite a source or archive file."""
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from session import exclusive_copy
from capture_health import RAW_HINTS
from recovery import Geometry, Media

FORMATS = ('ibm.160', 'ibm.180', 'ibm.320', 'ibm.360', 'ibm.720', 'ibm.1200', 'ibm.1440', 'ibm.2880')


def publish_new(candidate, target):
    # If copying fails, remove only the file this operation exclusively created.
    with candidate.open('rb') as src:
        out = target.open('xb')
        try:
            with out:
                shutil.copyfileobj(src, out)
                out.flush()
                os.fsync(out.fileno())
        except BaseException:
            target.unlink(missing_ok=True)
            raise


def decode(source, target, fmt, executable, collection, tracks=''):
    source, target = Path(source), Path(target)
    if source.suffix.lower() not in ('.scp', '.imd'):
        raise ValueError('Select an SCP or IMD capture.')
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}', fmt):
        raise ValueError('Choose a valid Greaseweazle format identifier.')
    if target.suffix.lower() != '.img':
        raise ValueError('Output must be an IMG file.')
    if source.is_relative_to(collection.media_root):
        collection.identity(source)
    if target.resolve().is_relative_to(collection.media_root.resolve()) and not target.is_relative_to(collection.media_root):
        raise ValueError('Choose a canonical archive path, not a filesystem alias.')
    if target.is_relative_to(collection.media_root):
        collection.identity(target)
        if target.parent != source.parent:
            raise ValueError('Archive derivatives must be saved alongside their source.')
    if target.exists() or target.is_symlink():
        raise FileExistsError(f'Output already exists: {target}')
    with tempfile.TemporaryDirectory(prefix='floppy-decode-') as temp:
        candidate = Path(temp) / 'decoded.img'
        if source.suffix.lower() == '.imd':
            if fmt not in FORMATS:
                raise ValueError('Select an IBM PC geometry for IMD conversion.')
            media = Media([source], Geometry(*RAW_HINTS[int(fmt.split('.')[1])]))
            bad = sum(x != 'recorded-good' for x in media.status)
            if bad:
                raise ValueError(f'{bad} sectors are missing, conflicting or CRC-damaged. No IMG written; use IMD recovery to extract available files.')
            candidate.write_bytes(media.data)
            log = f'All {len(media.status)} expected sectors have recorded-good data in the selected geometry.'
        else:
            args = [executable, 'convert', '--format', fmt]
            if tracks:
                if len(tracks) > 200 or tracks.startswith('-'):
                    raise ValueError('Invalid Greaseweazle track specification.')
                args += ['--tracks', tracks]
            result = subprocess.run(args + [str(source), str(candidate)],
                                    capture_output=True, text=True, errors='replace', timeout=300)
            log = (result.stdout + '\n' + result.stderr).strip()
            if result.returncode or not candidate.is_file() or candidate.stat().st_size == 0:
                raise ValueError('Greaseweazle did not produce an image.\n' + log[-6000:])
        # Re-check path after the conversion; no existing file may be replaced.
        if target.is_relative_to(collection.media_root):
            collection.identity(target)
        publish_new(candidate, target)
    return log


def decode_dialog(app, disk):
    win = tk.Toplevel(app.win)
    win.title('Re-decode archived capture')
    win.transient(app.win)
    frame = ttk.Frame(win, padding=14)
    frame.pack(fill='both', expand=True)
    ttk.Label(frame, text=disk.title, style='Sub.TLabel').pack(anchor='w')
    source = tk.StringVar(value=next((p.name for p in disk.captures if p.suffix.lower()=='.scp'), disk.captures[0].name))
    ttk.Label(frame, text='Source capture').pack(anchor='w', pady=(8,0))
    ttk.Combobox(frame, textvariable=source, values=[p.name for p in disk.captures],
                 state='readonly', width=55).pack(fill='x')
    fmt = tk.StringVar()
    ttk.Label(frame, text='Greaseweazle disk format (choose or type a supported format)').pack(anchor='w', pady=(8,0))
    ttk.Combobox(frame, textvariable=fmt, values=FORMATS).pack(fill='x')
    tracks = tk.StringVar()
    ttk.Label(frame,text='Optional SCP track selection (e.g. c=0-39:h=0-1:step=2)').pack(anchor='w',pady=(8,0))
    track_entry=ttk.Entry(frame,textvariable=tracks)
    track_entry.pack(fill='x')
    executable = tk.StringVar(value=shutil.which('gw') or '')
    ttk.Label(frame, text='Greaseweazle executable').pack(anchor='w', pady=(8,0))
    row = ttk.Frame(frame); row.pack(fill='x')
    ttk.Entry(row, textvariable=executable).pack(side='left', fill='x', expand=True)
    def browse():
        path = filedialog.askopenfilename(parent=win, title='Choose Greaseweazle executable')
        if path: executable.set(path)
    app.btn(row, 'Browse…', browse)
    ttk.Label(frame, text='A new derivative IMG will be created. Original files and checksum manifests will not be changed. Decode success is not proof of a clean capture; review the decoder output.', wraplength=540).pack(anchor='w', pady=10)
    status = tk.StringVar()
    ttk.Label(frame, textvariable=status, wraplength=540).pack(anchor='w')
    generation = app.generation
    def start():
        if app.generation != generation:
            win.destroy(); return
        p = next(x for x in disk.captures if x.name == source.get())
        f = fmt.get().strip()
        exe = executable.get().strip()
        if not f or (p.suffix.lower() == '.scp' and not exe):
            status.set('Choose the format and install or select the gw executable.')
            return
        if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}', f):
            status.set('Invalid format identifier.')
            return
        name = filedialog.asksaveasfilename(parent=win, initialdir=disk.folder,
                    initialfile=p.stem + '.decoded-' + f + '.img', defaultextension='.img',
                    filetypes=[('Disk image', '*.img')], title='Save new derivative (no overwrite)')
        if not name:
            return
        target = Path(name).expanduser().absolute()
        if target.is_relative_to(app.root) and not messagebox.askyesno('Add archive derivative',
              'Add this new IMG beside the original capture? Existing files and manifests will remain unchanged.', parent=win):
            return
        collection = app.collection
        selected_tracks = tracks.get().strip()
        def done(log):
            if not target.is_relative_to(app.root): app.external.append(target)
            app.refresh(prefer=target)
            if win.winfo_exists():
                win.destroy()
            from health_ui import show_text
            show_text(app.win, 'Decode result', f'Created {target}\n\n{log or "No decoder output."}')
        def failed(error):
            if win.winfo_exists():
                run.state(['!disabled'])
                status.set('Decode failed; no existing file was overwritten.')
            app.error(error)
        if app.background('decode', lambda: decode(p, target, f, exe, collection, selected_tracks), done, failed):
            run.state(['disabled'])
            status.set('Decoding capture…')
    def recover():
        p = next(x for x in disk.captures if x.name == source.get())
        from advanced_ui import recovery_dialog
        win.destroy()
        recovery_dialog(app, initial=[p])
    def sync(*_):
        is_imd=source.get().lower().endswith('.imd')
        recovery.state(['!disabled'] if is_imd else ['disabled'])
        track_entry.configure(state='disabled' if is_imd else 'normal')
    run = ttk.Button(frame, text='Decode to IMG…', command=start)
    run.pack(side='right', pady=8)
    ttk.Button(frame, text='Close', command=win.destroy).pack(side='right', padx=6)
    recovery=ttk.Button(frame, text='IMD file recovery…', command=recover)
    recovery.pack(side='left',pady=8)
    source.trace_add('write', sync)
    sync()


def export_images(app):
    images = app.selected_disks()
    if not images: return
    dest = filedialog.askdirectory(parent=app.win, title='Choose an export folder outside the archive')
    if not dest: return
    try:
        folder = Path(dest).resolve()
        if folder.is_relative_to(app.root.resolve()):
            raise ValueError('Choose a destination outside the archive.')
        # Each export gets a fresh directory; numbered names preserve swap order
        # and avoid collisions when capture folders all contain 'disk.img'.
        folder = Path(tempfile.mkdtemp(prefix='floppy-set-', dir=folder))
        targets = [folder / f'{i:03d}-{p.name}' for i, p in enumerate(images, 1)]
        for p, target in zip(images, targets):
            if p.is_relative_to(app.root): app.collection.identity(p)
            exclusive_copy(p, target)
        app.status.set(f'Exported {len(images)} images to {folder}')
    except (OSError, ValueError) as error:
        app.error(error)
