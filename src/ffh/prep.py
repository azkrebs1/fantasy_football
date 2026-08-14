"""One-command pre-draft refresh, with a diff against the last run.

Running the same analysis every day produces a wall of numbers that all look
alike. What you actually want to know is *what moved*: who rose or fell, whose
injury status changed, which keepers got declared, and whether any of that
changes the plan.

So this snapshots the board each run and reports the delta. A quiet report is a
real result -- it means nothing changed and the plan still stands.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

from .config import PROJECT_ROOT, Config
from .valuation import Board

log = logging.getLogger(__name__)

SNAPSHOT_PATH = PROJECT_ROOT / "data" / "prep_snapshot.json"
# Below this, a rank change is noise from Monte Carlo and rounding.
RANK_MOVE_THRESHOLD = 6


@dataclass
class PrepDiff:
    first_run: bool = False
    risers: list[tuple[str, int, int]] = field(default_factory=list)
    fallers: list[tuple[str, int, int]] = field(default_factory=list)
    injury_changes: list[tuple[str, str, str]] = field(default_factory=list)
    new_keepers: list[str] = field(default_factory=list)
    entered_top: list[str] = field(default_factory=list)
    left_top: list[str] = field(default_factory=list)
    days_to_draft: int | None = None
    expiring_soon: list[str] = field(default_factory=list)

    @property
    def quiet(self) -> bool:
        return not any(
            [
                self.risers,
                self.fallers,
                self.injury_changes,
                self.new_keepers,
                self.entered_top,
                self.left_top,
            ]
        )


def _snapshot(board: Board, keepers: list[str], top: int = 120) -> dict:
    ranked = board.ranked(limit=top)
    return {
        "at": dt.datetime.now().isoformat(timespec="seconds"),
        "players": {
            p.name: {
                "rank": i + 1,
                "vorp": round(p.vorp, 1),
                "injury": p.injury_status,
                "tier": p.tier,
                "position": p.position,
            }
            for i, p in enumerate(ranked)
        },
        "keepers": sorted(keepers),
    }


def load_snapshot(path: Path | None = None) -> dict | None:
    p = path or SNAPSHOT_PATH
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def save_snapshot(snap: dict, path: Path | None = None) -> None:
    p = path or SNAPSHOT_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(snap, indent=2), encoding="utf-8")


def diff_against_last(
    board: Board, keepers: list[str], config: Config, path: Path | None = None
) -> PrepDiff:
    previous = load_snapshot(path)
    current = _snapshot(board, keepers)
    diff = PrepDiff(first_run=previous is None)

    # Days to the draft, so the report can escalate as it approaches.
    raw_date = config.get("draft.date")
    if raw_date:
        try:
            draft = dt.datetime.fromisoformat(str(raw_date))
            now = dt.datetime.now(draft.tzinfo)
            diff.days_to_draft = (draft - now).days
        except ValueError:
            pass

    # Research entries that expire before the draft are the ones most likely to
    # be stale on draft day.
    diff.expiring_soon = _expiring_before_draft(config)

    if previous is None:
        save_snapshot(current, path)
        return diff

    old = previous.get("players", {})
    new = current.get("players", {})

    for name, data in new.items():
        if name not in old:
            diff.entered_top.append(name)
            continue
        move = old[name]["rank"] - data["rank"]
        if move >= RANK_MOVE_THRESHOLD:
            diff.risers.append((name, old[name]["rank"], data["rank"]))
        elif move <= -RANK_MOVE_THRESHOLD:
            diff.fallers.append((name, old[name]["rank"], data["rank"]))
        if old[name].get("injury") != data.get("injury"):
            diff.injury_changes.append(
                (name, old[name].get("injury", "?"), data.get("injury", "?"))
            )

    diff.left_top = [n for n in old if n not in new]
    diff.new_keepers = [k for k in current["keepers"] if k not in previous.get("keepers", [])]

    diff.risers.sort(key=lambda x: x[1] - x[2], reverse=True)
    diff.fallers.sort(key=lambda x: x[2] - x[1], reverse=True)

    save_snapshot(current, path)
    return diff


# A camp report older than this is worth re-checking before you draft on it,
# even if its `expires` date is still in the future.
STALE_AFTER_DAYS = 10


def _expiring_before_draft(config: Config) -> list[str]:
    """Research that will be unreliable on draft day.

    Two separate problems. An entry can *expire* before the draft, in which
    case the engine drops it silently. Or it can still be active but old -- an
    injury note written two weeks before kickoff is not evidence about draft
    day. Both belong on the pre-draft checklist.
    """
    from .valuation import load_adjustments

    raw_date = config.get("draft.date")
    if not raw_date:
        return []
    try:
        draft = dt.datetime.fromisoformat(str(raw_date)).date()
    except ValueError:
        return []

    adjustments, _, _ = load_adjustments()
    out = []
    for adj in adjustments.values():
        if adj.expires and adj.expires <= draft:
            out.append(f"{adj.name} — expires {adj.expires}, before the draft")
        elif adj.written and (draft - adj.written).days >= STALE_AFTER_DAYS:
            age = (draft - adj.written).days
            out.append(f"{adj.name} — written {age} days before the draft")
    return sorted(out)


def render_diff(diff: PrepDiff) -> str:
    lines: list[str] = []
    if diff.days_to_draft is not None:
        urgency = (
            "FINAL CHECK" if diff.days_to_draft <= 1
            else "draft week" if diff.days_to_draft <= 7
            else ""
        )
        lines.append(
            f"{diff.days_to_draft} days to the draft"
            + (f"  [{urgency}]" if urgency else "")
        )
        lines.append("")

    if diff.first_run:
        lines.append("First run -- nothing to compare against yet. Baseline saved.")
        return "\n".join(lines)

    if diff.quiet:
        lines.append("Nothing moved since the last run. The plan still stands.")
    else:
        if diff.new_keepers:
            lines.append("KEEPERS DECLARED (this changes the board most):")
            lines.extend(f"   + {k}" for k in diff.new_keepers)
            lines.append("")
        if diff.injury_changes:
            lines.append("INJURY STATUS CHANGED:")
            lines.extend(f"   {n}: {a} -> {b}" for n, a, b in diff.injury_changes)
            lines.append("")
        if diff.risers:
            lines.append("RISERS:")
            lines.extend(f"   {n}  {a} -> {b}  (+{a - b})" for n, a, b in diff.risers[:10])
            lines.append("")
        if diff.fallers:
            lines.append("FALLERS:")
            lines.extend(f"   {n}  {a} -> {b}  (-{b - a})" for n, a, b in diff.fallers[:10])
            lines.append("")
        if diff.entered_top:
            lines.append("ENTERED THE TOP 120: " + ", ".join(diff.entered_top[:8]))
        if diff.left_top:
            lines.append("DROPPED OUT: " + ", ".join(diff.left_top[:8]))

    if diff.expiring_soon:
        lines.append("")
        lines.append(
            "Research expiring before draft day -- re-verify these in the final "
            "48 hours rather than trusting them stale:"
        )
        lines.extend(f"   {e}" for e in diff.expiring_soon)

    return "\n".join(lines)
