# Floppy Archive Explorer

## Historical PC Profiles — 86Box

**Run historical PC…** is the era-oriented alternative to manually selecting an
existing VM. It targets 86Box 6.0; install 86Box and its compatible ROMs separately.
No OS installation media, ROMs or emulator binaries are bundled.

| Hardware profile | Representative era | CPU | Default RAM |
| --- | --- | --- | --- |
| IBM PC 5150 (1982) | 1981–1983 | 8088, 4.77 MHz | 256 KiB |
| IBM PC XT 5160 (1986) | 1983–1986 | 8088, 4.77 MHz | 640 KiB |
| IBM PC AT 5170 | 1984–1987 | 286, 8 MHz | 512 KiB |
| IBM PS/2 Model 30-286 | 1988–1990 | 286, 10 MHz | 1 MiB |
| IBM PS/2 Model 70 type 3 | 1988–1991 | 386DX, 25 MHz | 4 MiB |
| ASUS 386/33 | 1989–1992 | 386DX, 33 MHz | 8 MiB |
| ASUS VL/I-486SV2GX4 | 1992–1995 | 486DX2, 66 MHz | 16 MiB |
| Intel Plato | 1995–1997 | Pentium, 90 MHz | 32 MiB |
| IBM PCjr | 1984–1985 | 8088, 4.77 MHz | 128 KiB |
| Tandy 1000 SX | 1986–1988 | 8088, 7.16 MHz | 640 KiB |

Each profile has representative OS choices, graphics, floppy drives and fixed
HDD geometry where supported. Duplicate/customize a profile to change supported
CPU speed, RAM, video or drives without altering your existing machines. The
initial suggestion uses the floppy geometry or filename; it is not a compatibility
or bootability determination. PS/2, XENIX and OS/2 setups may require manual
reference disks, BIOS setup and appropriate installation media.

### Install once, then run archived software

1. Choose the hardware and OS, and select an installation/boot disk from the
   existing Boot Disk Library. Use **Add OS…** for a different OS/version.
2. Create a **Persistent machine** with a name. With no HDD template, its disk
   is blank. Boot the selected installation floppy or boot-library floppy and
   install the OS normally in 86Box. Close 86Box when finished.
3. Select the stopped machine and click **Snapshot machine as OS template…**.
   This copies the HDD and BIOS NVR files into a new template rather than
   modifying the original. The OS profile remembers the template and the
   collection's boot-disk choice. Alternatively, choose an existing full raw
   HDD image of exactly the profile's CHS size and save it as an OS template.
4. Choose **Clean session** and **Boot installed hard disk** for disposable
   runs using that template; choose **Persistent machine** to retain guest
   changes, or **Boot archived disk** to boot the selected floppy directly.

Archive images and library boot floppies are always copied to a private queue.
A: is used for the chosen boot floppy, B: for another compatible image. When
booting from HDD, compatible data media goes into B: (A: is empty). Other
selected images remain available through **Open floppy queue** and 86Box's
Media menu. Close 86Box before opening another session. Only modified floppy
copies may be explicitly exported; original media and HDD templates are not
mounted writable. A successful process start remembers the hardware, OS, mode
and selected persistent machine per archived disk on this host.

Managed HDDs, snapshots and BIOS files are local to
`~/.local/share/floppy-archive-explorer/historical-pcs` (or the corresponding
XDG/local Windows data directory), separate from the archive and catalog.
Back them up if you want to preserve installed software. The launcher regenerates
the managed VM's hardware config at each launch; persistent HDD and NVR survive,
but arbitrary hardware changes made in 86Box are not retained. If a session
crashes and leaves a lock, verify 86Box is stopped, back up the machine, and
inspect its `.historical-pc.lock` and `86box.cfg.fae-backup` before removing
stale markers. The old 86Box, DOSBox, MAME and SIMH launch paths remain available.

Validation: the generated hardware identifiers and configuration keys were
checked against 86Box 6.0 source. Automated tests cover disk isolation, geometry,
custom profiles, persistent machines and snapshots. Actual guest boot and
installation tests with ROMs must still be performed on the target system.

## Disk-centric Archive Explorer

The default **Disk list** view shows one row per archived disk, including capture-only
and manifest-only folders. It uses a flat list with set headings, not expandable trees.
A valid archive.json identifies a disk folder; loose media are associated only by
matching basename (including Explorer-generated derivative suffixes). Original
IMG/IMA files are preferred over derivatives. Select the image in the details panel
to browse a different variant. Double-click a disk to browse its image or decode
a capture. **Archive files…** lists media; Open folder exposes the original files.

- Grouped by title uses catalog groups first, then inferred disk numbering and
  normalized names. Disk numbers sort naturally, and likely missing slots and image
  counts appear in the set heading/details. Inferred grouping is visual only. It
  does not prove set membership or alter names. Version/platform qualifiers are retained.
- Search by disk or set name; use the **Without images**, **Needs decoding** and
  **Incomplete** filters. Image status describes file presence, not verified data
  integrity. Alternative sorting includes alphabetical, newest media modification,
  image size (a geometry hint), and decoding status.
- **Select set** (or double-click the heading) selects all displayed members.
  Clear filters to include the whole displayed set. Export selected images into a
  new numbered folder outside the archive, or launch the selected images as a
  DOSBox swap queue. Use the existing context menu to create/edit named catalog
  groups. The dedicated Groups view retains overlapping membership and unavailable
  catalog entries. Folders and All disks remain available as legacy views.
- **Re-decode…** accepts SCP with an installed Greaseweazle gw executable, a
  chosen format and optional track specification; it does not require connected
  hardware. Choose the decoder executable if it is not on PATH. IMD can be converted
  to IMG with an explicit supported IBM PC geometry only if every expected sector
  has recorded-good data. The existing IMD file recovery tool is available for
  incomplete captures.
