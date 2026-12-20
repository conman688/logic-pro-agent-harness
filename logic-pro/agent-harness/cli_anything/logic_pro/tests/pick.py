"""Pick the real-Logic tests a change needs, from the files it touches.

    python3 -m cli_anything.logic_pro.tests.pick            # vs main, plus uncommitted edits
    python3 -m cli_anything.logic_pro.tests.pick --base HEAD~1

Prints the unit command (always) and the real-Logic command for the markers the changed files map
to. Code that every Logic test leans on (session, project, bridge, the CLI, audio) maps to the full
suite; a file the table does not know maps to the full suite too, so a new module is never missed.
"""

from __future__ import annotations

import argparse
import subprocess
from pathlib import PurePosixPath

UNIT = 'python3 -m pytest cli_anything/logic_pro/tests -m "not gui and not library"'
SUITE = "python3 -m pytest cli_anything/logic_pro/tests"

# file name (or genres/ folder) -> markers its real-Logic tests carry
MARKERS = {
    "mcu.py": "d0 mix sends fx",
    "coremidi.py": "d0 mix sends fx",
    "mix.py": "mix sends fx",
    "song.py": "c6_quick d18",
    "drummer.py": "d18 d3",
    "genres.py": "c5 c6_quick",
    "genres/": "c5 c6_quick",
    "patterns.py": "c4 d18",
    "stepseq.py": "c4",
    "loops.py": "c3 c6_quick",
    "catalog.py": "c1 c2",
    "library.py": "c2 c5 c6_quick",
    "tracks.py": "core d3 d18",
    "projectdata.py": "readback placement d4",
    "midi.py": "core placement c6_quick",
    "theory.py": "c6_quick",
}
# shared by most Logic tests: run the whole (3-genre) suite
FULL = {"session.py", "project.py", "transport.py", "macos_bridge.py", "logic_pro_cli.py",
        "audio.py", "analysis.py", "conftest.py", "test_full_e2e.py", "pytest.ini", "setup.py"}
# no real-Logic test exercises these
UNIT_ONLY_SUFFIXES = (".md", ".txt", ".json")


def _classify(path: str) -> tuple[str, str]:
    """('unit'|'full'|<markers>, reason) for one changed path."""
    p = PurePosixPath(path)
    name = p.name
    if name.endswith(UNIT_ONLY_SUFFIXES) or "LICENSES" in p.parts or "dev" in p.parts:
        return "unit", f"{path}: docs/dev, unit tests only"
    if name in FULL:
        return "full", f"{path}: shared by most Logic tests, full suite"
    if "genres" in p.parts and name.endswith(".yaml"):
        return MARKERS["genres/"], f"{path}: genre profile -> {MARKERS['genres/']}"
    if name in MARKERS:
        return MARKERS[name], f"{path} -> {MARKERS[name]}"
    if "tests" in p.parts and name.startswith("test_") or name in ("timings.py", "pick.py"):
        return "unit", f"{path}: unit test file, unit tests only"
    if name.endswith((".py", ".yaml", ".ini", ".toml", ".cfg")):
        return "full", f"{path}: not in the table, full suite"
    return "unit", f"{path}: not code, unit tests only"


def plan(paths: list[str]) -> dict:
    """{'logic': '-m' expression or None, 'full': bool, 'reasons': [...]} for the changed paths."""
    markers: list[str] = []
    full = False
    reasons = []
    for path in paths:
        kind, why = _classify(path)
        reasons.append(why)
        if kind == "full":
            full = True
        elif kind != "unit":
            markers += [m for m in kind.split() if m not in markers]
    if full or not markers:
        return {"logic": None, "full": full, "reasons": reasons}
    return {"logic": " or ".join(["smoke"] + markers), "full": False, "reasons": reasons}


def changed_files(base: str) -> list[str]:
    def git(*args):
        out = subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout
        return [line for line in out.splitlines() if line]
    return sorted(set(git("diff", "--name-only", f"{base}...HEAD") + git("diff", "--name-only", "HEAD")
                      + git("ls-files", "--others", "--exclude-standard", "--full-name")))


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base", default="main", help="compare against this ref (default main)")
    args = ap.parse_args(argv)
    p = plan(changed_files(args.base))
    for why in p["reasons"]:
        print("  " + why)
    print(UNIT)
    if p["full"]:
        print(SUITE + "        # full suite, 3 genres (~47 min)")
    elif p["logic"]:
        print(f'{SUITE} -m "{p["logic"]}"')
    else:
        print("# no real-Logic tests needed")


if __name__ == "__main__":
    main()
