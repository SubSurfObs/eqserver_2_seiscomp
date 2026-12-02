#!/usr/bin/env python3
"""Accept-by-ruling done records for the VW/VX re-sweep queues
(eqserver_sweep_vwvx_v3_r*). A station-year that is not DONE in any queue is
accepted ONLY when every non-ok day of its latest run is in a class Dan has
ruled on; anything else stays failed and is listed. Dry run unless --commit.

Ruled classes:
  damaged file          gzip/zip CRC, undecodable miniSEED records, bad zip
                        (Dan 2026-11-10: skip unreadable files)
  record-scan fallback  data converted by the single-file read
                        (Codex 182b49e/b370d14; DDSW 2021 Codex 2026-11-26)
  no own files          the day holds only the previous day's tail
  rate change in file   overlapping sample rates in one file (Dan >99% ruling)
  misfiled file         a file holding only another station's traces
"""
import collections
import datetime
import glob
import json
import os
import re
import sys

COMMIT = "--commit" in sys.argv
ts = datetime.datetime.utcnow().isoformat(timespec="seconds") + "Z"
CLASSES = [
    (("Error -3", "incorrect data check", "BadZipFile", "msr_unpack", "InternalMSEED"),
     "damaged file (Dan 2026-11-10: skip unreadable)", True),
    (("record-scan unparseable",), "record-scan fallback (data converted; Codex-accepted class)", True),
    (("zero output",), "no files of its own, only the previous day's tail", False),
    (("identity collision",), "sample-rate change inside one file (Dan >99% ruling)", True),
    (("every trace names another station",),
     "file holds only another station's data (misfiled; not this station's)", True),
]
QUEUES = sorted(glob.glob("/mnt/seiscomp_staging/eqserver_sweep_vwvx_v3_r*"))


def rows(q, name):
    try:
        return [json.loads(l) for l in open(os.path.join(q, name))]
    except FileNotFoundError:
        return []


def _held_rows(q):
    out = []
    try:
        for l in open(os.path.join(q, "held.jsonl")):
            try:
                out.append(json.loads(l))
            except ValueError:
                pass
    except FileNotFoundError:
        pass
    return out


# 2026-12-03: a done record whose run is held SUPERSEDED (v3.2 reconversion)
# no longer counts; the unit is judged by its new run.
superseded = {e.get("run_id") for q in QUEUES for e in _held_rows(q)
              if "SUPERSEDED" in (e.get("reason") or "")}
done = {(r["sta"], int(r["year"])) for q in QUEUES for r in rows(q, "convert_done.jsonl")
        if r.get("run_id") not in superseded}
sup_ts = {}
for q in QUEUES:
    for e in _held_rows(q):
        if "SUPERSEDED" in (e.get("reason") or ""):
            k = (e["sta"], int(e["year"]))
            sup_ts[k] = max(sup_ts.get(k, ""), e.get("ts", ""))
latest = {}
for q in QUEUES:
    for r in rows(q, "convert_failed.jsonl"):
        k = (r["sta"], int(r["year"]))
        if k in done:
            continue
        if k in sup_ts and r.get("ts", "") <= sup_ts[k]:
            continue        # a failure of the superseded generation
        if k not in latest or r.get("ts", "") > latest[k][1].get("ts", ""):
            latest[k] = (q, r)
accepted, left = [], []
for k, (q, r) in sorted(latest.items()):
    mp = os.path.join(q, "run_manifests", r["run_id"] + ".json")
    if not os.path.exists(mp):
        left.append((k, "no run manifest: " + str(r.get("reason"))[:80]))
        continue
    days = json.load(open(mp))["eqserver"]["per_date_status"]
    parts = collections.defaultdict(list)
    bad = None
    for x in days:
        if x["status"] in ("ok", "no_files"):
            continue
        e = str(x.get("error", ""))
        for keys, label, with_files in CLASSES:
            if any(s in e for s in keys):
                files = sorted({p.rsplit("/", 1)[-1] for p in re.findall(r"\('(/[^']+)'", e)})
                parts[label] += ([f"{x['date']} {f}" for f in files] or [x["date"]]) if with_files else [x["date"]]
                break
        else:
            bad = f"{x['date']} {x['status']}: {e[-90:]}"
            break
    if bad:
        left.append((k, bad))
        continue
    note = "accepted per Dan's rulings: " + "; ".join(f"{l}: {', '.join(v)}" for l, v in parts.items())
    accepted.append((q, {"action": "done", "net": r.get("net") or "VW", "sta": k[0], "year": k[1],
                         "run_id": r["run_id"], "run_manifest_path": mp,
                         "staging_root": "/mnt/seiscomp_staging/seiscomp_archive",
                         "note": note, "ts": ts}))
for q, rec in accepted:
    print(("ACCEPT " if COMMIT else "would accept ") + os.path.basename(q), rec["sta"], rec["year"],
          rec["note"][:140])
    if COMMIT:
        with open(os.path.join(q, "convert_done.jsonl"), "a") as f:
            f.write(json.dumps(rec) + "\n")
print(f"{len(accepted)} accepted; {len(left)} left failed:")
for k, why in left:
    print("   ", k, why)
