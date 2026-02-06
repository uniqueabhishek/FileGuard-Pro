import os
import sys
import queue
import subprocess
import re
import hashlib
import shutil
from PyQt6.QtCore import QThread, pyqtSignal, QObject
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
import fg_database

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

# --- PAR2 Worker Thread ---


class WorkerSignal(QObject):
    log = pyqtSignal(str)
    progress = pyqtSignal(float)
    finished = pyqtSignal()
    status_update = pyqtSignal(str, str)  # path, status


class FRWorker(QThread):
    def __init__(self, task_queue):
        super().__init__()
        self.queue = task_queue
        self.signals = WorkerSignal()
        self.running = True

    def run(self):
        while self.running:
            try:
                # Non-blocking get with timeout to allow checking self.running
                task = self.queue.get(timeout=1)
                self.process_task(task)
                self.queue.task_done()
            except queue.Empty:
                continue
            except Exception as e:
                self.signals.log.emit(f"Worker Error: {e}")

    def stop(self):
        self.running = False

    def process_task(self, task):
        action = task.get("action")
        file_path = task.get("path")

        if action == "backup":
            self.do_backup(file_path, task.get("redundancy", 10))
        elif action == "restore":
            self.do_restore(file_path)
        elif action == "verify":
            self.do_verify(file_path)

    def find_par2(self):
        script_dir = os.path.dirname(os.path.abspath(__file__))
        local_par2 = os.path.join(script_dir, "par2.exe")
        return local_par2 if os.path.exists(local_par2) else shutil.which("par2")

    def do_backup(self, file_path, redundancy):
        par2_exe = self.find_par2()
        if not par2_exe:
            self.signals.log.emit("Error: par2.exe not found")
            return

        self.signals.log.emit(
            f"Thinking... Calculating checksum for {os.path.basename(file_path)}")
        # Calc sha256 first for DB
        sha = self.generate_checksum(file_path)

        self.signals.log.emit(
            f"Starting Backup: {os.path.basename(file_path)} (r={redundancy}%)")
        backup_folder = os.path.join(SCRIPT_DIR, "backups")
        os.makedirs(backup_folder, exist_ok=True)

        output_base = os.path.join(backup_folder, os.path.basename(file_path))
        cmd = [par2_exe, "c", f"-r{redundancy}", output_base, file_path]

        self.run_par2(cmd)

        # Update DB
        fg_database.add_or_update_file(
            file_path, checksum=sha, status="Protected", redundancy=redundancy)
        self.signals.status_update.emit(file_path, "Protected")
        self.signals.finished.emit()

    def do_restore(self, file_path):
        par2_exe = self.find_par2()
        if not par2_exe:
            return

        # Find par2 file
        backup_folder = os.path.join(SCRIPT_DIR, "backups")
        base_name = os.path.basename(file_path)
        par2_file = os.path.join(backup_folder, base_name + ".par2")

        # If strict match fails, try fuzzy
        if not os.path.exists(par2_file):
            candidates = [f for f in os.listdir(backup_folder) if f.startswith(
                base_name) and f.endswith(".par2")]
            if candidates:
                par2_file = os.path.join(backup_folder, candidates[0])

        if not os.path.exists(par2_file):
            self.signals.log.emit("Error: No recovery data found.")
            self.signals.status_update.emit(file_path, "No Backup")
            return

        self.signals.log.emit(f"Repairing {base_name}...")
        cmd = [par2_exe, "r", par2_file, file_path]
        success = self.run_par2(cmd)

        if success:
            self.signals.log.emit("Repair Successful!")
            self.signals.status_update.emit(file_path, "Restored")
        else:
            self.signals.log.emit("Repair Failed. Too much damage?")
            self.signals.status_update.emit(file_path, "Corrupted")
        self.signals.finished.emit()

    def do_verify(self, file_path):
        # Quick check using existing checksum
        self.signals.log.emit(f"Verifying {os.path.basename(file_path)}...")
        record = fg_database.get_file_by_path(file_path)
        if not record or not record['checksum']:
            self.signals.log.emit("No checksum record found.")
            # Could fallback to par2 v
            return

        current_sum = self.generate_checksum(file_path)
        if current_sum == record['checksum']:
            self.signals.log.emit("Verification Passed (Matches Checksum)")
            fg_database.update_file_status(file_path, "Protected")
            self.signals.status_update.emit(file_path, "Protected")
        else:
            self.signals.log.emit(
                "Verification FAILED! File differs from record.")
            fg_database.update_file_status(file_path, "Corrupted")
            self.signals.status_update.emit(file_path, "Corrupted")
        self.signals.finished.emit()

    def run_par2(self, cmd):
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            universal_newlines=True,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        )

        for line in (process.stdout or []):
            line = line.strip()
            if not line:
                continue

            # Parse progress: "Progress: 12.5%"
            match = re.search(r"(\d+\.\d+)%", line)
            if match:
                self.signals.progress.emit(float(match.group(1)))

            # Less verbose logging
            if "Progress" not in line:
                self.signals.log.emit(f"[PAR2] {line}")

        process.wait()
        return process.returncode == 0

    def generate_checksum(self, path):
        sha = hashlib.sha256()
        try:
            with open(path, "rb") as f:
                while chunk := f.read(1024*1024):
                    sha.update(chunk)
            return sha.hexdigest()
        except OSError:
            return None


# --- Watchdog Monitor ---

class WatchHandler(FileSystemEventHandler):
    def __init__(self, signal_callback):
        self.signal_callback = signal_callback

    def on_moved(self, event):
        if not event.is_directory:
            # Check if this file was tracked
            record = fg_database.get_file_by_path(event.src_path)
            if record:
                self.signal_callback.emit(
                    f"Detected Move: {event.src_path} -> {event.dest_path}")
                fg_database.update_file_path(event.src_path, event.dest_path)
                # Should emit signal towards main GUI to update table

    def on_deleted(self, event):
        if not event.is_directory:
            record = fg_database.get_file_by_path(event.src_path)
            if record:
                self.signal_callback.emit(f"Detected Delete: {event.src_path}")
                fg_database.update_file_status(event.src_path, "Missing")


class FRMonitor(QObject):
    log = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.observer = Observer()
        self.handler = WatchHandler(self.log)

    def start_monitoring(self):
        # In a real app, we might watch specific parent folders
        # For this prototype, we'll watch the drive roots of tracked files if feasible,
        # OR just watch simple paths.
        # Safest for now: Watch common user directories if we can't efficiently watch everything.
        # Let's verify: recursively watching C:\ is bad.
        # Strategy: Get all parent dirs of tracked files, make a set, watch those.

        self.observer = Observer()  # Reset
        self.handler = WatchHandler(self.log)

        watched_dirs = set()
        all_files = fg_database.get_all_files()
        for f in all_files:
            parent = os.path.dirname(f['path'])
            if os.path.exists(parent):
                watched_dirs.add(parent)

        for d in watched_dirs:
            try:
                self.observer.schedule(self.handler, d, recursive=False)
                # self.log.emit(f"Watching {d}")
            except OSError:
                pass

        self.observer.start()

    def stop(self):
        if self.observer.is_alive():
            self.observer.stop()
            self.observer.join()
