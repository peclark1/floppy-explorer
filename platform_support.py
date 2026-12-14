"""Platform-specific paths, host integration and safe extraction names."""
import os
import re
import shutil
import subprocess
from pathlib import Path


def locations(home=None, windows=None, env=None):
    home=Path.home() if home is None else Path(home)
    env=os.environ if env is None else env
    windows=os.name=='nt' if windows is None else windows
    default=home/'floppy-archives'/'IBM'
    if windows:
        data=Path(env.get('LOCALAPPDATA') or home/'AppData/Local')/'Floppy Archive Explorer'
        config=Path(env.get('APPDATA') or home/'AppData/Roaming')/'Floppy Archive Explorer'
        return default,config/'state.json',data/'cache'/'filename-index-v2.sqlite3',data/'dosbox-c'
    return (default,Path(env.get('XDG_CONFIG_HOME',home/'.config'))/'floppy-archive-explorer'/'state.json',Path(env.get('XDG_CACHE_HOME',home/'.cache'))/'floppy-archive-explorer'/'filename-index-v2.sqlite3',Path(env.get('XDG_DATA_HOME',home/'.local/share'))/'floppy-archive-explorer'/'dosbox-c')


def find_emulator(configured=None, windows=None, env=None):
    windows=os.name=='nt' if windows is None else windows
    env=os.environ if env is None else env
    if configured:
        p=Path(configured)
        # A stale explicit setting must not silently select a different emulator.
        return str(p.resolve()) if p.is_file() and (not windows or p.suffix.lower()=='.exe') else None
    names=('dosbox-x','dosbox','dosbox-staging')
    for name in names:
        found=shutil.which(name+('.exe' if windows else ''))
        if found: return found
    if windows:
        bases=[Path(env[k]) for k in ('ProgramFiles','ProgramFiles(x86)','LOCALAPPDATA') if env.get(k)]
        for base in bases:
            for folder in ('DOSBox-X','DOSBox','DOSBox-0.74-3','DOSBox Staging','DOSBox-Staging','Programs/DOSBox-X','Programs/DOSBox Staging'):
                for exe in ('dosbox-x.exe','dosbox.exe','dosbox-staging.exe'):
                    p=base/folder/exe
                    if p.is_file(): return str(p)
    return None


def open_host_path(path):
    if os.name=='nt': os.startfile(str(path))
    else: subprocess.Popen(['xdg-open',str(path)])


def validate_windows_paths(paths):
    """Reject Win32 device names, ADS, normalization and case collisions.

    Browse remains possible for Unix filenames that cannot be exported literally.
    Validate implicit parent directories too, before writing any files.
    """
    seen={}
    for path in paths:
        parts=path.split('/')
        for i,part in enumerate(parts):
            stem=part.split('.')[0].rstrip(' ').upper()
            if (not part or part in ('.','..') or part.endswith((' ','.')) or
                any(c in '<>:"\\|?*' or ord(c)<32 for c in part) or
                re.fullmatch(r'CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]',stem)):
                raise ValueError('Cannot extract this filename safely on Windows: '+path)
            prefix='/'.join(parts[:i+1]); key=prefix.casefold()
            if key in seen and seen[key]!=prefix:
                raise ValueError('Windows filename collision: '+seen[key]+' and '+prefix)
            seen[key]=prefix
