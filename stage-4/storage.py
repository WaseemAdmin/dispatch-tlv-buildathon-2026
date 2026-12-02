"""Atomic state transfer using data rows from the local application schema."""

import base64
import hashlib
import json
import sqlite3
import zlib

import upgrade
import legacy_undo


FORMAT = "dispatch.rows.v4"
OLDER_SCHEMAS = {"dispatch.rows.v1": upgrade.V1_COLUMNS, "dispatch.rows.v2": upgrade.V2_COLUMNS,
                 "dispatch.rows.v3": upgrade.V3_COLUMNS}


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
        version = document["format"]
        if version not in (FORMAT, *OLDER_SCHEMAS) or type(document["data"]) is not str:
            raise InvalidSnapshot()
        packed = base64.b64decode(document["data"], validate=True)
        if hashlib.sha256(packed).hexdigest() != document["sha256"]:
            raise InvalidSnapshot()
        tables = json.loads(zlib.decompress(packed))
        names = _tables(db)
        columns_by_table = OLDER_SCHEMAS[version] if version != FORMAT else {
            name: [row[1] for row in db.execute("PRAGMA table_info(" + _quote(name) + ")")]
            for name in names
        }
        if type(tables) is not dict or set(tables) != set(columns_by_table):
            raise InvalidSnapshot()
        db.execute("PRAGMA defer_foreign_keys=ON")
        for table in reversed(names):
            db.execute("DELETE FROM " + _quote(table))
        for table, columns in columns_by_table.items():
            contents = tables[table]
            quoted = _quote(table)
            if type(contents) is not dict or set(contents) != {"columns", "rows"}:
                raise InvalidSnapshot()
            rows = contents["rows"]
            if contents["columns"] != columns or type(rows) is not list:
                raise InvalidSnapshot()
            if any(type(row) is not list or len(row) != len(columns) for row in rows):
                raise InvalidSnapshot()
            params = ",".join("?" for _ in columns)
            fields = ",".join(map(_quote, columns))
            db.executemany("INSERT INTO " + quoted + " (" + fields + ") VALUES (" + params + ")", rows)
        if version == "dispatch.rows.v1":
            upgrade.from_stage_one(db)
        if version in ("dispatch.rows.v1", "dispatch.rows.v2"):
            upgrade.from_stage_two(db)
        if version != FORMAT:
            legacy_undo.restore(db)
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise InvalidSnapshot()
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, StopIteration,
            UnicodeError, OverflowError, RecursionError,
            zlib.error, sqlite3.IntegrityError, sqlite3.ProgrammingError) as exc:
        raise InvalidSnapshot("Invalid state transfer document") from exc
