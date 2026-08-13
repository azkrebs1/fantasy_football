"""Historical data, for turning guessed constants into measured ones.

Three sources, joined on ESPN's player id:

* **ESPN league history** -- this league's actual drafts for prior seasons.
  ~190 real picks a year by the same twelve managers. This is the ground truth
  for how the people in *this* league draft, which is not the same as generic
  ADP.
* **nflverse** -- free historical player stats. We score these ourselves under
  the league's real rules rather than trusting anyone's fantasy point totals.
* **nflverse players.csv** -- carries `espn_id`, so the join is exact rather
  than fuzzy name matching.

A note on what is *not* available: ESPN does not retain preseason projections
for past seasons, and its historical stat endpoints are locked behind the
current-season league. So we can't grade ESPN's old projections directly.
Instead we use the draft itself as the market's revealed preseason expectation
-- where a player actually went is what the league believed he was worth -- and
grade that against what he actually scored.
"""

from .store import HistoryStore  # noqa: F401

__all__ = ["HistoryStore"]
