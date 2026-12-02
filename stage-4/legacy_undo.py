"""Recover the last report from the receipts retained by earlier service versions."""

from collections import defaultdict
import json


def _route(record):
    if "route" in record:
        return [[stop["order_id"], stop["action"]] for stop in record["route"]]
    oid = record["order_id"]
    if record["status"] == "to_pickup":
        return [[oid, "pickup"], [oid, "dropoff"]]
    return [[oid, "dropoff"]] if oid is not None else []


def _held(record):
    if "order_ids" in record:
        return record["order_ids"]
    return [record["order_id"]] if record["order_id"] is not None else []


def _latest(reports, count, head, *, location=None):
    # A non-empty first stop is locked through every intervening dispatch. Receipt
    # count and locked head distinguish stops made in the same integer second.
    candidates = []
    for report in reports:
        record = report["courier"]
        if record["delivered_count"] != count:
            continue
        if location is not None and record["location"] != location:
            continue
        route = _route(record)
        if route and route[0] != head:
            continue
        candidates.append((report["at"], bool(route), report["event"] == "picked_up", report))
    return max(candidates, key=lambda item: item[:3])[3] if candidates else None


def _recover(db, rider, reports):
    current = json.loads(rider["route"])
    here = {"x": rider["x"], "y": rider["y"]}
    last = _latest(reports, rider["delivered_count"], current[0] if current else None, location=here)
    if last is None:
        raise ValueError("Cannot match the last legacy stop to the courier")
    event, oid, record = last["event"], last["order_id"], last["courier"]
    delivery = event == "delivered"
    action = "dropoff" if delivery else "pickup"
    previous = _latest((r for r in reports if r is not last and r["at"] <= last["at"]),
                       rider["delivered_count"] - int(delivery), [oid, action])
    # Legacy exports replaced the seed coordinates at the first report. If it was
    # the first-ever pickup, this stop is the only retained courier location.
    origin = previous["courier"]["location"] if previous else here
    additions = {d["order_id"] for d in last["dispatches"] if d["courier_id"] == rider["courier_id"]}
    held = [other for other in _held(record) if other not in additions]
    route = [step for step in _route(record) if step[0] in held]
    if delivery:
        pickup = next(r for r in reports if r["event"] == "picked_up" and r["order_id"] == oid)
        pickup_ids = _held(pickup["courier"])
        earlier = set(pickup_ids[:pickup_ids.index(oid)])
        held.insert(sum(other in earlier for other in held), oid)
    route.insert(0, [oid, action])
    orders = {other: db.execute("SELECT pay,picked_up_at FROM orders WHERE order_id=?",
                                (other,)).fetchone() for other in held}
    onboard = {other for other, row in orders.items() if row["picked_up_at"] is not None}
    if not delivery:
        onboard.discard(oid)
    blocks = abs(origin["x"] - here["x"]) + abs(origin["y"] - here["y"])
    share = 10 * blocks // len(onboard) if onboard else 0
    return {
        "event": event, "order_id": oid, "location": [origin["x"], origin["y"]],
        "held": held, "route": route, "status": "picked_up" if delivery else "dispatched",
        "picked_up_at": orders[oid]["picked_up_at"] if delivery else None,
        "second_picked_up_at": None, "delivered_at": None,
        "pay": {other: row["pay"] - (share if other in onboard else 0)
                for other, row in orders.items()},
    }


def restore(db):
    reports = defaultdict(list)
    # Successful report responses contain the courier at that stop and its next route.
    for row in db.execute("SELECT body,payload FROM responses WHERE status=200 AND path LIKE '/couriers/%/reports'"):
        body, answer = json.loads(row["body"]), json.loads(row["payload"])
        courier = answer["courier"]
        reports[courier["courier_id"]].append(dict(body, courier=courier, dispatches=answer["dispatches"]))
    for rider in db.execute("SELECT * FROM couriers WHERE last_report_at IS NOT NULL").fetchall():
        prior = _recover(db, rider, reports[rider["courier_id"]])
        db.execute("UPDATE couriers SET undo_record=? WHERE courier_id=?",
                   (json.dumps(prior, separators=(",", ":")), rider["courier_id"]))
