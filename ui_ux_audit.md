# FileGuard Pro — UI/UX Audit

Scope: `fileguard_pro.py` (GUI), with UX-relevant behaviour traced into
`fg_worker.py` and `fg_database.py`. Audited against `project_goals.md` and
`features.md`.

Findings are ordered by severity. Each one names the file and line so it can be
acted on directly.

---

## Summary

FileGuard Pro is functionally close to its stated goals, but the interface
currently under-communicates in the three places where a data-integrity tool
must be loudest:

1. **It doesn't tell you what it's doing.** Long operations (hashing and
   PAR2-ing multi-GB files) run with a status label that still reads "Ready".
2. **It doesn't tell you when it fails.** Several failure paths log a line to a
   scrolling text box and return, leaving the row stuck on "Pending" forever.
3. **It doesn't confirm before destructive actions.** Remove and Repair both
   act instantly, and Repair can act on the *wrong file*.

There is also a naming problem that affects user trust more than any widget:
the app calls PAR2 parity data a **"Backup"**. It is not a backup. If the drive
dies, the file and its parity die together. Users will act on that word.

Counts: **6 critical**, **11 high**, **10 medium**, **8 low**.

---

## Critical

### C1. Right-click actions can operate on the wrong file
`fileguard_pro.py:182-218`

`show_context_menu()` opens the menu first, then reads
`self.table.selectedIndexes()` and uses `rows[0]` — the *lowest-numbered
selected row*, not the row you right-clicked on.

If rows 3, 4 and 5 are selected and you right-click row 5 and choose
"Restore / Repair", **row 3 is repaired**. PAR2 repair rewrites a file in
place, so this silently modifies the wrong user file.

Fix: resolve the row from the click position, before showing the menu.

```python
def show_context_menu(self, position):
    index = self.table.indexAt(position)
    if not index.isValid():
        return                      # right-clicked empty space: no menu
    row = index.row()
    self.table.selectRow(row)       # make the target visibly obvious
    ...
```

### C2. "Restore / Repair" is destructive with no confirmation and no pre-check
`fileguard_pro.py:205-207`, `fg_worker.py:111-144`

`project_goals.md` specifies: *"Automatic checksum verification before
restoring. Restore only if checksum mismatch is detected."* This is not
implemented — `do_restore()` goes straight to `par2 r`.

So a single misclick runs a repair against a healthy file, with no dialog, no
"verify first", and no undo. Combined with C1, the user can rewrite a file they
never selected.

Fix: verify the checksum first; if it matches, report "already healthy, nothing
to repair" instead of running the repair. Add a confirmation dialog naming the
exact file path.

### C3. Failure paths leave rows stuck on "Pending" with no visible error
`fg_worker.py:71-74`, `fg_worker.py:112-114`, `fg_worker.py:150-153`

Three early returns exit without emitting `status_update` or `finished`:

| Location | Condition | What the user sees |
|---|---|---|
| `do_backup` L71-74 | `par2.exe` not found | One log line; row stays **Pending** forever |
| `do_restore` L112-114 | `par2.exe` not found | **Nothing at all** — no log, no status |
| `do_verify` L150-153 | no checksum on record | One log line; row unchanged |

A protection tool that says "Pending" indefinitely reads as "still working" —
the user believes the file is being protected when nothing is happening.

Fix: every exit path must emit a terminal status and `finished`. Missing
`par2.exe` in particular is a startup-level problem and deserves a modal dialog
once, not a log line per task.

### C4. Errors are only ever written to a scrolling log box
`fileguard_pro.py:107-112`, `272-275`

Every warning and error in the app — "Backup failed!", "Verification FAILED!",
"Error: No recovery data found." — goes to the same 150px `QTextEdit` as
routine chatter like "Watching: C:\Users\...". All messages are the same colour,
same weight, no severity, and **no timestamps**, despite `project_goals.md`
asking for *"Real-time logging panel with timestamps, success, warnings,
errors."*

The comment on line 275 (`# Check auto-scrolling`) is an open TODO: if the user
has clicked inside the log box, new lines stop scrolling into view and errors
scroll off unseen.

Fix: timestamp + colour-code by severity, force the cursor to the end on
append, and raise genuine failures (corruption detected, repair failed) as a
dialog or a persistent banner — not just a log line.

### C5. Closing the window does not stop the running job
`fileguard_pro.py:277-281`, `fg_worker.py:45-46`, `167-191`

`closeEvent` calls `worker.stop()`, which only sets `self.running = False`.
That flag is checked at the *top* of the loop — it does nothing to the
`par2.exe` subprocess currently streaming output in `run_par2()`. `event.accept()`
then closes the window immediately.

