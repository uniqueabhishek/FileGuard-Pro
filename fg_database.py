"""Database handling for FileGuard Pro."""
import sqlite3
import datetime

DB_NAME = "fr_files.db"


def init_db():
    """Initialize the database and create tables if they don't exist."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            path TEXT UNIQUE NOT NULL,
            checksum TEXT,
            last_verified TIMESTAMP,
            status TEXT DEFAULT 'Unprotected', -- 'Protected', 'Missing', 'Corrupted', 'Unprotected'
            redundancy INTEGER DEFAULT 10
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    ''')
    conn.commit()
    conn.close()


def add_or_update_file(path, checksum=None, status="Protected", redundancy=10):
    """Add a new file or update existing record."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    now = datetime.datetime.now()

    try:
        cursor.execute('''
            INSERT INTO files (path, checksum, last_verified, status, redundancy)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(path) DO UPDATE SET
                checksum = COALESCE(?, checksum),
                last_verified = ?,
                status = ?,
                redundancy = ?
        ''', (path, checksum, now, status, redundancy, checksum, now, status, redundancy))
        conn.commit()
    except sqlite3.Error as e:
        print(f"DB Error: {e}")
    finally:
        conn.close()


def get_all_files():
    """Retrieve all file records."""
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM files ORDER BY status, path")
    rows = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return rows


def get_file_by_path(path):
    """Get a single file record."""
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM files WHERE path = ?", (path,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def get_file_by_checksum(checksum):
    """Find a file by its checksum (for Smart Scan)."""
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM files WHERE checksum = ?", (checksum,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None


def update_file_status(path, status):
    """Update just the status of a file."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE files SET status = ? WHERE path = ?", (status, path))
    conn.commit()
    conn.close()


def update_file_path(old_path, new_path):
    """Update path when a file is moved."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    try:
        cursor.execute("UPDATE files SET path = ? WHERE path = ?",
                       (new_path, old_path))
        conn.commit()
    except sqlite3.IntegrityError:
        print(f"Error: Target path {new_path} already exists in DB.")
    finally:
        conn.close()


def delete_file(path):
    """Remove a file from tracking."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM files WHERE path = ?", (path,))
    conn.commit()
    conn.close()


def get_setting(key, default=None):
    """Get a setting value by key."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute("SELECT value FROM settings WHERE key = ?", (key,))
    row = cursor.fetchone()
    conn.close()
    return row[0] if row else default


def set_setting(key, value):
    """Set a setting value."""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO settings (key, value) VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value = ?
    ''', (key, value, value))
    conn.commit()
    conn.close()


# Initialize on import
init_db()
