"""Value-aware admission and routing for couriers with several held orders."""

from dataclasses import dataclass
from typing import NamedTuple


# Bound the work spent projecting downstream orders while couriers are occupied.
MAX_QUEUED_PER_COURIER = 8
MAX_QUEUED_ORDERS = 400
ROUTE_SEARCH_COURIERS = 10
TWO_PICKUP_SEARCH_COURIERS = 3
EARLY_DISPATCH_SECONDS = 900
MAX_EARLY_DISPATCH_SECONDS = 1800


class Order(NamedTuple):
    id: str
    restaurant: tuple[int, int]
    dropoff: tuple[int, int]
    price: int
    ready: int
    promise: int
    second: tuple[int, int] | None
    second_ready: int | None
    ready_for_dispatch: int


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
    shift_start: int
    shift_end: int | None
    offline: bool

    def on_shift(self, time):
        return self.shift_start <= time and (self.shift_end is None or time < self.shift_end)


def _default_travel(origin, destination, departure):
    return 20 * (abs(origin[0] - destination[0]) + abs(origin[1] - destination[1]))


def _order(row):
    restaurant = (row["restaurant_x"], row["restaurant_y"])
    dropoff = (row["dropoff_x"], row["dropoff_y"])
    second_ready = row.get("second_ready_at")
    second = None if second_ready is None else (row["second_restaurant_x"], row["second_restaurant_y"])
    ready = row["ready_at"]
    return Order(row["order_id"], restaurant, dropoff, row["price"], ready,
                 row["promised_by"], second, second_ready,
                 ready if second_ready is None else max(ready, second_ready))


def _finish(at, location, order, travel):
    pickup = max(order.ready, at + travel(location, order.restaurant, at))
    if order.second is None:
        return pickup + travel(order.restaurant, order.dropoff, pickup)
    if order.second == order.restaurant:
        pickup = max(pickup, order.second_ready)
        return pickup + travel(order.restaurant, order.dropoff, pickup)
    forward, reverse = _two_pickup_arrivals(at, location, order, travel, pickup)
    return min(forward, reverse)


def _two_pickup_arrivals(at, location, order, travel, pickup):
    second = max(order.second_ready, pickup + travel(order.restaurant, order.second, pickup))
    first_second = max(order.second_ready, at + travel(location, order.second, at))
    first = max(order.ready, first_second + travel(order.second, order.restaurant, first_second))
    return (second + travel(order.second, order.dropoff, second),
            first + travel(order.restaurant, order.dropoff, first))


def _idle_route(at, location, order, travel):
    primary = (order.id, "pickup")
    last = (order.id, "dropoff")
    if order.second is None:
        return [primary, last]
    pickup = max(order.ready, at + travel(location, order.restaurant, at))
    forward, reverse = _two_pickup_arrivals(at, location, order, travel, pickup)
    second = (order.id, "second_pickup")
    return [primary, second, last] if forward <= reverse else [second, primary, last]


