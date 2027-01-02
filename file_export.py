"""Export disposable copies of archived files for native drag and drop."""
from pathlib import Path, PurePosixPath
import shutil
import tempfile
import time
import subprocess
import sys

from platform_support import open_host_path


def export_selection(entries, selected):
    """Return selected roots and their descendants in filesystem order."""
    selected_paths = {PurePosixPath(entry.path) for entry in selected}
    roots = [
        entry for entry in entries
        if (path := PurePosixPath(entry.path)) in selected_paths
        and not any(parent in selected_paths for parent in path.parents)
    ]
    root_paths = {PurePosixPath(entry.path) for entry in roots}
    return roots, [
        entry for entry in entries
        if (path := PurePosixPath(entry.path)) in root_paths
        or any(parent in root_paths for parent in path.parents)
    ]


def stage_drag(reader, roots, entries, staging, archive_root):
    staging = staging.resolve()
    archive_root = archive_root.resolve()
    if staging.is_relative_to(archive_root) or archive_root.is_relative_to(staging):
        raise ValueError('The drag export folder overlaps the archive. Use Extract selected instead.')
    staging.mkdir(mode=0o700, parents=True, exist_ok=True)

    # File managers may copy after acknowledging a drop. Keep completed copies
    # available and expire old batches on subsequent drags.
    cutoff = time.time() - 24 * 60 * 60
    for old in staging.glob('copy-*'):
        try:
            if not old.is_symlink() and old.is_dir() and old.stat().st_mtime < cutoff:
                shutil.rmtree(old)
        except OSError:
            continue

    batch = Path(tempfile.mkdtemp(prefix='copy-', dir=staging))
    try:
        reader.extract(entries, batch)
    except (OSError, ValueError):
        shutil.rmtree(batch, ignore_errors=True)
        raise
    return batch, tuple(str(batch / entry.path) for entry in roots)


def open_drag_window(batch, paths):
    """Open the platform drag surface without running its event loop in Tk."""
    if sys.platform.startswith('linux'):
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), str(batch), *paths])
    else:
        open_host_path(batch)


def run_drag_window(batch, paths):
    try:
        import gi
        gi.require_version('Gtk', '4.0')
        gi.require_version('Gdk', '4.0')
        from gi.repository import Gdk, Gio, Gtk
    except (ImportError, ValueError):
        open_host_path(batch)
        return

    if not hasattr(Gdk, 'FileList'):
        open_host_path(batch)
        return

    app = Gtk.Application(flags=Gio.ApplicationFlags.NON_UNIQUE)

    def activate(application):
        window = Gtk.ApplicationWindow(application=application, title='Drag exported files')
        window.set_default_size(380, -1)
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        for side in ('top', 'bottom', 'start', 'end'):
            getattr(panel, 'set_margin_' + side)(18)
        window.set_child(panel)
        heading = Gtk.Label(label='Drag to a folder in your file manager')
        heading.set_xalign(0)
        panel.append(heading)

        card = Gtk.Frame()
        card.set_cursor_from_name('grab')
        names = [Path(path).name for path in paths]
        caption = '\n'.join(names[:4])
        if len(names) > 4:
            caption += f'\n… and {len(names) - 4} more'
        label = Gtk.Label(label=caption, xalign=0, wrap=True)
        for side in ('top', 'bottom', 'start', 'end'):
            getattr(label, 'set_margin_' + side)(12)
        card.set_child(label)
        panel.append(card)
        source = Gtk.DragSource()
        source.set_actions(Gdk.DragAction.COPY)
        files = Gdk.FileList.new_from_list([Gio.File.new_for_path(path) for path in paths])
        source.set_content(Gdk.ContentProvider.new_for_value(files))
        card.add_controller(source)
        window.present()

    app.connect('activate', activate)
    app.run([sys.argv[0]])


if __name__ == '__main__':
    run_drag_window(Path(sys.argv[1]), sys.argv[2:])
