#!/usr/bin/env python3
"""run_production_promote.py — runs on dev1, tails convert_done.jsonl on the
shared staging mount, invokes apply.py with the commit-iff-no-overrides gate,
appends to promote_done.jsonl or held.jsonl.

Runs on **dev1** (the SeisComp VM that owns /mnt/seiscomp_archive rw and
mounts the shared staging CIFS share). Per disk_to_sds reply 03 (2026-05-31):
file-queue on shared mount, NO SSH between hosts.

The commit gate (operator-approved policy 2026-05-31):

  1. Invoke apply.py --mode decide WITHOUT --commit (dry-run).
  2. Parse the dry-run's tail summary: "write=N  override=M  skip=K  fail=J".
  3. If M (override count) == 0:
       → invoke apply.py --mode decide --commit
       → append to promote_done.jsonl
     If M > 0:
       → append to held.jsonl (operator review surface)
       → skip --commit

Why this works for eqserver but NOT for disk_to_sds: ~99% of (sta, year)
units have nothing in LT, so apply.py decides "write" everywhere (M=0) and
the auto-commit fires safely. The rare M>0 case is the only genuine
collision and the only place that needs human eyes.

NEVER use --fast — it's size-only and blindly overwrites, destroying the
override detection that gives us the safety gate. (--fast is correct only
when you've ALREADY established the unit is all-write, like the WLSH
card. We can't know that ahead of time for an unattended sweep.)

Resume: at startup, reads promote_done.jsonl AND held.jsonl, builds a set
of run_ids already handled. Polls convert_done.jsonl on interval; for each
new entry, runs the gate. Failed apply.py runs are NOT appended → naturally
retried on next poll.

Run (long-lived, on dev1, as user `seiscomp`):
  python3 scan/run_production_promote.py \\
      --staging-root /mnt/seiscomp_staging/seiscomp_archive \\
      --lt-root /mnt/seiscomp_archive \\
      --ledger-root ~/projects/SubSurfObs/sds_staging_ledger/seiscomp_archive \\
      --poll-interval 60
"""
from __future__ import annotations
import argparse
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from orchestrate_queue import (
    queue_dir, append_event, read_all_events, utc_now,
)

DEFAULT_APPLY = "/home/seiscomp/projects/SubSurfObs/sds_staging_ledger/apply.py"
DEFAULT_PYTHON = "python3"  # dev1 may use system python or a venv; configurable

# Regex for apply.py's summary line:
#   "write=N  override=M  skip=K  fail=J"
# or "would write=N  would override=M  skip=K  fail=J" (dry-run mode)
SUMMARY_RE = re.compile(
    r"(?:would\s+)?write=(\d+)\s+(?:would\s+)?override=(\d+)\s+skip=(\d+)\s+fail=(\d+)"
)


def parse_apply_summary(stdout: str) -> dict | None:
    """Extract counts from apply.py's tail summary line."""
    for line in reversed(stdout.splitlines()):
        m = SUMMARY_RE.search(line)
        if m:
            return {
                "write": int(m.group(1)),
                "override": int(m.group(2)),
                "skip": int(m.group(3)),
                "fail": int(m.group(4)),
            }
    return None


# --partial (verdict mode, 2026-12-07): a unit may be copied file by file even
# when some of its files must stay held. apply.py already acts fail-closed per
# file; these hold reasons are EXPECTED and leave LT untouched for that file:
EXPECTED_HOLD = ("verdict conflict", "verdict unreadable", "spill neighbour",
                 "spill-over verdict without", "write-only mode")


def hold_lines(stdout: str) -> list[tuple[str, str]]:
    """(day-channel key, reason) for every final 'hold' line apply.py printed.
    A file deferred for a spill neighbour and installed on a later pass is not
    counted (its key reappears with another action)."""
    last = {}
    for line in stdout.splitlines():
        m = re.match(r"^(\S+)\s+\S*\s*\S*\s+(write|override|skip|record|hold|restore|unwind)\s+(.*)$", line)
        if m:
            last[m.group(1)] = (m.group(2), m.group(3).strip())
    return [(k, r) for k, (a, r) in last.items() if a in ("hold", "restore", "unwind")]


def _actions(stdout: str) -> list[tuple[str, str]]:
    out = []
    for line in stdout.splitlines():
        m = re.match(r"^(\S+)\s+\S*\s*\S*\s+(restore|unwind)\s", line)
        if m:
            out.append((m.group(1), m.group(2)))
    return out


