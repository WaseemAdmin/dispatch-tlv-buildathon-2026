"""Live delivery estimates for the couriers represented in one response."""

import json

import domain
import travel


def attach(db, views):
    requested = {}
    courier_ids = set()
    for view in views:
        view["eta"] = None
        if view["status"] in ("dispatched", "picked_up"):
            requested[view["order_id"]] = view
            courier_ids.add(view["courier_id"])
    if not courier_ids:
        return

    at, raw_traffic = db.execute("SELECT at,traffic FROM meta").fetchone()
    latest = domain.decoded_time(at)
    traffic = travel.from_json(raw_traffic)
    ids = sorted(courier_ids)
    markers = ",".join("?" for _ in ids)
    held = {
        row["order_id"]: row for row in db.execute(f"""
            SELECT o.order_id, o.ready_at, r.x, r.y, o.dropoff_x, o.dropoff_y
            FROM orders AS o JOIN restaurants AS r USING(restaurant_id)
            WHERE o.courier_id IN ({markers}) AND o.status IN ('dispatched','picked_up')
        """, ids)
    }
    riders = db.execute(
        f"SELECT x,y,route,departed_at FROM couriers WHERE courier_id IN ({markers})", ids
    )
    for courier in riders:
        location = courier["x"], courier["y"]
        when = domain.decoded_time(courier["departed_at"])
        for oid, action in json.loads(courier["route"]):
            order = held[oid]
            pickup = action == "pickup"
            destination = (order["x"], order["y"]) if pickup else (order["dropoff_x"], order["dropoff_y"])
            when = max(latest, when + traffic.travel(location, destination, when))
            if pickup:
                when = max(when, domain.decoded_time(order["ready_at"]))
            elif oid in requested:
                requested[oid]["eta"] = when
            location = destination
