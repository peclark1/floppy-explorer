"""Resizable Tk dialogs with independently visible actions."""
import tkinter as tk
from tkinter import ttk


def dialog_layout(win, padding=12):
    """Return a scrolling form and a footer that stays below its viewport."""
    win.resizable(True, True)
    frame = ttk.Frame(win)
    frame.pack(fill='both', expand=True)
    footer = ttk.Frame(frame, padding=(padding, 5, padding, padding))
    footer.pack(side='bottom', fill='x')
    canvas = tk.Canvas(frame, highlightthickness=0, height=1, width=1, background=win.cget('background'))
    scrollbar = ttk.Scrollbar(frame, orient='vertical', command=canvas.yview)
    canvas.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side='right', fill='y')
    canvas.pack(side='left', fill='both', expand=True)
    body = ttk.Frame(canvas, padding=padding)
    window = canvas.create_window(0, 0, anchor='nw', window=body)

    def reflow(event=None):
        canvas.itemconfigure(window, width=max(1, canvas.winfo_width()))
        canvas.configure(scrollregion=(0, 0, canvas.winfo_width(), body.winfo_reqheight()))

    def initial():
        if not win.winfo_exists():
            return
        win.update_idletasks()
        width = max(420, footer.winfo_reqwidth(), body.winfo_reqwidth() + scrollbar.winfo_reqwidth())
        height = footer.winfo_reqheight() + body.winfo_reqheight()
        # The current display may have several monitors in one desktop.
        # A conservative initial cap leaves room for decorations and scales through Tk.
        limit_width = max(280, min(1050, win.winfo_screenwidth() - 64))
        limit_height = max(220, min(700, win.winfo_screenheight() - 108))
        win.minsize(min(width, 520, limit_width), min(height, 330, limit_height))
        win.geometry(f'{min(width, limit_width)}x{min(max(240, height), limit_height)}')
        reflow()

    def wheel(event):
        target = event.widget
        if isinstance(target, (ttk.Treeview, tk.Text, tk.Listbox)):
            return None
        step = -1 if getattr(event, 'num', None) == 4 or getattr(event, 'delta', 0) > 0 else 1
        canvas.yview_scroll(step * 3, 'units')
        return 'break'

    def show_focus(event):
        widget = event.widget
        if widget is not body and str(widget).startswith(str(body) + '.'):
            y = widget.winfo_rooty() - body.winfo_rooty()
            top = canvas.canvasy(0)
            height = body.winfo_reqheight()
            if height > canvas.winfo_height():
                if y < top:
                    canvas.yview_moveto(y / height)
                elif y + widget.winfo_height() > top + canvas.winfo_height():
                    canvas.yview_moveto((y + widget.winfo_height() - canvas.winfo_height()) / height)

    for event in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
        win.bind(event, wheel, add='+')
    win.bind('<FocusIn>', show_focus, add='+')
    body.bind('<Configure>', reflow, add='+')
    canvas.bind('<Configure>', reflow, add='+')
    win.after_idle(initial)
    return body, footer


def show_modal(window, parent, initial=None):
    """Focus and grab a mapped transient, after any context menu has unposted."""
    window.transient(parent)
    window.update_idletasks()
    window.lift()
    window.grab_set()
    (initial or window).focus_set()
