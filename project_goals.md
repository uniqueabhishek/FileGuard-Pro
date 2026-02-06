# FileGuard Pro — Project Goals

## Primary Goal
Protect personal files against data corruption — detect when files have been silently corrupted (bit rot, bad sectors, incomplete transfers, etc.) and restore them to their original state without relying on external tools.

---

## Core Features

### 1. Create Checksum + Backup
- Generate SHA-256 checksums and store in SQLite database.
- Backup files using **PAR2** for industry-standard error correction.
- **Auto-update checksum paths** if the file is moved (via Watchdog monitoring).
- **Progress bar** must update live during checksum generation and backup creation.

### 2. Restore / Repair Files
- Automatic checksum verification before restoring.
- Restore only if checksum mismatch is detected.
- Use PAR2 repair to reconstruct corrupted files.
- **Auto-update checksum paths** when files exist elsewhere.

### 3. Verify Health
- Re-hash files and compare against stored SHA-256 checksums.
- Update status to "Protected" or "Corrupted" accordingly.

### 4. Real-Time File Monitoring
- Use the `watchdog` library to monitor file moves/renames in real-time.
- Update the database instantly instead of relying on slow full-disk scans.

---

## Performance
- **PAR2** for fast, reliable error correction.
- **SQLite** database for 100,000+ file records with millisecond lookups.
- **Job Queue + Worker Threads** for background operations without freezing the UI.
- Designed for **large files (multi-GB)**.

---

## Error Handling
- Catch and log all exceptions in the UI log panel.
- Gracefully skip locked or denied files with logged reasons.

---

## UI & UX (PyQt6)
- **Table-based interface** with sorting and right-click context menus.
- **Drag & Drop** file support.
- **Real-time logging panel** with timestamps, success, warnings, errors.
- **Progress bar** updates in real-time for all operations.

---

## Planned Features
- **Smart Scan** — multi-drive checksum-based file finder.
  - Smart matching by checksum hash (detect renamed/moved files).
  - Original Directory-First Logic: check original path before scanning entire drives.
  - Multi-threaded + indexed scanning with `ThreadPoolExecutor`.
  - Permission errors handled gracefully — skip inaccessible files & log them.
- **Right-click menu integration (Windows Registry)**:
  - "Scan with FileGuard Pro"
  - "Backup with FileGuard Pro"
  - "Restore with FileGuard Pro"

---

## Evolution
- **v11 (CustomTkinter + JSON)**: Proved the concept.
- **v12 (PAR2 Wrapper)**: Solved performance/reliability.
- **v13 (PyQt6 + SQLite)**: The "FileGuard Pro" upgrade.
