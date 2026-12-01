#!/usr/bin/env python3
"""seldiff_receipt — fail-closed promotion receipts for the claim-first
ranking fix (Codex 2026-12-02 rereview F2).

For every pre-2025 VW/VX station-year DONE in the vwvx queues, compare the
selection its promoted run actually used against the selection rebuilt by
release vwvx_v3_2 (claim-first ranking). One JSON line per station-year:

  eligible_zero_change: true  ONLY when all of these hold:
    - the unit has exactly one distinct done run_id (exact repeats collapse);
    - that run's manifest names a selection whose archived copy hashes to the
      manifest's sha256;
    - both selections are complete (complete_marker=1, schema selection-v0.4,
      net/sta/year match); the rebuilt one was generated at --generator-sha,
      clean;
    - the converter-facing decision rows are identical:
      (path, population, source_format, orientation, window_start_ns,
       window_end_ns, priority).
  Anything else: eligible_zero_change false, with the reason. Units changed by
  the fix are listed with their changed day-orientations (reconvert these).

The summary (stderr, and --summary) states expected vs receipted units; the
promoter must refuse unless every expected unit has exactly one receipt and
no error rows.

Usage: seldiff_receipt.py --new-dir ~/v3_prod/seldiff/sel --generator-sha <sha>
           --out receipts.jsonl --summary summary.json
"""
import argparse
import collections
import glob
import gzip
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile

QUEUES = "/mnt/seiscomp_staging/eqserver_sweep_vwvx_v3_r*"
ARCH = "/mnt/seiscomp_staging/eqserver_v3_selections"
ROWS = """SELECT sf.path, sf.population, sf.source_format, cd.orientation,
                 cd.window_start_ns, cd.window_end_ns, cd.priority, sf.date
          FROM component_decision cd JOIN selected_file sf USING(file_id)"""


def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def gunzip_tmp(g, d):
    t = tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False, dir=d)
    with gzip.open(g) as i:
        shutil.copyfileobj(i, t)
    t.close()
    return t.name


def meta_problem(path, net, sta, year, gen_sha=None):
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    m = dict(c.execute("SELECT key, value FROM meta"))
    c.close()
    if m.get("complete_marker") != "1":
        return "selection not complete"
    if m.get("schema_version") != "selection-v0.4":
        return f"schema {m.get('schema_version')}"
    if (m.get("net"), m.get("sta"), m.get("year")) != (net, sta, str(year)):
        return f"identity {m.get('net')}.{m.get('sta')}.{m.get('year')}"
    if gen_sha and (m.get("generator_sha") != gen_sha or m.get("generator_dirty") != "False"):
        return f"generator {m.get('generator_sha')} dirty={m.get('generator_dirty')}"
    return None


def rows(path):
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    r = {t[:7]: t[7] for t in c.execute(ROWS)}
    c.close()
    return r


def done_units():
    runs = collections.defaultdict(dict)       # unit -> run_id -> (queue, record)
    for q in sorted(glob.glob(QUEUES)):
        try:
            for line in open(q + "/convert_done.jsonl"):
                r = json.loads(line)
                if int(r["year"]) >= 2025:
                    continue
                k = (r.get("net") or "VW", r["sta"], int(r["year"]))
                runs[k].setdefault(r.get("run_id"), (q, r))
        except FileNotFoundError:
            pass
    return runs


def receipt(k, runs, new_dir, gen_sha, tmpd):
    net, sta, year = k
    out = {"unit": f"{net}.{sta}.{year}", "eligible_zero_change": False}
    if len(runs) != 1:
        out["error"] = f"{len(runs)} distinct done runs: {sorted(map(str, runs))}"
        return out
    run_id, (q, rec) = next(iter(runs.items()))
    out.update(run_id=run_id, queue=os.path.basename(q))
    try:
        sel = json.load(open(rec["run_manifest_path"]))["selection"]
        sp, ssha = sel["path"], sel["sha256"]
    except Exception as e:
        out["error"] = f"run manifest has no selection: {e}"
        return out
    rel = os.path.basename(os.path.dirname(sp)).replace("selections_", "")
    g_old = f"{ARCH}/{rel}/{net}.{sta}/{os.path.basename(sp)}.gz"
    g_new = f"{new_dir}/{net}.{sta}.{year}.selection.sqlite.gz"
    if not os.path.exists(g_new):
        out["error"] = "no rebuilt selection"
        return out
    old = new = None
    try:
        old = gunzip_tmp(g_old, tmpd)
        out["old_selection_sha256"] = sha_file(old)
        if out["old_selection_sha256"] != ssha:
            out["error"] = f"archived old selection {g_old} does not match the run manifest sha"
            return out
        new = gunzip_tmp(g_new, tmpd)
        out["new_selection_sha256"] = sha_file(new)
        for side, p, gs in (("old", old, None), ("new", new, gen_sha)):
            prob = meta_problem(p, net, sta, year, gs)
            if prob:
                out["error"] = f"{side} selection: {prob}"
                return out
        ro, rn = rows(old), rows(new)
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"[:300]
        return out
    finally:
        for p in (old, new):
            if p and os.path.exists(p):
                os.unlink(p)
    changed = set(ro) ^ set(rn)
    out["decision_rows"] = len(ro)
    out["changed_rows"] = len(changed)
    if changed:
        do = collections.defaultdict(set)
        for t in changed:
            do[(ro.get(t) or rn.get(t), t[3])].add(t)
        out["changed_day_orients"] = sorted(f"{d} {o}" for d, o in do)
    else:
        out["eligible_zero_change"] = True
    out["generator_sha"] = gen_sha
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--new-dir", required=True)
    ap.add_argument("--generator-sha", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--summary", required=True)
    a = ap.parse_args()
    units = done_units()
    tmpd = tempfile.mkdtemp(dir=os.path.dirname(os.path.abspath(a.out)))
    tally = collections.Counter()
    with open(a.out + ".partial", "w") as f:
        for k in sorted(units):
            r = receipt(k, units[k], a.new_dir, a.generator_sha, tmpd)
            tally["eligible" if r["eligible_zero_change"] else ("error" if "error" in r else "changed")] += 1
            f.write(json.dumps(r) + "\n")
            f.flush()
    os.replace(a.out + ".partial", a.out)
    os.rmdir(tmpd)
    s = {"expected_units": len(units), "receipts": sum(tally.values()), **tally,
         "complete": tally["error"] == 0 and sum(tally.values()) == len(units)}
    json.dump(s, open(a.summary, "w"), indent=1)
    print(json.dumps(s), file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