def partial_outcome(rc: int, summary: dict | None, stdout: str) -> tuple[str, dict]:
    """('promoted' | 'promoted_with_holds' | 'held' | 'retry', details) for one
    committed unit under --partial. Any failed file, or any hold whose reason is
    not an expected class, makes the unit 'held' for review."""
    if summary is None:
        return "retry", {"why": "no apply summary"}
    # Codex 2026-12-07 F2: apply.py prints APPLY_COMPLETE only after every file
    # action and its provenance records. Without it (fatal exit or exception
    # after the summary), or with a disagreeing rc/count, nothing is recorded
    # as promoted.
    m = re.search(r"^APPLY_COMPLETE rc=(\d+) write=(\d+) override=(\d+) skip=(\d+) held=(\d+) fail=(\d+)\s*$",
                  stdout, re.M)
    if not m:
        return "held", {"why": f"apply did not complete (rc={rc}, no APPLY_COMPLETE marker)"}
    m_rc, _, _, _, m_held, m_fail = (int(x) for x in m.groups())
    if m_rc != rc or m_held != summary.get("held", -1) or m_fail != summary.get("fail", -1):
        return "held", {"why": f"apply exit/marker disagree (rc={rc}, marker rc={m_rc} held={m_held} fail={m_fail})"}
    if rc != (1 if (m_held or m_fail) else 0):
        return "held", {"why": f"unexpected apply rc={rc} for held={m_held} fail={m_fail}"}
    if summary.get("fail"):
        return "held", {"why": f"{summary['fail']} failed file(s)"}
    holds = hold_lines(stdout)
    unexpected = [(k, r) for k, r in holds if not r.startswith(EXPECTED_HOLD)]
    unexpected += [(k, "interrupted-install recovery") for k, a in _actions(stdout) if a in ("restore", "unwind")]
    if unexpected:
        return "held", {"why": "unexpected hold reason(s)", "unexpected": unexpected[:50]}
    if summary.get("held", 0) != len(holds):
        return "held", {"why": f"held={summary.get('held')} but {len(holds)} hold lines parsed"}
    if not holds:
        return ("promoted", {}) if rc == 0 else ("held", {"why": f"rc={rc} with no holds"})
    by = {}
    for _, r in holds:
        cls = next(e for e in EXPECTED_HOLD if r.startswith(e))
        by[cls] = by.get(cls, 0) + 1
    return "promoted_with_holds", {"held_files": len(holds), "holds_by_reason": by,
                                   "held_keys": [k for k, _ in holds][:500]}


def unnamed_staged_files(entry: dict):
    """Staged SDS files for this unit's station-year that the run manifest
    does NOT name. Returns a list (empty = inventory exact), or None when
    the manifest cannot be read (fail-closed: the caller holds the unit)."""
    import json
    try:
        m = json.load(open(entry["run_manifest_path"]))
    except Exception:
        return None
    named = set()
    for day in (m.get("eqserver") or {}).get("per_date_status") or []:
        for item in day.get("sds_files_written") or []:
            named.add(str(Path(item[0])))
    root = (Path(entry["staging_root"]) / str(entry["year"])
            / entry["net"] / entry["sta"])
    if not root.is_dir():
        return []
    return sorted(str(p) for p in root.glob("*.D/*")
                  if p.is_file() and not p.name.endswith(".partial")
                  and str(p) not in named)


def inventory_problems(entry: dict):
    """Both directions (Codex 2026-11-26 F4): every active staged file of the
    station-year must be named by the run manifest, and every named file must
    exist at its recorded size. Returns a list of problems ([] = exact), or
    None when the manifest cannot be read."""
    import json
    try:
        m = json.load(open(entry["run_manifest_path"]))
    except Exception:
        return None
    named = {}
    for day in (m.get("eqserver") or {}).get("per_date_status") or []:
        for item in day.get("sds_files_written") or []:
            named[str(Path(item[0]))] = int(item[1]) if len(item) > 1 else None
    root = (Path(entry["staging_root"]) / str(entry["year"]) / entry["net"] / entry["sta"])
    staged = {str(p): p.stat().st_size for p in root.glob("*.D/*")
              if p.is_file() and not p.name.endswith(".partial")} if root.is_dir() else {}
    out = [f"not named by the manifest: {p}" for p in sorted(set(staged) - set(named))]
    out += [f"named but missing from staging: {p}" for p in sorted(set(named) - set(staged))]
    out += [f"size {staged[p]} != recorded {named[p]}: {p}" for p in sorted(set(named) & set(staged))
            if named[p] is not None and staged[p] != named[p]]
    if not named:
        out.append("run manifest names no files")
    return out


