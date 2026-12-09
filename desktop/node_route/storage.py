import sqlite3
from contextlib import closing
from datetime import datetime


class Store:
    def __init__(self, path, default_sources=()):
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
                CREATE TABLE IF NOT EXISTS sources (
                    repository TEXT PRIMARY KEY COLLATE NOCASE,
                    enabled INTEGER NOT NULL DEFAULT 1
                );
                CREATE TABLE IF NOT EXISTS collected_nodes (
                    fingerprint TEXT PRIMARY KEY,
                    uri TEXT NOT NULL,
                    protocol TEXT NOT NULL,
                    host TEXT NOT NULL,
                    port INTEGER NOT NULL,
                    repository TEXT NOT NULL,
                    collected_at TEXT NOT NULL
                );
                """
            )
            seed = db.execute("INSERT OR IGNORE INTO settings VALUES ('sources_initialized', '1')")
            if seed.rowcount:
                db.executemany(
                    "INSERT OR IGNORE INTO sources (repository) VALUES (?)",
                    [(repo,) for repo in default_sources],
                )

    def sources(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT repository, enabled FROM sources ORDER BY rowid").fetchall()

    def add_source(self, repository):
        with closing(sqlite3.connect(self.path)) as db, db:
            return bool(db.execute(
                "INSERT OR IGNORE INTO sources (repository) VALUES (?)", (repository,)
            ).rowcount)

    def set_source_enabled(self, repository, enabled):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE sources SET enabled = ? WHERE repository = ?", (int(enabled), repository))

    def remove_source(self, repository):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM sources WHERE repository = ?", (repository,))

    def add_nodes(self, repository, nodes):
        if not nodes:
            return 0
        stamp = datetime.now().astimezone().isoformat(timespec="seconds")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany(
                """
                INSERT INTO collected_nodes VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(fingerprint) DO NOTHING
                """,
                [(fingerprint, uri, proto, host, port, repository, stamp)
                 for fingerprint, uri, proto, host, port in nodes],
            )
            return db.total_changes

    def nodes(self, limit=1000):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(
                """
                SELECT protocol, host, port, repository
                FROM collected_nodes ORDER BY rowid DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()

    def node_count(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT COUNT(*) FROM collected_nodes").fetchone()[0]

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
