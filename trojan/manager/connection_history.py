import asyncio
import logging
import sqlite3
import time


RETENTION = 7 * 86400
PAGE_SIZE = 100


class ConnectionHistory:
    def __init__(self, path):
        self.database = sqlite3.connect(path)
        self.database.execute("PRAGMA cache_size = -1024")
        self.database.execute("PRAGMA auto_vacuum = INCREMENTAL")
        self.database.execute("""
            CREATE TABLE IF NOT EXISTS peer_hits (seen INTEGER, ip TEXT, hits INTEGER NOT NULL,
                                                 PRIMARY KEY (seen, ip)) WITHOUT ROWID
        """)
        self.database.execute("""
            CREATE TABLE IF NOT EXISTS peer_account_hits (
                seen INTEGER, ip TEXT, account_id TEXT, account TEXT, hits INTEGER NOT NULL,
                PRIMARY KEY (seen, ip, account_id)
            ) WITHOUT ROWID
        """)
        self.pending = {}

    def record(self, address, account_id, account):
        if not address.is_loopback:
            key = (int(time.time()), str(address), account_id, account)
            self.pending[key] = self.pending.get(key, 0) + 1

    def flush(self):
        if self.pending:
            with self.database:
                self.database.executemany(
                    """INSERT INTO peer_account_hits VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(seen, ip, account_id) DO UPDATE SET hits = hits + excluded.hits""",
                    ((*key, hits) for key, hits in self.pending.items()),
                )
            self.pending.clear()

    def prune(self):
        with self.database:
            cutoff = (int(time.time()) - RETENTION,)
            self.database.execute("DELETE FROM peer_hits WHERE seen < ?", cutoff)
            self.database.execute("DELETE FROM peer_account_hits WHERE seen < ?", cutoff)
        self.database.execute("PRAGMA incremental_vacuum").fetchall()

    def page(self, number):
        self.flush()
        cutoff = int(time.time()) - RETENTION
        # Keep the old table readable by older images and group those rows under an unknown account.
        grouped = """
            WITH hits AS (
                SELECT seen, ip, '' AS account_id, NULL AS account, hits FROM peer_hits WHERE seen >= ?
                UNION ALL
                SELECT seen, ip, account_id, account, hits FROM peer_account_hits WHERE seen >= ?
            ), grouped AS (
                SELECT ip, account_id, MAX(account) AS account, MAX(seen) AS latest, SUM(hits) AS count
                FROM hits GROUP BY ip, account_id
            )
        """
        total, = self.database.execute(grouped + "SELECT COUNT(*) FROM grouped", (cutoff, cutoff)).fetchone()
        pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
        number = min(number, pages)
        rows = self.database.execute(
            grouped + "SELECT ip, account, latest, count FROM grouped ORDER BY latest DESC, ip, account_id LIMIT ? OFFSET ?",
            (cutoff, cutoff, PAGE_SIZE, (number - 1) * PAGE_SIZE),
        )
        return {"items": [{"ip": ip, "account": account, "at": seen, "count": hits} for ip, account, seen, hits in rows],
                "page": number, "pages": pages, "total": total}

    async def maintain(self):
        next_prune = 0
        while True:
            try:
                self.flush()
                if time.monotonic() >= next_prune:
                    self.prune()
                    next_prune = time.monotonic() + 3600
            except sqlite3.Error as error:
                logging.warning("Could not maintain connection history: %s", error)
            await asyncio.sleep(15)

    def close(self):
        try:
            self.flush()
        except sqlite3.Error as error:
            logging.warning("Could not save connection history on shutdown: %s", error)
        finally:
            self.database.close()
