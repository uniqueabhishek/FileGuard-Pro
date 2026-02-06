# FileGuard Pro — Features

## Backup (PAR2 Create)
- Select files via file dialog or drag & drop onto the window.
- Generates SHA-256 checksum and stores it in SQLite database.
- Creates PAR2 recovery files in the `backups/` folder using the `-B` basepath flag (no file copying).
- Configurable redundancy level (default 10%).
  - Redundancy is the percentage of extra recovery data PAR2 creates.
  - With r=10% (the current default), PAR2 generates recovery files that are ~10% the size of the original file. This recovery data can repair up to 10% of the file if it gets corrupted.
  - Example: A 100 MB file with 10% redundancy creates ~10 MB of `.par2` recovery files. If up to ~10 MB worth of the original file gets damaged (bad sectors, bit rot), PAR2 can fully reconstruct it.
  - Trade-off: Higher redundancy (e.g., 30%) = more protection, but larger `.par2` files and slower to create.
- Live progress bar updates during backup.
- File status set to **Protected** on success, **Error** on failure.

## Restore / Repair (PAR2 Repair)
- Right-click a tracked file and select "Restore / Repair".
- Locates the matching `.par2` recovery file in `backups/`.
- Falls back to fuzzy filename matching if exact match not found.
- Repairs the file in-place using PAR2 with `-B` basepath flag.
- Status updated to **Restored** on success, **Corrupted** on failure.

## Verify Health
- Right-click a tracked file and select "Verify Health".
- Re-computes SHA-256 checksum and compares against stored value.
- Status updated to **Protected** (match) or **Corrupted** (mismatch).

## Real-Time File Monitoring (Watchdog)
- Watches parent directories of all tracked files using the `watchdog` library.
- Monitors directories, not individual files (how OS-level filesystem watchers work).
- Non-recursive — only watches immediate parent folders.

### Detected Events
| Event | Action |
|-------|--------|
| **File Moved/Renamed** | Auto-updates the file path in the database. |
| **File Deleted** | Sets file status to **Missing** in the database. |

### Not Yet Implemented
| Event | Potential Use |
|-------|---------------|
| `on_modified` | Auto-verify checksum when a tracked file changes. |
| `on_created` | Detect when a missing file reappears (e.g., restored from recycle bin). |

### Dynamic Watch Updates
- New directories are watched immediately when files are added (no restart needed).
- Uses `refresh(path)` to add a single new directory without restarting the observer.
- Full restart via `start_monitoring()` safely stops the old observer first.

## Worker Queue
- Background `QThread` processes backup, restore, and verify tasks from a job queue.
- Non-blocking — UI stays responsive during all operations.
- Worker emits signals for log messages, progress updates, status changes, and task completion.

## GUI (PyQt6)
- Table-based interface with columns: File Name, Status, Redundancy, Full Path.
- Table is read-only (non-editable cells).
- Row selection with right-click context menu (Restore, Verify, Show Backups Folder).
- Drag & drop file support.
- Real-time log panel.
- Progress bar with live updates.

## File Statuses
| Status | Meaning |
|--------|---------|
| **Pending** | File queued for backup, not yet processed. |
| **Protected** | Backup created and checksum verified. |
| **Corrupted** | Checksum mismatch detected or repair failed. |
| **Missing** | File deleted or not found at recorded path. |
| **Restored** | File successfully repaired via PAR2. |
| **Error** | Backup creation failed. |
| **No Backup** | Restore attempted but no `.par2` recovery data found. |

## Database (SQLite)
- Stores: file path, SHA-256 checksum, last verified timestamp, status, redundancy level.
- Path is unique — adding the same file updates the existing record.
- Supports path updates when files are moved.
- Initialized automatically on import.

## Tech Stack
- **PyQt6** — GUI framework.
- **PAR2** — Error correction / recovery file generation.
- **SQLite** — File tracking database.
- **Watchdog** — Real-time filesystem monitoring.
- **Python 3.12+** — Walrus operator, type unions.