- The decoder writes to a temporary candidate and publishes exclusively to a new
  filename after successful conversion. Confirm if saving a derivative beside the
  capture; existing media and checksum manifests are never overwritten. The new
  derivative is not part of the original checksum manifest. Review the decoder log
  for bad sectors or geometry errors: a produced IMG is not proof of a clean decode.
  No automatic decoding or archive modification occurs when browsing.


## v0.13.1 release notes

- **Rename archive…** is the primary capture correction command. Select an image inside a capture folder (with archive.json or SHA256SUMS), enter a corrected folder name, and review the proposed filenames. Matching capture-name prefixes are changed while read numbers and extensions remain intact; unrelated filenames and capture log contents are preserved. The operation updates capture labels, records previous labels and manifest hashes, verifies existing checksums, rebuilds checksum filename references and the changed manifest checksum, and moves shared catalog references. It copies and verifies replacements before publishing the catalog and removing originals. If interrupted, retain the old folders and inspect the replacement folders before retrying. On DiskArchiving, select the local floppy-archives staging root to rename both copies together. On another host, use an accessible staging mount or perform the rename from DiskArchiving; a shared-only rename can recreate the old name at the next backup unless staging is separately corrected. Close other Explorer instances and stop capture/backup jobs before renaming. Parent checksum manifests, invalid checksums, collisions and links are rejected. Other hosts must refresh their browser; their local emulator preferences are not automatically rewritten.

- **Boot disks → Choose directory…** registers existing floppy images from a shared or local directory without duplicating them. The library discovers new images when opened or refreshed, records SHA-256, infers standard raw floppy geometry from image size, and suggests DOS names/versions from filenames. New disks remain Unverified until tested. Choose the same directory (or its equivalent mount path) on each computer. A first directory-backed entry requires an explicit schema 3 upgrade; update all Explorer clients first. Existing imported and archive-reference boot disks are retained. A configured directory containing `Dos6.22.img` defaults to that image unless you choose another with Preferred.

- **Rename file…** in the disk browser changes one selected image's actual filename within its existing directory. It retains the extension, refuses collisions, moves shared image/group/boot-library references, and updates applicable SHA256SUMS filename entries without changing the image bytes. The source is retained until the new copy has been verified and the catalog revision published. If interrupted, inspect both names before retrying. Original capture folder names, capture history, companion images and other computers' local preferences are unchanged. Close other archive editors, pause capture/backup jobs and correct the corresponding staging filename and checksum references separately before the next publish; otherwise the old name can reappear. Refresh the browser on other computers after renaming.

