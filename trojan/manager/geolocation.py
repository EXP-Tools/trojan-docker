import asyncio
import csv
import gzip
import ipaddress
import logging
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone

import maxminddb
from maxminddb.errors import InvalidDatabaseError

from certificates import STATE, command


DATABASE = STATE / "ip-country.sqlite3"
CITY_DATABASE = STATE / "ip-city.mmdb"
MAX_COUNTRY_DOWNLOAD = 12 * 1024 * 1024
MAX_CITY_DOWNLOAD = 96 * 1024 * 1024
MAX_CITY_DATABASE = 256 * 1024 * 1024


def add_city_locations(public):
    try:
        with maxminddb.open_database(str(CITY_DATABASE), mode=maxminddb.MODE_MMAP) as database:
            for item, address in public:
                result = database.get(str(address)) or {}
                country = result.get("country", {}).get("iso_code")
                if country:
                    item["location"] = country
                names = result.get("city", {}).get("names", {})
                city = names.get("zh-CN") or names.get("zh") or names.get("en")
                if city:
                    item["city"] = city
    except (OSError, ValueError, InvalidDatabaseError):
        pass


def add_locations(items):
    public = []
    for item in items:
        address = ipaddress.ip_address(item["ip"])
        if address.is_global:
            public.append((item, address))
        else:
            item["location"] = "非公网地址"
    if not public:
        return
    if CITY_DATABASE.is_file():
        add_city_locations(public)
    missing_country = [(item, address) for item, address in public if "location" not in item]
    if not missing_country or not DATABASE.is_file():
        return
    try:
        with closing(sqlite3.connect(DATABASE.as_uri() + "?mode=ro", uri=True)) as database:
            database.execute("PRAGMA cache_size = -256")
            for item, address in missing_country:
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


def import_city_data(compressed, candidate):
    size = 0
    with gzip.open(compressed, "rb") as source, candidate.open("xb") as target:
        while chunk := source.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_CITY_DATABASE:
                raise ValueError("IP city database exceeds the size limit")
            target.write(chunk)
    with maxminddb.open_database(str(candidate), mode=maxminddb.MODE_MMAP) as database:
        if not database.metadata().database_type.lower().startswith("dbip-city"):
            raise ValueError("Unexpected IP city database type")
    candidate.replace(CITY_DATABASE)


async def refresh_geolocation(current, database, dataset, max_download, timeout, install):
    compressed = database.with_suffix(".gz.part")
    candidate = database.with_suffix(database.suffix + ".part")
    compressed.unlink(missing_ok=True)
    candidate.unlink(missing_ok=True)
    if database.is_file() and datetime.fromtimestamp(database.stat().st_mtime, timezone.utc).date() >= current:
        return
    for release in (current, current - timedelta(days=1)):
        try:
            url = f"https://download.db-ip.com/free/dbip-{dataset.format(release=release)}.gz"
            await command("curl", "--disable", "--fail", "--silent", "--show-error", "--location",
                          "--proto", "=https", "--proto-redir", "=https", "--max-time", str(timeout),
                          "--max-filesize", str(max_download), "--output", str(compressed), url, timeout=timeout + 5)
            await asyncio.to_thread(install, compressed, candidate)
            return
        except (OSError, EOFError, RuntimeError, TimeoutError, ValueError, csv.Error, sqlite3.Error,
                InvalidDatabaseError) as error:
            logging.warning("Could not update %s for %s: %s", database.name, release, error)
        finally:
            compressed.unlink(missing_ok=True)
            candidate.unlink(missing_ok=True)


async def maintain_geolocation():
    while True:
        current = datetime.now(timezone.utc).date().replace(day=1)
        await refresh_geolocation(current, DATABASE, "country-lite-{release:%Y-%m}.csv",
                                  MAX_COUNTRY_DOWNLOAD, 60, import_country_data)
        await refresh_geolocation(current, CITY_DATABASE, "city-lite-{release:%Y-%m}.mmdb",
                                  MAX_CITY_DOWNLOAD, 180, import_city_data)
        await asyncio.sleep(86400)
