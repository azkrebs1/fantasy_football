"""ffh -- a fantasy football harness for ESPN leagues.

Layers, bottom to top:

    espn/          raw read-only API access + caching
    scoring.py     league scoring table, with your overrides (e.g. 0.2 PPR)
    valuation.py   projections -> blended points -> VORP -> tiers  (the Board)
    draft/         keeper math, VONA engine, live draft tracking
    weekly/        lineup optimizer, waivers, trades, weekly briefing
    api.py + web/  local UI
    cli.py         `ffh ...` commands, which the agents drive
"""

__version__ = "0.1.0"

from .config import load_config, reload_config  # noqa: F401

__all__ = ["load_config", "reload_config", "__version__"]
