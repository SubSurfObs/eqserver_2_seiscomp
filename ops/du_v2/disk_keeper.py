#!/usr/bin/env python3
"""VM disk keeper for the VW/VX re-sweep. Runs on the VM, every 5 minutes:
every file list of a station-year that is DONE or FAILED in any vwvx queue,
and not open by a running process, is gzipped to the share, verified by
sha256, and removed locally. The controls restore a list from the share when
a later year needs it, so nothing is lost. Logs free space each pass and
writes ALARM lines when free space is under the build threshold."""
import gzip
import re
import zlib
import hashlib
import json
import os
import shutil
import subprocess
import time
from glob import glob

SEL = os.path.expanduser("~/v3_prod/selections_vwvx_v3_1")
ARCH = "/mnt/seiscomp_staging/eqserver_v3_selections/vwvx_v3_1"
LOG = os.path.expanduser("~/v3_prod/disk_keeper.log")
THRESH_GB = 45


def log(msg):
    with open(LOG, "a") as f:
        f.write(time.strftime("%Y-%m-%dT%H:%M:%SZ ", time.gmtime()) + msg + "\n")


# (list dir, archive dir, queues whose DONE records count) — 2026-12-02: v3.2
# reconversion lists count as finished only when DONE in the v3.2 queues.
PAIRS = [(SEL, ARCH, "/mnt/seiscomp_staging/eqserver_sweep_vwvx_v3_r*"),
         (os.path.expanduser("~/v3_prod/selections_vwvx_v3_2"),
          "/mnt/seiscomp_staging/eqserver_v3_selections/vwvx_v3_2",
          "/mnt/seiscomp_staging/eqserver_sweep_vwvx_v3_r2[0-9]")]


def finished_units(qglob="/mnt/seiscomp_staging/eqserver_sweep_vwvx_v3_r*"):
    out = set()
    for q in glob(qglob):
        # DONE only: a failed unit may be rerun, and its fresh list must not be
        # archived between build and conversion (2026-11-30, LOYU 2016).
        for name in ("convert_done.jsonl",):
            try:
                for line in open(os.path.join(q, name)):
                    r = json.loads(line)
                    out.add((r["sta"], int(r["year"])))
            except FileNotFoundError:
                pass
    return out


def sha(path, opener=open):
    h = hashlib.sha256()
    with opener(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def one_pass():
    open_now = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True).stdout
    freed = n = 0
    for f, ARCH, done in ((f, a, d) for sel, a, qg in PAIRS for d in [finished_units(qg)]
                          for f in sorted(glob(sel + "/*.selection.sqlite"))):
        b = os.path.basename(f)
        net, sta, y = b.split(".")[:3]
        if (sta, int(y)) not in done or b in open_now:
            continue
        # 2026-12-01: a running conversion of ANY year of this station may read
        # this list as its previous-year context (STBK 2022 lost its 2021 list)
        if re.search(rf"--sta(tions)? {re.escape(sta)}( |$)", open_now, re.M) or f"{net}.{sta}." in open_now:
            continue
        g = f"{ARCH}/{net}.{sta}/{b}.gz"
        try:
            os.makedirs(os.path.dirname(g), exist_ok=True)
            if os.path.exists(g):
                try:
                    sha(g, gzip.open)
                except (EOFError, OSError, zlib.error):
                    log(f"corrupt archive {b}.gz rewritten")
                    os.remove(g)
            if not os.path.exists(g):
                with open(f, "rb") as i, gzip.open(g + ".partial", "wb") as o:
                    shutil.copyfileobj(i, o)
                os.replace(g + ".partial", g)
            if sha(f) == sha(g, gzip.open):
                size = os.path.getsize(f)
                os.remove(f)
                for x in glob(f + ".*.json"):
                    os.remove(x)
                freed += size
                n += 1
            else:
                log(f"MISMATCH {b} (kept locally)")
        except OSError as e:
            log(f"share error on {b}: {e} (kept locally, retry next pass)")
    st = os.statvfs("/")
    free_gb = st.f_bavail * st.f_frsize / 1e9
    log(f"free {free_gb:.0f} GB; archived {n} lists ({freed / 1e9:.1f} GB)")
    if free_gb < THRESH_GB:
        log(f"ALARM free {free_gb:.0f} GB < {THRESH_GB} GB")


if __name__ == "__main__":
    while True:
        try:
            one_pass()
        except Exception as e:  # never die silently
            log(f"keeper error: {type(e).__name__}: {e}")
        time.sleep(300)
