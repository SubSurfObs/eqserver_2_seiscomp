#!/usr/bin/env python3
"""Promoter gates for the VW/VX re-sweep (Codex 2026-11-26 F3-F5):
two-way inventory with sizes, and a comparison file that covers exactly the
manifest's files, once each, made by the pinned comparator."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_production_promote import inventory_problems, verdict_file_problems, partial_outcome, hold_lines  # noqa: E402

FAIL = []


def check(name, cond, detail=""):
    print(f"{'PASS' if cond else 'FAIL'}  {name}")
    if not cond:
        FAIL.append(name)
        if detail:
            print(f"      {detail}")


def main():
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        root = td / "st"
        d = root / "2019" / "VW" / "X" / "HHZ.D"
        d.mkdir(parents=True)
        files = []
        for doy in (160, 161):
            f = d / f"VW.X.00.HHZ.D.2019.{doy}"
            f.write_bytes(b"x" * (100 + doy))
            files.append(f)
        man = td / "m.json"

        def manifest(items):
            man.write_text(json.dumps({"eqserver": {"per_date_status": [{"sds_files_written": items}]}}))

        entry = {"run_manifest_path": str(man), "staging_root": str(root), "year": 2019, "net": "VW", "sta": "X"}
        manifest([[str(f), f.stat().st_size] for f in files])
        check("exact inventory", inventory_problems(entry) == [])
        extra = d / "VW.X.00.HHZ.D.2019.162"; extra.write_bytes(b"y")
        check("extra staged file", any("not named" in p for p in inventory_problems(entry)))
        extra.unlink()
        files[1].unlink()
        check("one named file missing", any("missing" in p for p in inventory_problems(entry)))
        files[1].write_bytes(b"x" * 5)
        check("size differs from the record", any("size" in p for p in inventory_problems(entry)))
        entry2 = dict(entry, sta="NOPE")
        manifest([[str(root / "2019/VW/NOPE/HHZ.D/VW.NOPE.00.HHZ.D.2019.160"), 10]])
        check("whole unit directory missing", any("missing" in p for p in inventory_problems(entry2)))
        manifest([])
        check("manifest names nothing", inventory_problems(entry) != [])
        # comparison-file coverage and comparator pin
        manifest([[str(f), 1] for f in files])
        vf = td / "v.jsonl"
        sha = "c" * 64
        vf.write_text("".join(json.dumps({"staged": str(f), "comparator_sha256": sha}) + "\n" for f in files))
        check("verdicts cover the manifest exactly", verdict_file_problems(vf, entry, sha) == [])
        vf.write_text(json.dumps({"staged": str(files[0]), "comparator_sha256": sha}) + "\n")
        check("a manifest file without a verdict", any("no verdict" in p for p in verdict_file_problems(vf, entry, sha)))
        vf.write_text("".join(json.dumps({"staged": str(f), "comparator_sha256": "d" * 64}) + "\n" for f in files))
        check("wrong comparator", any("comparator" in p for p in verdict_file_problems(vf, entry, sha)))
        r = json.dumps({"staged": str(files[0]), "comparator_sha256": sha})
        vf.write_text(r + "\n" + r + "\n" + json.dumps({"staged": str(files[1]), "comparator_sha256": sha}) + "\n")
        check("duplicate verdict path", any("duplicate" in p for p in verdict_file_problems(vf, entry, sha)))
    # --- 2026-12-07 partial commits: classification of what stayed held
    def out(lines, held, fail=0, rc=None, marker=True, marker_rc=None):
        rc = (1 if (held or fail) else 0) if rc is None else rc
        mk = ("\nAPPLY_COMPLETE rc=%d write=1 override=1 skip=0 held=%d fail=%d\n"
              % (rc if marker_rc is None else marker_rc, held, fail)) if marker else ""
        return partial_outcome(rc, {"write": 1, "override": 1, "skip": 0, "fail": fail, "held": held},
                               "\n".join(lines) + "\nwrite=1  override=1  skip=0  fail=%d\nheld=%d\n" % (fail, held) + mk)
    W = "VW.X.00.HHZ.2019.160                                    write     verdict write: LT absent"
    C = "VW.X.00.HHZ.2019.161                                    hold      verdict conflict: lt samples absent or different in staging"
    S = "VW.X.00.HHZ.2019.365                                    hold      spill neighbour 2020/VW/X/HHZ.D/VW.X.00.HHZ.D.2020.001 not in LT"
    U = "VW.X.00.HHZ.2019.162                                    hold      LT file changed since its verdict"
    o, i = out([W, C], 1)
    check("conflict-only holds: promoted_with_holds", o == "promoted_with_holds" and i["held_files"] == 1, (o, i))
    o, i = out([W, C, S], 2)
    check("conflict + spill-wait holds: promoted_with_holds", o == "promoted_with_holds"
          and i["holds_by_reason"] == {"verdict conflict": 1, "spill neighbour": 1}, (o, i))
    o, i = out([W, C, U], 2)
    check("an unexpected hold reason: whole unit held", o == "held" and "unexpected" in i["why"], (o, i))
    o, i = out([W, C], 1, fail=1)
    check("any failed file: whole unit held", o == "held", (o, i))
    o, i = out([W], 0)
    check("no holds, rc 0: promoted", o == "promoted", (o, i))
    o, i = out([W, C], 1, rc=2, marker=False)
    check("F2: rc 2 after a valid summary (no marker): held, never promoted", o == "held", (o, i))
    o, i = out([W, C], 1, rc=1, marker=False)
    check("F2: exception after the summary (rc 1, no marker): held", o == "held", (o, i))
    o, i = out([W, C], 1, rc=1, marker_rc=0)
    check("F2: marker rc disagrees with the exit code: held", o == "held", (o, i))
    o, i = out([W, C], 2)
    check("summary/line disagreement: held", o == "held", (o, i))
    S2 = "VW.X.00.HHZ.2019.364                                    override  verdict superset (+5 samples)"
    o, i = out(["VW.X.00.HHZ.2019.364                                    hold      spill neighbour 2019/VW/X/HHZ.D/VW.X.00.HHZ.D.2019.365 is not a version holding the spill", S2], 0)
    check("a spill file deferred then installed on a later pass is not a hold", o == "promoted", (o, i))
    R = "VW.X.00.HHZ.2019.170                                    restore   spill neighbour x changed; interrupted replace: old file put back"
    o, i = out([W, R], 1)
    check("an interrupted-install recovery: whole unit held for review", o == "held", (o, i))
    WOH = "VW.X.00.HHZ.2026.150                                    hold      write-only mode: superset verdict left untouched"
    o, i = out([W, WOH], 1)
    check("write-only holds are an expected class: promoted_with_holds", o == "promoted_with_holds"
          and i["holds_by_reason"] == {"write-only mode": 1}, (o, i))
    # write-only years: apply is called with --write-only only for those years
    import run_production_promote as rp, types, subprocess as sp
    seen = []
    real_run = rp.subprocess.run
    rp.subprocess.run = lambda cmd, **k: (seen.append(cmd), types.SimpleNamespace(returncode=0, stdout="", stderr=""))[1]
    try:
        a = types.SimpleNamespace(log_dir=str(Path(tempfile.mkdtemp())), python="py", apply="apply.py", lt_root="/lt",
                                  ledger_root="/led", comparator_sha="c" * 64, no_autocommit=True, write_only_years=[2026])
        base = {"run_id": "r", "staging_root": "/st", "net": "DU", "sta": "X", "run_manifest_path": "/m", "verdicts": "/v"}
        rp.invoke_apply(a, dict(base, year=2026), commit=True)
        rp.invoke_apply(a, dict(base, year=2024), commit=True)
    finally:
        rp.subprocess.run = real_run
    check("write-only year passes --write-only to apply", "--write-only" in seen[0])
    check("other years do not", "--write-only" not in seen[1])
    check("hold_lines parses keys", hold_lines(C + "\n" + W) == [("VW.X.00.HHZ.2019.161", "verdict conflict: lt samples absent or different in staging")])
    print("all promoter verdict-gate tests passed" if not FAIL else f"{len(FAIL)} FAILED")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