- Single-image capture folders select their disk directly. Multi-image folders retain their children. The browser sorts numbers naturally and remembers expanded rows, pane widths and column widths. Use **Emulator settings** to hide extra child rows for single-image capture folders.
- Group actions work from headings and member disks. When an edit cannot save, Explorer reports the catalog status. Launch and editing dialogs use visible action footers with scrollable forms.
- **Boot disks** opens a collection library. Add an archive reference or copy a user-owned image, record its platform and emulator compatibility, and mark it known-good after testing. The preferred boot disk is a local setting. Emulators work on disposable copies of library masters and archived images.
- DOSBox and DOSBox-X support booting a library disk in A: with an archive disk in B:. 86Box can use compatible configured floppy drives or boot from the VM’s installed hard disk according to its BIOS. MAME IBM PC profiles use the actual first and second floppy devices. SIMH requires the exact controller profile in the entry’s compatibility list. Live MAME and SIMH library boots remain unverified.
- Explorer’s 86Box startup prompt is optional. The VM session lock remains active. The 86Box 6.0 quit checkbox changes an in-memory preference. To save the setting, use the emulator’s **Preferences → Emulator** and press **OK**, or use the supported per-profile quit option in Explorer’s Advanced settings. [86Box 6.0 preferences](https://86box.readthedocs.io/en/v6.0/usage/preferences.html)
- Installing v0.13.1 keeps existing catalogs at schema 1. Enabling the library requires a separate upgrade confirmation. See [schema compatibility](docs/catalog-v013.md#boot-disk-library-in-schema-2) and [deployment](docs/deploy-v013.md#deploy-v0131).
- [Browser in Light mode](docs/screenshots/v0131-browser-light.png) · [86Box in Light mode](docs/screenshots/v0131-86box-light.png) · [86Box in Dark mode](docs/screenshots/v0131-86box-dark.png) · [Boot Disk Library](docs/screenshots/v0131-boot-library.png)

## v0.13 release notes

- Named collections keep disk identities relative to the archive root. Configure a
  standalone catalog or open the same JSON catalog from different SMB clients.
- The disk browser offers **Folders**, **Groups**, and **All disks**. Search by media
  name, path or group name. Use Ctrl-click and Shift-click to select disks. The browser labels the active disk
  when multiple disks are selected.
- Use the browser context menu or **Archive management → Disk groups** to create
  packages, add or remove members, reorder disks, and assign volume numbers or roles.
  A disk can belong to several groups. Missing expected volumes and unavailable
  cataloged images have separate labels. Deleting a group preserves every image.
- Use the **Appearance** selector for System, Light or Dark. Changes apply immediately
  and persist on the current host. System follows GNOME or Windows appearance when
  detection is available, and falls back to Light. Native system dialogs may use the
  OS appearance. See the [light screenshot](docs/screenshots/v013-light.png) and
  [dark screenshot](docs/screenshots/v013-dark.png).

### Set up a collection

Use **Collections** to select the directory of images and a dedicated catalog directory
outside the archive. Select **local** for host-only storage or **shared** for SMB.
Choose **Create catalog** for a new collection and **Open / switch** for an existing
one. Give each machine the local mount paths it uses to reach the same collection.
See [the catalog format and concurrency protocol](docs/catalog-v013.md) and the
[TrueNAS deployment guide](docs/deploy-v013.md) for mount requirements, copy and
migration examples, backup and recovery.

The status bar shows media and catalog connections independently. **Connection
details** shows the catalog path and most recent connection error. An unavailable
catalog keeps its last in-memory snapshot visible as stale and read-only. The app
will prompt you to retry a write if another instance has advanced the catalog revision.
Standalone catalogs are available without SMB.

### Migrate metadata and upgrade

Install with the existing Linux or Windows installer. v0.13 reads host preferences
from the legacy state on first launch, then writes a separate preferences file.
Emulator configuration and workspaces stay in place. To carry forward shared metadata,
make a copy of `state.json` and use **Archive management → Migrate v0.12**. Set source
root aliases where necessary and review additions, unresolved references, duplicates
and conflicts before applying. Portable v0.12 and v0.13 exports are also importable
through the same archive management dialog.

v0.13 has no offline catalog editing or persistent offline cache. Live shared writes
require SMB server byte locks and coherent caching. An archive file is still browsable
without a shared catalog when its media root is reachable. Changes to existing legacy
state files after the first v0.13 launch require a new import. Groups do not infer disk
order or launch a group automatically.


## v0.12 — restored release and display scaling

This release restores the complete v0.11 development package to GitHub, preserving the existing archive management, historical filesystem and emulator features. Treeview rows now follow the active theme's actual font line height, with six pixels of padding and a minimum height of 26 pixels. This applies to the main disk and file lists and other dialogs using the shared Treeview style. No system-wide font or display settings need to be changed.

The original v0.11 package passed all 62 unit tests on Ubuntu. The equivalent local row-height fix was confirmed visually on an Ubuntu iMac; the repository implementation adds a regression test. Other dialog dimensions are unchanged and live emulator compatibility is unchanged from v0.11.



## v0.10 / v0.11 — archive management and historical machine profiles

This cumulative release retains v0.9.1 and adds two dialogs. No new Python dependencies.

### Archive management

* **Capture inventory:** recursively reads existing `archive.json` files, including folders without IMG files, and reports stored media sizes, original labels, recorded geometry and capture status. Missing or malformed manifests have notices. Recorded status is not a fresh verification. Export CSV or standalone escaped HTML outside the archive; existing files are not overwritten.
* **Integrity:** verifies existing `SHA256SUMS` entries, reports matches, mismatches, missing files and malformed/unsafe entries. It does not rewrite the checksums, invent new baselines or verify unlisted files. Verification is cancelable; canceled results are partial.
* **Software packages:** explicitly define expected volume count and assign paths to numbered volumes. Missing assignments or unavailable files are shown. Grouping does not rename, move, or edit disks. Volume counts are supplied by the user, not inferred from labels or backup headers.
* **Documentation:** link photos or scans already stored inside the current archive root to the selected image; open them in the host viewer. These are relative references, not copied or embedded documents. External documents must be placed in the archive by the user first.
* **Portable metadata:** export JSON outside the archive with relative image paths, notes, favorites, filesystem selections, recorded local checksum baselines, documentation links and package definitions. Import under a different archive root with the same relative layout. Existing local metadata wins on conflicts, which are reported. Emulator executables, workspaces, and custom CP/M definitions are machine-specific and are not exported. Documents themselves are not included; copy the archive and documents separately. The metadata import validates relative paths, but does not prove the target images are identical.

### Machine profiles

Select a disk, click **Machine profiles…**, and choose a MAME PC 5150, XT 5160, AT 5170, experimental Altos 586, or SIMH AltairZ80 DSK/HDSK controller. Existing 86Box machines remain available via the dedicated 86Box dialog. Suggestions are based on filesystem/name hints and do not establish the original hardware or bootability. A TAR disk is normally data media. Set emulator executable and (for MAME) absolute ROM directory; ROMs and emulators are not bundled. Only trusted local emulator executables should be used. MAME uses a temporary current directory, so an explicit absolute ROM directory is recommended.

Additional disks can be chosen in drive order or loaded from a defined software package up to the selected machine's supported drive count. The selected image stays first; choose the boot image before opening the dialog. To swap later volumes, create separate disposable copies first; do not mount archive originals. These templates use MAME `-flop1`/`-flop2` and SIMH `attach dsk0`/`hdsk0` commands. Controller slots and disk layouts may require the existing advanced launcher. SIMH's optional boot command is only appropriate for a compatible system image; arbitrary CP/M disks are not interchangeable.

MAME may retain its config, NVRAM and save-state directories in a dedicated workspace outside the archive. That is not a hard-disk provisioning system. Persistent installed hard disks remain supported through existing 86Box VMs. SIMH templates remain disposable sessions. The chosen template and settings are remembered per disk; additional disk selections are session-specific. Original images are copied before launch; the emulators themselves are not sandboxed.

**Altos 586:** driver name `altos586`, media switch `-flop1`. MAME's not-working status notes report that only the diagnostics floppy boots; this is experimental, not a working XENIX installation recipe. See https://wiki.mamedev.org/index.php/MNW and https://docs.mamedev.org/usingmame/usingmame.html. Actual ROM/hardware match and XENIX boot remain to be tested. MAME and SIMH guest launches have not been tested live for this release.

Validation: 62 unit tests on Linux, virtual-display startup of the new dialogs, inventory and 38 matching checksums from seven supplied backup-volume folders. Native Windows and live new emulator profiles remain untested. No media or ROM dumps are bundled.

## v0.9.1 — search usability

The **Content search…** dialog now starts in Files mode. Enter `AUTOEXEC.BAT` or `*.BAS` in Filename/path, and click **Search / scan** to check the collection. Use Content mode to search inside files; irrelevant controls are disabled. Duplicate disks ignores file-only filters. After the initial scan, editing a search field or switching modes re-queries the cached SQLite index after a short debounce, without decoding the images again. Click Search / scan to pick up new or changed captures and profile changes (refresh the main archive listing first if necessary). Rebuild index on next scan is a one-shot option. Clear filters resets the fields without changing the selected mode. The status shows matches, total indexed files, checked images (including ones with scan notices), and the number of notices. The report remains available while filtering.

Disk paths are displayed relative to the archive root; external images keep their full paths. Click column headers to sort (numeric sort for Bytes); click again to reverse. Horizontal scrolling, a full-path/hash detail area, and highlighted content excerpts make long values easier to inspect. Double-click to preview the selected file; Go to file reveals it in the main browser. CSV export preserves full paths and hashes in displayed sort order. The search remains capped at 20,000 displayed rows, with a notice if truncated. Content matches use the existing CP437/case-folded index, so highlighting applies to the normalized snippet rather than a full document. Live cached results are a snapshot, not proof that a disk image is still unchanged.

Validation: 56 automated tests passed on Linux plus an Xvfb GUI smoke test for mode switching, disabled fields, filename search, cache-only filtering, numeric sorting, relative paths, highlighting, clear filters, and retained notices. No changes to the recovery or emulator subsystems; native Windows remains untested. The same content-index database is reused.

## v0.8 + v0.9 — search, recovery and early DOS BACKUP

Install with the existing Linux or Windows installers; close the older explorer first. No new Python packages. Previous state, notes, profiles, and DOSBox workspace are preserved.

### Content search
Click **Content search…** below the archive list. Select Content (literal case-insensitive CP437 text, including printable binary strings), Files, Duplicate files, or Duplicate disks. Search names using the existing filename/path wildcard rules; filter file results by byte range and filesystem name. Duplicate groups use SHA-256 of extracted bytes or entire raw image bytes, not filenames; file filters narrow displayed group members, which may hide other copies. The result list is limited to 20,000 rows; use narrower searches. Select two file rows with Ctrl-click for a byte-position comparison and a bounded text diff; Strings shows printable ASCII runs with offsets. Double-click a file row to reveal it in the main browser. Export displayed results as CSV, and inspect the scan report for unsupported filesystems or read failures. A separate disposable SQLite content index (`content-index-v1.sqlite3`) lives next to the filename index; changed images and profiles are reindexed. Search covers complete IMG/IMA images in the current archive list, not recovered IMD candidates. It stores decoded file contents locally; delete the cache to remove indexed text. Search is not a Unicode-aware document decoder; file-date filtering is deferred. SHA-256 equality means byte equality of the available image/file representation, not a guarantee of a clean physical capture.

### IMD recovery
Click **IMD recovery…** and select one normalized logical IMD or explicitly choose multiple captures of the SAME physical disk. Enter the expected cylinders, heads, sectors per track, bytes per sector and first sector ID; choose FAT12 or TAR. Default geometry is 80/2/9/512/1. Do not use an unnormalized physical-scan IMD from a double-stepped capture. Geometry is explicit because missing tracks cannot be inferred safely from recorded counts. The reader maps each sector by CHR, preserves source SHA-256 and provenance, handles compressed IMD records, refuses mixed sector sizes/alternate CH maps/duplicate IDs, and distinguishes absent sectors, unavailable records, CRC-error records, conflicts and available recorded data. Multiple passes fill gaps only from non-CRC-error data; disagreeing good sectors are withheld, not voted on. No full IMG is created.

FAT12 requires intact boot/allocation metadata and matching FAT copies; it stops a directory at unavailable metadata and withholds incomplete/cross-linked file chains. TAR validates header checksums, skips hard links/special files in this recovery mode, and can locate candidate headers after gaps. Resynchronized TAR entries are provisional archive members, even when all their payload bytes are available. User confirmation is required to export those candidates. Incomplete files are listed but never silently zero-filled or exported as complete. Extraction creates a new folder outside the archive/source folders, and saves a sibling JSON report containing source hashes, sector provenance and file byte ranges. The tool cannot prove physical correctness, infer geometry, or recover metadata that was never captured. CP/M, Pascal and XENIX filesystem-level incomplete IMD recovery are not yet supported; traditional XENIX TAR is supported.

### DOS BACKUP
Click **DOS BACKUP…** and select complete IMG files from a single early DOS BACKUP set (DOS 2.x–3.2x, BACKUPID.@@@ layout). Reconstructs original relative paths, strips the 128-byte per-file wrappers, joins contiguous uniquely numbered split parts only when there is a terminal part, and reports missing volume numbers or conflicting parts. Dates and sequences are checked but cannot prove set identity; confirm disk grouping yourself. No restore to original host paths. Only complete files are exported to a new folder, with a sibling JSON report. DOS 3.3+ CONTROL/BACKUP pairs and proprietary backup formats are not implemented. Format references: https://www.ibiblio.org/pub/micro/pc-stuff/freedos/files/dos/restore/brtecdoc.htm and https://www.pcjs.org/documents/books/mspl13/msdos/encyclopedia/section3/ .

### Validation
54 automated tests (including the previous 48) plus Linux Tk GUI smoke testing. Real archived XENIX utilities IMD: 1431 good sectors, 9 missing; 95 regular-file entries located, 94 with available payload bytes (92 resynchronized/provisional), one incomplete. Real DOS backup volume labeled 23: internally volume 1, final flag set, five complete files under PASCAL. Six real IMG files indexed successfully, yielding 302 entries. Real multi-volume restoration has not yet been verified; tested split reconstruction with synthetic fixtures. Native Windows testing is outstanding. No original media were modified and no user disk images are distributed with this package.


Separate desktop companion to `archive-floppy.py`. Ubuntu 24.04 and experimental Windows 10/11 support; Python 3.12+, Tkinter, optional DOSBox or DOSBox-X (required for DOS sessions). No pip dependencies. Does not change the existing `explore-floppy` utility.

## Install on Ubuntu
Extract the ZIP, enter the `floppy-archive-explorer` directory, and run `bash install.sh`. The installer uses apt only if Tkinter or an emulator is missing. Files are installed in `~/.local/share/floppy-archive-explorer/app`, with a command `~/.local/bin/floppy-archive-explorer` and an application-menu entry. Run `floppy-archive-explorer` (or the full path if `~/.local/bin` is not in PATH). An optional positional IMG path and `--root /path/to/archive` are supported.

## Install on Windows 10/11 (0.6)
1. Install Python 3.12 or newer from https://www.python.org/downloads/windows/ using the standard installer with Tcl/Tk and the Python launcher enabled. No pip packages are needed.
2. Extract the entire ZIP into a normal folder (do not run from inside the ZIP). Close any existing Explorer window and double-click `install-windows.cmd`. This copies the application into `%LOCALAPPDATA%\Floppy Archive Explorer\app` and creates a Start menu shortcut. No administrator access is required. There is no bundled executable or third-party download in the installer.
3. Start **Floppy Archive Explorer** from the Start menu. Choose **Change root** to select your local or accessible network archive directory. You can browse, preview, index and extract supported disk images without an emulator.
4. For DOS sessions, install DOSBox or DOSBox-X separately from its official site (https://www.dosbox.com/ or https://dosbox-x.com/). The explorer checks PATH and common installation directories. If it cannot find your emulator, open **Emulator settings…**, browse for its `.exe` and save. Clearing the setting restores automatic discovery. The same setting is available on Linux.
5. Upgrade by extracting a newer release into a fresh directory and running `install-windows.cmd` again after closing the explorer. Notes and the C: workspace are preserved. To remove the app, delete its `app` folder and the Start menu shortcut; do not delete the data folders unless you want to remove preferences and workspace files too.

Windows preferences: `%APPDATA%\Floppy Archive Explorer\state.json`; local index: `%LOCALAPPDATA%\Floppy Archive Explorer\cache`; persistent C: workspace: `%LOCALAPPDATA%\Floppy Archive Explorer\dosbox-c`. The default archive root is `~/floppy-archives/IBM` on both platforms, and can be changed in the GUI. Windows uses the normal temporary directory for disposable disk copies and mounts the dedicated C: directory directly rather than requiring symlinks or developer mode. Native folder opening uses Windows Explorer. The original IMG/IMA is never mounted in DOSBox. The emulator is not a security sandbox. Some legacy DOSBox builds may fail on non-ASCII paths or network/UNC paths; select a compatible emulator or use a local ASCII-path setup if necessary. Network archives can be slower to index.

Windows cannot represent every Unix filename: extraction rejects reserved device names, alternate-stream syntax, forbidden characters, trailing dots/spaces and case-colliding paths before writing files. Such filenames remain visible in the disk browser; use Linux for faithful extraction of those files. This is not a Windows filesystem image reader.

**Validation status:** 35 unit tests passed on Linux, including simulated Windows discovery, paths, filename rejection, installer file-copy/upgrade and shortcut invocation. Native Windows startup, shortcut creation, and actual DOSBox sessions have not yet been tested. A Windows/Linux GitHub Actions matrix is provided for future CI runs; no hosted runs are claimed. This release is a Windows testing candidate, not a signed MSI or standalone executable.

## Workflow
- The archive root defaults to `~/floppy-archives/IBM`. Refresh (F5) after new captures; search by disk name or relative path. Open IMG accepts an external image. Favorites and recent launches are saved.
- Select an image to browse supported filesystems. Double-click a file, or use View text / View hex. Preview is limited to 64 KiB. Use **Extract selected** or **Extract all** to copy files into a new directory on the host. Ctrl-click to select multiple files or folders. Use **Drag selected…** to prepare disposable copies. On Ubuntu with GTK 4 and PyGObject, drag the files from the window that opens into Files. Other setups open the prepared copies in the host file manager. Explorer expires old drag copies on subsequent exports prepared this way.
- Quick launch opens a disposable copy as A: and runs DIR. Launch DOSBox lets you set B:, boot from A:, CPU cycles, graphics machine, optional dedicated writable C: and optional save of changed copies. Exit DOSBox to return to the same selection. DOSBox-X or Staging supports queued A: image swapping; classic DOSBox uses A:/B: or a boot queue. Ctrl+F4 is the standard swap shortcut; emulator-specific settings may vary. Boot mode does not mount the host-folder C: drive.
- Archive notes, favorites and local SHA-256 baselines are stored in `~/.config/floppy-archive-explorer/state.json` (or XDG_CONFIG_HOME). SHA-256 first records a baseline and subsequently checks against it, not an independently authenticated archive checksum. The dedicated C: workspace is `~/.local/share/floppy-archive-explorer/dosbox-c` (or XDG_DATA_HOME). Keep valuable files and links to archive files out of that writable workspace. DOSBox is not a security sandbox for untrusted software.
- Archive folder counts indicate files present, not completeness of each capture. FAT-copy mismatch is a warning, not a comprehensive capture-health assessment. Directory preview supports FAT12 with BPB and selected early DOS geometries; uses short 8.3 names, skips deleted and long-name entries; unsupported formats remain launchable but may need a different emulator. No built-in raw flux decoder or drag-and-drop; SCP re-decoding requires external Greaseweazle. See the historical filesystem section for non-FAT support.
- To uninstall the GUI, remove `~/.local/bin/floppy-archive-explorer`, `~/.local/share/applications/floppy-archive-explorer.desktop` and `~/.local/share/floppy-archive-explorer/app`. Leave notes and C: workspace intact unless you want to delete them.

## Collection-wide filename search (0.2)
Click **Find files…** or press Ctrl+Shift+F. Enter `*.BAS`, `README`, or `SUBDIR/*.DAT`. Searches are case-insensitive; plain terms match part of a filename, and patterns containing a slash match the full internal path. The search discovers images in the archive root as it stood when the search window was opened, plus previously opened external images. Close/reopen the window after changing the root. Searches run in a worker thread; Stop cancels between images. Double-click a result or use Go to file to select its disk and expand its folder. Preview file opens the existing viewer. Results show at most 10,000 rows; narrower searches can reveal more. Scan report lists skipped images and reader warnings. A skipped image is not proof that it lacks a matching file.

The disposable SQLite index is in `~/.cache/floppy-archive-explorer/filename-index-v2.sqlite3` (or XDG_CACHE_HOME). Image identity, size and modification/change times invalidate old entries; select Rebuild index for a forced rescan. The index does not contain file contents and is not an integrity checksum. It is never stored inside the archive root. You can delete it while the application is closed. Window geometry, last selected disk and last filename query persist in the existing preferences. Existing notes and C: workspace are unaffected by upgrading.

## Capture health and collection statistics (0.3)
- Select an IMG and open the **Capture health** tab. An exact same-stem IMD in its directory is selected automatically only if unique. Other IMDs in the directory are candidates; select the correct capture manually or use Open IMD. Raw-only archives can be inspected via Open IMD even without a selected IMG. IMD records are analyzed read-only, including compressed records, optional cylinder/head maps, mixed sector sizes and variable-size tables. Track rows identify recorded unavailable sectors, CRC-error data and deleted-data address marks. Double-click a track for the sector ID map. Deleted marks alone are not failures.
- IMG size is only a common PC geometry hint; FAT12 layout comes from the filesystem reader. IMD geometry describes recorded track coordinates, not necessarily physical stepping or the original disk's full geometry. Missing records that are absent from IMD cannot be counted; a report of no recorded errors does not certify a complete capture. SCP files are inventoried; explicit re-decoding uses an external Greaseweazle executable. No data comparison between IMG and IMD is performed.
- **Collection stats…** scans all media folders under the current archive root, including folders with no IMG. It counts file types, stored bytes and per-IMD status; double-click a folder for individual IMD results. Counts are per file/folder, not unique physical disks or verified capture sets. Scans run in a worker thread; Stop returns partial results. Reopen the window for a fresh scan. Parse failures are separate from recorded media errors. No archives are modified.
- IMD format reference: https://old-file-viewer.bobpritchett.com/docs/imagedisk-format/ (ImageDisk format and sector record definitions).

## Historical filesystems (0.4 and 0.5)
The **Filesystem profile** selector is in Disk contents. Auto checks FAT12, standard UCSD Pascal, classic XENIX 1K, early word-swapped 512-byte XENIX and traditional TAR; if multiple readers match, select the correct one explicitly. CP/M has no universal magic number or geometry, so the application never automatically assumes it is CP/M. Choose a known profile; the selection is saved per image outside the archive. The filename index includes the profile in its cache key and indexes all supported readers. Changing profiles invalidates that image's cached index on the next search. The v2 cache is rebuilt independently of the old cache. Notes, checksums, favorites and C: workspace are unaffected.

### CP/M 2.x and CP/M-86 (0.4)
- Built-in profiles: IBM 3740 8-inch logical-sector order or ascending sector-ID order with standard skew 6; IBM PC CP/M-86 160K and 320K, Kaypro II/IV, Amstrad CPC system/data in logical-sector order. These are specific layouts, not universal device profiles. Exact image size is checked; matching size alone does not establish the correct format. Except for IBM 3740 skew-6 mode, all expect already logical track and sector order. No automatic side-order or skew correction, no DSK container decoding. Different formats may require conversion to logical raw bytes first.
- User areas appear as USER00–USER15 virtual directories. Multiple extents are assembled; 128-byte record lengths and trailing padding are preserved, not trimmed. Deleted entries, CP/M 3 metadata and sparse files are not recovered. Invalid allocation vectors, cross-linked blocks, bad directory names, missing intermediate extents and incompatible layouts are rejected rather than silently guessed. A wrong but plausible profile can still yield incorrect file data; compare extracted data with an independent tool before relying on it.
- Profile reference: https://sources.debian.org/src/cpmtools/2.20-1/diskdefs/ ; directory/extent format: https://old-file-viewer.bobpritchett.com/docs/cpm-disk-format/ .

### UCSD Pascal and XENIX (0.5)
- UCSD p-System: standard 512-byte logical blocks with directory at blocks 2–5; both byte orders; volume label, contiguous file extents and exact final-block byte count. No Apple sector-order conversion, embedded volumes, duplicate directories or native Pascal text decoding. Text is shown as generic decoded bytes; hex view and raw extraction preserve original bytes. Reference: https://markbessey.blog/2025/04/30/ucsd-pascal-in-depth-2/ .
- XENIX: experimental classic little-endian whole-volume XENIX filesystem with 1024-byte blocks and standard superblock magic, 64-byte inodes, 14-character directory names, nested directories and direct/indirect data block addresses. Special devices and possible symlinks are omitted; hard-linked regular files are copied as independent byte streams. Other 512-byte variants, partitioned images, System V variants, other byte orders and damaged/unrecognized layouts are not supported; see 0.5.1 below for the validated early XENIX variant and TAR media. Directory listing does not verify every data block; extraction may report further corruption. Reference: https://docs.kernel.org/6.14/filesystems/sysv-fs.html and https://sources.debian.org/src/linux/4.19.235-1/include/linux/sysv_fs.h .
- All readers operate on raw IMG/IMA data, read only, without mounting filesystems or changing captured images. DOSBox remains a separate protected session launcher; it does not emulate CP/M, XENIX or the p-System automatically. Filesystem detection is not an integrity or completeness certificate. The readers have synthetic-fixture coverage; the 0.5.1 XENIX/TAR readers also have real-media validation as described below.

## Roadmap
- 0.1: baseline GUI, read-only FAT12 browser and protected DOSBox sessions.
- 0.2: indexed filename search and restored window/selection.
- 0.3: IMD capture health, geometry and collection statistics.
- 0.4: CP/M 2.x filesystem support with explicit profiles (included in 0.5).
- 0.5: UCSD Pascal and experimental classic XENIX 1K support; synthetic fixtures, real-media validation pending.
- 0.6: Windows per-user installer and emulator settings (native Windows validation pending).
- 0.7: additional emulators and format profiles.
- 0.8: full-text search and duplicate file identification.
- 0.9: archive reporting and portable metadata.
- 1.0: mature documentation, packaging and community distribution.

## Tests
`python3 -m unittest -v` in the source directory. Synthetic FAT12 image, nested directories, extraction, invalid filesystem, simulated DOSBox modification and cleanup, A/B and boot queue. Actual DOSBox behavior should be verified on the target host.

## 0.5.1 — Real-media XENIX compatibility

- Early XENIX / V7-style: 512-byte blocks, superblock at byte 512, inode table at byte 1024, little-endian 16-bit values, word-swapped 32-bit values and high-byte-first packed 24-bit block pointers. There is no superblock magic on the tested volume. Auto detection requires plausible volume/free-list bounds, valid directory relationships and readable regular-file block maps. This is structural validation, not proof of the precise OS version or capture completeness. The older 1K reader is retained.
- Traditional TAR: uncompressed archive directly on a disk image, including pre-ustar headers, checksum validation, nested paths and historical hard-link headers with nonzero target sizes but no payload. Hard links are copied as ordinary independent files. Special files and symbolic links are not created. Two zero end blocks were required in 0.5.1; see the 0.5.2 exception below. Unused floppy slack after the marker is ignored. Extended TAR formats, multi-volume reconstruction and truncated payloads are not supported.
- Both formats are included in the filesystem profile selector and Auto detection, browsing, preview, extraction and collection-wide search. Cache signatures are versioned to retry previously unsupported images. No archive data is written.

Real-media validation (private test inputs, not included in this distribution):

* XENIX ROOT RUNTIME V2.4CS0: 720 KiB image, 990 logical 512-byte filesystem blocks, 38 regular file paths, 6 directories, 21 special entries skipped. All regular file paths successfully extracted.
* XENIX UTILITIES RUNTIME V2.4CS0: 720 KiB image, 113 file paths, including three hard links; 18 synthesized directory paths. All extracted contents match Python's independent TAR reader. 26 of 27 common file paths match the root filesystem image byte-for-byte; `etc/mtab` differs in length (64 versus 0 bytes).
* XENIX 2.5AS0 RUNTIME UTILITIES: no IMG was created by the archiver because cylinder 0/head 1 is missing. The first recorded track begins with a traditional TAR header. This release intentionally does not reconstruct or zero-fill incomplete images.
* 27 unit tests and a virtual-display GUI smoke test passed. Actual captured media are not included, and no physical disk was reread.

## 0.5.2 — Full-floppy TAR and absolute Unix paths

- Traditional TAR members and hard-link targets beginning with `/` are mapped to the virtual disk root. Extraction remains relative to the chosen destination; traversal components, unsafe names, collisions, unresolved links and existing destination files remain rejected. No host links or special files are created.
- A TAR stream whose checksum-validated headers and padded payloads end exactly at the 720 KiB floppy boundary is accepted even without the two normal zero end blocks. A warning explicitly states that the end marker is absent and the archive may continue on another disk. Short/truncated payloads and invalid headers still fail. This is not general multi-volume reconstruction or a guarantee of archive completeness.
- Index signature updated so previously unsupported images are automatically retried.
- Real-media validation (private images not redistributed): Horizon Word Processor V3.251 disk 1 of 2, 113 files / 653,550 bytes; WORKNET 1.1A, 31 files / 359,315 bytes; XENIX CLEO 1.02 IOP, 1 file / 119,896 bytes. All 145 paths and file contents matched Python's independent TAR reader; extraction and indexing verified; source image hashes unchanged.
- 29 automated tests passed, plus virtual-display GUI browsing, capture-health and indexed result navigation for all three images.

## 0.7 — additional emulators and custom CP/M layouts

**Other emulator…** launches a foreground emulator process using temporary copies of up to four selected media files. Select a disk, click the button, and choose MAME, 86Box, SIMH or Custom. The executable and machine-specific arguments can be saved for each image. The original DOSBox buttons are unchanged. Emulator installation, compatible system ROMs and machine-specific setup are your responsibility; no ROMs or emulators are bundled. Filesystem detection is not a bootability test. Data disks and raw TAR volumes are generally not boot disks.

- **86Box (5.2+ with `-P`)**: pick the executable; leave VM directory blank for a disposable VM or select a dedicated existing VM directory outside the archives for a persistent XENIX installation. The explorer copies the floppy images to a temporary folder and displays their full paths before launch. The folder is also copied to the clipboard. Mount those copies using 86Box's Media menu; no automatic disk insertion in this version. Choose a compatible PC machine and drive, and disable Check BPB for non-DOS floppies where necessary. For a persistent VM, eject temporary floppies before exiting. Virtual hard disks, BIOS settings, and other media in your chosen VM directory are writable and are not managed or backed up by the explorer. Do not configure that VM to mount archive originals. Docs: https://86box.readthedocs.io/en/latest/hardware/diskimages.html and https://86box.readthedocs.io/en/v5.2/usage/manager.html.
- **MAME**: default example arguments `["ibm5170", "-flop1", "{disk1}"]`. Substitute the appropriate machine and device switches (use MAME's `-listmedia` for the machine). For two floppy drives, add `"-flop2", "{disk2}"` only if supported. Add `"-rompath", "/your/roms"` if needed. See https://docs.mamedev.org/usingmame/usingmame.html.
- **SIMH**: configure the exact simulator, e.g. `altairz80`, and startup commands appropriate to the emulated controller. The default example attaches the first copy but leaves `boot dsk0` commented out; do not boot until the machine and format are correct. The startup file uses relative copied image filenames and runs in the temporary directory. Linux needs GNOME Terminal or xterm for interactive SIMH. Windows uses a new console.
- **Custom**: trusted foreground executable and arguments as a JSON array (no shell expansion). `{disk1}` through `{disk4}` resolve to copies; `{session}` is the temporary folder; `{script}` is the SIMH startup file. Include `{disk1}` in the arguments or SIMH startup script. Do not enter original archive paths or launch a detached process: the copies are cleaned up when the tracked process exits. External emulators are not sandboxed, and the explorer cannot guarantee the behavior of custom scripts or externally configured machines.
- Use Replace disk 1 or Add disk to select IMD, SCP, DSK, 86F, TD0, IMG or IMA images. Actual support depends on the emulator/controller. No format conversion occurs. If there is no selected IMG, Other emulator opens a file chooser. The filesystem browser focuses on IMG/IMA; the disk list also shows capture-only archives.
- Modified floppy copies can optionally be saved outside the archive root when a session ends. A persistent 86Box VM's own storage is separate. The main window remains open and monitors the foreground process.

**Custom CP/M profiles**: click Custom… next to the filesystem selector and enter a JSON object such as:

```json
{"My documented layout": {"tracks": 77, "sectors": 26, "sector_size": 128, "boot": 2, "block": 1024, "entries": 64, "skew": 1}}
```

Restart to apply the profile, then explicitly select it. Tracks are flattened surface tracks in the image's existing order; boot is reserved tracks, block is the CP/M allocation block size, entries is the directory entry count, and skew is the sector ordering step. This reader still requires the documented track order and CP/M 2.x extent/allocation rules. It does not infer unknown media geometry or perform arbitrary side-order remapping. Index signatures include custom profile values so layout changes invalidate cached results.

Validation: 42 automated tests on Linux, including subprocess modification of working copies, MAME and SIMH argument/script generation, disposable and persistent 86Box directory handling, invalid placeholders, and custom profile validation. GUI dialog tested under Xvfb. Actual 86Box/MAME/SIMH launches and guest boot tests, and native Windows testing, remain outstanding. No source or releases have been pushed to GitHub by this package.

## 0.7.1 — streamlined 86Box launching

The new **86Box…** button supersedes the manual 86Box workflow described in 0.7. Select an archived image, open this dialog, choose a stopped, dedicated VM from the discovered machines, and optionally choose a second image for drive B:. The selected archive is initially drive A:. Use Browse to select an `86box.cfg` outside the default VM locations. The executable setting from 0.7 is retained and can be changed under Advanced. No manual command-line arguments are required.

- The application searches `$XDG_DATA_HOME/86Box/Virtual Machines` (default `~/.local/share/86Box/Virtual Machines`), `~/86Box VMs`, and `~/Library/86Box/Virtual Machines`. Additional locations can be selected manually.
- Auto drive selection retains a compatible drive when possible. Common raw PC sizes can suggest a drive type, but size is not a unique physical-format identifier. For ambiguous 720 KiB media, select 5.25-inch or 3.5-inch explicitly if the existing drive does not resolve the ambiguity. Nonstandard media may require an explicit override. A change of drive hardware may require updating the emulated CMOS/BIOS; no guest BIOS settings are edited automatically. Leave Check BPB off for non-DOS disks. Boot order and whether the image is bootable depend on the selected VM and its firmware.
- **Save profile** associates the VM, drive settings and executable with the currently selected archive. **86Box quick** or Ctrl+Shift+B reuses that association and mounts the selected image in A: (B: empty); the full dialog is available to change the VM or add a second disk. A confirmation reminds you to close any other instance of that VM. The explorer cannot reliably detect a separately running 86Box Manager instance.
- The selected VM directory and its hard disks remain persistent and writable. Only use a dedicated VM whose other media, shared folders and devices do not reference archive originals. The explorer is not a sandbox. Before starting, it copies the selected floppy images into a temporary folder, backs up `86box.cfg`, then inserts those copies in the existing `[Floppy and CD-ROM drives]` section. Old floppy mounts, host-floppy device references, and floppy history entries are removed. Existing hard disk configuration and unrelated settings are retained. The emulator is started with `-P` pointing at the actual VM directory. Do not open or modify the same VM elsewhere while the session is running.
- On normal tracked-process exit, the launcher removes floppy mount/history references (including manually mounted floppy references), keeps other saved VM settings and virtual disk changes, and deletes the disposable copies after optionally offering to save modified copies. If process startup fails, it restores the exact pre-launch config. `86box.cfg.fae-backup` is an exclusive session marker and pre-launch backup. On Linux, a new launch can recover a stale backup when the prior working folder is gone and no running VM is detected. If the explorer cannot verify ownership, close 86Box, back up the current config, inspect the backup, and remove stale floppy paths from the current config or restore the backup if appropriate. Only then remove `86box.cfg.fae-backup`. Do not restore old archive-original mounts and then run them writable. Hard disk contents are not rolled back by restoring a config. This backup protects the configuration, not the VM's disk contents.
- The config keys and drive type strings were checked against 86Box v6.0 source (`src/config.c`, `src/floppy/fdd.c`). The v0.7 manual integration was successfully booted with IBM PC DOS 3.30 on an IBM AT; v0.7.1 automatic mounting still needs live 86Box testing. Other emulators retain the advanced dialog and working-copy behavior. Native Windows testing remains outstanding.