def _value(order, finish):
    late = finish - order.promise
    if late > 1800:
        return -(order.price // 2)
    return order.price * (1800 - max(0, late)) // 1800


def _route_projection(at, actor, stops, orders, travel, target=None, prefix=None, checkpoints=None):
    if prefix is None:
        time, location, score = at, actor.location, 0
    else:
        time, location, score = prefix
    locked = prefix is None and actor.locked
    arrival = at
    for index, (order_id, action) in enumerate(stops):
        order = orders[order_id]
        if action == "dropoff":
            destination = order.dropoff
        elif action == "pickup":
            destination = order.restaurant
        else:
            destination = order.second
        if index == 0 and locked:
            left = actor.departed_at
            duration = 0 if location == destination else travel(location, destination, left)
            time = max(at, left + duration)
        elif location != destination:
            time += travel(location, destination, time)
        if action == "dropoff":
            score += _value(order, time)
            if order_id == target:
                arrival = time
        else:
            time = max(time, order.ready if action == "pickup" else order.second_ready)
        location = destination
        if checkpoints is not None:
            checkpoints.append((time, location, score))
    return (time, location), score, arrival


def _dispatch_time(time, actor, order):
    ready = order.ready_for_dispatch
    earliest = ready - EARLY_DISPATCH_SECONDS
    if actor.shift_end is not None and earliest >= actor.shift_end - 60:
        # Give a courier a tick before its shift closes when it could finish
        # the order on time by leaving earlier than the normal window.
        earliest = max(ready - MAX_EARLY_DISPATCH_SECONDS, actor.shift_end - 60)
    return max(time, actor.shift_start, earliest)


def _queue_value(start, actor, travel):
    time, location = start
    value = 0
    for order in actor.queue:
        time = _dispatch_time(time, actor, order)
        if time > order.promise or not actor.on_shift(time):
            return None
        time = _finish(time, location, order, travel)
        if time > order.promise + 1800:
            return None
        value += _value(order, time)
        location = order.dropoff
    return value


def _insertion_suffixes(route, order, first, thorough):
    pickup, dropoff = (order.id, "pickup"), (order.id, "dropoff")
    if order.second is not None:
        second = (order.id, "second_pickup")
        permutations = ((pickup, second), (second, pickup))
        if order.second == order.restaurant and order.second_ready == order.ready:
            # Identical stops have identical scores in either order; keep the
            # primary-first permutation that wins the existing tie break.
            permutations = permutations[:1]
        for picks in permutations:
            if not thorough:
                yield len(route), [*picks, dropoff]
                continue
            for index in range(first, len(route) + 1):
                for drop in range(index, len(route) + 1):
                    yield index, [*picks, *route[index:drop], dropoff, *route[drop:]]
                if index < len(route):
                    # With interleaved pickups, test dropping off immediately
                    # after the second pickup and after the existing tail.
                    tail = route[index + 1:]
                    interleaved = [picks[0], route[index], picks[1]]
                    yield index, interleaved + [dropoff] + tail
                    if tail:
                        yield index, interleaved + tail + [dropoff]
        return
    if not thorough:
        yield len(route), [pickup, dropoff]
        return
    for pickup_index in range(first, len(route) + 1):
        for dropoff_index in range(pickup_index, len(route) + 1):
            yield (pickup_index, [pickup] + route[pickup_index:dropoff_index]
                   + [dropoff] + route[dropoff_index:])


def _best_route(at, actor, orders, candidate, checkpoints, travel, thorough, required=False,
                pickup_after=None):
    time, location, current_value = checkpoints[-1]
    start = time, location
    queued_value = _queue_value(start, actor, travel)
    if queued_value is None and not required:
        return None
    best = None
    first = int(actor.locked) if pickup_after is None else pickup_after
    for index, suffix in _insertion_suffixes(actor.route, candidate, first, thorough):
        prefix = checkpoints[index] if index else None
        end, value, arrival = _route_projection(at, actor, suffix, orders, travel, candidate.id, prefix)
        if not required and arrival > candidate.promise + 1800:
            continue
        new_queued = _queue_value(end, actor, travel)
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


def _route_checkpoints(at, actor, orders, travel):
    # Insertion never changes the stops before its pickup. Keep their exact
    # elapsed time, location and delivered value for each possible prefix.
    checkpoints = [(at, actor.location, 0)]
    _route_projection(at, actor, actor.route, orders, travel, checkpoints=checkpoints)
    return checkpoints


def _vacancy_candidates(actors, projections, candidate, travel):
    """Shortlist full couriers that can start a waiting order after a dropoff."""
    vacancies = []
    for actor in actors:
        if actor.held != actor.capacity or actor.held < 2 or actor.queue:
            continue
        first_dropoff = next(index for index, stop in enumerate(actor.route) if stop[1] == "dropoff")
        pickup_after = first_dropoff + 1
        time, location, _ = projections[actor.id][pickup_after]
        if time <= candidate.promise and actor.on_shift(time) and _dispatch_time(time, actor, candidate) == time:
            vacancies.append((_finish(time, location, candidate, travel), actor.id, pickup_after))
    search_limit = ROUTE_SEARCH_COURIERS if candidate.second is None else TWO_PICKUP_SEARCH_COURIERS
    return {actor_id: pickup_after
            for _, actor_id, pickup_after in sorted(vacancies)[:search_limit]}


def _improve_tail(at, actor, orders, travel):
    """Try single-stop moves after a report, while the courier has yet to depart."""
    def rank(route):
        end, value, _ = _route_projection(at, actor, route, orders, travel)
        queued = _queue_value(end, actor, travel)
        return queued is not None, value + (queued or 0), -end[0]

    route = actor.route
    best, best_rank = route, rank(route)
    for index, stop in enumerate(route):
        remaining = route[:index] + route[index + 1:]
        first, last = 0, len(remaining)
        if stop[1] == "dropoff":
            first = max((i + 1 for i, pair in enumerate(remaining) if pair[0] == stop[0]), default=0)
        else:
            last = remaining.index((stop[0], "dropoff"))
        for position in range(first, last + 1):
            if position == index:
                continue
            option = remaining[:position] + [stop] + remaining[position:]
            score = rank(option)
            if score > best_rank:
                best, best_rank = option, score
    return best


def _insert(start, actor, candidate, travel):
    """Return the feasible insertion that preserves the most projected value."""
    at, location = start
    queue = actor.queue
    times = [at]
    values = [0]
    for order in queue:
        at = _dispatch_time(at, actor, order)
        if at > order.promise or not actor.on_shift(at):
            return None
        at = _finish(at, location, order, travel)
        if at > order.promise + 1800:
            return None
        times.append(at)
        values.append(values[-1] + _value(order, at))
        location = order.dropoff

    best = None
    for position in reversed(range(len(times))):
        dispatch_at = _dispatch_time(times[position], actor, candidate)
        if dispatch_at > candidate.promise or not actor.on_shift(dispatch_at):
            continue
        location = start[1] if position == 0 else queue[position - 1].dropoff
        finish = _finish(dispatch_at, location, candidate, travel)
        gain = _value(candidate, finish)
        if finish > candidate.promise + 1800:
            continue

        at, location = finish, candidate.dropoff
        feasible = True
        for index in range(position, len(queue)):
            order = queue[index]
            at = _dispatch_time(at, actor, order)
            if at > order.promise or not actor.on_shift(at):
                feasible = False
                break
            at = _finish(at, location, order, travel)
            if at > order.promise + 1800:
                feasible = False
                break
            if at == times[index + 1]:
                # The remaining orders leave at their original times and locations.
                break
            gain -= (values[index + 1] - values[index]) - _value(order, at)
            location = order.dropoff
        if not feasible or gain * 4 < candidate.price * 3:
            continue
        score = (gain, -finish, -(finish - dispatch_at), position - len(queue))
        if best is None or score > best[0]:
            best = score, position
    return best


def plan(at, couriers, orders, candidate=None, reporting_courier_id=None, *, traffic=None):
    """Return acceptance, dispatch pairs, queue position edits, and route replacements."""
    travel = traffic.travel if traffic is not None else _default_travel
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
            row.get("shift_start") or 0, row.get("shift_end"),
            bool(row.get("offline")),
        )
    on_shift = [actor for actor in actors.values() if not actor.offline and actor.on_shift(at)]
    if reporting_courier_id is None and not any(actor.held < actor.capacity for actor in on_shift) and (
        candidate is None or len(placed) >= MAX_QUEUED_ORDERS
    ):
        return candidate is None, [], {}, {}

    original_positions = {}
    unplanned = {}
    for row in sorted(placed, key=lambda order: (order["queue_position"] or 0, order["order_id"])):
        actor = actors.get(row["queue_courier_id"])
        order_id = row["order_id"]
        if actor is None:
            unplanned[order_id] = order_map[order_id]
        else:
            actor.queue.append(order_map[order_id])
            original_positions[order_id] = actor.id, row["queue_position"]

    dispatches = []
    routes = {}

    reporter = actors.get(reporting_courier_id)
    if reporter is not None and reporter.held >= 2:
        improved = _improve_tail(at, reporter, order_map, travel)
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
        eligible = [actor for actor in actors.values()
                    if not actor.offline and (actor.shift_end is None or at < actor.shift_end)]
        projections = {
            actor.id: _route_checkpoints(at, actor, order_map, travel)
            for actor in eligible
        }
        can_dispatch = order.ready_for_dispatch - MAX_EARLY_DISPATCH_SECONDS <= at
        nearby = sorted(
            (actor for actor in on_shift if actor.route and actor.held < actor.capacity),
            key=lambda actor: (_finish(*projections[actor.id][int(actor.locked)][:2], order, travel), actor.id),
        ) if can_dispatch else []
        search_limit = ROUTE_SEARCH_COURIERS if order.second is None else TWO_PICKUP_SEARCH_COURIERS
        selected = {actor.id for actor in nearby[:search_limit]}
        queue_has_room = len(placed) < MAX_QUEUED_ORDERS
        vacancies = (_vacancy_candidates(eligible, projections, order, travel)
                     if queue_has_room else {})
        best = None
        for actor in eligible:
            checkpoints = projections[actor.id]
            start = checkpoints[-1][:2]
            if (can_dispatch and actor.held < actor.capacity and actor.on_shift(at)
                    and _dispatch_time(at, actor, order) == at):
                option = _best_route(at, actor, order_map, order, checkpoints, travel, actor.id in selected)
                if option is not None:
                    (gain, arrival, end), route = option
                    rank = gain, arrival, 1, end, 0, -len(actor.queue)
                    if 4 * gain >= 3 * order.price and (best is None or rank > best[0]):
                        best = rank, actor, route, None
            if actor.id in vacancies:
                option = _best_route(at, actor, order_map, order, checkpoints, travel, True,
                                     pickup_after=vacancies[actor.id])
                if option is not None:
                    (gain, arrival, end), _ = option
                    rank = gain, arrival, 0, end + start[0], 0, 0
                    if 4 * gain >= 3 * order.price and (best is None or rank > best[0]):
                        # Only reserve the order. The slot and route change take
                        # effect after the dropoff report frees capacity.
                        best = rank, actor, None, 0
            if queue_has_room and len(actor.queue) < MAX_QUEUED_PER_COURIER:
                option = _insert(start, actor, order, travel)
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

    def remove_waiting(owner_id, order):
        if owner_id is None:
            del unplanned[order.id]
        else:
            actors[owner_id].queue.remove(order)

    idle = {actor.id: actor for actor in on_shift if not actor.held}
    if idle and placed:
        overdue = [(order.promise, order.id, actor.id, order)
                   for actor in actors.values() for order in actor.queue if order.promise < at]
        overdue.extend((order.promise, order.id, None, order)
                       for order in unplanned.values() if order.promise < at)
        overdue.sort()
        for _, _, owner_id, order in overdue:
            if not idle:
                break
            actor = min(idle.values(), key=lambda rider: (_finish(at, rider.location, order, travel), rider.id))
            del idle[actor.id]
            remove_waiting(owner_id, order)
            assign(actor, order, _idle_route(at, actor.location, order, travel))

    for actor in on_shift:
        ready = [order for order in actor.queue if _dispatch_time(at, actor, order) == at]
        for order in ready[:actor.capacity - actor.held]:
            actor.queue.remove(order)
            checkpoints = _route_checkpoints(at, actor, order_map, travel)
            _, route = _best_route(at, actor, order_map, order, checkpoints, travel, True, required=True)
            assign(actor, order, route)

    available = [actor for actor in on_shift if actor.held < actor.capacity]
    if available:
        stranded = [(order.promise, order.id, owner.id, order) for owner in actors.values()
                    if owner.offline or (owner.shift_end is not None and owner.shift_end <= at)
                    for order in owner.queue if order.ready_for_dispatch - MAX_EARLY_DISPATCH_SECONDS <= at]
        stranded.extend((order.promise, order.id, None, order) for order in unplanned.values()
                        if order.ready_for_dispatch - MAX_EARLY_DISPATCH_SECONDS <= at)
        stranded.sort()
        for _, _, owner_id, order in stranded[:ROUTE_SEARCH_COURIERS]:
            if not available:
                break
            options = []
            for actor in available:
                if _dispatch_time(at, actor, order) != at:
                    continue
                checkpoints = _route_checkpoints(at, actor, order_map, travel)
                option = _best_route(at, actor, order_map, order, checkpoints, travel, False)
                if option is not None and option[0][0] > 0:
                    options.append((option[0], actor, option[1]))
            if options:
                _, actor, route = max(options, key=lambda option: option[0])
                remove_waiting(owner_id, order)
                assign(actor, order, route)
                if actor.held == actor.capacity:
                    available.remove(actor)

    positions = {}
    for actor in actors.values():
        for index, order in enumerate(actor.queue):
            assignment = actor.id, index
            if original_positions.get(order.id) != assignment:
                positions[order.id] = assignment
    return True, dispatches, positions, routes
