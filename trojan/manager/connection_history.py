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
        self.pending = {}

    def record(self, address):
        if not address.is_loopback:
            key = (int(time.time()), str(address))
            self.pending[key] = self.pending.get(key, 0) + 1

    def flush(self):
        if self.pending:
            with self.database:
                self.database.executemany(
                    "INSERT INTO peer_hits VALUES (?, ?, ?) ON CONFLICT(seen, ip) DO UPDATE SET hits = hits + excluded.hits",
                    ((seen, ip, hits) for (seen, ip), hits in self.pending.items()),
                )
            self.pending.clear()

    def prune(self):
        with self.database:
            self.database.execute("DELETE FROM peer_hits WHERE seen < ?", (int(time.time()) - RETENTION,))
        self.database.execute("PRAGMA incremental_vacuum").fetchall()

    def page(self, number):
        self.flush()
        cutoff = int(time.time()) - RETENTION
        total, = self.database.execute("SELECT COUNT(DISTINCT ip) FROM peer_hits WHERE seen >= ?", (cutoff,)).fetchone()
        pages = max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)
        number = min(number, pages)
        rows = self.database.execute(
            "SELECT ip, MAX(seen) AS latest, SUM(hits) FROM peer_hits WHERE seen >= ? "
            "GROUP BY ip ORDER BY latest DESC, ip LIMIT ? OFFSET ?",
            (cutoff, PAGE_SIZE, (number - 1) * PAGE_SIZE),
        )
        return {"items": [{"ip": ip, "at": seen, "count": hits} for ip, seen, hits in rows],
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