Result: the window vanishes, but `par2.exe` keeps consuming CPU and disk on a
multi-GB file with no UI attached to it, and the DB row is never updated.

Fix: track the `Popen` handle, terminate it on stop, `wait()` for the thread
with a timeout, and if a job is mid-flight ask "A backup is in progress. Quit
anyway?" before accepting the close event.

### C6. There is no way to cancel anything
`fileguard_pro.py` (no cancel control exists)

Once a multi-GB PAR2 create is queued there is no Cancel, no Pause, and no way
to clear the queue. Drop 50 files by accident and the only escape is killing the
process — which per C5 doesn't even stop `par2.exe`.

Fix: a **Cancel current** and **Clear queue** control next to the progress bar.

---

## High

### H1. "Backup" is the wrong word and it misleads users about their safety
`fileguard_pro.py:56` ("Add File / Backup"), `:66` ("Backup Folder"),
`features.md` throughout

PAR2 creates ~10-30% parity data, not a copy. It repairs bit rot and bad
sectors on a file that still exists. It cannot help with a deleted file, a
failed drive, ransomware, or an accidental overwrite — and by default the
parity lives on the *same disk* as the original.

Users read "Backup" as "I have a second copy." That misunderstanding is the
highest-consequence UX defect in the product.

Fix: rename throughout — **"Protect File"**, **"Recovery Data Folder"**,
status "Protected". Add one line of in-app text near the folder chooser:
*"Recovery data repairs corruption. It is not a copy — store it on a different
drive for real protection."*

### H2. No progress at all during checksum generation
`fg_worker.py:76-79`, `193-201`

For a multi-GB file, SHA-256 hashing is one of the slowest steps, and it runs
*before* PAR2 starts. During it the progress bar sits at its previous value and
the status label says "Ready". `project_goals.md` explicitly requires
*"Progress bar must update live during checksum generation and backup
creation."* Half of that is missing.

Fix: `generate_checksum` already loops in 1 MB chunks — emit
`bytes_read / total_size` from inside that loop.

### H3. The progress bar is stale, never resets, and refills several times
`fileguard_pro.py:104-105`, `124`; `fg_worker.py:180-184`

- It is never reset to 0 when a task starts, so a new job begins at the last
  job's leftover percentage.
- `run_par2` emits *any* `NN.N%` it finds in PAR2 output. PAR2 create has
  several internal phases, each running 0→100, so the bar fills and resets
  repeatedly within a single file with no indication of which phase is running.
- It has no text format, so it shows a bare percentage with no context.

Fix: reset on task start, use `setFormat("Hashing %p%")` /
`setFormat("Creating recovery data %p%")` per phase, and set 100% on completion.

### H4. The status label never says "working"
`fileguard_pro.py:69-70`, `125-126`

`lbl_status` is initialised to "Ready" and is only ever changed to "Task
Finished". It is never set when a task *starts*. So during a 20-minute backup
the app reads "Ready", and after the queue drains it permanently reads "Task
Finished" instead of returning to "Ready".

Fix: set it on task start (`"Protecting report.pdf (2 of 7)…"`), and reset to
"Ready" when the queue is empty.

### H5. The queue is invisible
`fileguard_pro.py:144-157`

Queued work exists only as `queue.Queue` entries and one log line each. There is
no "3 of 50 remaining", no indication of which file is currently being
processed, and no way to see or reorder pending work.

Fix: show `queue.qsize()` plus the current filename in the status bar.

### H6. "Remove Selected" is destructive, unconfirmed, and ambiguous
`fileguard_pro.py:60`, `171-179`

- No confirmation dialog and no undo.
- The label doesn't say what is removed. A nervous user reasonably fears it
  deletes their actual file.
- It deletes the DB record but **leaves the `.par2` files orphaned** in the
  recovery folder. The user believes they reclaimed space; the disk usage stays.

Fix: rename to **"Stop Protecting"**, confirm with a count
(*"Stop protecting 4 files? Their recovery data will also be deleted."*), and
offer to delete the matching `.par2` set.

### H7. Changing the recovery folder silently orphans every existing file
`fileguard_pro.py:159-169`

`pick_backup_folder()` writes the new path to settings and logs one line. Every
previously protected file's `.par2` data is still in the *old* folder, so
`do_restore()` will no longer find it — every existing file becomes
unrepairable, silently.

Fix: warn on change, and offer to move existing recovery data to the new
location. Also **display the current folder in the UI** — right now the only way
to discover where your recovery data lives is to open the chooser dialog.

### H8. Fuzzy backup matching can repair a file with the wrong parity data
`fg_worker.py:121-126`

