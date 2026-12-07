#!/usr/bin/env python3
"""Codex 2026-12-07 F4: cleanup must not consume a promoted_with_holds run;
once a later full 'promoted' event exists, cleanup takes it up (here: invokes
the cleanup command once, stubbed to record its argv)."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FAIL = []


def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'}  {name}")
    if not cond:
        FAIL.append(name)
        if detail:
            print("      " + str(detail)[:600])


def run(td, q):
    stub = td / "stub_cleanup.py"
    stub.write_text("import sys,json\nopen(%r,'a').write(json.dumps(sys.argv)+'\\n')\nprint('stub ok')\n"
                    % str(td / "calls.jsonl"))
    return subprocess.run([sys.executable, str(HERE / "run_production_cleanup.py"), "--staging-root", str(td / "st"),
                           "--lt-root", str(td / "lt"), "--ledger-root", str(td / "led"), "--queue-dir", str(q),
                           "--cleanup", str(stub), "--python", sys.executable, "--log-dir", str(td / "logs"),
                           "--once", "--no-autocommit"], capture_output=True, text=True)


def main():
    with tempfile.TemporaryDirectory() as td:
        td = Path(td); q = td / "q"; q.mkdir()
        for d in ("st", "lt", "led"):
            (td / d).mkdir()
        ev = {"run_id": "eqserver_VW_X_2019_T", "net": "VW", "sta": "X", "year": 2019}
        (q / "promote_done.jsonl").write_text(json.dumps(dict(ev, action="promoted_with_holds")) + "\n")
        p = run(td, q)
        cd = q / "cleanup_done.jsonl"
        check("promoted_with_holds: no cleanup disposition recorded",
              not cd.exists() or "eqserver_VW_X_2019_T" not in cd.read_text(), p.stdout[-400:] + p.stderr[-400:])
        with open(q / "promote_done.jsonl", "a") as f:
            f.write(json.dumps(dict(ev, action="promoted")) + "\n")
        p = run(td, q)
        calls = (td / "calls.jsonl").read_text().splitlines() if (td / "calls.jsonl").exists() else []
        check("after a full 'promoted' event cleanup takes the run up once", len(calls) == 1,
              p.stdout[-600:] + p.stderr[-400:])
    print("all cleanup-partial tests passed" if not FAIL else f"{len(FAIL)} FAILED")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
