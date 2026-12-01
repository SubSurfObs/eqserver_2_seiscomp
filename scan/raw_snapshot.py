#!/usr/bin/env python3
"""raw_snapshot — a thin, self-describing sample of the raw EqServer archive
(Dan 2026-11-30), so original file headers (PC-SUDS headers, Gecko .ss
settings) survive the EqServer decommission.

Selection (from the Level-1 indexes; the EqServer tree is not re-walked):
  stations  every registry station with include: true, under its target network
  waveform  per station, day and recorder type: ONE file — a disk copy if the day
            has one, else telemetry; the one whose HHMM is nearest 12:00
            (ties broken by path). Years before 2012 are excluded (Dan's .wrno
            ruling; pre-2012 directories are bogus-date artefacts).
  metadata  every file the index classes as role='metadata' (Gecko .ss), plus
            ancillary files it leaves 'unknown': .ss.gz, .soh, .csv, .dat, .ka2

  --plan   writes the selection as TSV + a per-network summary; copies nothing.
  --copy   copies the planned files to OUT/<NET>/<STA>/<original archive
           relative path>, verifying each copy's sha256, and writes
           OUT/<NET>/MANIFEST.tsv (path, size, sha256, kind, reason).
Read-only on EqServer; writes only under OUT.
"""
import argparse
import csv
import hashlib
import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path

import yaml

ARCHIVE = "/mnt/eqserver_archive/shared/data/repository/archive/"
INDEX_DIRS = [
    os.path.expanduser("~/station_dbs"),
    "/mnt/seiscomp_staging/eqserver_station_dbs/vwvx_2026-11-19",
    "/mnt/seiscomp_staging/eqserver_station_dbs/du_final_2026-11-24",
]
WAVEFORM_SQL = """
SELECT path, file_year, file_month, file_day, recorder_type, source_type, hhmm, size_bytes FROM (
  SELECT path, file_year, file_month, file_day, recorder_type, source_type, hhmm, size_bytes,
         ROW_NUMBER() OVER (
           PARTITION BY file_year, file_month, file_day, recorder_type
           ORDER BY (source_type = 'disk') DESC,
                    ABS(COALESCE(CAST(hhmm AS INTEGER), 0) - 1200), path) AS rn
  FROM files
  WHERE role = 'waveform' AND station_mismatch = 0 AND file_year >= 2012
    AND (exclude_reason IS NULL OR exclude_reason IN ('single_channel', 'unparsed')))
WHERE rn = 1
"""
# metadata = what the index classes as metadata (Gecko .ss) PLUS ancillary files
# it leaves as role='unknown' (census 2026-12-02): gzipped settings snapshots
# (TPSOP *.ss.gz), recorder state-of-health (.soh: HMV1, HODL), and the few
# .csv / .dat / .ka2 logs. Not included: rsync temp files, garbled names,
# unparsed waveform (.msd, .zip), extensionless entries.
META_SQL = """SELECT path, size_bytes FROM files WHERE role = 'metadata'
   OR (role = 'unknown' AND (lower(path) LIKE '%.ss.gz' OR lower(path) LIKE '%.soh'
       OR lower(path) LIKE '%.csv' OR lower(path) LIKE '%.dat' OR lower(path) LIKE '%.ka2'))"""


def find_index(net, sta):
    for d in INDEX_DIRS:
        p = Path(d) / f"{net}.{sta}.db"
        if p.exists():
            return p
    return None


def plan(registry, out_tsv):
    reg = yaml.safe_load(open(registry))
    stations = sorted((v["target_network"], k) for k, v in reg.items()
                      if isinstance(v, dict) and v.get("include") is True and v.get("target_network"))
    summary, missing = {}, []
    with open(out_tsv, "w", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["net", "sta", "kind", "date", "recorder", "source", "path", "size_bytes"])
        for net, sta in stations:
            db = find_index(net, sta)
            if db is None:
                missing.append(f"{net}.{sta}")
                continue
            c = sqlite3.connect(f"file:{db}?mode=ro&immutable=1", uri=True)
            s = summary.setdefault(net, {"stations": 0, "waveform_files": 0, "waveform_bytes": 0,
                                         "metadata_files": 0, "metadata_bytes": 0})
            s["stations"] += 1
            for p, y, mo, d, rec, src, hhmm, size in c.execute(WAVEFORM_SQL):
                w.writerow([net, sta, "waveform", f"{y:04d}-{mo:02d}-{d:02d}", rec, src, p, size or 0])
                s["waveform_files"] += 1
                s["waveform_bytes"] += size or 0
            for p, size in c.execute(META_SQL):
                w.writerow([net, sta, "metadata", "", "", "", p, size or 0])
                s["metadata_files"] += 1
                s["metadata_bytes"] += size or 0
            c.close()
    tot = {k: sum(v[k] for v in summary.values()) for k in
           ("stations", "waveform_files", "waveform_bytes", "metadata_files", "metadata_bytes")}
    print(json.dumps({"per_network": summary, "total": tot,
                      "total_GB": round((tot["waveform_bytes"] + tot["metadata_bytes"]) / 1e9, 2),
                      "stations_without_index": missing}, indent=1))


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def copy(plan_tsv, out):
    out = Path(out)
    manifests = {}
    n = 0
    for row in csv.DictReader(open(plan_tsv), delimiter="\t"):
        src = Path(row["path"])
        rel = src.relative_to(ARCHIVE)                  # <STA>/continuous/<Y>/<M>/<D>/<file>
        dst = out / row["net"] / rel
        if dst.exists() and dst.stat().st_size == int(row["size_bytes"] or -1):
            h = sha(dst)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_name(dst.name + ".partial")
            shutil.copyfile(src, tmp)
            h = sha(tmp)
            if h != sha(src):
                tmp.unlink()
                print(f"COPY MISMATCH {src}", flush=True)
                continue
            os.replace(tmp, dst)
        if row["net"] not in manifests:
            mf = open(out / row["net"] / "MANIFEST.tsv", "w", newline="")
            mw = csv.writer(mf, delimiter="\t")
            mw.writerow(["archive_path", "snapshot_path", "size_bytes", "sha256", "kind", "date",
                         "recorder", "source"])
            manifests[row["net"]] = (mf, mw)
        manifests[row["net"]][1].writerow([str(src), str(rel), dst.stat().st_size, h, row["kind"],
                                           row["date"], row["recorder"], row["source"]])
        n += 1
        if n % 5000 == 0:
            print(f"{n} files copied", flush=True)
    for mf, _ in manifests.values():
        mf.close()
    print(f"done: {n} files", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--registry", required=True)
    ap.add_argument("--plan-tsv", required=True)
    ap.add_argument("--copy-to", default=None, help="with this: copy the planned files")
    a = ap.parse_args()
    if a.copy_to:
        copy(a.plan_tsv, a.copy_to)
    else:
        plan(a.registry, a.plan_tsv)


if __name__ == "__main__":
    sys.exit(main())
