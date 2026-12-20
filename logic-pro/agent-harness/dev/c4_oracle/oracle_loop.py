"""Load factory patterns into the selected pattern region (Pattern Browser, AX only),
export all MIDI tracks, and diff each with render_pattern. Probe script (scratch)."""
import json
import os
import subprocess
import sys
import time

from cli_anything.logic_pro.utils import macos_bridge as b

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import diffpat  # noqa: E402

FIND = """set w to first window whose name ends with " - Tracks"
set ed to missing value
repeat with g in (groups of w)
  try
    if value of static text 1 of g is "Step Sequencer" then set ed to g
  end try
end repeat
if ed is missing value then error "Step Sequencer not shown"
"""
INSP = "group 1 of splitter group 1 of splitter group 1 of group 2 of ed"


def tell(body):
    return b.run_applescript(f'tell application "System Events" to tell process "Logic Pro"\n{FIND}{body}\nend tell')


def load(name):
    tell(f'''set insp to {INSP}
set f to first text field of insp
set value of f to {b.as_quote(name)}
perform action "AXConfirm" of f''')
    deadline = time.time() + 10
    while time.time() < deadline:
        out = tell(f'''set insp to {INSP}
set t to table 1 of scroll area 1 of group 1 of insp
set AppleScript's text item delimiters to linefeed
if (count rows of t) is 0 then return ""
return (value of text field 1 of every row of t) as text''')
        names = out.split("\n") if out else []
        if name in names:
            i = names.index(name) + 1
            tell(f'''set insp to {INSP}
set r to row {i} of table 1 of scroll area 1 of group 1 of insp
set selected of r to false
delay 0.3
set selected of r to true''')
            return
        time.sleep(0.5)
    raise RuntimeError(f"pattern {name!r} not found in Pattern Browser: {names}")


def crashes():
    return sum(1 for f in os.listdir(os.path.expanduser("~/Library/Logs/DiagnosticReports"))
               if f.startswith("Logic Pro"))


def main(names):
    base = crashes()
    for name in names:
        load(name)
        time.sleep(2.0)
        rows = tell('''set sa to scroll area 1 of splitter group 1 of splitter group 1 of group 2 of ed
set AppleScript's text item delimiters to "|"
return (description of (every button of sa whose description does not start with "Step ")) as text''')
        print("rows in Logic:", rows)
        regions = [r for lane in b.logic_regions() for r in lane["regions"] if r["kind"] == "pattern"]
        reg = regions[0]
        beats = 4 * (reg["end_bar"] - reg["start_bar"])
        safe = name.replace("/", "_").replace(" ", "_").replace("'", "")
        odir = os.environ.get("ORACLE_OUT", "exports"); out = os.path.join(HERE, odir, safe + ".mid")
        k = 2
        while os.path.exists(out):
            out = os.path.join(HERE, odir, f"{safe}__{k}.mid"); k += 1
        os.makedirs(os.path.dirname(out), exist_ok=True)
        r = subprocess.run(["cli-anything-logic-pro", "--json", "midi", "export", out, "--scope", "all"],
                           capture_output=True, text=True)
        if r.returncode:
            print("EXPORT FAILED", name, r.stdout[-500:], r.stderr[-500:])
            break
        print(f"=== {name} (region {reg['start']}..{reg['end']}, {beats} beats)")
        try:
            diffpat.main(out, name, beats, None)
        except Exception as e:
            print("diff error", e)
        json.dump({"beats": beats}, open(out + ".json", "w"))
        if crashes() != base:
            print("NEW CRASH REPORT; stopping")
            break
        sys.stdout.flush()


if __name__ == "__main__":
    main(sys.argv[1:])
