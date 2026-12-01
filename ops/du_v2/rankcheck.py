#!/usr/bin/env python3
"""rankcheck — which VW/VX station-years does the claim-first ranking fix
change? Computed from each station-year's OWN selection, without rebuilding.

Why this is exact: choose_day ranks the populations carrying an orientation
by key (reach, disk, size) before the fix and (claim, reach, disk, size)
after it; every priority is a function of that rank order alone (winner =
rank 0, gap fill = 2 + rank - 1, truncated = below all ranks, short fill
depends only on the winner). The new order is therefore the old order
stably re-sorted by claimed minutes — computable from the stored decisions
(population per file, its old priority, its nominal start minute). A
station-year is unchanged iff, for every day and orientation, the old order
is already sorted by claim.

Cross-check: the result must agree with seldiff_receipt.py (full rebuild)
on every station-year the rebuild has finished.

Output: one JSON line per station-year with changed day-orientations.
"""
import collections
import json
import os
import re
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import seldiff_receipt as R  # noqa: E402

HOUR = re.compile(r"[ _](\d{2})hr[ _]", re.IGNORECASE)


def claim_minute(path, hhmm):
    m = HOUR.search(os.path.basename(path))
    if m:
        return int(m.group(1)) * 60
    if hhmm and len(hhmm) == 4 and hhmm.isdigit():
        return int(hhmm[:2]) * 60 + int(hhmm[2:])
    return None


def changed_day_orients(sel_path):
    c = sqlite3.connect(f"file:{sel_path}?mode=ro", uri=True)
    hh = {(d, p): h for d, p, h in c.execute("SELECT date, path, hhmm FROM selection")}
    pops = collections.defaultdict(lambda: collections.defaultdict(
        lambda: {"prio": None, "claims": set(), "kinds": set()}))
    q = """SELECT cd.decision_id, cd.orientation, cd.priority, cd.selection_reason,
                  sf.path, sf.population, sf.date
           FROM component_decision cd JOIN selected_file sf USING(file_id)"""
    for did, o, prio, reason, path, pop, date in c.execute(q):
        kind = reason.split(":")[0]
        if reason.endswith(":truncated"):
            continue                                  # below every rank, unaffected
        e = pops[(did, o)][pop]
        e["kinds"].add(kind)
        if kind in ("winner", "gap_fill"):
            e["prio"] = prio if e["prio"] is None else min(e["prio"], prio)
        m = claim_minute(path, hh.get((date, path)))
        if m is not None:
            e["claims"].add(m)
    c.close()
    changed, undetermined = [], []
    for (did, o), ps in pops.items():
        if any(e["prio"] is None for e in ps.values()):
            undetermined.append(f"{did} {o}")       # e.g. a population seen only as short fill
            continue
        old = sorted(ps, key=lambda p: ps[p]["prio"])
        new = sorted(old, key=lambda p: -len(ps[p]["claims"]))   # stable
        if new != old:
            changed.append(f"{did} {o}")
    return sorted(changed), sorted(undetermined)


def main():
    out_path = sys.argv[1]
    units = R.done_units()
    only = set(sys.argv[2].split(",")) if len(sys.argv) > 2 else None
    if only:
        units = {k: v for k, v in units.items() if f"{k[0]}.{k[1]}.{k[2]}" in only}
    tmpd = tempfile.mkdtemp(dir=os.path.dirname(os.path.abspath(out_path)))
    tally = collections.Counter()
    with open(out_path, "w") as f:
        for k in sorted(units):
            net, sta, year = k
            out = {"unit": f"{net}.{sta}.{year}", "unchanged": False}
            runs = units[k]
            if len(runs) != 1:
                out["error"] = f"{len(runs)} distinct done runs"
            else:
                run_id, (q, rec) = next(iter(runs.items()))
                out["run_id"] = run_id
                old = None
                try:
                    sel = json.load(open(rec["run_manifest_path"]))["selection"]
                    rel = os.path.basename(os.path.dirname(sel["path"])).replace("selections_", "")
                    g = f"{R.ARCH}/{rel}/{net}.{sta}/{os.path.basename(sel['path'])}.gz"
                    old = R.gunzip_tmp(g, tmpd)
                    if R.sha_file(old) != sel["sha256"]:
                        out["error"] = "archived selection does not match the run manifest sha"
                    else:
                        prob = R.meta_problem(old, net, sta, year)
                        if prob:
                            out["error"] = prob
                        else:
                            ch, und = changed_day_orients(old)
                            out.update(changed_day_orients=len(ch),
                                       changed_days=len({x.split(":")[0] for x in ch}),
                                       undetermined=len(und), sample=ch[:5] + und[:3],
                                       unchanged=not ch and not und)
                except Exception as e:
                    out["error"] = f"{type(e).__name__}: {e}"[:300]
                finally:
                    if old and os.path.exists(old):
                        os.unlink(old)
            tally["error" if "error" in out else ("unchanged" if out["unchanged"] else "changed")] += 1
            f.write(json.dumps(out) + "\n")
            f.flush()
    os.rmdir(tmpd)
    print(json.dumps({"units": len(units), **tally}))


if __name__ == "__main__":
    sys.exit(main())
