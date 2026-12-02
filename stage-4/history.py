"""Read historical projections from immutable lifecycle timestamps and the ledger."""

import re

import domain


def initialize(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS past_assignments(
            order_id TEXT NOT NULL, dispatched_at TEXT NOT NULL, ended_at TEXT NOT NULL,
            courier_id TEXT NOT NULL, PRIMARY KEY(order_id, dispatched_at)
        ) WITHOUT ROWID
    """)


def close_assignment(db, order_row, at):
    end = domain.encoded_time(at)
    start = order_row["dispatched_at"]
    if start is not None and start < end:
        db.execute("INSERT INTO past_assignments VALUES(?,?,?,?)",
                   (order_row["order_id"], start, end, order_row["courier_id"]))


def _cutoff(db, query):
    values = query.get("as_of", [])
    if len(values) != 1 or re.fullmatch(r"[0-9]+", values[0]) is None:
        domain.invalid("as_of must be a nonnegative integer")
    at = int(values[0])
    latest = domain.decoded_time(db.execute("SELECT at FROM meta").fetchone()[0])
    if at > latest:
        domain.invalid("as_of exceeds the latest accepted time")
    return at


def order_as_of(db, row, query):
    at = _cutoff(db, query)
    result = domain.order_view(row)
    result["eta"] = None
    if result["placed_at"] > at:
        domain.not_found()
    if result["dispatched_at"] is None or result["dispatched_at"] > at:
        cutoff = domain.encoded_time(at)
        prior = db.execute("""
            SELECT dispatched_at,courier_id FROM past_assignments
            WHERE order_id=? AND dispatched_at<=? AND ended_at>? ORDER BY dispatched_at DESC LIMIT 1
        """, (row["order_id"], cutoff, cutoff)).fetchone()
        result["dispatched_at"] = domain.decoded_time(prior[0]) if prior else None
        result["courier_id"] = prior[1] if prior else None
    for field in ("picked_up_at", "second_picked_up_at", "delivered_at", "cancelled_at"):
        observed = result[field]
        if observed is None or observed > at:
            result[field] = None
    picked = (result["picked_up_at"] is not None and
              (result["second_restaurant_id"] is None or result["second_picked_up_at"] is not None))
    if result["cancelled_at"] is not None:
        result["status"] = "cancelled"
    elif result["delivered_at"] is not None:
        result["status"] = "delivered"
    elif picked:
        result["status"] = "picked_up"
    else:
        result["status"] = "dispatched" if result["dispatched_at"] is not None else "placed"
    return result


def summary_as_of(db, query):
    at = _cutoff(db, query)
    cutoff = domain.encoded_time(at)
    result = dict(db.execute("""
        SELECT count(*) delivered, coalesce(sum(l.value), 0) value,
               coalesce(sum(l.restaurant+l.second_restaurant), 0) restaurant_total,
               coalesce(sum(l.courier), 0) courier_total,
               coalesce(sum(l.platform), 0) platform_total
        FROM ledger l JOIN orders o USING (order_id) WHERE o.delivered_at <= ?
    """, (cutoff,)).fetchone())
    result["at"] = at
    result["accepted"] = db.execute(
        "SELECT count(*) FROM orders WHERE placed_at <= ?", (cutoff,)
    ).fetchone()[0]
    result["cancelled"] = db.execute(
        "SELECT count(*) FROM orders WHERE cancelled_at <= ?", (cutoff,)
    ).fetchone()[0]
    if at > 1800:
        loss = db.execute("""
            SELECT coalesce(sum(price / 2), 0) FROM orders
            WHERE promised_by < ? AND (delivered_at IS NULL OR delivered_at > ?)
              AND (cancelled_at IS NULL OR cancelled_at > ?)
        """, (domain.encoded_time(at - 1800), cutoff, cutoff)).fetchone()[0]
        result["value"] -= loss
    return result
