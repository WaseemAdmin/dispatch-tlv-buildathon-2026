"""Admission and dispatch decisions for the one-order courier model."""

from collections import defaultdict
from typing import NamedTuple


# Bound the work spent projecting downstream orders while couriers are occupied.
MAX_QUEUED_PER_COURIER = 8
MAX_QUEUED_ORDERS = 400


class Order(NamedTuple):
    id: str
    restaurant: tuple[int, int]
    dropoff: tuple[int, int]
    price: int
    ready: int
    promise: int
    delivery_seconds: int


def _travel(origin, destination):
    return 20 * (abs(origin[0] - destination[0]) + abs(origin[1] - destination[1]))


def _order(row):
    restaurant = (row["restaurant_x"], row["restaurant_y"])
    dropoff = (row["dropoff_x"], row["dropoff_y"])
    return Order(row["order_id"], restaurant, dropoff, row["price"], row["ready_at"],
                 row["promised_by"], _travel(restaurant, dropoff))


def _finish(at, location, order):
    return max(order.ready, at + _travel(location, order.restaurant)) + order.delivery_seconds


def _value(order, finish):
    late = finish - order.promise
    if late > 1800:
        return -(order.price // 2)
    return order.price * (1800 - max(0, late)) // 1800


def _available(at, courier, active):
    location = (courier["x"], courier["y"])
    if courier["status"] == "idle":
        return at, location
    row = active[courier["order_id"]]
    order = _order(row)
    if courier["status"] == "to_pickup":
        pickup = max(at, order.ready, row["dispatched_at"] + _travel(location, order.restaurant))
        return pickup + order.delivery_seconds, order.dropoff
    return max(at, row["picked_up_at"] + order.delivery_seconds), order.dropoff


def _insert(start, queue, candidate):
    """Return the feasible insertion that preserves the most projected value."""
    at, location = start
    times = [at]
    values = [0]
    for order in queue:
        if at > order.promise:
            return None
        at = _finish(at, location, order)
        if at > order.promise + 1800:
            return None
        times.append(at)
        values.append(values[-1] + _value(order, at))
        location = order.dropoff

    best = None
    earliest = _finish(*start, candidate)
    for position in reversed(range(len(times))):
        dispatch_at = times[position]
        if dispatch_at > candidate.promise:
            continue
        location = start[1] if position == 0 else queue[position - 1].dropoff
        finish = _finish(dispatch_at, location, candidate)
        gain = _value(candidate, finish)
        if gain * 4 < candidate.price * 3 or (best is not None and gain < best[0][0]):
            continue

        at, location = finish, candidate.dropoff
        feasible = True
        for index in range(position, len(queue)):
            order = queue[index]
            if at > order.promise:
                feasible = False
                break
            at = _finish(at, location, order)
            if at > order.promise + 1800:
                feasible = False
                break
            if at == times[index + 1]:
                # The remaining orders leave at their original times and locations.
                break
            gain -= (values[index + 1] - values[index]) - _value(order, at)
            if gain * 4 < candidate.price * 3 or (best is not None and gain < best[0][0]):
                feasible = False
                break
            location = order.dropoff
        if not feasible:
            continue
        score = (gain, -finish, -(finish - dispatch_at), position - len(queue))
        if best is None or score > best[0]:
            best = score, position
        # Earlier insertion points move more orders, so a full-price, earliest
        # arrival with minimum occupation cannot be improved.
        if (gain == candidate.price and finish == earliest
                and finish - dispatch_at == candidate.delivery_seconds):
            break
    return best


def plan(at, couriers, orders, candidate=None):
    """Return acceptance, dispatch pairs, and changed queue positions."""
    couriers = list(couriers)
    has_idle = any(row["status"] == "idle" for row in couriers)
    if candidate is None and not has_idle:
        return True, [], {}

    active = {}
    placed = []
    for row in orders:
        if row["status"] == "placed":
            placed.append(row)
        else:
            active[row["order_id"]] = row

    queue_full = len(placed) >= MAX_QUEUED_ORDERS
    if queue_full and not has_idle:
        return False, [], {}

    queues = defaultdict(list)
    original_positions = {}
    for row in sorted(placed, key=lambda row: (row["queue_position"], row["order_id"])):
        courier_id = row["queue_courier_id"]
        order = _order(row)
        queues[courier_id].append(order)
        original_positions[order.id] = courier_id, row["queue_position"]

    idle = {}
    starts = {}
    for courier in sorted(couriers, key=lambda row: row["courier_id"]):
        courier_id = courier["courier_id"]
        start = _available(at, courier, active)
        starts[courier_id] = start
        if courier["status"] == "idle":
            idle[courier_id] = start[1]

    if candidate is not None:
        order = _order(candidate)
        best = None
        for courier_id, start in starts.items():
            queue = queues[courier_id]
            # An admission involving an idle courier also releases at least one
            # order in this response, so it can use a full shared queue budget.
            if len(queue) >= MAX_QUEUED_PER_COURIER or (queue_full and courier_id not in idle):
                continue
            insertion = _insert(start, queue, order)
            if insertion is not None:
                score, position = insertion
                rank = (*score, -len(queue))
                if best is None or rank > best[0]:
                    best = rank, courier_id, position
        if best is None:
            return False, [], {}
        _, courier_id, position = best
        queues[courier_id].insert(position, order)

    dispatches = []

    def dispatch(courier_id, order):
        location = idle.pop(courier_id)
        starts[courier_id] = _finish(at, location, order), order.dropoff
        dispatches.append((courier_id, order.id))

    if idle:
        overdue = sorted((order.promise, order.id, owner, order)
                         for owner, queue in queues.items() for order in queue
                         if order.promise < at)
        for _, _, owner, order in overdue:
            if not idle:
                break
            courier_id = min(idle, key=lambda id_: (_finish(at, idle[id_], order), id_))
            dispatch(courier_id, order)
            queues[owner].remove(order)

    for courier_id in list(idle):
        queue = queues[courier_id]
        if queue:
            dispatch(courier_id, queue.pop(0))

    # A report or a changed queue can make a replacement courier faster than
    # the original one. Use spare idle couriers when that preserves order value.
    if idle:
        heads = sorted((queue[0].promise, queue[0].id, owner)
                       for owner, queue in queues.items() if queue and owner not in idle)
        for _, _, owner in heads:
            if not idle:
                break
            order = queues[owner][0]
            planned_at, planned_location = starts[owner]
            if planned_at > order.promise:
                planned_value = -(order.price // 2)
            else:
                planned_value = _value(order, _finish(planned_at, planned_location, order))
            courier_id = min(idle, key=lambda id_: (_finish(at, idle[id_], order), id_))
            if _value(order, _finish(at, idle[courier_id], order)) > planned_value:
                dispatch(courier_id, order)
                queues[owner].pop(0)

    positions = {}
    for courier_id, queue in queues.items():
        for position, order in enumerate(queue):
            assignment = courier_id, position
            if original_positions.get(order.id) != assignment:
                positions[order.id] = assignment
    return True, dispatches, positions