def verdict_file_problems(vf: Path, entry: dict, comparator_sha: str):
    """The comparison file must cover exactly the manifest's files, once each,
    all made by the pinned comparator (Codex 2026-11-26 F4/F5)."""
    import json
    m = json.load(open(entry["run_manifest_path"]))
    named = {str(Path(i[0])) for d in (m.get("eqserver") or {}).get("per_date_status") or []
             for i in d.get("sds_files_written") or []}
    seen, out = set(), []
    for line in open(vf):
        r = json.loads(line)
        if r["staged"] in seen:
            out.append(f"duplicate verdict: {r['staged']}")
        seen.add(r["staged"])
        if r.get("comparator_sha256") != comparator_sha:
            out.append(f"comparator {r.get('comparator_sha256')!r} != pinned: {r['staged']}")
    out += [f"no verdict for {p}" for p in sorted(named - seen)]
    out += [f"verdict for a file the manifest does not name: {p}" for p in sorted(seen - named)]
    return out


def invoke_apply(args, entry: dict, commit: bool) -> dict:
    """Invoke apply.py for one entry. `commit=False` runs dry-run; `True` adds --commit.
    Returns parsed result dict including counts."""
    log_dir = Path(args.log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    log_name = f"{entry['run_id']}.{'commit' if commit else 'dry'}.log"
    log_path = log_dir / log_name
    cmd = [args.python, "-u", args.apply,
           "--staging-root", entry["staging_root"],
           "--lt-root", args.lt_root,
           "--ledger-root", args.ledger_root,
           "--net", entry["net"],
           "--sta", entry["sta"],
           "--year", str(entry["year"]),
           "--source-kind", "eqserver",
           "--run-manifest", entry["run_manifest_path"],
           "--mode", "decide"]
    if entry.get("verdicts"):
        cmd += ["--verdicts", entry["verdicts"], "--comparator-sha", args.comparator_sha]
        if int(entry["year"]) in (args.write_only_years or []):
            cmd.append("--write-only")      # live year: only days LT lacks (Codex 2026-12-22 F1)
    if commit:
        cmd.append("--commit")
    if args.no_autocommit:
        cmd.append("--no-autocommit")
    t0 = time.time()
    proc = subprocess.run(cmd, capture_output=True, text=True)
    elapsed = time.time() - t0
    log_path.write_text(proc.stdout + ("\n=== STDERR ===\n" + proc.stderr if proc.stderr else ""))
    summary = parse_apply_summary(proc.stdout)
    if summary is not None:
        mh = re.search(r"^held=(\d+)", proc.stdout, re.M)
        summary["held"] = int(mh.group(1)) if mh else 0
    return {
        "rc": proc.returncode,
        "elapsed_s": round(elapsed, 1),
        "summary": summary,
        "log_path": str(log_path),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--staging-root", required=True,
                    help="Shared staging SDS, e.g. /mnt/seiscomp_staging/seiscomp_archive")
    ap.add_argument("--lt-root", required=True,
                    help="LT root (writable on dev1), e.g. /mnt/seiscomp_archive")
    ap.add_argument("--ledger-root", required=True,
                    help="ledger manifest tree root, e.g. "
                         "~/projects/SubSurfObs/sds_staging_ledger/seiscomp_archive")
    ap.add_argument("--queue-dir", default=None,
                    help="default: <staging-root-parent>/eqserver_sweep")
    ap.add_argument("--apply", default=DEFAULT_APPLY)
    ap.add_argument("--python", default=DEFAULT_PYTHON)
    ap.add_argument("--log-dir", default="/tmp/eqserver_promote_logs")
    ap.add_argument("--poll-interval", type=int, default=60,
                    help="seconds between polls of convert_done.jsonl")
    ap.add_argument("--once", action="store_true",
                    help="process current entries then exit (default: poll forever)")
    ap.add_argument("--partial", action="store_true",
                    help="with --verdicts-dir: no dry-run gate; commit each unit and record it "
                         "'promoted_with_holds' when its only held files are expected classes "
                         "(conflict/unreadable verdicts, spill neighbour not yet live)")
    ap.add_argument("--write-only-years", type=int, nargs="*", default=[],
                    help="with --verdicts-dir: these years bypass the live-year hold but are "
                         "promoted with apply.py --write-only (only days LT lacks; identical "
                         "skipped; superset/conflict/unreadable held)")
    ap.add_argument("--revisit-partial", action="store_true",
                    help="with --partial: units recorded 'promoted_with_holds' are run again "
                         "(idempotent), e.g. after the next year is in LT")
    ap.add_argument("--no-autocommit", action="store_true",
                    help="pass --no-autocommit to apply.py (skip ledger git push)")
    ap.add_argument("--verdicts-dir", default=None,
                    help="VW/VX re-sweep (Codex 2026-11-24 F4): directory of compare_lt "
                         "results <NET>.<STA>.<YEAR>.jsonl. apply.py then acts only on those "
                         "verdicts; a unit commits only when its dry run holds nothing "
                         "(approved superset replacements are allowed).")
    ap.add_argument("--live-from-year", type=int, default=2025,
                    help="with --verdicts-dir: station-years from this year on overlap live "
                         "SeedLink writes in LT and are HELD (Codex 2026-11-30 F1) until an "
                         "explicit union procedure exists; 0 disables")
    ap.add_argument("--comparator-sha", default=None,
                    help="with --verdicts-dir (required): sha256 of the approved scan/compare_lt.py")
    ap.add_argument("--skip-empty", action="store_true",
                    help="skip convert_done entries with items_succeeded == 0 "
                         "(nothing to promote — record them as handled to avoid "
                         "polling overhead)")
    args = ap.parse_args()

    # Mandatory Stage-5 preflight (Codex fix-review F8): promotion must not
    # run with dirty/unpinned code any more than conversion may.
    from lib.preflight import run_preflight, PreflightError
    try:
        pf = run_preflight("promote", strict=True)
    except PreflightError as exc:
        print(f"[promote] PREFLIGHT ABORT: {exc}", file=sys.stderr, flush=True)
        return 2
    print("[promote] preflight OK: " + ", ".join(
        f"{c['repo']}@{c['head'][:9]}" for c in pf["repos"]), flush=True)

    queue = Path(args.queue_dir) if args.queue_dir else \
            queue_dir(Path(args.staging_root).parent)
    queue.mkdir(parents=True, exist_ok=True)
    if args.verdicts_dir and not args.comparator_sha:
        ap.error("--verdicts-dir requires --comparator-sha")
    convert_done = queue / "convert_done.jsonl"
    promote_done = queue / "promote_done.jsonl"
    held = queue / "held.jsonl"

    # Build resume set from both promote_done and held — either disposition
    # means we're done with that run_id.
    handled: set[str] = set()
    latest_done: dict[str, str] = {}
    for e in read_all_events(promote_done):
        if "run_id" in e:
            latest_done[e["run_id"]] = e.get("action") or ""
    for rid, act in latest_done.items():
        if args.partial and args.revisit_partial and act == "promoted_with_holds":
            continue            # rerun: apply is idempotent; may now clear spill waits
        handled.add(rid)
    # A hold can be lifted by a later {"action": "released", "run_id",
    # "releases": <reason prefix>} event (2026-11-02, e.g. Codex clearing a
    # naming hold). It lifts ONLY holds whose reason starts with that prefix;
    # a run with any other active hold stays held.
    active: dict[str, list[str]] = {}
    for e in read_all_events(held):
        rid = e.get("run_id")
        if not rid:
            continue
        if e.get("action") == "released":
            pre = e.get("releases") or ""
            active[rid] = [r for r in active.get(rid, []) if not (pre and r.startswith(pre))]
        else:
            active.setdefault(rid, []).append(e.get("reason") or "")
    handled |= {rid for rid, reasons in active.items() if reasons}

    print(f"[promote] queue dir: {queue}", flush=True)
    print(f"[promote] already handled (promoted + held): {len(handled)}", flush=True)
    print(f"[promote] poll={args.poll_interval}s once={args.once}", flush=True)
    print(f"[promote] apply.py: {args.apply}", flush=True)
    print(f"[promote] LT root: {args.lt_root}", flush=True)

    iteration = 0
    while True:
        iteration += 1
        try:
            entries = read_all_events(convert_done)
        except FileNotFoundError:
            entries = []
        new = [e for e in entries if e.get("run_id") and e["run_id"] not in handled]

        for entry in new:
            rid = entry["run_id"]
            # Done records written when Dan accepted a failed run by ruling
            # (S88U 2016, UTT 2024/25, NSTM 2025, LILH 2016, WEPH 2025) carry
            # only run_id/net/sta/year/manifest: their staging tree is this
            # promoter's own --staging-root (2026-11-10 KeyError fix).
            entry.setdefault("staging_root", args.staging_root)
            # Some of those records also carry an EMPTY run_manifest_path
            # (UTT 2024/25): the manifest is at its standard queue location.
            if not entry.get("run_manifest_path"):
                entry["run_manifest_path"] = str(
                    queue / "run_manifests" / f"{rid}.json")
            sta = entry["sta"]
            year = entry["year"]

            # Skip-empty short-circuit
            if args.skip_empty and entry.get("items_succeeded", 1) == 0:
                print(f"[promote] {rid} SKIP-EMPTY (items_succeeded=0)", flush=True)
                append_event(promote_done, {
                    "run_id": rid, "net": entry["net"], "sta": sta, "year": year,
                    "action": "skip-empty", "ts": utc_now(),
                })
                handled.add(rid)
                continue

            # Step 0: inventory guard (Codex launch review F1). Stage 5 scans
            # the staged directory, so every active staged file for this
            # station-year must be NAMED by the current run manifest. Any
            # unnamed file (a leftover from an earlier run) holds the unit
            # for review — it is never promoted under this run's provenance.
            unnamed = unnamed_staged_files(entry)
            if unnamed is None or unnamed:
                why = ("run manifest unreadable" if unnamed is None else
                       f"{len(unnamed)} staged file(s) not named by the run "
                       f"manifest (first: {unnamed[0]})")
                print(f"[promote] {rid} HELD — {why}", flush=True)
                append_event(held, {
                    "run_id": rid, "net": entry["net"], "sta": sta,
                    "year": year, "action": "held",
                    "reason": "inventory mismatch: " + why,
                    "unnamed_files": (unnamed or [])[:50], "ts": utc_now(),
                })
                handled.add(rid)
                continue

            # Verdict mode: exact two-way inventory, then a comparison file that
            # covers exactly that inventory, made by the pinned comparator.
            if (args.verdicts_dir and args.live_from_year and int(year) >= args.live_from_year
                    and int(year) not in (args.write_only_years or [])):
                print(f"[promote] {rid} HELD — live-feed year {year}", flush=True)
                append_event(held, {"run_id": rid, "net": entry["net"], "sta": sta, "year": year,
                                    "action": "held", "reason": "live-feed year: awaiting union procedure",
                                    "ts": utc_now()})
                handled.add(rid)
                continue
            if args.verdicts_dir:
                probs = inventory_problems(entry)
                if probs is None or probs:
                    why = "run manifest unreadable" if probs is None else f"{len(probs)} problem(s): {probs[0]}"
                    print(f"[promote] {rid} HELD — inventory {why}", flush=True)
                    append_event(held, {"run_id": rid, "net": entry["net"], "sta": sta, "year": year,
                                        "action": "held", "reason": "inventory mismatch: " + why,
                                        "problems": (probs or [])[:50], "ts": utc_now()})
                    handled.add(rid)
                    continue
                vf = Path(args.verdicts_dir) / f"{entry['net']}.{sta}.{year}.jsonl"
                if not vf.is_file():
                    print(f"[promote] {rid} waiting — no comparison verdicts yet ({vf})", flush=True)
                    continue          # not handled: retried on the next poll
                vprobs = verdict_file_problems(vf, entry, args.comparator_sha)
                if vprobs:
                    print(f"[promote] {rid} HELD — comparison file: {vprobs[0]}", flush=True)
                    append_event(held, {"run_id": rid, "net": entry["net"], "sta": sta, "year": year,
                                        "action": "held", "reason": "compare_lt file invalid: " + vprobs[0],
                                        "problems": vprobs[:50], "ts": utc_now()})
                    handled.add(rid)
                    continue
                entry["verdicts"] = str(vf)

            if args.verdicts_dir and args.partial:
                # No dry-run gate: apply.py is fail-closed per file. Commit, then
                # classify what stayed held.
                print(f"[promote] {rid} committing (partial mode) ...", flush=True)
                cr = invoke_apply(args, entry, commit=True)
                stdout = Path(cr["log_path"]).read_text()
                outcome, info = partial_outcome(cr["rc"], cr["summary"], stdout)
                print(f"[promote] {rid} {outcome.upper()} {cr['summary']} {info.get('why', '')} "
                      f"({cr['elapsed_s']:.0f}s)", flush=True)
                if outcome == "retry":
                    continue
                if outcome == "held":
                    append_event(held, {"run_id": rid, "net": entry["net"], "sta": sta, "year": year,
                                        "action": "held", "reason": "partial commit: " + info["why"],
                                        "commit_summary": cr["summary"], "details": info,
                                        "log_path": cr["log_path"], "ts": utc_now()})
                else:
                    append_event(promote_done, {"run_id": rid, "net": entry["net"], "sta": sta,
                                                "year": year, "action": outcome, "summary": cr["summary"],
                                                "write_only": int(year) in (args.write_only_years or []),
                                                **info, "elapsed_s": cr["elapsed_s"],
                                                "log_path": cr["log_path"], "ts": utc_now()})
                handled.add(rid)
                continue

            # Step 1: dry-run
            print(f"[promote] {rid} dry-run ...", flush=True)
            dry = invoke_apply(args, entry, commit=False)
            if dry["rc"] != 0 or dry["summary"] is None:
                print(f"[promote] {rid} DRY-RUN FAILED rc={dry['rc']} "
                      f"summary={dry['summary']} log={dry['log_path']}",
                      flush=True)
                # Don't add to handled — will retry on next poll
                continue
            s = dry["summary"]
            print(f"[promote] {rid} dry-run: write={s['write']} "
                  f"override={s['override']} skip={s['skip']} fail={s['fail']} "
                  f"({dry['elapsed_s']:.0f}s)", flush=True)

            # Step 2: gate. Verdict mode: hold on any held/failed file; a
            # superset replacement is an approved override. Otherwise: hold
            # on any override.
            if args.verdicts_dir:
                if s.get("held", 0) > 0 or s["fail"] > 0:
                    print(f"[promote] {rid} HELD (held={s.get('held')}, fail={s['fail']}) — "
                          "comparison found files needing review", flush=True)
                    append_event(held, {
                        "run_id": rid, "net": entry["net"], "sta": sta, "year": year,
                        "action": "held", "reason": "compare_lt: files held",
                        "dry_run_summary": s, "log_path": dry["log_path"],
                        "verdicts": entry["verdicts"], "ts": utc_now(),
                    })
                    handled.add(rid)
                    continue
            elif s["override"] > 0:
                print(f"[promote] {rid} HELD (overrides={s['override']}) — "
                      "needs human review", flush=True)
                append_event(held, {
                    "run_id": rid, "net": entry["net"], "sta": sta, "year": year,
                    "action": "held", "reason": "overrides > 0",
                    "dry_run_summary": s, "log_path": dry["log_path"],
                    "ts": utc_now(),
                })
                handled.add(rid)
                continue

            # Step 3: zero overrides — auto-commit
            print(f"[promote] {rid} committing (zero overrides) ...", flush=True)
            commit_r = invoke_apply(args, entry, commit=True)
            if args.verdicts_dir:
                cs = commit_r["summary"]
                if commit_r["rc"] != 0 or cs is None or cs.get("held", 0) or cs["fail"]:
                    # Never record a partly applied unit as promoted (Codex
                    # 2026-11-26 F3). File actions are idempotent, so a later
                    # rerun completes it safely after review.
                    print(f"[promote] {rid} HELD after commit rc={commit_r['rc']} summary={cs}", flush=True)
                    append_event(held, {"run_id": rid, "net": entry["net"], "sta": sta, "year": year,
                                        "action": "held", "reason": "compare_lt: commit held or failed files",
                                        "commit_summary": cs, "log_path": commit_r["log_path"],
                                        "ts": utc_now()})
                    handled.add(rid)
                    continue
            if commit_r["rc"] != 0:
                print(f"[promote] {rid} COMMIT FAILED rc={commit_r['rc']} "
                      f"log={commit_r['log_path']}", flush=True)
                # Don't add to handled — will retry on next poll
                continue
            cs = commit_r["summary"] or {}
            print(f"[promote] {rid} COMMITTED write={cs.get('write','?')} "
                  f"override={cs.get('override','?')} skip={cs.get('skip','?')} "
                  f"fail={cs.get('fail','?')} ({commit_r['elapsed_s']:.0f}s)",
                  flush=True)
            append_event(promote_done, {
                "run_id": rid, "net": entry["net"], "sta": sta, "year": year,
                "action": "promoted",
                "summary": cs,
                "elapsed_s": commit_r["elapsed_s"],
                "ts": utc_now(),
            })
            handled.add(rid)

        if args.once:
            break
        try:
            time.sleep(args.poll_interval)
        except KeyboardInterrupt:
            print("\n[promote] interrupted; exiting cleanly", flush=True)
            break

    return 0


if __name__ == "__main__":
    sys.exit(main())
