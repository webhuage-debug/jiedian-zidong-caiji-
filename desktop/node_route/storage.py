import sqlite3
from contextlib import closing
from datetime import datetime

from .entry_test import EXCLUDED_STATUSES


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
                CREATE TABLE IF NOT EXISTS entry_checks (
                    fingerprint TEXT PRIMARY KEY REFERENCES collected_nodes(fingerprint),
                    status TEXT NOT NULL,
                    latency_ms INTEGER,
                    checked_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS protocol_checks (
                    fingerprint TEXT PRIMARY KEY REFERENCES collected_nodes(fingerprint),
                    status TEXT NOT NULL,
                    latency_ms INTEGER,
                    checked_at TEXT NOT NULL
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

    def entry_overview(
        self, limit=1000, *, latency_descending=None, include_excluded=True,
        include_verification=False, verified_only=False,
    ):
        order = "n.rowid DESC"
        if latency_descending is not None:
            direction = "DESC" if latency_descending else "ASC"
            order = f"c.latency_ms IS NULL, c.latency_ms {direction}, n.rowid DESC"
        parameters = (limit,)
        filter_clause = ""
        if verified_only:
            filter_clause = "WHERE c.status = 'reachable' AND p.status = 'passed'"
        elif not include_excluded:
            placeholders = ", ".join("?" for _ in EXCLUDED_STATUSES)
            filter_clause = f"WHERE c.status IS NULL OR c.status NOT IN ({placeholders})"
            parameters = (*EXCLUDED_STATUSES, limit)
        verification = ", p.status, p.latency_ms" if include_verification else ""
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(
                f"""
                SELECT n.fingerprint, n.protocol, n.host, n.port, n.repository,
                       c.status, c.latency_ms{verification}
                FROM collected_nodes AS n
                LEFT JOIN entry_checks AS c ON c.fingerprint = n.fingerprint
                LEFT JOIN protocol_checks AS p ON p.fingerprint = n.fingerprint
                {filter_clause}
                ORDER BY {order} LIMIT ?
                """,
                parameters,
            ).fetchall()

    def entry_candidates(self, selected=None):
        columns = "SELECT n.fingerprint, n.uri, n.protocol, n.host, n.port FROM collected_nodes AS n"
        with closing(sqlite3.connect(self.path)) as db:
            if selected is None:
                return db.execute(
                    columns + """
                    WHERE NOT EXISTS (
                        SELECT 1 FROM entry_checks AS c WHERE c.fingerprint = n.fingerprint
                    )
                    ORDER BY n.rowid DESC
                    """
                ).fetchall()
            return [
                row
                for fingerprint in selected
                for row in db.execute(columns + " WHERE n.fingerprint = ?", (fingerprint,))
            ]

    def pending_entry_count(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(
                """
                SELECT COUNT(*) FROM collected_nodes AS n
                WHERE NOT EXISTS (
                    SELECT 1 FROM entry_checks AS c WHERE c.fingerprint = n.fingerprint
                )
                """
            ).fetchone()[0]

    def verification_candidates(self, selected=None):
        query = """
            SELECT n.fingerprint, n.uri, n.protocol, n.host, n.port
            FROM collected_nodes AS n
            JOIN entry_checks AS c ON c.fingerprint = n.fingerprint
            WHERE c.status = 'reachable'
        """
        with closing(sqlite3.connect(self.path)) as db:
            if selected is None:
                return db.execute(query + """
                    AND NOT EXISTS (
                        SELECT 1 FROM protocol_checks AS p
                        WHERE p.fingerprint = n.fingerprint AND p.status = 'passed'
                    )
                    ORDER BY n.rowid DESC
                """).fetchall()
            return [row for fingerprint in selected for row in db.execute(query + " AND n.fingerprint = ?", (fingerprint,))]

    def verified_links(self, selected):
        with closing(sqlite3.connect(self.path)) as db:
            return [
                uri
                for fingerprint in selected
                for (uri,) in db.execute(
                    """
                    SELECT n.uri FROM collected_nodes AS n
                    JOIN entry_checks AS c ON n.fingerprint = c.fingerprint
                    JOIN protocol_checks AS p ON n.fingerprint = p.fingerprint
                    WHERE n.fingerprint = ? AND c.status = 'reachable' AND p.status = 'passed'
                    """,
                    (fingerprint,),
                )
            ]

    def record_verification(self, fingerprint, result):
        timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                """
                INSERT INTO protocol_checks (fingerprint, status, latency_ms, checked_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(fingerprint) DO UPDATE SET status = excluded.status,
                    latency_ms = excluded.latency_ms, checked_at = excluded.checked_at
                """,
                (fingerprint, result.status, result.latency_ms, timestamp),
            )

    def record_entry_checks(self, fingerprints, result):
        timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany(
                """
                INSERT INTO entry_checks (fingerprint, status, latency_ms, checked_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(fingerprint) DO UPDATE SET status = excluded.status,
                    latency_ms = excluded.latency_ms, checked_at = excluded.checked_at
                """,
                [(fingerprint, result.status, result.latency_ms, timestamp) for fingerprint in fingerprints],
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
