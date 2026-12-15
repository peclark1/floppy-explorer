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
   clients write access to it. The iMac's existing Hobby mount passed a writable-catalog
   test. DiskArchiving's current mount uses `nobrl`, so Explorer opens shared catalogs
   read-only there. Configure a server-locking SMB mount for DiskArchiving's catalog
   directory during deployment. You may keep media on a separate read-only mount. The corresponding catalog mount must use normal
   SMB byte-range locking and coherent caching, such as Linux `cache=strict`.
   Update those mounts only as part of an approved deployment.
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

At development time the private read-only preview found six importable logical emulator
associations on the iMac and three unresolved associations. DiskArchiving's three
associations duplicated entries from the iMac. Neither state copy had nonempty disk
notes, favorites, software groups, custom CP/M profiles, selected filesystem profiles
or documentation references to import. No production migration was applied.