```python
candidates = [f for f in os.listdir(backup_folder)
              if f.startswith(base_name) and f.endswith(".par2")]
if candidates:
    par2_file = os.path.join(backup_folder, candidates[0])
```

`startswith` + `candidates[0]` means `report.pdf` can match
`report.pdf.old.par2` and `os.listdir` order decides which. Repairing a file
against the wrong parity set corrupts it further. The user is never told which
recovery set was chosen.

Fix: at minimum log which `.par2` was matched; better, ask the user to confirm
when the match isn't exact, and prefer the newest candidate.

### H9. The table cannot be sorted
`fileguard_pro.py:82-97`

`project_goals.md` lists *"Table-based interface with sorting"*. `setSortingEnabled(True)`
is never called, so headers are inert. With 100,000 records as the stated
target, and no search/filter box either, finding a specific file is impossible.

Fix: `self.table.setSortingEnabled(True)`, plus a filter box above the table.
(Note: sorting must be temporarily disabled while `refresh_table` repopulates,
or rows land in the wrong order.)

### H10. "Last Verified" is stored but never shown
`fg_database.py:17`, `fileguard_pro.py:83-85`

The DB records `last_verified` and the UI never displays it. For a bit-rot tool
this is arguably the most important column on screen: a file last verified two
years ago is not in the same trust state as one verified this morning, yet both
show a green "Protected".

Fix: add a "Last Verified" column, and de-emphasise (e.g. amber) anything
verified more than N days ago. File size is similarly absent and would help
users reason about how long a job will take.

### H11. Status colour is the only signal, and it's red/green
`fileguard_pro.py:233-239`

Only "Protected" (dark green) and "Corrupted"/"Missing" (red) get colour.
**"Error", "No Backup", "Pending" and "Restored" are plain black** — including
"Error", which is one of the states that most needs to be noticed.

Colour is also the *only* differentiator: no icon, no badge, no text weight. A
red/green colourblind user (~8% of men) cannot tell Protected from Corrupted.
The colours are hard-coded `Qt.GlobalColor` values, so on a dark system theme
dark green on near-black is close to unreadable.

Fix: pair every status with an icon or symbol (✓ / ⚠ / ✕ / …), colour all seven
statuses, and take colours from the palette rather than hard-coding them.

---

## Medium

### M1. Every log message rebuilds the entire table
`fileguard_pro.py:130-132`

```python
self.monitor.log.connect(self.log)
self.monitor.log.connect(self.refresh_table)   # brute force
```

Even a harmless `"Watching: C:\Users\..."` line triggers a full
`setRowCount(0)` → repopulate. `update_row_status` (L243-247) does the same on
every status change.

User-visible effect: **the table flickers, the selection is cleared, and the
scroll position jumps to the top** — potentially in the middle of the user
choosing a row to act on. With a large table this is also a visible freeze.

Fix: update only the affected row; if a full refresh is needed, save and restore
selection and scroll position.

### M2. Dropping many files freezes the UI
`fileguard_pro.py:144-157`, `258-269`

`queue_backup()` writes to the DB, calls `monitor.refresh()`, and calls
`refresh_table()` — **per file**. Dropping 100 files means 100 full table
rebuilds and 100 DB writes on the GUI thread, back to back.

Fix: batch — queue everything, then refresh once at the end.

### M3. Empty state is a blank grid; drag & drop is undiscoverable
`fileguard_pro.py:82-99`

First launch shows an empty table with headers and nothing else. Nothing in the
UI mentions that drag & drop works, and there is no drop-target highlight during
a drag.

Fix: a centred placeholder — *"No files protected yet. Drag files here, or click
Protect File."* — and a visible border highlight in `dragEnterEvent`.

### M4. Redundancy is a hidden mode that resets every launch
`fileguard_pro.py:62-64`, `147`

The combo box only affects files added *after* it is changed, but nothing
communicates that. It is not persisted (though a `settings` table exists and is
already used for the backup folder), so a user who deliberately chose 30% last
session silently gets 10% today. There is also no way to change the redundancy
of an already-protected file — no "re-protect at higher redundancy".

