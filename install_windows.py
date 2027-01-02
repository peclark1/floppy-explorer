"""Per-user Windows installation; requires Python 3.12+ with Tcl/Tk."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
from platform_support import find_emulator, locations

APP_FILES=('explorer.py','fat12.py','session.py','archive_index.py','capture_health.py','health_ui.py','historical.py','platform_support.py','emulator_profiles.py','emulator_ui.py','box86.py','content_index.py','recovery.py','dos_backup.py','advanced_ui.py','catalog.py','catalog_ui.py','machine_profiles.py','machine_ui.py',
           'collections_model.py', 'catalog_store.py', 'migration.py', 'groups.py', 'collection_browser.py', 'collection_ui.py', 'group_ui.py', 'appearance.py','dialog_layout.py','boot_library.py','boot_ui.py','file_export.py','disk_browser.py','disk_actions.py','historical_pc.py','historical_pc_ui.py')


def install_files(source, destination):
    source=Path(source); destination=Path(destination)
    for name in APP_FILES:
        if not (source/name).is_file(): raise FileNotFoundError(source/name)
    destination.mkdir(parents=True,exist_ok=True)
    for name in APP_FILES:
        temp=destination/(name+'.new')
        shutil.copyfile(source/name,temp)
        temp.replace(destination/name)


def shortcut(target, script, link):
    # Pass paths as environment data, never interpolate paths into PowerShell code.
    env=dict(os.environ, FAE_TARGET=str(target), FAE_SCRIPT=str(script), FAE_LINK=str(link))
    link.parent.mkdir(parents=True,exist_ok=True)
    command=("$ErrorActionPreference='Stop'; "
             "$ws=New-Object -ComObject WScript.Shell; "
             "$s=$ws.CreateShortcut($env:FAE_LINK); "
             "$s.TargetPath=$env:FAE_TARGET; "
             "$s.Arguments='\"'+$env:FAE_SCRIPT+'\"'; "
             "$s.WorkingDirectory=[System.IO.Path]::GetDirectoryName($env:FAE_SCRIPT); "
             "$s.Description='Browse preserved floppy disk images'; $s.Save()")
    subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',command],env=env,check=True)


def main():
    if os.name!='nt': raise RuntimeError('This installer is for Windows only; use install.sh on Ubuntu.')
    if sys.version_info<(3,12): raise RuntimeError('Install Python 3.12 or newer from python.org first.')
    import tkinter
    # Test that the installed Python has a working Tcl/Tk distribution.
    root=tkinter.Tk(); root.withdraw(); root.destroy()
    _,state,_,workspace=locations()
    app=workspace.parent/'app'
    pythonw=Path(sys.executable).with_name('pythonw.exe')
    if not pythonw.is_file(): raise FileNotFoundError('pythonw.exe is missing; use a standard Python installation from python.org.')
    install_files(Path(__file__).resolve().parent,app)
    menu=state.parent.parent/'Microsoft/Windows/Start Menu/Programs/Floppy Archive Explorer.lnk'
    shortcut(pythonw,app/'explorer.py',menu)
    print('Installed Floppy Archive Explorer 0.12 in '+str(app))
    print('Launch Floppy Archive Explorer from the Start menu.')
    if not find_emulator(): print('DOSBox not found. Browsing works without it. To launch DOS software, install DOSBox or DOSBox-X and use Emulator settings to select its executable.')


if __name__=='__main__':
    try: main()
    except Exception as exc:
        print('Installation failed: '+str(exc),file=sys.stderr); sys.exit(1)
