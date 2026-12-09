import sqlite3
from contextlib import closing
from datetime import datetime


class Store:
    def __init__(self, path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY,
                    ended_at TEXT NOT NULL,
                    name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    log TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS settings (
                    name TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )

    def setting(self, name, default):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                "SELECT value FROM settings WHERE name = ?", (name,)
            ).fetchone()
        return row[0] if row else default

    def set_setting(self, name, value):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                """
                INSERT INTO settings VALUES (?, ?)
                ON CONFLICT(name) DO UPDATE SET value = excluded.value
                """,
                (name, value),
            )

    def record_task(self, name, status, detail, log):
        ended_at = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "INSERT INTO tasks (ended_at, name, status, detail, log) VALUES (?, ?, ?, ?, ?)",
                (ended_at, name, status, detail, log),
            )

    def recent_tasks(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return db.execute("SELECT * FROM tasks ORDER BY id DESC LIMIT 100").fetchall()

    def has_collection(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(
                "SELECT 1 FROM tasks WHERE name = ? AND status = ? LIMIT 1",
                ("节点采集", "已完成"),
            ).fetchone() is not None
