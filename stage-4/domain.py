"""Dispatch API semantics. The HTTP adapter serializes calls in durable transactions."""

import json
import re
import sys
from functools import lru_cache
from types import MappingProxyType

import estimates
import history
import policy
import travel
import undo


TABLES = ("meta", "restaurants", "couriers", "customers", "principals",
          "orders", "ledger", "responses", "past_assignments")
STATUSES = ("placed", "dispatched", "picked_up", "delivered", "cancelled")
TIMES = ("placed_at", "ready_at", "promised_by", "dispatched_at", "picked_up_at",
         "delivered_at")


class Error(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message

    def payload(self):
        return {"error": {"code": self.code, "message": self.message}}


def invalid(message):
    raise Error(422, "validation_failed", message)


def encoded_time(second):
    # Prefixing the digit count makes SQLite's binary TEXT order chronological,
    # including integer timestamps beyond its signed 64-bit range.
    digits = str(second)
    return f"{len(digits):08d}{digits}"


def decoded_time(stored):
    return int(stored[8:]) if stored is not None else None


def initialize(db):
    # JSON timestamps and derived deadlines are arbitrary nonnegative integers.
    # The Python interpreter's default decimal digit ceiling also affects JSON I/O.
    sys.set_int_max_str_digits(0)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS meta (
            singleton INTEGER PRIMARY KEY, at TEXT NOT NULL, accepted INTEGER NOT NULL,
            traffic TEXT NOT NULL DEFAULT '[{"from":0,"seconds_per_block":20}]'
        );
        CREATE TABLE IF NOT EXISTS restaurants (
            restaurant_id TEXT PRIMARY KEY, x INTEGER, y INTEGER, prep_seconds TEXT
        );
        CREATE TABLE IF NOT EXISTS couriers (
            courier_id TEXT PRIMARY KEY, x INTEGER, y INTEGER, status TEXT,
            order_id TEXT, delivered_count INTEGER, capacity INTEGER NOT NULL DEFAULT 1,
            order_ids TEXT NOT NULL DEFAULT '[]', route TEXT NOT NULL DEFAULT '[]',
            departed_at TEXT DEFAULT NULL, shift_start TEXT, shift_end TEXT, last_report_at TEXT,
            offline INTEGER NOT NULL DEFAULT 0, undo_record TEXT
        );
        CREATE TABLE IF NOT EXISTS customers (customer_id TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS principals (token TEXT PRIMARY KEY, role TEXT, actor TEXT);
        CREATE TABLE IF NOT EXISTS orders (
            order_id TEXT PRIMARY KEY, customer_id TEXT, restaurant_id TEXT,
            dropoff_x INTEGER, dropoff_y INTEGER, price INTEGER, status TEXT,
            placed_at TEXT, ready_at TEXT, promised_by TEXT, courier_id TEXT,
            dispatched_at TEXT, picked_up_at TEXT, delivered_at TEXT,
            queue_courier_id TEXT, queue_position INTEGER, pay INTEGER NOT NULL DEFAULT 0,
            scheduled_for TEXT, cancelled_at TEXT, second_restaurant_id TEXT,
            second_ready_at TEXT, second_picked_up_at TEXT
        );
        CREATE INDEX IF NOT EXISTS order_listing ON orders(placed_at, order_id);
        CREATE INDEX IF NOT EXISTS status_listing ON orders(status, placed_at, order_id);
        CREATE INDEX IF NOT EXISTS onboard ON orders(courier_id) WHERE delivered_at IS NULL
            AND (picked_up_at IS NOT NULL OR second_picked_up_at IS NOT NULL);
        CREATE INDEX IF NOT EXISTS held_by_courier ON orders(courier_id)
            WHERE status IN ('dispatched','picked_up');
        CREATE INDEX IF NOT EXISTS pending_deadlines ON orders(promised_by)
            WHERE status IN ('placed','dispatched','picked_up');
        CREATE TABLE IF NOT EXISTS ledger (
            seq INTEGER PRIMARY KEY, order_id TEXT UNIQUE, courier_id TEXT,
            restaurant_id TEXT, price INTEGER, restaurant INTEGER, courier INTEGER,
            platform INTEGER, value INTEGER, second_restaurant_id TEXT,
            second_restaurant INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS responses (
            token TEXT, key TEXT, path TEXT, body TEXT, status INTEGER, payload TEXT,
            PRIMARY KEY (token, key)
        ) WITHOUT ROWID;
    """)
    history.initialize(db)
    db.execute("INSERT OR IGNORE INTO meta(singleton,at,accepted) VALUES(1, ?, 0)", (encoded_time(0),))


def fields(value, *names, optional=()):
    if type(value) is not dict or not set(names) <= value.keys() <= set(names).union(optional):
        invalid("Expected an object with fields " + ", ".join(names))


def string(value):
    if type(value) is not str or not value:
        invalid("Expected a non-empty string")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        invalid("Expected a Unicode string")
    return value


def integer(value, lower, upper=None):
    if type(value) is not int or value < lower or (upper is not None and value > upper):
        invalid("Integer outside its allowed range")
    return value


def point(value):
    fields(value, "x", "y")
    return integer(value["x"], 0, 399), integer(value["y"], 0, 399)


def validate_traffic(entries):
    if type(entries) is not list or not entries:
        invalid("Traffic must contain at least one rate")
    previous = -1
    for entry in entries:
        fields(entry, "from", "seconds_per_block")
        start = integer(entry["from"], previous + 1)
        if previous == -1 and start != 0:
            invalid("Traffic must start at zero")
        integer(entry["seconds_per_block"], 5, 120)
        previous = start


def reset(db, body):
    fields(body, "restaurants", "couriers", "customers", "ops_token", optional=("traffic",))
    traffic = body.get("traffic", [{"from": 0, "seconds_per_block": 20}])
    validate_traffic(traffic)
    entities = set()
    tokens = set()
    restaurants, couriers, customers, principals = [], [], [], []

    def unique(value, seen):
        string(value)
        if value in seen:
            invalid("Duplicate id or token")
        seen.add(value)
        return value

    principals.append((unique(body["ops_token"], tokens), "ops", None))
    for collection, role, extra in (
        ("restaurants", "restaurant", ("location", "prep_seconds")),
        ("couriers", "courier", ("location", "token")),
        ("customers", "customer", ("token",)),
    ):
        if type(body[collection]) is not list:
            invalid("Expected a list for " + collection)
        for item in body[collection]:
            id_field = role + "_id"
            fields(item, id_field, *extra, optional=("capacity", "shift") if role == "courier" else ())
            actor = unique(item[id_field], entities)
            if role != "restaurant":
                principals.append((unique(item["token"], tokens), role, actor))
            if role == "restaurant":
                restaurants.append((actor, *point(item["location"]),
                                    str(integer(item["prep_seconds"], 0))))
            elif role == "courier":
                capacity = integer(item.get("capacity", 1), 1, 4)
                start = end = None
                if "shift" in item:
                    shift = item["shift"]
                    fields(shift, "start", "end")
                    first = integer(shift["start"], 0)
                    start = encoded_time(first)
                    end = encoded_time(integer(shift["end"], first + 1))
                couriers.append((actor, *point(item["location"]), "idle", None, 0, capacity, start, end))
            else:
                customers.append((actor,))

    for table in reversed(TABLES):
        db.execute("DELETE FROM " + table)
    db.execute("INSERT INTO meta(singleton,at,accepted,traffic) VALUES(1, ?, 0, ?)",
               (encoded_time(0), json.dumps(traffic, separators=(",", ":"))))
    db.executemany("INSERT INTO restaurants VALUES(?,?,?,?)", restaurants)
    db.executemany("""INSERT INTO couriers(courier_id,x,y,status,order_id,delivered_count,capacity,
                                          shift_start,shift_end) VALUES(?,?,?,?,?,?,?,?,?)""", couriers)
    db.executemany("INSERT INTO customers VALUES(?)", customers)
    db.executemany("INSERT INTO principals VALUES(?,?,?)", principals)


def order_view(row):
    result = {key: row[key] for key in ("order_id", "customer_id", "restaurant_id",
                                        "price", "status", "courier_id")}
    result["dropoff"] = {"x": row["dropoff_x"], "y": row["dropoff_y"]}
    result["scheduled_for"] = decoded_time(row["scheduled_for"])
    result["second_restaurant_id"] = row["second_restaurant_id"]
    for field in ("cancelled_at", "second_ready_at", "second_picked_up_at"):
        result[field] = decoded_time(row[field])
    result["eta"] = None
    result.update((key, decoded_time(row[key])) for key in TIMES)
    return result


def validate_snapshot(db):
    """Check persisted cross-table invariants while the import can still roll back."""
    try:
        _validate_rows(db)
    except (KeyError, IndexError, TypeError, ValueError, OverflowError, RecursionError):
        invalid("Invalid domain state in transfer")


def _validate_rows(db):
    def require(condition):
        if not condition:
            invalid("Inconsistent domain state in transfer")

    def timestamp(raw):
        value = decoded_time(raw)
        integer(value, 0)
        require(raw == encoded_time(value))
        return value

    metas = db.execute("SELECT * FROM meta").fetchall()
    require(len(metas) == 1 and metas[0]["singleton"] == 1)
    at, count = timestamp(metas[0]["at"]), integer(metas[0]["accepted"], 0)
    validate_traffic(json.loads(metas[0]["traffic"]))
    traffic = travel.from_json(metas[0]["traffic"])
    restaurants = {r["restaurant_id"]: r for r in db.execute("SELECT * FROM restaurants")}
    riders = {r["courier_id"]: r for r in db.execute("SELECT * FROM couriers")}
    customers = {r[0] for r in db.execute("SELECT customer_id FROM customers")}
    require(len(set(restaurants) | set(riders) | customers) ==
            len(restaurants) + len(riders) + len(customers))
    for actor in set(restaurants) | set(riders) | customers:
        string(actor)
    for row in restaurants.values():
        integer(row["x"], 0, 399)
        integer(row["y"], 0, 399)
        require(str(integer(int(row["prep_seconds"]), 0)) == row["prep_seconds"])
    accounts = list(db.execute("SELECT * FROM principals"))
    expected = {("customer", c) for c in customers} | {("courier", c) for c in riders}
    if accounts or restaurants or customers or riders or count or at:
        expected.add(("ops", None))
    require({(p["role"], p["actor"]) for p in accounts} == expected and len(accounts) == len(expected))
    tokens = {string(p["token"]) for p in accounts}

    orders = {row["order_id"]: row for row in db.execute("SELECT * FROM orders")}
    require(len(orders) == count)
    ledgers = {r["order_id"]: r for r in db.execute("SELECT * FROM ledger")}
    delivered = {c: 0 for c in riders}
    carrying, queues, latest_reports = {}, {}, {}
    for seq in range(1, count + 1):
        oid = f"o{seq:08}"
        row = orders[oid]
        site = restaurants[row["restaurant_id"]]
        require(row["customer_id"] in customers)
        price = integer(row["price"], 1000, 100000)
        x, y = integer(row["dropoff_x"], 0, 399), integer(row["dropoff_y"], 0, 399)
        placed, ready, promised = (timestamp(row[k]) for k in TIMES[:3])
        earliest = placed + int(site["prep_seconds"])
        schedule = row["scheduled_for"]
        if schedule is None:
            require(ready == earliest)
        else:
            require(earliest <= timestamp(schedule) == ready)
        second = None
        second_ready = None
        if row["second_restaurant_id"] is None:
            require(row["second_ready_at"] is None and row["second_picked_up_at"] is None)
        else:
            second = restaurants[row["second_restaurant_id"]]
            require(row["second_restaurant_id"] != row["restaurant_id"])
            second_ready = timestamp(row["second_ready_at"])
            require(second_ready == (ready if schedule is not None else placed + int(second["prep_seconds"])))
        require(placed <= at and promised == promise(site, second, (x,y), ready, second_ready, traffic))
        status = row["status"]
        require(status in STATUSES)
        pay = integer(row["pay"], 0)
        require((row["cancelled_at"] is not None) == (status == "cancelled"))
        if status == "cancelled":
            require(placed <= timestamp(row["cancelled_at"]) <= at)
        pickups = []
        cid = row["courier_id"]
        if status in ("placed", "cancelled"):
            require(cid is None and all(row[k] is None for k in
                                        ("dispatched_at","picked_up_at","second_picked_up_at","delivered_at")))
            owner = row["queue_courier_id"]
            if owner is None:
                require(row["queue_position"] is None)
            else:
                require(status == "placed" and owner in riders and not riders[owner]["offline"])
                queues.setdefault(owner, []).append(integer(row["queue_position"], 0))
        else:
            require(cid in riders and row["queue_courier_id"] is None and row["queue_position"] is None)
            dispatched = timestamp(row["dispatched_at"])
            require(placed <= dispatched <= at)
            shift = riders[cid]
            if shift["shift_start"] is not None:
                require(shift["shift_start"] <= row["dispatched_at"] < shift["shift_end"])
            for key, available in (("picked_up_at",ready),("second_picked_up_at",second_ready)):
                if row[key] is not None:
                    arrived = timestamp(row[key])
                    require(max(dispatched, available) <= arrived <= at)
                    pickups.append(arrived)
            require((len(pickups) == (2 if second is not None else 1)) == (status in ("picked_up", "delivered")))
        require(pickups or pay == 0)
        require((row["delivered_at"] is not None) == (status == "delivered"))
        if status in ("dispatched","picked_up"):
            carrying.setdefault(cid, {})[oid] = remaining_stops(row)
        if status == "delivered":
            arrived = timestamp(row["delivered_at"])
            require(max(pickups) <= arrived <= at)
            delivered[cid] += 1
            entry = ledgers.pop(oid)
            amounts = settlement(price, pay, arrived - promised, second is not None)
            require((entry["courier_id"], entry["restaurant_id"],entry["second_restaurant_id"],entry["price"]) ==
                    (cid, row["restaurant_id"],row["second_restaurant_id"],price))
            require(tuple(entry[k] for k in ("restaurant", "courier", "platform", "value","second_restaurant")) == amounts)
    require(not ledgers)
    for positions in queues.values():
        require(sorted(positions) == list(range(len(positions))))
    for cid, rider in riders.items():
        integer(rider["x"], 0, 399)
        integer(rider["y"], 0, 399)
        capacity = integer(rider["capacity"], 1, 4)
        require((rider["shift_start"] is None) == (rider["shift_end"] is None))
        if rider["shift_start"] is not None:
            require(timestamp(rider["shift_start"]) < timestamp(rider["shift_end"]))
        require(rider["offline"] in (0, 1))
        if rider["last_report_at"] is not None:
            require(timestamp(rider["last_report_at"]) <= at)
        ids, route = json.loads(rider["order_ids"]), json.loads(rider["route"])
        held = carrying.get(cid, {})
        require(type(ids) is list and set(ids) == set(held) and len(held) == len(ids) <= capacity)
        dispatch_times = [orders[oid]["dispatched_at"] for oid in ids]
        require(dispatch_times == sorted(dispatch_times))
        require(type(route) is list and valid_stops(route, held))
        require((rider["status"], rider["order_id"]) == head(route))
        require((rider["departed_at"] is not None) == bool(route))
        if route:
            require(timestamp(rider["departed_at"]) <= at)
        require(rider["delivered_count"] == delivered[cid])
        undo.validate(db, rider)
    last_end = {}
    for interval in db.execute("SELECT * FROM past_assignments ORDER BY order_id,dispatched_at"):
        job = orders[interval["order_id"]]
        start = timestamp(interval["dispatched_at"])
        end = timestamp(interval["ended_at"])
        require(interval["courier_id"] in riders and decoded_time(job["placed_at"]) <= start < end <= at)
        require(start >= last_end.get(job["order_id"], 0))
        if job["dispatched_at"] is not None:
            require(end <= decoded_time(job["dispatched_at"]))
        last_end[job["order_id"]] = end
    require(db.execute("SELECT 1 FROM ledger WHERE seq < 1 LIMIT 1").fetchone() is None)
    courier_tokens = {p["token"]: p["actor"] for p in accounts if p["role"] == "courier"}
    for entry in db.execute("SELECT * FROM responses"):
        require(entry["token"] in tokens and len(string(entry["key"])) <= 200)
        body, payload = json.loads(entry["body"]), json.loads(entry["payload"])
        require(type(body) is dict and type(payload) is dict and "at" in body)
        require(type(entry["path"]) is str and entry["status"] in (200, 201, 409))
        if entry["status"] == 409:
            require(payload["error"]["code"] in ("no_capacity", "not_ready", "wrong_order",
                                                 "wrong_state", "stale_time","too_late"))
        else:
            require(integer(body["at"], 0) <= at and type(payload["dispatches"]) is list)
            if entry["token"] in courier_tokens:
                cid = courier_tokens[entry["token"]]
                latest_reports[cid] = max(latest_reports.get(cid, ""), encoded_time(body["at"]))
    require(all(r["last_report_at"] == latest_reports.get(cid) for cid,r in riders.items()))


def remaining_stops(row):
    actions = []
    if row["picked_up_at"] is None:
        actions.append("pickup")
    if row["second_restaurant_id"] is not None and row["second_picked_up_at"] is None:
        actions.append("second_pickup")
    return actions + ["dropoff"]


def valid_stops(route, held):
    actions = {oid: [] for oid in held}
    for oid, action in route:
        if oid not in actions:
            return False
        actions[oid].append(action)
    return all(actual and actual[-1] == "dropoff" and sorted(actual) == sorted(held[oid])
               for oid, actual in actions.items())


def head(route):
    if not route:
        return "idle", None
    oid, action = route[0]
    return ("to_dropoff" if action == "dropoff" else "to_pickup"), oid


def stop_views(route):
    return [{"order_id": oid, "action": action} for oid, action in route]


def courier_view(row):
    result = {key: row[key] for key in ("courier_id", "status", "order_id", "delivered_count", "capacity")}
    result["location"] = {"x": row["x"], "y": row["y"]}
    result["order_ids"] = json.loads(row["order_ids"])
    result["offline"] = bool(row["offline"])
    result["route"] = stop_views(json.loads(row["route"]))
    result["shift"] = (None if row["shift_start"] is None else
                       {"start": decoded_time(row["shift_start"]), "end": decoded_time(row["shift_end"])})
    return result


def order(db, order_id):
    return db.execute("SELECT * FROM orders WHERE order_id=?", (order_id,)).fetchone()


def courier(db, courier_id):
    return db.execute("SELECT * FROM couriers WHERE courier_id=?", (courier_id,)).fetchone()


def auth(db, authorization):
    if isinstance(authorization, str):
        scheme, sep, token = authorization.partition(" ")
        if sep and scheme.lower() == "bearer":
            principal = db.execute("SELECT * FROM principals WHERE token=?", (token,)).fetchone()
            if principal is not None:
                return principal
    raise Error(401, "unauthenticated", "Missing or unknown bearer token")


def allow(principal, *roles):
    if principal["role"] not in roles:
        raise Error(403, "forbidden", "Caller may not access this resource")


def not_found():
    raise Error(404, "not_found", "Resource not found")


def resolve(db, method, path, principal):
    if method == "POST" and path in ("/orders", "/ticks"):
        allow(principal, "customer" if path == "/orders" else "ops")
        return path[1:], None
    if method == "GET" and path in ("/orders", "/ledger", "/summary", "/couriers"):
        allow(principal, "ops")
        return path[1:], None
    if path.startswith("/orders/"):
        oid = path[len("/orders/"):]
        if method == "POST" and oid.endswith("/cancel"):
            allow(principal, "customer")
            action, oid = "cancel", oid[:-len("/cancel")]
        elif method == "GET":
            allow(principal, "ops", "customer")
            action = "order"
        else:
            not_found()
        row = order(db, oid)
        if row is None or (principal["role"] == "customer" and row["customer_id"] != principal["actor"]):
            not_found()
        return action, row
    if path.startswith("/couriers/"):
        courier_id = path[len("/couriers/"):]
        if method == "POST" and courier_id.endswith("/reports"):
            courier_id = courier_id[:-len("/reports")]
            allow(principal, "courier")
            action = "report"
        elif method == "GET":
            allow(principal, "ops", "courier")
            action = "courier"
        else:
            not_found()
        if principal["role"] == "courier" and courier_id != principal["actor"]:
            raise Error(403, "forbidden", "Courier may only access their own record")
        row = courier(db, courier_id)
        if row is None:
            not_found()
        return action, row
    not_found()


def page(db, action, query):
    allowed = {"after", "limit", "status"} if action == "orders" else {"after", "limit"}
    if query.keys() - allowed or any(len(values) != 1 for values in query.values()):
        invalid("Invalid list parameters")
    raw_limit = query.get("limit", ["50"])[0]
    if not re.fullmatch(r"[0-9]+", raw_limit):
        invalid("Invalid limit")
    significant = raw_limit.lstrip("0")
    if not significant or len(significant) > 3:
        invalid("Invalid limit")
    limit = integer(int(significant), 1, 200)
    where, bindings = [], []
    if "status" in query:
        status = query["status"][0]
        if status not in STATUSES:
            invalid("Unknown status")
        where.append("status=?")
        bindings.append(status)
    if "after" in query:
        cursor = db.execute("SELECT * FROM " + action + " WHERE order_id=?",
                            (query["after"][0],)).fetchone()
        if cursor is None:
            invalid("Unknown cursor")
        if action == "orders":
            where.append("(placed_at, order_id) > (?, ?)")
            bindings.extend((cursor["placed_at"], cursor["order_id"]))
        else:
            where.append("seq > ?")
            bindings.append(cursor["seq"])
    ordering = "placed_at, order_id" if action == "orders" else "seq"
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    rows = db.execute("SELECT * FROM " + action + clause + " ORDER BY " + ordering + " LIMIT ?",
                      (*bindings, limit + 1)).fetchall()
    if action == "orders":
        result = {"orders": [order_view(row) for row in rows[:limit]]}
        estimates.attach(db, result["orders"])
    else:
        result = {"entries": [{k: row[k] for k in ("order_id", "courier_id", "restaurant_id",
                                                    "price", "restaurant", "courier", "platform",
                                                    "second_restaurant_id", "second_restaurant")}
                              for row in rows[:limit]]}
    result["has_more"] = len(rows) > limit
    return result


def summary(db):
    meta = db.execute("SELECT * FROM meta").fetchone()
    at = decoded_time(meta["at"])
    totals = db.execute("""
        SELECT COUNT(*) delivered, coalesce(sum(value),0) value,
               coalesce(sum(restaurant+second_restaurant),0) restaurant_total, coalesce(sum(courier),0) courier_total,
               coalesce(sum(platform),0) platform_total FROM ledger
    """).fetchone()
    result = dict(totals, at=at, accepted=meta["accepted"])
    result["cancelled"] = db.execute("SELECT count(*) FROM orders WHERE status='cancelled'").fetchone()[0]
    if at > 1800:
        penalty = db.execute("""
            SELECT coalesce(sum(price / 2),0) FROM orders
            WHERE status IN ('placed','dispatched','picked_up') AND promised_by < ?
        """, (encoded_time(at - 1800),)).fetchone()[0]
        result["value"] -= penalty
    return result


def validate_change(db, action, key, body):
    string(key)
    if len(key) > 200:
        invalid("Idempotency key is too long")
    if action == "orders":
        fields(body, "restaurant_id", "dropoff", "price", "at", optional=("scheduled_for","second_restaurant_id"))
        restaurant_id = string(body["restaurant_id"])
        restaurant = db.execute("SELECT * FROM restaurants WHERE restaurant_id=?",
                                (restaurant_id,)).fetchone()
        if restaurant is None:
            invalid("Unknown restaurant")
        second = None
        if "second_restaurant_id" in body:
            second_id = string(body["second_restaurant_id"])
            second = db.execute("SELECT * FROM restaurants WHERE restaurant_id=?", (second_id,)).fetchone()
            if second is None or second_id == restaurant_id:
                invalid("Expected a distinct known second restaurant")
        point(body["dropoff"])
        integer(body["price"], 1000, 100000)
    elif action == "report":
        if type(body) is dict and body.get("event") == "offline":
            fields(body, "event", "at")
        else:
            fields(body, "event", "order_id", "at")
            string(body["order_id"])
            if body["event"] not in ("picked_up", "second_picked_up", "delivered", "undo"):
                invalid("Unknown report event")
    else:
        fields(body, "at")
    integer(body["at"], 0)
    if action == "orders" and "scheduled_for" in body:
        integer(body["scheduled_for"], body["at"] + int(restaurant["prep_seconds"]))
    return (restaurant, second) if action == "orders" else (None, None)


def promise(restaurant, second, dropoff, ready, second_ready, traffic):
    origin = restaurant["x"], restaurant["y"]
    if second is None:
        return ready + traffic.travel(origin, dropoff, ready) + 900
    when = max(ready, second_ready)
    middle = second["x"], second["y"]
    return when + traffic.travel(origin, middle, when) + traffic.travel(middle, dropoff, when) + 900


def make_candidate(meta, body, restaurant, second, customer_id, traffic):
    x, y = body["dropoff"]["x"], body["dropoff"]["y"]
    ready = body.get("scheduled_for", body["at"] + int(restaurant["prep_seconds"]))
    second_ready = (body.get("scheduled_for", body["at"] + int(second["prep_seconds"]))
                    if second is not None else None)
    return dict(order_id=f"o{meta['accepted'] + 1:08}", customer_id=customer_id,
                restaurant_id=restaurant["restaurant_id"], price=body["price"],
                status="placed", placed_at=body["at"], ready_at=ready,
                promised_by=promise(restaurant, second, (x, y), ready, second_ready, traffic),
                dropoff_x=x, dropoff_y=y, second_restaurant_id=body.get("second_restaurant_id"),
                second_restaurant_x=second["x"] if second is not None else None,
                second_restaurant_y=second["y"] if second is not None else None, second_ready_at=second_ready,
                scheduled_for=body.get("scheduled_for"),
                restaurant_x=restaurant["x"], restaurant_y=restaurant["y"], courier_id=None,
                dispatched_at=None, picked_up_at=None, delivered_at=None,
                queue_position=None, queue_courier_id=None)


def save_route(db, cid, ids, stops, departed_at):
    status, first_id = head(stops)
    db.execute("""
        UPDATE couriers SET order_ids=?, route=?, departed_at=?, status=?, order_id=?
        WHERE courier_id=?
    """, (json.dumps(ids), json.dumps(stops), encoded_time(departed_at) if stops else None,
          status, first_id, cid))


@lru_cache(maxsize=1024)
def planner_courier(row):
    # The whole SQL projection keys the cache, so restored or reset state
    # can reuse a parsed route only when every input is identical.
    cid, x, y, capacity, ids, route, departure, start, end, offline = row
    return MappingProxyType(dict(courier_id=cid, x=x, y=y, capacity=capacity,
                                 order_ids=tuple(json.loads(ids)), departed_at=decoded_time(departure),
                                 shift_start=decoded_time(start), shift_end=decoded_time(end), offline=bool(offline),
                                 route=tuple(tuple(stop) for stop in json.loads(route))))


@lru_cache(maxsize=2048)
def planner_order(row):
    oid, status, rx, ry, dx, dy, price, ready, promise, owner, position, sx, sy, second_ready = row
    return MappingProxyType(dict(order_id=oid, status=status, restaurant_x=rx, restaurant_y=ry,
                                 dropoff_x=dx, dropoff_y=dy, price=price, ready_at=decoded_time(ready),
                                 promised_by=decoded_time(promise), queue_courier_id=owner,
                                 queue_position=position, second_restaurant_x=sx, second_restaurant_y=sy,
                                 second_ready_at=decoded_time(second_ready)))


def dispatch(db, at, candidate, reporter, traffic):
    if candidate is None and not db.execute(
            "SELECT 1 FROM orders WHERE status='placed' LIMIT 1").fetchone():
        if reporter is None or len(json.loads(courier(db, reporter)["order_ids"])) < 2:
            return [], []
    cursor = db.cursor()
    cursor.row_factory = None
    couriers = [planner_courier(row) for row in cursor.execute("""
        SELECT courier_id,x,y,capacity,order_ids,route,departed_at,shift_start,shift_end,offline FROM couriers
    """)]
    active = [planner_order(row) for row in cursor.execute("""
        SELECT order_id,status,r.x,r.y,dropoff_x,dropoff_y,price,ready_at,promised_by,
               queue_courier_id,queue_position,s.x,s.y,o.second_ready_at FROM orders o
        JOIN restaurants r ON o.restaurant_id=r.restaurant_id
        LEFT JOIN restaurants s ON o.second_restaurant_id=s.restaurant_id
        WHERE status IN ('placed','dispatched','picked_up')
    """)]
    accepted, assignments, positions, routes = policy.plan(at, couriers, active, candidate, reporter,
                                                          traffic=traffic)
    if candidate is not None:
        if not accepted:
            raise Error(409, "no_capacity", "Cannot deliver this order")
        values = dict(candidate)
        if values["scheduled_for"] is not None:
            values["scheduled_for"] = encoded_time(values["scheduled_for"])
        if values["second_ready_at"] is not None:
            values["second_ready_at"] = encoded_time(values["second_ready_at"])
        for key in ("ready_at", "promised_by", "placed_at"):
            values[key] = encoded_time(values[key])
        db.execute("""
            INSERT INTO orders(order_id,customer_id,restaurant_id,price,status,placed_at,
                               ready_at,promised_by,dropoff_x,dropoff_y,scheduled_for,second_restaurant_id,second_ready_at)
            VALUES(:order_id,:customer_id,:restaurant_id,:price,:status,:placed_at,
                   :ready_at,:promised_by,:dropoff_x,:dropoff_y,:scheduled_for,:second_restaurant_id,:second_ready_at)
        """, values)
        db.execute("UPDATE meta SET accepted=accepted+1")
    db.executemany("UPDATE orders SET queue_courier_id=?, queue_position=? WHERE order_id=?",
                   [(actor, pos, oid) for oid, (actor, pos) in positions.items()])
    issued, replacements = [], []
    additions = {}
    for cid, oid in assignments:
        changed = db.execute("""
            UPDATE orders SET status='dispatched', dispatched_at=?, courier_id=?,
                              queue_position=NULL, queue_courier_id=NULL WHERE order_id=? AND status='placed'
        """, (encoded_time(at), cid, oid)).rowcount
        if changed != 1:
            raise RuntimeError("Planner dispatched an unavailable order")
        additions.setdefault(cid, []).append(oid)
        issued.append({"courier_id": cid, "order_id": oid})
    if routes or additions:
        riders = {r["courier_id"]: r for r in couriers}
        doubles = {row["order_id"] for row in active if row["second_ready_at"] is not None}
        if candidate and candidate["second_restaurant_id"] is not None:
            doubles.add(candidate["order_id"])
        for cid in dict.fromkeys((*additions, *routes)):
            rider = riders[cid]
            if cid in additions and rider["offline"]:
                raise RuntimeError("Planner dispatched to an offline courier")
            if (cid in additions and rider["shift_start"] is not None
                    and not rider["shift_start"] <= at < rider["shift_end"]):
                raise RuntimeError("Planner dispatched to an off-shift courier")
            old_route = rider["route"]
            ids = list(rider["order_ids"]) + additions.get(cid, [])
            held = {oid: [] for oid in ids}
            for oid, action in old_route:
                held[oid].append(action)
            for oid in additions.get(cid, []):
                held[oid] = ["pickup", "second_pickup", "dropoff"] if oid in doubles else ["pickup", "dropoff"]
            if cid in routes:
                stops = routes[cid]
                replacements.append({"courier_id": cid, "stops": stop_views(stops)})
            else:
                stops = list(old_route) + [(oid, action) for oid in additions[cid] for action in held[oid]]
            if len(held) != len(ids) or len(ids) > rider["capacity"] or not valid_stops(stops, held):
                raise RuntimeError("Planner returned an invalid route")
            if old_route and cid != reporter and old_route[0] != stops[0]:
                raise RuntimeError("Planner changed a stop after departure")
            departure = at if not old_route or cid == reporter else rider["departed_at"]
            save_route(db, cid, ids, stops, departure)
    return issued, replacements


def settlement(price, pay, late, two_restaurants):
    restaurant = price * 70 // 100
    courier_pay = min(600 + pay, price - restaurant)
    if late <= 0:
        value = price
    elif late <= 1800:
        value = price * (1800 - late) // 1800
    else:
        value = -(price // 2)
    second = restaurant // 2 if two_restaurants else 0
    return restaurant - second, courier_pay, price - restaurant - courier_pay, value, second


def release(db, order_row, at):
    history.close_assignment(db, order_row, at)
    db.execute("""UPDATE orders SET status='placed',courier_id=NULL,dispatched_at=NULL,
                  queue_position=NULL,queue_courier_id=NULL WHERE order_id=?""", (order_row["order_id"],))


def go_offline(db, rider, at):
    if rider["offline"]:
        raise Error(409, "wrong_state", "Courier is already offline")
    cid = rider["courier_id"]
    retained = []
    for oid in json.loads(rider["order_ids"]):
        job = order(db, oid)
        if job["picked_up_at"] is None and job["second_picked_up_at"] is None:
            release(db, job, at)
        else:
            retained.append(oid)
    remaining = [stop for stop in json.loads(rider["route"]) if stop[0] in retained]
    save_route(db, cid, retained, remaining, at)
    db.execute("UPDATE orders SET queue_courier_id=NULL,queue_position=NULL WHERE queue_courier_id=?", (cid,))
    db.execute("UPDATE couriers SET offline=1,undo_record=NULL,last_report_at=? WHERE courier_id=?",
               (encoded_time(at), cid))


def cancel(db, job, at):
    if job["status"] != "placed":
        raise Error(409, "too_late", "Only a placed order can be cancelled")
    if job["queue_courier_id"] is not None:
        db.execute("""UPDATE orders SET queue_position=queue_position-1
                      WHERE queue_courier_id=? AND queue_position>?""",
                   (job["queue_courier_id"], job["queue_position"]))
    db.execute("""UPDATE orders SET status='cancelled', cancelled_at=?, queue_position=NULL, queue_courier_id=NULL
                  WHERE order_id=?""", (encoded_time(at), job["order_id"]))


def record_report(db, body, rider, effective_at):
    oid, at = body["order_id"], body["at"]
    second_pickup = body["event"] == "second_picked_up"
    pickup = body["event"] != "delivered"
    action = {"second_picked_up": "second_pickup", "picked_up": "pickup", "delivered": "dropoff"}[body["event"]]
    cid = rider["courier_id"]
    event_time = encoded_time(at)
    if rider["last_report_at"] is not None and event_time < rider["last_report_at"]:
        raise Error(409, "stale_time", "Time precedes the courier's last accepted report")
    current = order(db, oid)
    if pickup and current is not None and current["dispatched_at"] is not None and event_time < current["dispatched_at"]:
        raise Error(409, "stale_time", "Pickup precedes dispatch")
    ids, route = json.loads(rider["order_ids"]), json.loads(rider["route"])
    if oid not in ids:
        raise Error(409, "wrong_order", "Order is not held by this courier")
    if route[0] != [oid, action]:
        raise Error(409, "wrong_state", "Report does not match the first stop")
    restaurant_id = current["restaurant_id"]
    if pickup:
        if at < decoded_time(current["second_ready_at" if second_pickup else "ready_at"]):
            raise Error(409, "not_ready", "Order is not ready")
        site_id = current["second_restaurant_id"] if second_pickup else restaurant_id
        site = db.execute("SELECT * FROM restaurants WHERE restaurant_id=?", (site_id,)).fetchone()
        x, y = site["x"], site["y"]
    else:
        x, y = current["dropoff_x"], current["dropoff_y"]
    # A courier's onboard orders can change only at its own report. Thus
    # this set is exactly the load at departure, including the arriving dropoff.
    undo.capture(db, rider, body)
    onboard_filter = """ WHERE courier_id=? AND delivered_at IS NULL
                             AND (picked_up_at IS NOT NULL OR second_picked_up_at IS NOT NULL)"""
    onboard = db.execute("SELECT count(*) FROM orders" + onboard_filter, (cid,)).fetchone()[0]
    share = 10 * (abs(x - rider["x"]) + abs(y - rider["y"])) // onboard if onboard else 0
    if share:
        db.execute("UPDATE orders SET pay=pay+?" + onboard_filter, (share, cid))
    if pickup:
        field = "second_picked_up_at" if second_pickup else "picked_up_at"
        other = current["picked_up_at" if second_pickup else "second_picked_up_at"]
        status = "picked_up" if current["second_restaurant_id"] is None or other is not None else "dispatched"
        db.execute("UPDATE orders SET status=?, " + field + "=? WHERE order_id=?", (status, event_time, oid))
    else:
        price = current["price"]
        amounts = settlement(price, current["pay"] + share, at - decoded_time(current["promised_by"]),
                             current["second_restaurant_id"] is not None)
        db.execute("""
            INSERT INTO ledger(order_id,courier_id,restaurant_id,price,restaurant,courier,platform,value,
                               second_restaurant,second_restaurant_id)
            VALUES(?,?,?,?,?,?,?,?,?,?)
        """, (oid, cid, restaurant_id, price, *amounts, current["second_restaurant_id"]))
        db.execute("UPDATE orders SET status='delivered', delivered_at=? WHERE order_id=?",
                   (encoded_time(at), oid))
        ids.remove(oid)
    db.execute("""UPDATE couriers SET x=?, y=?, delivered_count=delivered_count+?, last_report_at=?
                  WHERE courier_id=?""", (x, y, int(not pickup), event_time, cid))
    save_route(db, cid, ids, route[1:], effective_at)


def request(db, method, path, query, authorization, key, body):
    principal = auth(db, authorization)
    action, resource = resolve(db, method, path, principal)
    if method == "GET":
        if action == "couriers":
            rows = db.execute("SELECT * FROM couriers ORDER BY courier_id")
            return 200, {"couriers": [courier_view(row) for row in rows]}
        if action == "courier":
            return 200, courier_view(resource)
        if action == "order":
            if "as_of" in query:
                return 200, history.order_as_of(db, resource, query)
            view = order_view(resource)
            estimates.attach(db, [view])
            return 200, view
        if action == "summary":
            if "as_of" in query:
                return 200, history.summary_as_of(db, query)
            return 200, summary(db)
        return 200, page(db, action, query)

    restaurant, second = validate_change(db, action, key, body)
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
    token = principal["token"]
    cached = db.execute("SELECT * FROM responses WHERE token=? AND key=?", (token, key)).fetchone()
    if cached is not None:
        if cached["path"] != path or cached["body"] != canonical:
            raise Error(409, "idempotency_key_reuse", "Key already used for another request")
        return cached["status"], json.loads(cached["payload"])
    at = body["at"]
    meta = db.execute("SELECT * FROM meta").fetchone()
    latest = decoded_time(meta["at"])
    effective_at = max(latest, at)
    traffic = travel.from_json(meta["traffic"])
    try:
        event = body.get("event") if action == "report" else None
        if at < latest and event not in ("picked_up","second_picked_up","delivered"):
            raise Error(409, "stale_time", "Time precedes the latest accepted request")
        candidate = None
        if action == "orders":
            candidate = make_candidate(meta, body, restaurant, second, principal["actor"], traffic)
        elif action == "cancel":
            cancel(db, resource, at)
        elif event == "offline":
            go_offline(db, resource, at)
        elif event == "undo":
            undo.apply(db, resource, body)
        elif action == "report":
            record_report(db, body, resource, effective_at)
        reporter = resource["courier_id"] if action == "report" and event != "undo" else None
        issued, routes = dispatch(db, effective_at, candidate, reporter, traffic)
        db.execute("UPDATE meta SET at=?", (encoded_time(effective_at),))
        payload = {"dispatches": issued, "routes": routes}
        if candidate is not None or action == "cancel":
            oid = candidate["order_id"] if candidate is not None else resource["order_id"]
            payload["order"] = order_view(order(db, oid))
            estimates.attach(db, [payload["order"]])
        if action == "report":
            payload["courier"] = courier_view(courier(db, resource["courier_id"]))
        status = 201 if action == "orders" else 200
    except Error as error:
        # All business refusals occur before the first domain write.
        status, payload = error.status, error.payload()
    db.execute("INSERT INTO responses VALUES(?,?,?,?,?,?)",
               (token, key, path, canonical, status, json.dumps(payload, separators=(",", ":"))))
    return status, payload
