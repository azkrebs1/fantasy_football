"""Supplemental data sources beyond your ESPN league.

ESPN tells us projections, rosters and scoring. It's weak on *news* -- injury
detail, depth-chart movement, and what the wider market is doing. These modules
fill that gap with free, unauthenticated sources.
"""

from .sleeper import SleeperSource  # noqa: F401

__all__ = ["SleeperSource"]
