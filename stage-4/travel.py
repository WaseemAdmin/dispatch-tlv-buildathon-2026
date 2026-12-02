"""A trip uses the traffic rate at departure for its entire Manhattan distance."""

import json
from bisect import bisect_right
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True, slots=True)
class RateTable:
    starts: tuple
    rates: tuple

    def rate(self, at):
        if len(self.rates) == 1:
            return self.rates[0]
        return self.rates[bisect_right(self.starts, at) - 1]

    def travel(self, origin, destination, departure_at):
        blocks = abs(origin[0] - destination[0]) + abs(origin[1] - destination[1])
        return blocks * self.rate(departure_at)


@lru_cache(maxsize=8)
def from_json(raw):
    entries = json.loads(raw)
    return RateTable(tuple(entry["from"] for entry in entries),
                     tuple(entry["seconds_per_block"] for entry in entries))
