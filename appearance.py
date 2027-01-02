"""Application palette, operating-system preference, and Tk widget theming."""
import os
import re
import subprocess
import sys
import tkinter as tk
from tkinter import ttk


MODES = ('System', 'Light', 'Dark')
PALETTES = {
    'Light': dict(window='#f0f2f5', panel='#ffffff', control='#e4e9ef', text='#1b2430',
                  muted='#566474', border='#aeb9c7', selected='#275d9a', selected_text='#ffffff',
                  focus='#155fa9', error='#9d281d', warning='#795000'),
    'Dark': dict(window='#24272c', panel='#1b1e23', control='#31363e', text='#ebedf1',
                 muted='#adb6c1', border='#535f6c', selected='#365477', selected_text='#ffffff',
                 focus='#81b6fa', error='#ffa99e', warning='#ffd481'),
}


def system_mode():
    if os.name == 'nt':
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                               r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize') as key:
                return 'Light' if winreg.QueryValueEx(key, 'AppsUseLightTheme')[0] else 'Dark'
        except OSError:
            return 'Light'
    commands = {
        'linux': ('gsettings', 'get', 'org.gnome.desktop.interface', 'color-scheme'),
        'darwin': ('defaults', 'read', '-g', 'AppleInterfaceStyle'),
    }
    if sys.platform in commands:
        try:
            value = subprocess.run(commands[sys.platform], capture_output=True, text=True,
                                   timeout=0.4, check=True).stdout.strip().strip("'").casefold()
            if value in ('prefer-dark', 'dark'):
                return 'Dark'
        except (OSError, subprocess.SubprocessError):
            pass
    return 'Light'


def configure_treeview_rows(win, style):
    """Grow rows with the selected theme's font and the user's DPI."""
    font = style.lookup('Treeview', 'font') or 'TkDefaultFont'
    linespace = int(win.tk.call('font', 'metrics', font, '-linespace'))
    style.configure('Treeview', rowheight=max(26, linespace + 6))


class Appearance:
    def __init__(self, root, mode):
        self.root = root
        self.style = ttk.Style(root)
        self.style.theme_use('clam')
        self.mode = None
        self.effective = None
        self.set(mode)
        root.bind_all('<Map>', self.mapped, add='+')
        root.after(4000, self.follow_system)

    def follow_system(self):
        if self.mode == 'System':
            effective = system_mode()
            if self.effective != effective:
                self.set('System', effective)
        self.root.after(4000, self.follow_system)

    def set(self, mode, effective=None):
        self.mode = mode if mode in MODES else 'System'
        self.effective = effective or (system_mode() if self.mode == 'System' else self.mode)
        p = self.palette = PALETTES[self.effective]
        s = self.style
        s.configure('.', background=p['window'], foreground=p['text'],
                    bordercolor=p['border'], darkcolor=p['control'], lightcolor=p['control'],
                    troughcolor=p['panel'], selectbackground=p['selected'],
                    selectforeground=p['selected_text'], arrowcolor=p['text'],
                    insertcolor=p['text'], focuscolor=p['focus'])
        s.map('.', foreground=[('disabled', p['muted'])])
        for name in ('TButton', 'Treeview.Heading', 'TNotebook.Tab', 'TMenubutton', 'TScrollbar'):
            s.configure(name, background=p['control'])
            s.map(name, background=[('selected', p['window']), ('pressed', p['selected']),
                                    ('active', p['control'])],
                  bordercolor=[('focus', p['focus']), ('active', p['focus'])])
        s.configure('TButton', padding=(6, 4))
        s.configure('Title.TLabel', font=('TkDefaultFont', 17, 'bold'))
        s.configure('Sub.TLabel', font=('TkDefaultFont', 11, 'bold'))
        s.configure('Warning.TLabel', foreground=p['warning'])
        for name in ('TEntry', 'TCombobox', 'TSpinbox', 'Treeview'):
            s.configure(name, fieldbackground=p['panel'], background=p['panel'])
            s.map(name, fieldbackground=[('readonly', p['panel']), ('disabled', p['window'])],
                  foreground=[('disabled', p['muted']), ('selected', p['selected_text'])],
                  bordercolor=[('focus', p['focus'])],
                  background=[('selected', p['selected'])])
        for name in ('TCheckbutton', 'TRadiobutton'):
            s.configure(name, indicatorcolor=p['panel'])
            s.map(name, indicatorcolor=[('selected', p['focus'])],
                  background=[('active', p['control'])])
        s.configure('TProgressbar', background=p['selected'])
        for pattern, value in (
            ('*TCombobox*Listbox.background', p['panel']), ('*TCombobox*Listbox.foreground', p['text']),
            ('*TCombobox*Listbox.selectBackground', p['selected']),
            ('*TCombobox*Listbox.selectForeground', p['selected_text']),
        ):
            self.root.option_add(pattern, value, 'interactive')
        configure_treeview_rows(self.root, s)
        self.paint(self.root, recursive=True)

    def paint(self, widget, recursive=False):
        p = self.palette
        try:
            if isinstance(widget, (tk.Tk, tk.Toplevel, tk.Frame, tk.Canvas)):
                widget.configure(background=p['window'])
            elif isinstance(widget, (tk.Text, tk.Listbox, tk.Entry)):
                widget.configure(background=p['panel'], foreground=p['text'],
                                 selectbackground=p['selected'], selectforeground=p['selected_text'],
                                 highlightcolor=p['focus'], highlightbackground=p['border'],
                                 highlightthickness=1, relief='flat')
                if isinstance(widget, (tk.Text, tk.Entry)):
                    widget.configure(insertbackground=p['text'])
            elif isinstance(widget, tk.Menu):
                widget.configure(background=p['panel'], foreground=p['text'],
                                 activebackground=p['selected'], activeforeground=p['selected_text'],
                                 disabledforeground=p['muted'])
            elif isinstance(widget, ttk.Combobox):
                popup = widget.tk.call('ttk::combobox::PopdownWindow', str(widget))
                widget.tk.call(popup + '.f.l', 'configure', '-background', p['panel'],
                               '-foreground', p['text'], '-selectbackground', p['selected'],
                               '-selectforeground', p['selected_text'])
            elif isinstance(widget, ttk.Treeview):
                widget.tag_configure('issue', foreground=p['error'])
                widget.tag_configure('review', foreground=p['warning'])
                widget.tag_configure('set-header', background=p['control'], foreground=p['text'])
            if recursive:
                for child in widget.winfo_children():
                    self.paint(child, True)
        except tk.TclError:
            # Native or platform-specific widgets may own their appearance.
            pass

    def mapped(self, event):
        widget = event.widget
        if isinstance(widget, tk.Misc):
            self.paint(widget)
        if isinstance(widget, tk.Toplevel):
            width, height = widget.winfo_screenwidth() - 48, widget.winfo_screenheight() - 90
            match = re.match(r'([0-9]+)x([0-9]+)', widget.geometry())
            if match:
                w, h = map(int, match.groups())
                if w > width or h > height:
                    widget.geometry(f'{min(w, width)}x{min(h, height)}')