Fix: persist via `fg_database.set_setting`, label it (*"Recovery strength for
new files"*), and add a context-menu "Re-protect at…" action.

### M5. Multi-selection is silently ignored
`fileguard_pro.py:194-203`

The comment says it: *"Only verify/restore first selected for now."* The table
allows row multi-selection, so a user can select 10 files, click Verify, and get
one file verified with a log line naming a single path — reading as if the
operation succeeded for all 10.

Fix: loop over all selected rows, or disable multi-select until it's supported.

### M6. Context menu appears over empty space and does nothing
`fileguard_pro.py:182-197`

The menu is built and executed before any check that a row exists. Right-click
below the last row and you get a full menu of enabled actions that silently
return. (C1's fix resolves this too.)

### M7. `os.startfile` crashes on anything but Windows
`fileguard_pro.py:218`

`os.startfile` exists only on Windows. On Linux/macOS "Show Backups Folder"
raises `AttributeError` inside a signal handler — unhandled, with no user-facing
message. The rest of the app already guards for platform
(`fg_worker.py:173` handles `CREATE_NO_WINDOW` correctly), so this is an
inconsistency.

Fix: use `QDesktopServices.openUrl(QUrl.fromLocalFile(folder))` — cross-platform
and already available via PyQt6.

### M8. Dropping a folder is a dead end
`fileguard_pro.py:267-269`

Dropping a folder writes *"Folder support pending. Use Files for now"* to the
log — which the user may never see (C4). Nothing else happens; the drop looks
like it silently failed.

Fix: either walk the folder and offer *"Add 42 files from this folder?"*, or
reject the drop visibly in `dragEnterEvent` so the cursor shows it's not
droppable.

### M9. No keyboard support
`fileguard_pro.py` (throughout)

No `Del` to remove, no `Ctrl+O` to add, no `F5` to refresh, no button mnemonics
(`&Protect File`), no `setAccessibleName` anywhere, and no tooltips on the
table. Long paths in the "Full Path" column truncate with no tooltip to reveal
them. The app is keyboard- and screen-reader-hostile.

### M10. "Restored" is a permanent-looking status
`fg_worker.py:140`, `features.md` status table

After a successful repair the row reads "Restored" and stays that way forever.
It is neither "healthy" nor "unhealthy" — it sits outside the binary the user
actually cares about. A repaired file should be re-verified and returned to
"Protected". Relatedly, `fg_database.py:18` defaults status to `'Unprotected'`,
a word that appears nowhere in the UI or in `features.md`.

---

## Low / polish

### L1. Inconsistent styling
`fileguard_pro.py:57-58` — only "Add File / Backup" is styled, with hard-coded
`#4CAF50` and `padding: 5px`, making it a different height from the buttons
beside it and ignoring the system theme (including dark mode). Either style all
controls as a small stylesheet, or none.

### L2. `lbl_status` belongs in the status bar
`fileguard_pro.py:69`, `77` — `QMainWindow` provides `statusBar()`, the
conventional home for transient status. Crowding it into the toolbar row costs
horizontal space and breaks user expectation.

### L3. No minimum window size
`fileguard_pro.py:26` — `resize(1000, 700)` sets the initial size only. The
window can be shrunk until the toolbar clips. Add `setMinimumSize(700, 450)`.

### L4. Log panel is fixed-height and unmanageable
`fileguard_pro.py:109` — `setMaximumHeight(150)` is not resizable. Use a
`QSplitter` between table and log. There is also no Clear, no Copy/Export, and
the log grows unbounded in memory over a long session.

### L5. Progress bar is always visible at 0% when idle
`fileguard_pro.py:104-105`, `111` — implies something is stuck at zero. Hide it
when idle, or show "Idle" via `setFormat`.

### L6. No menu bar
No File / Help / About. No version display (`pyproject.toml` says 1.0.0), no
link to where the DB lives, no access to `features.md`.

### L7. "Thinking..." is odd phrasing for a file utility
`fg_worker.py:77` — *"Thinking... Calculating checksum for X"*. Just
*"Calculating checksum for X…"*.

### L8. "Backup Folder" button reads like it opens the folder
`fileguard_pro.py:66` — it's a noun, so it looks like a navigation action, but
it opens a chooser. Use a verb: **"Change Recovery Folder…"** (the ellipsis is
the standard signal that a dialog follows). Meanwhile the context menu item
"Show Backups Folder" *does* open the folder — the two are easy to confuse.

---

## Suggested order of work

**Phase 1 — stop the app from causing or hiding damage**
C1 (wrong-file repair), C2 (verify before repair + confirm), C3 (no more stuck
"Pending"), C5 (kill subprocess on quit).

**Phase 2 — make the app honest about what it's doing**
H2/H3/H4/H5 (real progress, real status, visible queue), C4 (severity +
timestamps + auto-scroll), C6 (cancel).

**Phase 3 — naming and trust**
H1 (Backup → Protect / Recovery Data), H6, H7, H11, M10.

**Phase 4 — scale and comfort**
H9 (sorting + filter), H10 (Last Verified column), M1/M2 (stop rebuilding the
table), M3 (empty state), M9 (keyboard/accessibility).

Phase 1 is roughly a day's work and removes every path where the UI can lead a
user into losing data. Everything after that is quality.
