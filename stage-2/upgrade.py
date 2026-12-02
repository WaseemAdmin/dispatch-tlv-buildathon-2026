"""Restore the frozen Stage 1 row format without rewriting completed responses."""

import json


V1_COLUMNS = {
    "meta": "singleton at accepted".split(),
    "restaurants": "restaurant_id x y prep_seconds".split(),
    "couriers": "courier_id x y status order_id delivered_count".split(),
    "customers": ["customer_id"],
    "principals": "token role actor".split(),
    "orders": (
        "order_id customer_id restaurant_id dropoff_x dropoff_y price status placed_at "
        "ready_at promised_by courier_id dispatched_at picked_up_at delivered_at "
        "queue_courier_id queue_position"
    ).split(),
    "ledger": "seq order_id courier_id restaurant_id price restaurant courier platform value".split(),
    "responses": "token key path body status payload".split(),
}


def from_stage_one(db):
    # Every settled Stage 1 order travelled a single paid leg by itself.
    db.execute("""
        UPDATE orders SET pay = 10 * (
            SELECT abs(restaurants.x - orders.dropoff_x) + abs(restaurants.y - orders.dropoff_y)
            FROM restaurants WHERE restaurants.restaurant_id = orders.restaurant_id
        ) WHERE status = 'delivered'
    """)
    carriers = db.execute("""
        SELECT c.courier_id, c.order_id, o.status, o.dispatched_at, o.picked_up_at
        FROM couriers c JOIN orders o ON c.order_id = o.order_id
    """).fetchall()
    for carrier in carriers:
        oid = carrier["order_id"]
        stops = [[oid, "dropoff"]]
        departure = carrier["picked_up_at"]
        if carrier["status"] == "dispatched":
            stops.insert(0, [oid, "pickup"])
            departure = carrier["dispatched_at"]
        db.execute("""
            UPDATE couriers SET order_ids=?, route=?, departed_at=? WHERE courier_id=?
        """, (json.dumps([oid]), json.dumps(stops), departure, carrier["courier_id"]))
