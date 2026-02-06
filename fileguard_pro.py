"""
FileGuard Pro - Main GUI
Powered by PyQt6, SQLite, and PAR2.
"""
import sys
import os
import queue
from PyQt6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
                             QPushButton, QTableWidget, QTableWidgetItem, QFileDialog,
                             QLabel, QProgressBar, QTextEdit, QHeaderView, QMenu, QComboBox)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QDropEvent

import fg_database
import fg_worker

APP_TITLE = "FileGuard Pro"


class MainWindow(QMainWindow):
    """Main Application Window."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        self.resize(1000, 700)
        self.setAcceptDrops(True)  # Drag & Drop

        # State
        self.task_queue = queue.Queue()
        self.worker = fg_worker.FRWorker(self.task_queue)
        self.monitor = fg_worker.FRMonitor()

        # UI Setup
        self.setup_ui()
        self.setup_connections()

        # Start Worker
        self.worker.start()

        # Load Data
        self.refresh_table()

        # Start Monitor (Refresh watching based on loaded files)
        self.monitor.start_monitoring()

    def setup_ui(self):
        """Initialize the user interface components."""
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        layout = QVBoxLayout(central_widget)

        # Top Bar (Toolbar)
        top_bar = QHBoxLayout()

        self.btn_add = QPushButton("Add File / Backup")
        self.btn_add.setStyleSheet(
            "background-color: #4CAF50; color: white; padding: 5px;")

        self.btn_remove = QPushButton("Remove Selected")

        self.cmb_redundancy = QComboBox()
        self.cmb_redundancy.addItems(["10%", "20%", "30%"])
        self.cmb_redundancy.setToolTip("Redundancy — how much recovery data to create")

        self.btn_settings = QPushButton("Backup Folder")
        self.btn_settings.setToolTip("Choose where PAR2 recovery files are stored")

        self.lbl_status = QLabel("Ready")
        self.lbl_status.setStyleSheet("color: gray; font-style: italic;")

        top_bar.addWidget(self.btn_add)
        top_bar.addWidget(self.cmb_redundancy)
        top_bar.addWidget(self.btn_remove)
        top_bar.addWidget(self.btn_settings)
        top_bar.addStretch()
        top_bar.addWidget(self.lbl_status)

        layout.addLayout(top_bar)

        # Table
        self.table = QTableWidget()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(
            ["ID", "File Name", "Status", "Redundancy", "Full Path"])
        header = self.table.horizontalHeader()
        if header:
            header.setSectionResizeMode(
                1, QHeaderView.ResizeMode.Stretch)  # Name stretches
            header.setSectionResizeMode(
                4, QHeaderView.ResizeMode.Stretch)  # Path stretches
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.show_context_menu)
        self.table.hideColumn(0)  # Hide ID

        layout.addWidget(self.table)

        # Bottom Panel (Progress + Log)
        bottom_panel = QVBoxLayout()

        self.progress_bar = QProgressBar()
        self.progress_bar.setValue(0)

        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumHeight(150)

        bottom_panel.addWidget(self.progress_bar)
        bottom_panel.addWidget(self.log_box)

        layout.addLayout(bottom_panel)

    def setup_connections(self):
        """Connect UI signals to slots."""
        self.btn_add.clicked.connect(self.add_file_dialog)
        self.btn_remove.clicked.connect(self.remove_selected)
        self.btn_settings.clicked.connect(self.pick_backup_folder)

        # Worker Signals
        self.worker.signals.log.connect(self.log)
        self.worker.signals.progress.connect(lambda v: self.progress_bar.setValue(int(v)))
        self.worker.signals.finished.connect(
            lambda: self.lbl_status.setText("Task Finished"))
        self.worker.signals.status_update.connect(self.update_row_status)

        # Monitor Signals
        self.monitor.log.connect(self.log)
        # Brute force refresh on move for now
        self.monitor.log.connect(self.refresh_table)

    # --- Actions ---

    def add_file_dialog(self):
        """Open file dialog to add files for backup."""
        files, _ = QFileDialog.getOpenFileNames(
            self, "Select Files to Protect")
        if files:
            for f in files:
                self.queue_backup(f)

    def queue_backup(self, path):
        """Send a backup task to the worker queue."""
        path = os.path.normpath(path)
        redundancy = int(self.cmb_redundancy.currentText().replace("%", ""))
        self.log(f"Queued for Backup: {path}")
        self.task_queue.put({
            "action": "backup",
            "path": path,
            "redundancy": redundancy
        })
        # Add placeholder to DB immediately so list updates
        fg_database.add_or_update_file(path, status="Pending", redundancy=redundancy)
        self.monitor.refresh(path)
        self.refresh_table()

    def pick_backup_folder(self):
        """Let user choose where PAR2 recovery files are stored."""
        current = fg_database.get_setting(
            "backup_folder",
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "backups"))
        folder = QFileDialog.getExistingDirectory(
            self, "Select Backup Folder", current)
        if folder:
            folder = os.path.normpath(folder)
            fg_database.set_setting("backup_folder", folder)
            self.log(f"Backup folder set to: {folder}")

    def remove_selected(self):
        """Remove selected files from the database."""
        rows = sorted(set(index.row()
                      for index in self.table.selectedIndexes()), reverse=True)
        for row in rows:
            item = self.table.item(row, 4)
            if item:
                fg_database.delete_file(item.text())
        self.refresh_table()

    # --- Context Menu ---
    def show_context_menu(self, position):
        """Show context menu on right-click."""
        menu = QMenu()
        restore_action = menu.addAction("Restore / Repair")
        verify_action = menu.addAction("Verify Health")
        properties_action = menu.addAction("Show Backups Folder")

        viewport = self.table.viewport()
        if not viewport:
            return
        action = menu.exec(viewport.mapToGlobal(position))

        rows = sorted(set(index.row()
                      for index in self.table.selectedIndexes()))
        if not rows:
            return

        # Simplification: Only verify/restore first selected for now vs loop
        item = self.table.item(rows[0], 4)
        if not item:
            return
        path = item.text()

        if action == restore_action:
            self.task_queue.put({"action": "restore", "path": path})
            self.log(f"Queued Restore: {path}")

        elif action == verify_action:
            self.task_queue.put({"action": "verify", "path": path})
            self.log(f"Queued Verify: {path}")

        elif action == properties_action:
            backup_folder = fg_database.get_setting(
                "backup_folder",
                os.path.join(os.path.dirname(os.path.abspath(__file__)), "backups"))
            os.makedirs(backup_folder, exist_ok=True)
            os.startfile(backup_folder)

    # --- Data Handling ---
    def refresh_table(self):
        """Reload the file table from the database."""
        self.table.setRowCount(0)
        files = fg_database.get_all_files()
        self.table.setRowCount(len(files))

        for i, row in enumerate(files):
            # ID, Name, Status, Redundancy, Path
            self.table.setItem(i, 0, QTableWidgetItem(str(row['id'])))
            self.table.setItem(i, 1, QTableWidgetItem(
                os.path.basename(row['path'])))

            status_item = QTableWidgetItem(row['status'])
            if row['status'] == "Protected":
                status_item.setForeground(Qt.GlobalColor.darkGreen)
            elif row['status'] == "Corrupted" or row['status'] == "Missing":
                status_item.setForeground(Qt.GlobalColor.red)

            self.table.setItem(i, 2, status_item)
            self.table.setItem(i, 3, QTableWidgetItem(f"{row['redundancy']}%"))
            self.table.setItem(i, 4, QTableWidgetItem(row['path']))

    def update_row_status(self, _path, _status):
        """Callback to update status when a task finishes."""
        # Efficiently find row and update
        # For now, simplistic refresh is safer to avoid sync bugs
        self.refresh_table()

    # --- Drag & Drop ---
    def dragEnterEvent(self, event: QDropEvent):  # pylint: disable=invalid-name
        """Handle drag enter events."""
        mime = event.mimeData()
        if mime and mime.hasUrls():
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent):  # pylint: disable=invalid-name
        """Handle drop events."""
        mime = event.mimeData()
        if not mime:
            return
        for url in mime.urls():
            path = url.toLocalFile()
            if os.path.isfile(path):
                self.queue_backup(path)
            elif os.path.isdir(path):
                # Walk dir?
                self.log(f"Folder support pending. Use Files for now: {path}")

    # --- Logging ---
    def log(self, message):
        """Append a message to the log box."""
        self.log_box.append(message)
        # Check auto-scrolling

    def closeEvent(self, event):  # pylint: disable=invalid-name
        """Cleanup threads on close."""
        self.worker.stop()
        self.monitor.stop()
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
