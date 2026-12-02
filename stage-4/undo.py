"""The last accepted stop has a bounded inverse, captured in the same transaction."""

import json

import domain


def validate(db, rider):
    raw = rider["undo_record"]
    if raw is None:
        return
    prior = json.loads(raw)
    expected = {"event", "order_id", "location", "held", "route", "status",
                "picked_up_at", "second_picked_up_at", "delivered_at", "pay"}
    if type(prior) is not dict or set(prior) != expected:
        domain.invalid("Invalid undo record")
    event = prior["event"]
    actions = {"picked_up": "pickup", "second_picked_up": "second_pickup", "delivered": "dropoff"}
    held, route, oid = prior["held"], prior["route"], prior["order_id"]
    if (event not in actions or type(held) is not list or oid not in held or
            len(held) != len(set(held)) or len(held) > rider["capacity"] or
            type(route) is not list or not route or route[0] != [oid, actions[event]] or
            set(held) != set(prior["pay"]) or prior["status"] not in ("dispatched","picked_up")):
        domain.invalid("Inconsistent undo record")
    if type(prior["location"]) is not list or len(prior["location"]) != 2:
        domain.invalid("Invalid undo location")
    for coordinate in prior["location"]:
        domain.integer(coordinate, 0, 399)
    for order_id in held:
        row = domain.order(db, order_id)
        if row is None or row["courier_id"] != rider["courier_id"]:
            domain.invalid("Undo refers to a different courier's order")
        domain.integer(prior["pay"][order_id], 0)
    if any(not isinstance(stop, list) or len(stop) != 2 or stop[0] not in held or
           stop[1] not in actions.values() for stop in route):
        domain.invalid("Invalid route in undo record")


def capture(db, rider, body):
    held = json.loads(rider["order_ids"])
    target = domain.order(db, body["order_id"])
    prior = {
        "event": body["event"],
        "order_id": body["order_id"],
        "location": [rider["x"], rider["y"]],
        "held": held,
        "route": json.loads(rider["route"]),
        "status": target["status"],
        "picked_up_at": target["picked_up_at"],
        "second_picked_up_at": target["second_picked_up_at"],
        "delivered_at": target["delivered_at"],
        "pay": {oid: domain.order(db, oid)["pay"] for oid in held},
    }
    db.execute("UPDATE couriers SET undo_record=? WHERE courier_id=?",
               (json.dumps(prior, separators=(",", ":")), rider["courier_id"]))


def apply(db, rider, body):
    if rider["undo_record"] is None:
        raise domain.Error(409, "wrong_state", "There is no stop report to undo")
    prior = json.loads(rider["undo_record"])
    oid = body["order_id"]
    if oid != prior["order_id"]:
        raise domain.Error(409, "wrong_order", "Order differs from the last reported stop")
    at, courier_id = body["at"], rider["courier_id"]
    for other in json.loads(rider["order_ids"]):
        if other not in prior["held"]:
            domain.release(db, domain.order(db, other), at)

    db.execute("""
        UPDATE orders SET status=?, picked_up_at=?, second_picked_up_at=?, delivered_at=?
        WHERE order_id=?
    """, (prior["status"], prior["picked_up_at"], prior["second_picked_up_at"],
          prior["delivered_at"], oid))
    db.executemany("UPDATE orders SET pay=? WHERE order_id=?",
                   [(pay, order_id) for order_id, pay in prior["pay"].items()])
    delivery = prior["event"] == "delivered"
    if delivery:
        db.execute("DELETE FROM ledger WHERE order_id=?", (oid,))
    db.execute("""
        UPDATE couriers SET x=?,y=?,delivered_count=delivered_count-?,
            undo_record=NULL,last_report_at=? WHERE courier_id=?
    """, (*prior["location"], int(delivery), domain.encoded_time(at), courier_id))
    # Retain the route the courier has since received for its original orders.
    # Only the undone stop and work released by the undo implicitly change it.
    remaining = [stop for stop in json.loads(rider["route"]) if stop[0] in prior["held"]]
    domain.save_route(db, courier_id, prior["held"], [prior["route"][0], *remaining], at)
