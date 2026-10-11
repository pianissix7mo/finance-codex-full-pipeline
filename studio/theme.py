"""Small, native ttk theme for the Windows desktop; never touches video styles."""
import os
from tkinter import ttk, font

COLORS = {
    'background': '#F7F7F5', 'panel': '#FFFFFF', 'text': '#202124',
    'secondary': '#777777', 'line': '#E8E8E5', 'button': '#252525',
    'success': '#365F4C', 'warning': '#8A692F', 'danger': '#883F3F',
}


def enable_windows_dpi():
    """Request native DPI before Tk creates a window; tolerate an existing policy."""
    if os.name != 'nt':
        return
    import ctypes
    try:
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except (AttributeError, OSError):
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        ctypes.windll.user32.SetProcessDPIAware()


def configure(root):
    scale = max(1.0, root.winfo_fpixels('1i') / 96.0)
    px = lambda value: round(value * scale)
    available = set(font.families(root))
    body = next((f for f in ('Microsoft YaHei UI', 'Segoe UI') if f in available),
                font.nametofont('TkDefaultFont').actual('family'))
    title = 'Segoe UI' if 'Segoe UI' in available else body
    for name in ('TkDefaultFont', 'TkTextFont', 'TkMenuFont', 'TkHeadingFont'):
        font.nametofont(name).configure(family=body, size=11)
    root.configure(background=COLORS['background'])
    root.option_add('*Font', (body, 11))
    root.option_add('*Background', COLORS['background'])
    root.option_add('*Foreground', COLORS['text'])
    root.option_add('*Listbox.background', COLORS['panel'])
    root.option_add('*Listbox.selectBackground', '#EAEAE7')
    root.option_add('*Listbox.selectForeground', COLORS['text'])
    root.option_add('*TCombobox*Listbox.background', COLORS['panel'])
    root.option_add('*TCombobox*Listbox.foreground', COLORS['text'])
    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('.', font=(body, 11), background=COLORS['background'],
                    foreground=COLORS['text'], bordercolor=COLORS['line'],
                    lightcolor=COLORS['line'], darkcolor=COLORS['line'])
    style.configure('TFrame', background=COLORS['background'])
    style.configure('Panel.TFrame', background=COLORS['panel'])
    style.configure('TLabel', background=COLORS['background'])
    style.configure('Title.TLabel', font=(title, 23), foreground=COLORS['text'])
    style.configure('Section.TLabel', font=(body, 14))
    style.configure('Muted.TLabel', foreground=COLORS['secondary'])
    style.configure('Panel.TLabel', background=COLORS['panel'],
                    foreground=COLORS['secondary'], font=(body, 10))
    style.configure('TButton', padding=(px(12), px(7)), relief='flat',
                    background='#EFEFEC', borderwidth=1)
    style.map('TButton', background=[('disabled', '#F0F0ED'), ('pressed', '#DDDDD9'),
                                    ('active', '#E7E7E3')],
              foreground=[('disabled', '#A0A09A')],
              bordercolor=[('focus', '#777777')])
    style.configure('Primary.TButton', background=COLORS['button'], foreground='white')
    style.map('Primary.TButton', background=[('disabled', '#DDDDD8'),
              ('pressed', '#101010'), ('active', '#3D3D3D')],
              foreground=[('disabled', '#969690'), ('!disabled', 'white')])
    style.configure('Danger.TButton', background='#F4E9E7', foreground=COLORS['danger'])
    style.map('Danger.TButton', background=[('disabled', '#F0F0ED'),
              ('pressed', '#E6CFCA'), ('active', '#ECDAD6')],
              foreground=[('disabled', '#A0A09A'), ('!disabled', COLORS['danger'])])
    style.configure('TCombobox', padding=px(5), arrowsize=px(14),
                    fieldbackground=COLORS['panel'], background=COLORS['panel'])
    style.map('TCombobox', fieldbackground=[('disabled', '#F2F2EF'),
              ('readonly', COLORS['panel'])], foreground=[('disabled', '#A0A09A')],
              selectbackground=[('readonly', COLORS['panel'])],
              selectforeground=[('readonly', COLORS['text'])],
              bordercolor=[('focus', '#777777')])
    style.configure('TEntry', padding=px(5), fieldbackground=COLORS['panel'])
    style.map('TEntry', fieldbackground=[('readonly', '#F3F3F0')],
              bordercolor=[('focus', '#777777')])
    style.configure('Treeview', background=COLORS['panel'], fieldbackground=COLORS['panel'],
                    rowheight=px(30), borderwidth=0)
    style.map('Treeview', background=[('selected', '#EAEAE7')],
              foreground=[('selected', COLORS['text'])])
    style.configure('Treeview.Heading', background='#F1F1EE', relief='flat',
                    padding=(px(8), px(7)), font=(body, 10))
    style.map('Treeview.Heading', background=[('active', '#EAEAE6')])
    style.configure('TScrollbar', background='#DDDDD7', troughcolor=COLORS['background'],
                    arrowsize=px(12), borderwidth=0, relief='flat')
    style.configure('Horizontal.TProgressbar', background=COLORS['success'],
                    troughcolor=COLORS['line'], borderwidth=0, thickness=px(7))
    return px, body
