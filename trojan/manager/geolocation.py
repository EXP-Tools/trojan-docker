import asyncio
import csv
import gzip
import ipaddress
import logging
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone

from certificates import STATE, command


DATABASE = STATE / "ip-country.sqlite3"
MAX_DOWNLOAD = 12 * 1024 * 1024


def add_locations(items):
    public = []
    for item in items:
        address = ipaddress.ip_address(item["ip"])
        if address.is_global:
            public.append((item, address))
        else:
            item["location"] = "非公网地址"
    if not public or not DATABASE.is_file():
        return
    try:
        with closing(sqlite3.connect(DATABASE.as_uri() + "?mode=ro", uri=True)) as database:
            database.execute("PRAGMA cache_size = -256")
            for item, address in public:
                match = database.execute(
                    "SELECT last, country FROM ranges WHERE family = ? AND first <= ? ORDER BY first DESC LIMIT 1",
                    (address.version, address.packed),
                ).fetchone()
                if match and address.packed <= match[0]:
                    item["location"] = match[1]
    except sqlite3.Error:
        pass  # The connection history is still available if the optional country data cannot be read.


def ranges(source):
    for row in csv.reader(source):
        if not row:
            continue
        first, last, country = row
        start, end = ipaddress.ip_address(first), ipaddress.ip_address(last)
        if (start.version != end.version or start > end or len(country) != 2
                or not country.isascii() or not country.isalpha()):
            raise ValueError("Invalid IP country range")
        yield start.version, start.packed, end.packed, country.upper()


def import_country_data(compressed, candidate):
    with closing(sqlite3.connect(candidate)) as database, gzip.open(compressed, "rt", encoding="utf-8") as source:
        database.execute("PRAGMA page_size = 4096")
        database.execute("PRAGMA max_page_count = 16384")
        database.execute("PRAGMA journal_mode = OFF")
        database.execute("PRAGMA cache_size = -2048")
        with database:
            database.execute("""
                CREATE TABLE ranges (family INTEGER, first BLOB, last BLOB NOT NULL, country TEXT NOT NULL,
                                     PRIMARY KEY (family, first)) WITHOUT ROWID
            """)
            with closing(database.executemany("INSERT INTO ranges VALUES (?, ?, ?, ?)", ranges(source))) as inserted:
                if not inserted.rowcount:
                    raise ValueError("Empty IP country database")
    candidate.replace(DATABASE)


async def maintain_geolocation():
    compressed = DATABASE.with_suffix(".gz.part")
    candidate = DATABASE.with_suffix(".sqlite3.part")
    compressed.unlink(missing_ok=True)
    candidate.unlink(missing_ok=True)
    while True:
        current = datetime.now(timezone.utc).date().replace(day=1)
        if not DATABASE.is_file() or datetime.fromtimestamp(DATABASE.stat().st_mtime, timezone.utc).date() < current:
            for release in (current, current - timedelta(days=1)):
                try:
                    url = f"https://download.db-ip.com/free/dbip-country-lite-{release:%Y-%m}.csv.gz"
                    await command("curl", "--disable", "--fail", "--silent", "--show-error", "--location",
                                  "--proto", "=https", "--proto-redir", "=https", "--max-time", "60",
                                  "--max-filesize", str(MAX_DOWNLOAD), "--output", str(compressed), url, timeout=65)
                    await asyncio.to_thread(import_country_data, compressed, candidate)
                    break
                except (OSError, EOFError, RuntimeError, TimeoutError, ValueError, csv.Error, sqlite3.Error) as error:
                    logging.warning("Could not update the IP country data for %s: %s", release, error)
                finally:
                    compressed.unlink(missing_ok=True)
                    candidate.unlink(missing_ok=True)
        await asyncio.sleep(86400)
