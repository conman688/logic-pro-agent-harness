"""Run a milestone test song (ROADMAP "Principles") from a plan of harness commands.

    python3 dev/milestone_song.py PLAN.json

PLAN.json: {"title", "milestone", "folder", "steps": [{"step", "command": [...], "features": [...],
"timeout": s}]}. Each command runs as `cli-anything-logic-pro --json ...`; its exit code, seconds
and JSON result are recorded. `{folder}` in an argument is replaced by the song folder. The run
stops at the first failing step. `report.json` in the folder gets the commands, the features
exercised and `bugs` (carried over from an earlier report.json, so fixes and reruns accumulate).
A `song build` step's own report.json is kept as `build-report.json`.
"""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path


def main(plan_path: str) -> int:
    plan = json.loads(Path(plan_path).read_text())
    folder = Path(os.path.expanduser(plan["folder"]))
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / "report.json"
    old = json.loads(out.read_text()) if out.exists() else {}
    report = {"title": plan["title"], "milestone": plan["milestone"],
              "started": time.strftime("%Y-%m-%d %H:%M:%S"), "commands": [], "features": [],
              "bugs": old.get("bugs", []) + plan.get("bugs", []),
              "earlier_runs": old.get("earlier_runs", []) + ([{k: old.get(k) for k in
                                                               ("started", "finished", "ok")}]
                                                             if old else [])}
    ok = True
    for s in plan["steps"]:
        cmd = ["cli-anything-logic-pro", "--json"] + [a.replace("{folder}", str(folder))
                                                      for a in s["command"]]
        t0 = time.monotonic()
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=s.get("timeout", 3600))
        try:
            result = json.loads(proc.stdout)
        except ValueError:
            result = {"stdout": proc.stdout[-2000:], "stderr": proc.stderr[-2000:]}
        entry = {"step": s["step"], "command": cmd, "exit": proc.returncode,
                 "seconds": round(time.monotonic() - t0, 1), "features": s.get("features", []),
                 "result": result}
        report["commands"].append(entry)
        report["features"] += [f for f in s.get("features", []) if f not in report["features"]]
        print(f"{s['step']}: exit {proc.returncode} in {entry['seconds']} s", flush=True)
        if s["command"][:2] == ["song", "build"] and (folder / "report.json").exists():
            shutil.move(str(folder / "report.json"), str(folder / "build-report.json"))
        if proc.returncode != 0 and not s.get("may_fail"):
            ok = False
            break
    report.update(ok=ok, finished=time.strftime("%Y-%m-%d %H:%M:%S"))
    out.write_text(json.dumps(report, indent=2, default=str))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
