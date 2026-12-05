# Floppy Archive Explorer — 0.1

Separate desktop companion to `archive-floppy.py`. Ubuntu 24.04; Python 3.12+, Tkinter, DOSBox or DOSBox-X. No pip dependencies. Does not change the existing `explore-floppy` utility.

## Install
Extract the ZIP, enter the `floppy-archive-explorer` directory, and run `bash install.sh`. The installer uses apt only if Tkinter or an emulator is missing. Files are installed in `~/.local/share/floppy-archive-explorer/app`, with a command `~/.local/bin/floppy-archive-explorer` and an application-menu entry. Run `floppy-archive-explorer` (or the full path if `~/.local/bin` is not in PATH). An optional positional IMG path and `--root /path/to/archive` are supported.

## Workflow
- The archive root defaults to `~/floppy-archives/IBM`. Refresh (F5) after new captures; search by disk name or relative path. Open IMG accepts an external image. Favorites and recent launches are saved.
- Select a FAT12 image to browse folders. Double-click a file, or use View text / View hex. Preview is limited to 64 KiB. Extract selected (including a folder) or all into a newly created directory. Original files are read only.
- Quick launch opens a disposable copy as A: and runs DIR. Launch DOSBox lets you set B:, boot from A:, CPU cycles, graphics machine, optional dedicated writable C: and optional save of changed copies. Exit DOSBox to return to the same selection. DOSBox-X or Staging supports queued A: image swapping; classic DOSBox uses A:/B: or a boot queue. Ctrl+F4 is the standard swap shortcut; emulator-specific settings may vary. Boot mode does not mount the host-folder C: drive.
- Archive notes, favorites and local SHA-256 baselines are stored in `~/.config/floppy-archive-explorer/state.json` (or XDG_CONFIG_HOME). SHA-256 first records a baseline and subsequently checks against it, not an independently authenticated archive checksum. The dedicated C: workspace is `~/.local/share/floppy-archive-explorer/dosbox-c` (or XDG_DATA_HOME). Keep valuable files and links to archive files out of that writable workspace. DOSBox is not a security sandbox for untrusted software.
- Archive folder counts indicate files present, not completeness of each capture. FAT-copy mismatch is a warning, not a comprehensive capture-health assessment. Directory preview supports FAT12 with BPB and selected early DOS geometries; uses short 8.3 names, skips deleted and long-name entries; unsupported formats remain launchable but may need a different emulator. No raw flux/IMD parsing, file-content index, drag-and-drop, or non-FAT filesystem parser in this release.
- To uninstall the GUI, remove `~/.local/bin/floppy-archive-explorer`, `~/.local/share/applications/floppy-archive-explorer.desktop` and `~/.local/share/floppy-archive-explorer/app`. Leave notes and C: workspace intact unless you want to delete them.

## Tests
`python3 -m unittest -v` in the source directory. Synthetic FAT12 image, nested directories, extraction, invalid filesystem, simulated DOSBox modification and cleanup, A/B and boot queue. Actual DOSBox behavior should be verified on the target host.
