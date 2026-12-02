"""The last accepted stop has a bounded inverse, captured in the same transaction."""

import json

import domain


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
    domain.save_route(db, courier_id, prior["held"], prior["route"], at)
