import json
import sqlite3
from contextlib import closing
from datetime import datetime

from .entry_test import EXCLUDED_STATUSES, UDP_VERIFY_PROTOCOLS
from .subscriptions import subscription_key, subscription_label


UDP_PROTOCOL_SQL = ", ".join(repr(protocol) for protocol in UDP_VERIFY_PROTOCOLS)
VERIFICATION_READY = f"(c.status = 'reachable' OR (c.status = 'protocol_only' AND n.protocol IN ({UDP_PROTOCOL_SQL})))"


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
                CREATE TABLE IF NOT EXISTS subscription_urls (
                    source TEXT PRIMARY KEY,
                    url TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS node_sources (
                    fingerprint TEXT NOT NULL,
                    source TEXT NOT NULL,
                    PRIMARY KEY(fingerprint, source)
                );
                CREATE INDEX IF NOT EXISTS node_sources_source ON node_sources(source, fingerprint);
                CREATE TABLE IF NOT EXISTS source_results (
                    source TEXT PRIMARY KEY,
                    read_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    candidates INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS favorite_nodes (
                    fingerprint TEXT PRIMARY KEY
                );
                CREATE TABLE IF NOT EXISTS verification_history (
                    id INTEGER PRIMARY KEY,
                    fingerprint TEXT NOT NULL,
                    status TEXT NOT NULL,
                    latency_ms INTEGER,
                    checked_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS verification_history_lookup ON verification_history(fingerprint, id DESC);
                CREATE TABLE IF NOT EXISTS node_exits (
                    fingerprint TEXT PRIMARY KEY,
                    ip TEXT NOT NULL,
                    country TEXT NOT NULL,
                    checked_at TEXT NOT NULL
                );
                """
            )
            migrated = db.execute("INSERT OR IGNORE INTO settings VALUES ('source_provenance_v1', '1')")
            if migrated.rowcount:
                db.execute("INSERT OR IGNORE INTO node_sources SELECT fingerprint, repository FROM collected_nodes")
                db.execute("""
                    INSERT INTO verification_history(fingerprint, status, latency_ms, checked_at)
                    SELECT fingerprint, status, latency_ms, checked_at FROM protocol_checks
                """)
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

    def add_subscription(self, url):
        key = subscription_key(url)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT OR IGNORE INTO subscription_urls VALUES (?, ?)", (key, url))
            return bool(db.execute("INSERT OR IGNORE INTO sources(repository) VALUES (?)", (key,)).rowcount)

    def subscription_url(self, source):
        if not source.startswith("url:"):
            return None
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT url FROM subscription_urls WHERE source = ?", (source,)).fetchone()
            return row[0] if row else None

    def source_labels(self):
        with closing(sqlite3.connect(self.path)) as db:
            return {source: subscription_label(url, source) for source, url in db.execute("SELECT source, url FROM subscription_urls")}

    def record_source_result(self, source, status, candidates):
        timestamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""
                INSERT INTO source_results VALUES (?,?,?,?)
                ON CONFLICT(source) DO UPDATE SET read_at=excluded.read_at,
                    status=excluded.status, candidates=excluded.candidates
            """, (source, timestamp, status, candidates))

    def source_results(self):
        with closing(sqlite3.connect(self.path)) as db:
            return {source: (read_at, status, count) for source, read_at, status, count in db.execute(
                "SELECT source,read_at,status,candidates FROM source_results"
            )}

    def edit_source(self, old, repository, url=None):
        key = subscription_key(url) if url else repository
        with closing(sqlite3.connect(self.path)) as db, db:
            if old.casefold() == key.casefold():
                return True
            if db.execute("SELECT 1 FROM sources WHERE repository = ?", (key,)).fetchone():
                return False
            if url:
                db.execute("INSERT OR IGNORE INTO subscription_urls VALUES (?, ?)", (key, url))
            changed = db.execute("UPDATE sources SET repository = ? WHERE repository = ?", (key, old)).rowcount
            if changed:
                db.execute("DELETE FROM subscription_urls WHERE source = ?", (old,))
                db.execute("DELETE FROM source_results WHERE source = ?", (old,))
            return bool(changed)

    def source_counts(self):
        with closing(sqlite3.connect(self.path)) as db:
            return {
                source: (total, ready, passed)
                for source, total, ready, passed in db.execute(f"""
                    SELECT s.source, COUNT(*),
                           SUM(CASE WHEN c.status = 'reachable' THEN 1 ELSE 0 END),
                           SUM(CASE WHEN {VERIFICATION_READY} AND p.status = 'passed' THEN 1 ELSE 0 END)
                    FROM node_sources AS s
                    JOIN collected_nodes AS n USING(fingerprint)
                    LEFT JOIN entry_checks AS c USING(fingerprint)
                    LEFT JOIN protocol_checks AS p USING(fingerprint)
                    GROUP BY s.source
                """)
            }

    def node_source_labels(self, fingerprints):
        source_names = self.source_labels()
        with closing(sqlite3.connect(self.path)) as db:
            return {
                fingerprint: [source_names.get(source, "已删除的订阅" if source.startswith("url:") else source)
                              for (source,) in db.execute(
                    "SELECT source FROM node_sources WHERE fingerprint = ? ORDER BY rowid", (fingerprint,)
                )]
                for fingerprint in fingerprints
            }

    def set_source_enabled(self, repository, enabled):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE sources SET enabled = ? WHERE repository = ?", (int(enabled), repository))

    def remove_source(self, repository):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM sources WHERE repository = ?", (repository,))
            db.execute("DELETE FROM subscription_urls WHERE source = ?", (repository,))
            db.execute("DELETE FROM source_results WHERE source = ?", (repository,))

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
            created = db.total_changes
            db.executemany(
                "INSERT OR IGNORE INTO node_sources VALUES (?, ?)",
                [(row[0], repository) for row in nodes],
            )
            return created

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
        include_verification=False, verified_only=False, favorites_only=False, fingerprints=None,
        result_filter=None, protocol_sort=None,
    ):
        order = "n.rowid DESC"
        if latency_descending is not None:
            direction = "DESC" if latency_descending else "ASC"
            order = f"c.latency_ms IS NULL, c.latency_ms {direction}, n.rowid DESC"
        if protocol_sort is not None:
            direction = "DESC" if protocol_sort else "ASC"
            order = f"p.latency_ms IS NULL, p.latency_ms {direction}, n.rowid DESC"
        parameters = (limit,)
        filter_clause = ""
        if verified_only:
            filter_clause = f"WHERE {VERIFICATION_READY} AND p.status = 'passed'"
        elif not include_excluded:
            placeholders = ", ".join("?" for _ in EXCLUDED_STATUSES)
            filter_clause = f"WHERE (c.status IS NULL OR c.status NOT IN ({placeholders}))"
            parameters = (*EXCLUDED_STATUSES, limit)
        if favorites_only:
            clause = "EXISTS (SELECT 1 FROM favorite_nodes AS f WHERE f.fingerprint = n.fingerprint)"
            filter_clause = f"{filter_clause} AND {clause}" if filter_clause else f"WHERE {clause}"
        if result_filter == "entry":
            clause = "c.status = 'reachable'"
            filter_clause = f"{filter_clause} AND {clause}" if filter_clause else f"WHERE {clause}"
        if result_filter == "failed":
            clause = ("(c.status IN ('timeout', 'unreachable', 'dns_failed', 'non_public')"
                      " OR (p.status IS NOT NULL AND p.status != 'passed'))")
            filter_clause = f"{filter_clause} AND {clause}" if filter_clause else f"WHERE {clause}"
        if fingerprints is not None:
            clause = "n.fingerprint IN (SELECT value FROM json_each(?))"
            filter_clause = f"{filter_clause} AND {clause}" if filter_clause else f"WHERE {clause}"
            parameters = (*parameters[:-1], json.dumps(fingerprints), limit)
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

    def dashboard_counts(self, fingerprints=None):
        scope = "WHERE n.fingerprint IN (SELECT value FROM json_each(?))" if fingerprints is not None else ""
        parameters = (json.dumps(fingerprints),) if fingerprints is not None else ()
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(f"""
                SELECT COUNT(*),
                       COUNT(c.status),
                       COUNT(CASE WHEN c.status = 'reachable' THEN 1 END),
                       COUNT(CASE WHEN {VERIFICATION_READY} THEN p.status END),
                       COUNT(CASE WHEN {VERIFICATION_READY} AND p.status = 'passed' THEN 1 END)
                FROM collected_nodes AS n
                LEFT JOIN entry_checks AS c USING(fingerprint)
                LEFT JOIN protocol_checks AS p USING(fingerprint)
                {scope}
            """, parameters).fetchone()

    def entry_candidates(self, selected=None, *, pending_only=False):
        columns = "SELECT n.fingerprint, n.uri, n.protocol, n.host, n.port FROM collected_nodes AS n"
        pending = "NOT EXISTS (SELECT 1 FROM entry_checks AS c WHERE c.fingerprint = n.fingerprint)"
        with closing(sqlite3.connect(self.path)) as db:
            if selected is None:
                return db.execute(
                    f"{columns} WHERE {pending} ORDER BY n.rowid DESC"
                ).fetchall()
            if pending_only:
                return db.execute(
                    f"{columns} WHERE {pending} AND n.fingerprint IN (SELECT value FROM json_each(?)) "
                    "ORDER BY n.rowid DESC",
                    (json.dumps(selected),),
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

    def verified_count(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(f"""
                SELECT COUNT(*) FROM protocol_checks AS p JOIN entry_checks AS c USING(fingerprint)
                JOIN collected_nodes AS n USING(fingerprint)
                WHERE p.status='passed' AND {VERIFICATION_READY}
            """).fetchone()[0]

    def favorites(self):
        with closing(sqlite3.connect(self.path)) as db:
            return {row[0] for row in db.execute("SELECT fingerprint FROM favorite_nodes")}

    def set_favorites(self, fingerprints, value):
        sql = (
            "INSERT OR IGNORE INTO favorite_nodes(fingerprint) SELECT fingerprint FROM collected_nodes WHERE fingerprint = ?"
            if value else "DELETE FROM favorite_nodes WHERE fingerprint = ?"
        )
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany(sql, [(fingerprint,) for fingerprint in fingerprints])

    def remove_nodes(self, fingerprints):
        inputs = [(fingerprint,) for fingerprint in fingerprints]
        with closing(sqlite3.connect(self.path)) as db, db:
            for table in ("entry_checks", "protocol_checks", "verification_history", "node_exits",
                          "favorite_nodes", "node_sources", "collected_nodes"):
                db.executemany(f"DELETE FROM {table} WHERE fingerprint = ?", inputs)

    def clear_history(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM tasks")
            db.execute("DELETE FROM verification_history")

    def verification_stats(self, fingerprint):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("""
                SELECT COUNT(*), SUM(status='passed'), MAX(CASE WHEN status='passed' THEN checked_at END)
                FROM (
                    SELECT status, checked_at FROM verification_history
                    WHERE fingerprint = ? ORDER BY id DESC LIMIT 10
                )
            """, (fingerprint,)).fetchone()

    def node_exit(self, fingerprint):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT ip,country,checked_at FROM node_exits WHERE fingerprint = ?", (fingerprint,)).fetchone()

    def verification_candidates(self, selected=None):
        query = f"""
            SELECT n.fingerprint, n.uri, n.protocol, n.host, n.port
            FROM collected_nodes AS n
            JOIN entry_checks AS c ON c.fingerprint = n.fingerprint
            WHERE {VERIFICATION_READY}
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
                    f"""
                    SELECT n.uri FROM collected_nodes AS n
                    JOIN entry_checks AS c ON n.fingerprint = c.fingerprint
                    JOIN protocol_checks AS p ON n.fingerprint = p.fingerprint
                    WHERE n.fingerprint = ? AND p.status = 'passed'
                      AND {VERIFICATION_READY}
                    """,
                    (fingerprint,),
                )
            ]

    def record_verification(self, fingerprint, result):
        timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
        with closing(sqlite3.connect(self.path)) as db, db:
            if result.exit_ip:
                db.execute("""
                    INSERT INTO node_exits VALUES (?,?,?,?) ON CONFLICT(fingerprint)
                    DO UPDATE SET ip=excluded.ip, country=excluded.country, checked_at=excluded.checked_at
                """, (fingerprint, result.exit_ip, result.exit_country, timestamp))
            db.execute(
                "INSERT INTO verification_history(fingerprint,status,latency_ms,checked_at) VALUES (?,?,?,?)",
                (fingerprint, result.status, result.latency_ms, timestamp),
            )
            db.execute("""
                DELETE FROM verification_history WHERE fingerprint = ? AND id NOT IN
                    (SELECT id FROM verification_history WHERE fingerprint = ? ORDER BY id DESC LIMIT 30)
            """, (fingerprint, fingerprint))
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
