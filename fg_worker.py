import os
import sys
import queue
import subprocess
import re
import hashlib
import shutil
import glob
from PyQt6.QtCore import QThread, pyqtSignal, QObject
from watchdog.observers.polling import PollingObserver as Observer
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

    def get_backup_folder(self):
        default = os.path.join(SCRIPT_DIR, "backups")
        folder = fg_database.get_setting("backup_folder", default)
        os.makedirs(folder, exist_ok=True)
        return folder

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
        backup_folder = self.get_backup_folder()

        base_name = os.path.basename(file_path)
        source_dir = os.path.dirname(file_path)
        output_base = os.path.join(backup_folder, base_name)

        # Remove old par2 files for this file before creating new ones
        for old in glob.glob(glob.escape(output_base) + "*.par2"):
            os.remove(old)

        cmd = [par2_exe, "c", f"-r{redundancy}", f"-B{source_dir}", output_base, file_path]

        success = self.run_par2(cmd)

        if not success:
            self.signals.log.emit("Backup failed!")
            fg_database.add_or_update_file(
                file_path, checksum=sha, status="Error", redundancy=redundancy)
            self.signals.status_update.emit(file_path, "Error")
            self.signals.finished.emit()
            return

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
        backup_folder = self.get_backup_folder()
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
        source_dir = os.path.dirname(file_path)
        cmd = [par2_exe, "r", f"-B{source_dir}", par2_file, file_path]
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

            # Less verbose logging — skip progress/processing lines
            if "Processing" not in line and "Progress" not in line:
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

    def _find_record(self, path):
        """Look up a tracked file, trying both slash formats."""
        normalized = os.path.normpath(path)
        return (fg_database.get_file_by_path(normalized)
                or fg_database.get_file_by_path(normalized.replace("\\", "/"))
                or fg_database.get_file_by_path(normalized.replace("/", "\\")))

    def on_moved(self, event):
        if not event.is_directory:
            src = os.path.normpath(event.src_path)
            dest = os.path.normpath(event.dest_path)
            record = self._find_record(src)
            if record:
                self.signal_callback.emit(
                    f"Detected Move: {src} -> {dest}")
                fg_database.update_file_path(record['path'], dest)

    def on_deleted(self, event):
        if not event.is_directory:
            src = os.path.normpath(event.src_path)
            record = self._find_record(src)
            if record:
                self.signal_callback.emit(f"Detected Delete: {src}")
                fg_database.update_file_status(record['path'], "Missing")


class FRMonitor(QObject):
    log = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.observer: Observer | None = None
        self.handler = WatchHandler(self.log)
        self._watched_dirs: set[str] = set()

    def start_monitoring(self):
        """Watch parent directories of all tracked files."""
        self.stop()

        self.handler = WatchHandler(self.log)
        self._watched_dirs = set()

        all_files = fg_database.get_all_files()
        for f in all_files:
            parent = os.path.normpath(os.path.dirname(f['path']))
            if os.path.exists(parent):
                self._watched_dirs.add(parent)

        if not self._watched_dirs:
            return

        self.observer = Observer()
        for d in self._watched_dirs:
            try:
                self.observer.schedule(self.handler, d, recursive=False)
                self.log.emit(f"Watching: {d}")
            except OSError:
                pass

        self.observer.start()

    def refresh(self, new_path: str):
        """Watch a new file's parent dir without restarting everything."""
        parent = os.path.normpath(os.path.dirname(new_path))
        if not os.path.exists(parent) or parent in self._watched_dirs:
            return

        self._watched_dirs.add(parent)
        if not self.observer or not self.observer.is_alive():
            self.start_monitoring()
            return

        try:
            self.observer.schedule(self.handler, parent, recursive=False)
            self.log.emit(f"Watching: {parent}")
        except OSError:
            pass

    def stop(self):
        if self.observer and self.observer.is_alive():
            self.observer.stop()
            self.observer.join()
        self.observer = None
