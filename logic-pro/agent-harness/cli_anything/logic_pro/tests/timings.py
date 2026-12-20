"""Where a C6 run's time goes: sum the step seconds of every song build report.json.

conftest prints this at the end of any run that wrote reports (``-m c6``, ``-m c6_quick``), so the
slowest step is known before anyone tries to make a long run shorter.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

_LOAD = re.compile(r"^load .+ \((\w+)\)$")


def step_category(name: str) -> str:
    """Group per-song step names ("load Vintage Soul on track 1 (Bass)") across genres."""
    m = _LOAD.match(name)
    if m:
        return f"load sound ({m.group(1)})"
    if name.startswith("place loop"):
        return "place loop"
    if name.startswith("fader "):
        return "faders"
    return name


def summarize_song_reports(root: str | Path) -> str:
    """A table of step totals (largest first), per-genre totals and failed steps; "" if none."""
    reports = sorted(Path(root).rglob("report.json"))
    if not reports:
        return ""
    total: dict[str, float] = defaultdict(float)
    count: dict[str, int] = defaultdict(int)
    genres, fails = [], []
    for path in reports:
        data = json.loads(path.read_text())
        steps = data.get("steps", [])
        genre = path.parent.name
        genres.append(f"  {genre:<12}{sum(s['seconds'] for s in steps):>6.0f} s  ok={data.get('ok')}")
        for s in steps:
            cat = step_category(s["step"])
            total[cat] += s["seconds"]
            count[cat] += 1
            if not s["ok"]:
                fails.append(f"FAIL {genre} {s['step']}: {s.get('error', '').splitlines()[0][:160]}")
    grand = sum(total.values()) or 1.0
    lines = [f"{len(reports)} song reports, {grand / 60:.1f} min in steps",
             f"{'step':<28}{'total s':>8}{'share':>7}{'n':>4}{'mean s':>8}"]
    for cat in sorted(total, key=total.get, reverse=True):
        lines.append(f"{cat:<28}{total[cat]:>8.0f}{total[cat] / grand:>7.0%}{count[cat]:>4}"
                     f"{total[cat] / count[cat]:>8.1f}")
    return "\n".join(lines + ["per genre:"] + genres + fails)
