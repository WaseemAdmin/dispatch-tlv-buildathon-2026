"""Atomic state transfer using data rows from the local application schema."""

import base64
import hashlib
import json
import sqlite3
import zlib


FORMAT = "dispatch.rows.v1"


class InvalidSnapshot(ValueError):
    pass


def _tables(db):
    return [row[0] for row in db.execute(
        "SELECT name FROM sqlite_schema WHERE type='table' "
        "AND name NOT GLOB 'sqlite_*' ORDER BY name"
    )]


def _quote(name):
    return '"' + name.replace('"', '""') + '"'


def export_state(db):
    tables = {}
    for table in _tables(db):
        cursor = db.execute("SELECT * FROM " + _quote(table))
        tables[table] = {
            "columns": [field[0] for field in cursor.description],
            "rows": [tuple(row) for row in cursor],
        }
    data = json.dumps(tables, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    packed = zlib.compress(data, level=1)
    return {
        "format": FORMAT,
        "sha256": hashlib.sha256(packed).hexdigest(),
        "data": base64.b64encode(packed).decode("ascii"),
    }


def import_state(db, document):
    try:
        if type(document) is not dict or set(document) != {"format", "sha256", "data"}:
            raise InvalidSnapshot()
        if document["format"] != FORMAT or type(document["data"]) is not str:
            raise InvalidSnapshot()
        packed = base64.b64decode(document["data"], validate=True)
        if hashlib.sha256(packed).hexdigest() != document["sha256"]:
            raise InvalidSnapshot()
        tables = json.loads(zlib.decompress(packed))
        names = _tables(db)
        if type(tables) is not dict or set(tables) != set(names):
            raise InvalidSnapshot()
        db.execute("PRAGMA defer_foreign_keys=ON")
        for table in reversed(names):
            db.execute("DELETE FROM " + _quote(table))
        for table in names:
            contents = tables[table]
            quoted = _quote(table)
            columns = [row[1] for row in db.execute("PRAGMA table_info(" + quoted + ")")]
            if type(contents) is not dict or set(contents) != {"columns", "rows"}:
                raise InvalidSnapshot()
            rows = contents["rows"]
            if contents["columns"] != columns or type(rows) is not list:
                raise InvalidSnapshot()
            if any(type(row) is not list or len(row) != len(columns) for row in rows):
                raise InvalidSnapshot()
            params = ",".join("?" for _ in columns)
            db.executemany("INSERT INTO " + quoted + " VALUES (" + params + ")", rows)
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise InvalidSnapshot()
    except (ValueError, TypeError, KeyError, UnicodeError, OverflowError,
            zlib.error, sqlite3.IntegrityError, sqlite3.ProgrammingError) as exc:
        raise InvalidSnapshot("Invalid state transfer document") from exc
