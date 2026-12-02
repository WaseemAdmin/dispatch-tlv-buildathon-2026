"""Value-aware admission and routing for couriers with several held orders."""

from dataclasses import dataclass
from typing import NamedTuple


# Bound the work spent projecting downstream orders while couriers are occupied.
MAX_QUEUED_PER_COURIER = 8
MAX_QUEUED_ORDERS = 400
ROUTE_SEARCH_COURIERS = 10


class Order(NamedTuple):
    id: str
    restaurant: tuple[int, int]
    dropoff: tuple[int, int]
    price: int
    ready: int
    promise: int
    delivery_seconds: int


@dataclass
class Courier:
    id: str
    location: tuple[int, int]
    capacity: int
    held: int
    route: list[tuple[str, str]]
    departed_at: int | None
    locked: bool
    queue: list[Order]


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


def _route_projection(at, actor, stops, orders, target=None, prefix=None, checkpoints=None):
    if prefix is None:
        time, location, score = at, actor.location, 0
    else:
        time, location, score = prefix
    locked = prefix is None and actor.locked
    arrival = at
    for index, (order_id, action) in enumerate(stops):
        order = orders[order_id]
        destination = order.restaurant if action == "pickup" else order.dropoff
        travel = _travel(location, destination)
        if index == 0 and locked:
            time = max(at, actor.departed_at + travel)
        else:
            time += travel
        if action == "pickup":
            time = max(time, order.ready)
        else:
            score += _value(order, time)
            if order_id == target:
                arrival = time
        location = destination
        if checkpoints is not None:
            checkpoints.append((time, location, score))
    return (time, location), score, arrival


def _queue_value(start, queue):
    time, location = start
    value = 0
    for order in queue:
        if time > order.promise:
            return None
        time = _finish(time, location, order)
        if time > order.promise + 1800:
            return None
        value += _value(order, time)
        location = order.dropoff
    return value


def _insertion_suffixes(route, order, first, thorough):
    pickup, dropoff = (order.id, "pickup"), (order.id, "dropoff")
    if not thorough:
        yield len(route), [pickup, dropoff]
        return
    for pickup_index in range(first, len(route) + 1):
        for dropoff_index in range(pickup_index, len(route) + 1):
            yield (pickup_index, [pickup] + route[pickup_index:dropoff_index]
                   + [dropoff] + route[dropoff_index:])


def _best_route(at, actor, orders, candidate, checkpoints, thorough, required=False,
                pickup_after=None):
    time, location, current_value = checkpoints[-1]
    start = time, location
    queued_value = _queue_value(start, actor.queue)
    if queued_value is None and not required:
        return None
    best = None
    first = int(actor.locked) if pickup_after is None else pickup_after
    for index, suffix in _insertion_suffixes(actor.route, candidate, first, thorough):
        prefix = checkpoints[index] if index else None
        end, value, arrival = _route_projection(at, actor, suffix, orders, candidate.id, prefix)
        if not required and arrival > candidate.promise + 1800:
            continue
        new_queued = _queue_value(end, actor.queue)
        if not required and new_queued is None:
            continue
        if queued_value is not None and new_queued is not None:
            value += new_queued - queued_value
        elif new_queued is None:
            value -= sum(order.price for order in actor.queue)
        gain = value - current_value
        rank = gain, -arrival, -end[0]
        if best is None or rank > best[0]:
            best = rank, actor.route[:index] + suffix
    return best


def _route_checkpoints(at, actor, orders):
    # Insertion never changes the stops before its pickup. Keep their exact
    # elapsed time, location and delivered value for each possible prefix.
    checkpoints = [(at, actor.location, 0)]
    _route_projection(at, actor, actor.route, orders, checkpoints=checkpoints)
    return checkpoints


def _vacancy_candidates(actors, projections, candidate):
    """Shortlist full couriers that can start a waiting order after a dropoff."""
    vacancies = []
    for actor in actors:
        if actor.held != actor.capacity or actor.held < 2 or actor.queue:
            continue
        first_dropoff = next(index for index, stop in enumerate(actor.route) if stop[1] == "dropoff")
        pickup_after = first_dropoff + 1
        time, location, _ = projections[actor.id][pickup_after]
        if time <= candidate.promise:
            vacancies.append((_finish(time, location, candidate), actor.id, pickup_after))
    return {actor_id: pickup_after
            for _, actor_id, pickup_after in sorted(vacancies)[:ROUTE_SEARCH_COURIERS]}


def _improve_tail(at, actor, orders):
    """Try single-stop moves after a report, while the courier has yet to depart."""
    def rank(route):
        end, value, _ = _route_projection(at, actor, route, orders)
        queued = _queue_value(end, actor.queue)
        return queued is not None, value + (queued or 0), -end[0]

    route = actor.route
    best, best_rank = route, rank(route)
    for index, stop in enumerate(route):
        remaining = route[:index] + route[index + 1:]
        counterpart = (stop[0], "dropoff" if stop[1] == "pickup" else "pickup")
        first, last = 0, len(remaining)
        if stop[1] == "pickup":
            last = remaining.index(counterpart)
        elif counterpart in remaining:
            first = remaining.index(counterpart) + 1
        for position in range(first, last + 1):
            if position == index:
                continue
            option = remaining[:position] + [stop] + remaining[position:]
            score = rank(option)
            if score > best_rank:
                best, best_rank = option, score
    return best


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


