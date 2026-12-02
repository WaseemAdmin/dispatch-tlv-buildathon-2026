"""Read historical projections from immutable lifecycle timestamps and the ledger."""

import re

import domain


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
    result["status"] = "placed"
    for field, status in (("dispatched_at", "dispatched"), ("picked_up_at", "picked_up"),
                          ("delivered_at", "delivered")):
        observed = result[field]
        if observed is None or observed > at:
            result[field] = None
        else:
            result["status"] = status
    if result["dispatched_at"] is None:
        result["courier_id"] = None
    return result


def summary_as_of(db, query):
    at = _cutoff(db, query)
    cutoff = domain.encoded_time(at)
    result = dict(db.execute("""
        SELECT count(*) delivered, coalesce(sum(l.value), 0) value,
               coalesce(sum(l.restaurant), 0) restaurant_total,
               coalesce(sum(l.courier), 0) courier_total,
               coalesce(sum(l.platform), 0) platform_total
        FROM ledger l JOIN orders o USING (order_id) WHERE o.delivered_at <= ?
    """, (cutoff,)).fetchone())
    result["at"] = at
    result["accepted"] = db.execute(
        "SELECT count(*) FROM orders WHERE placed_at <= ?", (cutoff,)
    ).fetchone()[0]
    if at > 1800:
        loss = db.execute("""
            SELECT coalesce(sum(price / 2), 0) FROM orders
            WHERE promised_by < ? AND (delivered_at IS NULL OR delivered_at > ?)
        """, (domain.encoded_time(at - 1800), cutoff)).fetchone()[0]
        result["value"] -= loss
    return result
