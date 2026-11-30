#!/bin/bash
# Comparison batch for VW/VX promotion (Codex 2026-11-30 PROCEED, pre-2025).
# For every station-year DONE in any vwvx queue with year < 2025, run the
# pinned compare_lt.py (release vwvx_v3_1; sha checked) and write
# $OUT/<NET>.<STA>.<YEAR>.jsonl. Skips existing results. Repeats until no
# conversion runner is left and every done unit has a result.
set -u
REL=$HOME/projects/SubSurfObs_releases/vwvx_v3_1/eqserver_2_seiscomp
PY=/home/unimelb.edu.au/dsand/projects/SubSurfObs/disk_to_sds/.venv/bin/python3
PIN=c18f0a3bbc5b3f9daa2e4db811f146a7059ce911f40b6db20004848a1b483ddf
OUT=/mnt/seiscomp_staging/eqserver_vwvx_compare
STATUS=$HOME/v3_prod/compare_vwvx.status
mkdir -p "$OUT"
say() { echo "$(date -u +%FT%TZ) $*" >> "$STATUS"; }
[ "$(sha256sum "$REL/scan/compare_lt.py" | cut -c1-64)" = "$PIN" ] || { say "ABORT comparator sha mismatch"; exit 1; }
while true; do
  todo=$(python3 - "$OUT" <<'PY'
import glob, json, os, sys
out = sys.argv[1]
seen = set()
for q in sorted(glob.glob("/mnt/seiscomp_staging/eqserver_sweep_vwvx_v3_r*")):
    try:
        for l in open(q + "/convert_done.jsonl"):
            r = json.loads(l)
            k = (r.get("net") or "VW", r["sta"], int(r["year"]))
            if k[2] < 2025 and k not in seen and not os.path.exists(f"{out}/{k[0]}.{k[1]}.{k[2]}.jsonl"):
                seen.add(k)
    except FileNotFoundError:
        pass
print(" ".join(f"{n}.{s}.{y}" for n, s, y in sorted(seen)))
PY
)
  if [ -z "$todo" ]; then
    if pgrep -f "[v]wvx_runner" >/dev/null; then sleep 600; continue; fi
    say "COMPARE_ALL_DONE"; break
  fi
  for u in $todo; do
    IFS=. read -r N S Y <<< "$u"
    say "comparing $u"
    if (cd "$REL" && $PY scan/compare_lt.py --staging-root /mnt/seiscomp_staging/seiscomp_archive \
          --lt-root /mnt/seiscomp_archive --net "$N" --sta "$S" --year "$Y" --workers 6 \
          --out "$OUT/$u.jsonl") >> "$STATUS" 2>&1; then
      say "compared $u"
    else
      rm -f "$OUT/$u.jsonl.partial"; say "COMPARE FAILED $u (retried next pass)"
    fi
  done
done
