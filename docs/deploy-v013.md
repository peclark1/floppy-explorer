# Deploy v0.13 on the iMac and DiskArchiving

Use these two TrueNAS paths for the production collection:

| Purpose | Path |
|---|---|
| Authoritative archive media | `/mnt/hobby/Archiving Backups/DiskArchiving/floppy-archives` |
| Shared collection catalog | `/mnt/hobby/Archive Catalogs/Floppy Collection` |
| Local capture staging on DiskArchiving | `/home/peclark/floppy-archives` |

Keep capturing locally and publishing with the existing `archive-backup` command. Both
Explorer installations browse the **parent** `floppy-archives` directory on TrueNAS so
that paths retain their `IBM/` prefix. Keep media read-only in Explorer and leave all
emulator executables, ROMs, VM directories, writable disks and workspaces on the
individual computers.

1. Have the storage administrator provision the catalog directory and grant both
   clients write access to it. The existing Hobby mounts passed two-way catalog
   validation with SMB 3.1.1, `cache=strict`, `actimeo=1`, and server-side byte-range
   locking enabled. The production catalog directory had yet to be provisioned
   at validation time.
2. With temporary media and a separate test catalog, have each computer make a change.
   Verify that the other sees it, that a stale editor reports a conflict, and that a
   client with its catalog mount unavailable displays the read-only stale state.
   Confirm that source media checksums are unchanged.
3. Install the approved version on each host. On the first computer, use **Collections**
   to enter the collection name and both directories, select **shared**, and click
   **Create catalog** once. On the second, enter its local mount paths to the same
   directories and use **Open / switch**. Verify the collection UUID on both computers.
4. Make private copies of each computer's
   `~/.config/floppy-archive-explorer/state.json`. On the first computer open
   **Archive management → Migrate v0.12** and select a copy. Add one alias per line.
   The authoritative root on the importing host maps to the collection root automatically.
   A source alias without a prefix maps to the collection root. A tab followed by
   `IBM` maps a source subdirectory to `IBM/` under the collection root.
   Examples for a catalog configured with the media path above:

   | Old absolute prefix | Relative prefix |
   |---|---|
   | `/home/peclark/floppy-archives` | empty |
   | `/home/peclark/floppy-archives/IBM` | `IBM` |
   | `/mnt/hobby/Archiving Backups/DiskArchiving/floppy-archives/IBM` | `IBM` |

5. Preview both state files with the same mappings. Review unresolved references and
   differing values before applying additions. Import the chosen source first, then
   preview the second again against that revision. Duplicates become no-ops. Resolve
   conflicts through the editor after checking the source values. Keep the state copies
   and a catalog snapshot.
6. Switch both hosts to the same catalog and test browsing, a metadata edit and a
   disposable emulator launch. A change to the media staging/publishing or TrueNAS/ZFS
   replication workflow is outside the Explorer deployment.

## Cross-machine validation on December 15, 2026

The iMac created a disposable catalog on the existing Hobby share and wrote a group
with two synthetic disk records. DiskArchiving read that revision, changed the group
name and a member role, and added a disk note. The iMac read all three changes.

Each host held a write transaction while the other attempted to write and received
a lock conflict. After lock release, both hosts rejected stale revisions. Two
simultaneous edits to different disk records were preserved after the rejected
writer refreshed and retried. Two simultaneous edits to the same disk note left the
accepted value intact and the stale retry was rejected. Both hosts agreed on the
complete final catalog and independently validated the six retained revisions (0–5).
The disposable catalog was removed. All 80 regression tests passed, including the
Tk tests under Xvfb.

At development time the private read-only preview found six importable logical emulator
associations on the iMac and three unresolved associations. DiskArchiving's three
associations duplicated entries from the iMac. Neither state copy had nonempty disk
notes, favorites, software groups, custom CP/M profiles, selected filesystem profiles
or documentation references to import. No production migration was applied.

## Deploy v0.13.1

Install the release on both hosts before adding boot definitions to the production
catalog. Installation preserves existing settings and schema 1 data. Back up the
catalog directory before approving the upgrade to schema 2, and include its
`Boot Disks` directory in future backups.

Use user-owned media for boot masters and record hardware compatibility after a
successful guest boot. Configure 86Box floppy drives and boot order in the VM BIOS
before launching with two disks or a persistent hard disk. The archive and library
images are copied locally for use by the guest. Explorer’s startup prompt is a
separate local setting and does not affect the VM lock. To persist the 86Box 6.0 quit
setting, update the emulator’s **Preferences** and press **OK**.

### Existing boot disk directories

For a shared directory of user-owned DOS images, open **Boot disks → Choose directory…**
on each updated computer and select the existing directory, for example
`/mnt/hobby/Archiving Backups/BootDisks`. Confirm the schema 3 upgrade once on the
first computer, then refresh the library on the other. No master images are copied.
Both computers must run the directory-aware release before upgrading the catalog.
The chosen directory is saved locally for each collection. Select a preferred boot disk
if the default DOS 6.22 image is not appropriate for the chosen virtual machine.
