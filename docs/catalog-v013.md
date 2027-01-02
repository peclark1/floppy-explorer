# v0.13 catalog format and storage protocol

A collection has a permanent UUID, a display name, a media root and a catalog directory.
Each host stores its own paths and catalog mode in `preferences-v013.json` next to legacy
`state.json`. The original state file remains available for migration or a v0.12 rollback.
Keep each catalog outside its media tree, including in standalone mode. Linux and
Windows clients can use different mount paths for the same collection UUID.

## Schema 1

`catalog.json` is the conventional snapshot copy. The authoritative commits are the
numbered immutable `catalog.<revision>.json` files. Both use UTF-8 JSON with these top-level fields:

| Field | Representation |
|---|---|
| `schema` | Integer catalog schema version, currently 1 |
| `collection_id` | Canonical UUID, generated when the catalog is created |
| `name` | Collection name recorded at creation |
| `revision` | Nonnegative integer, incremented for each committed change |
| `images` | Object keyed by collection-relative paths using forward slashes |
| `groups` | Object keyed by stable group UUID |
| `custom_cpm_profiles` | Object keyed by user-assigned profile name, using the existing CP/M geometry definition |

Each image record can contain `notes`, `research`, a `favorite` boolean, a `filesystem_profiles`
selection, `checksums` and `hashes` preserved as recorded strings, `catalog_documents`
with relative references, and a logical `emulator` association such as SIMH. All other
emulator settings, local indexes, window geometry and appearance stay in host preferences
or host cache files.

A group has `id`, `name`, optional `type`, `description`, `notes`, `publisher`, `platform`,
`version`, an optional integer `expected` count and an ordered `members` array. Each member
has a `path`, optional integer `number` and text `role`. A null path with a number represents
an explicitly missing volume. Unassigned numbers up to the expected count are shown as
missing implicitly. A member with a path still counts as cataloged when the image is
unavailable. Use exact archive spelling for paths. Two files with identical bytes retain
independent identities. Traversal, Windows-incompatible names and symlink aliases are
rejected at the path boundary.

Portable export uses `floppy-explorer-catalog-v2`, which carries images, groups and custom
CP/M profiles without the source catalog UUID or revision. The importer also understands
v0.12's portable v1 packages and state files. Existing values are preserved on conflict.

## Concurrent access and recovery

1. Clients read complete snapshots and check the collection UUID and revision. The main
   browser polls every three seconds, checks revisions rather than modification dates,
   and displays its last in-memory snapshot as stale if the share becomes unavailable.
2. Writers obtain an exclusive nonblocking byte-range lock on byte zero of the permanent
   sidecar `catalog.lock`. Linux uses POSIX record locking, which CIFS forwards to the SMB
   server on a supported mount. Windows uses the corresponding CRT byte-range lock on
   the mapped SMB drive or UNC path. Every writer uses this protocol, including recovery.
   Leave the sidecar in place. The operating system closes the handle on process exit.
3. While holding the lock, the writer opens and validates the current document and
   compares its revision with the revision the user edited. If they differ, Explorer
   reports a conflict and reloads the latest catalog. The edit must be reviewed and
   retried against that revision. Concurrent edits to different fields are also retried
   after a revision change. A note draft stays in the open application after a conflict.
4. A writer reserves the next revision with an exclusive, server-side create of
   `catalog.<revision>.rev`. Even a stale client that acquired the write lock cannot
   overwrite a newer revision. The writer flushes a unique temporary file in the same
   directory and atomically publishes the immutable numbered JSON revision. Then it
   atomically replaces the conventional `catalog.json` snapshot. Readers discover the
   latest immutable revision even when SMB still caches the older conventional name.
   Interrupted writers can leave ignored `.catalog-*.tmp` files.
5. If the conventional snapshot is invalid or missing, the newest valid retained
   revision opens read-only. Review it, then use **Archive management → Recover catalog**
   to publish the reviewed copy at a new revision. The damaged conventional snapshot,
   if present, is retained separately. In standalone mode this can also resolve a
   stalled reservation. For a shared reservation that remains ahead of every
   published revision, check the catalog directly on the server. After stopping all
   writers, preserve the directory and move the confirmed orphaned reservation aside
   before reopening Explorer. Never remove a reservation for a published revision.
On Linux the shared catalog requires a verified CIFS/SMB mount. The app triggers
automount by opening the configured directory and anchors operations to that opened
filesystem. A mount with `nobrl` can read complete revisions in read-only mode. The app refuses
shared writes on that mount and rejects `cache=loose` entirely. It cannot initialize a
catalog if the network mount is absent. Windows shared catalogs require a mapped network drive or UNC
directory on SMB. Use a server/mount setup that supports byte-range locks and atomic
same-directory replacement. A mount or permission failure blocks shared writes.

Include the whole catalog directory in backups or snapshots. Revisions are kept without
automatic pruning in v0.13. Restore or prune with every Explorer instance closed, after
backing up current data. Remove abandoned temporary files only when all writers are
stopped. The catalog can be restored independently of the media. Existing replication
can continue unchanged.

## Boot Disk Library in schema 2

v0.13.1 reads and edits schema 1. Saving the first boot definition or applying a
portable import with boot records explicitly upgrades the catalog to schema 2 in
a locked transaction. Installing the application or opening the library leaves
the catalog schema unchanged. The upgrade keeps the previous numbered revision.
Old clients cannot write the new schema. Upgrade all clients before enabling the
library in a production collection.

Schema 2 adds a `boot_disks` object keyed by stable UUID. A definition stores a name,
a collection-relative image reference tagged `archive` or `imported`, verification
status, compatibility labels and optional OS, version, platform, architecture,
drive type, geometry, notes and SHA-256. Explorer explicitly copies imported images
into `Boot Disks` beside the catalog with UUID filenames and verifies their SHA-256
before use. Emulators receive disposable working copies. Standalone catalogs use the
same layout and locking protocol.

Removing a definition keeps the original archive image or imported master.
An interrupted publication can leave an unreferenced imported master. Include
`Boot Disks` in catalog backups. An earlier catalog revision can still refer to
an imported master. Portable format v3 carries definitions and omits image bytes.
Restore imported masters under their UUID filenames before applying an export to
another catalog. The import preview reports missing or mismatched masters.

## Directory-backed boot disks in schema 3

The Boot Disk Library can use an existing directory of master images without copying
or renaming them. Use Choose directory on each host to configure its local path to the
same directory. The path is a host-local collection preference; shared entries hold
only a single filename (kind `directory`), a stable UUID, and a SHA-256 baseline.
Files are discovered when the library opens or Refresh library is selected. Discovery
adds missing definitions but never replaces edits or an existing checksum. An image
whose bytes change is rejected at launch until the library definition is explicitly
reviewed. Removing a directory entry leaves the file in place, so the next scan can
rediscover it. New entries are Unverified even when a standard image size is recognized.

The first discovery that adds entries requires explicit approval to upgrade to schema 3;
existing schema 1 and 2 catalogs and imported masters are supported. Upgrade all clients
before using schema 3. Portable format v4 carries directory-backed definitions, not the
source files or machine-specific directory settings. Configure the source directory
before importing an export. Back up the external boot disk directory separately along
with the catalog and any imported masters. Emulator launches continue to use disposable
working copies.