def plan(at, couriers, orders, candidate=None, reporting_courier_id=None):
    """Return acceptance, dispatch pairs, queue position edits, and route replacements."""
    order_map = {}
    placed = []
    for row in orders:
        order_map[row["order_id"]] = _order(row)
        if row["status"] == "placed":
            placed.append(row)
    if candidate is None and not placed and reporting_courier_id is None:
        return True, [], {}, {}

    actors = {}
    for row in sorted(couriers, key=lambda courier: courier["courier_id"]):
        courier_id = row["courier_id"]
        route = [tuple(stop) for stop in row["route"]]
        actors[courier_id] = Courier(
            courier_id, (row["x"], row["y"]), row["capacity"], len(row["order_ids"]),
            route, row["departed_at"], bool(route) and courier_id != reporting_courier_id, [],
        )
    if reporting_courier_id is None and not any(actor.held < actor.capacity for actor in actors.values()) and (
        candidate is None or len(placed) >= MAX_QUEUED_ORDERS
    ):
        return candidate is None, [], {}, {}

    original_positions = {}
    for row in sorted(placed, key=lambda order: (order["queue_position"], order["order_id"])):
        courier_id = row["queue_courier_id"]
        order_id = row["order_id"]
        actors[courier_id].queue.append(order_map[order_id])
        original_positions[order_id] = courier_id, row["queue_position"]

    dispatches = []
    routes = {}

    reporter = actors.get(reporting_courier_id)
    if reporter is not None and reporter.held >= 2:
        improved = _improve_tail(at, reporter, order_map)
        if improved != reporter.route:
            reporter.route = improved
            routes[reporter.id] = improved

    def assign(actor, order, route):
        dispatches.append((actor.id, order.id))
        actor.held += 1
        actor.route = route
        routes[actor.id] = route

    if candidate is not None:
        order = _order(candidate)
        order_map[order.id] = order
        projections = {
            actor.id: _route_checkpoints(at, actor, order_map)
            for actor in actors.values()
        }
        nearby = sorted(
            (actor for actor in actors.values() if actor.route and actor.held < actor.capacity),
            key=lambda actor: (_finish(*projections[actor.id][int(actor.locked)][:2], order), actor.id),
        )
        selected = {actor.id for actor in nearby[:ROUTE_SEARCH_COURIERS]}
        queue_has_room = len(placed) < MAX_QUEUED_ORDERS
        vacancies = (_vacancy_candidates(actors.values(), projections, order)
                     if queue_has_room else {})
        best = None
        for actor in actors.values():
            checkpoints = projections[actor.id]
            start = checkpoints[-1][:2]
            if actor.held < actor.capacity:
                option = _best_route(at, actor, order_map, order, checkpoints, actor.id in selected)
                if option is not None:
                    (gain, arrival, end), route = option
                    rank = gain, arrival, 1, end, 0, -len(actor.queue)
                    if 4 * gain >= 3 * order.price and (best is None or rank > best[0]):
                        best = rank, actor, route, None
            if actor.id in vacancies:
                option = _best_route(at, actor, order_map, order, checkpoints, True,
                                     pickup_after=vacancies[actor.id])
                if option is not None:
                    (gain, arrival, end), _ = option
                    rank = gain, arrival, 0, end + start[0], 0, 0
                    if 4 * gain >= 3 * order.price and (best is None or rank > best[0]):
                        # Only reserve the order. The slot and route change take
                        # effect after the dropoff report frees capacity.
                        best = rank, actor, None, 0
            if queue_has_room and len(actor.queue) < MAX_QUEUED_PER_COURIER:
                option = _insert(start, actor.queue, order)
                if option is not None:
                    (gain, arrival, occupation, displacement), position = option
                    rank = gain, arrival, 0, occupation, displacement, -len(actor.queue)
                    if best is None or rank > best[0]:
                        best = rank, actor, None, position
        if best is None:
            return False, [], {}, {}
        _, actor, route, position = best
        if route is None:
            actor.queue.insert(position, order)
        else:
            assign(actor, order, route)

    idle = {actor.id: actor for actor in actors.values() if not actor.held}
    if idle and placed:
        overdue = sorted((order.promise, order.id, actor.id, order)
                         for actor in actors.values() for order in actor.queue if order.promise < at)
        for _, _, owner_id, order in overdue:
            if not idle:
                break
            actor = min(idle.values(), key=lambda rider: (_finish(at, rider.location, order), rider.id))
            del idle[actor.id]
            actors[owner_id].queue.remove(order)
            assign(actor, order, [(order.id, "pickup"), (order.id, "dropoff")])

    for actor in actors.values():
        while actor.queue and actor.held < actor.capacity:
            order = actor.queue.pop(0)
            checkpoints = _route_checkpoints(at, actor, order_map)
            _, route = _best_route(at, actor, order_map, order, checkpoints, True, required=True)
            assign(actor, order, route)

    positions = {}
    for actor in actors.values():
        for index, order in enumerate(actor.queue):
            assignment = actor.id, index
            if original_positions.get(order.id) != assignment:
                positions[order.id] = assignment
    return True, dispatches, positions, routes
