# Handoff — promoting the VW/VX re-sweep (releases v3.0/v3.1, reconversion v3.2)

For `seiscomp_server_uom`. Written 2026-11-24 by the conversion session.
Codex: plan `reviews/2026-11-18_vwvx_resweep_plan.md` (F1, F2),
release `reviews/2026-11-24_vwvx_release_v30.md`.

## ▶ 2026-12-02 — BATCH 1: the 53 station-years cleared to copy now (read this first)

Codex cleared these 53 pre-2025 station-years
(`reviews/2026-12-02_vwvx_rankcheck_and_reconvert.md`): the stub-over-disk
ranking fix provably changes none of their file choices, so their staged output
is exactly what the fixed pipeline produces.

- **List:** `/mnt/seiscomp_staging/eqserver_vwvx_compare/BATCH1_53_units.txt`
  (receipts: `rankcheck_receipts_2026-12-02.jsonl`, `unchanged: true`).
- **Queues they live in:** `eqserver_sweep_vwvx_v3_r0` (18, all VX), `_r1`,
  `_r4`–`_r9`, `_r11`.
- **The other 247 pre-2025 runs in those queues are held `SUPERSEDED`**
  (reconverting now with release v3.2 into `_r20`–`_r25`). The promoter reads
  holds only at startup, so **start a fresh promoter process**. 2025–26 years
  stay held (`--live-from-year 2025`).
- **Verdicts:** `/mnt/seiscomp_staging/eqserver_vwvx_compare/<NET>.<STA>.<YEAR>.jsonl`.
  Comparator pin `763674645722c5d01e49f67300b9c16a1c20003822a04377a771d406355d7efb`.
- **Code:**
  - `sds_staging_ledger` branch `verdict-mode` at **≥ 4e2946f**. This includes
    the spill-dependency enforcement and the unwind fixes (Codex 2026-12-02);
    older apply.py ignores `spill_dependencies`.
  - Promoter: eqserver branch `promote-verdicts` (4f01e29).
- **Rules:**
  - `write` → write.
  - `identical` → skip.
  - `superset` → replace, with the old file renamed `.pre-eqserver-v3.<run_id>`.
  - Midnight-spill files are replaced only while their recorded neighbour is
    live. apply.py works newest day first and retries, so chains clear in one
    run.
  - `conflict` → held. Option B (replacing conflicts) is **not** approved.
- **One promoter at a time.** Run the dev1 preflight first, including the
  hard-link test.

Batch 2 (the 247 reconverted station-years) follows queue by queue as their
comparisons finish; same rules, queues `_r20`–`_r25`.

## What is different from DU

VW and most VX station-years are **already in LT** (v1 pipeline, June 2026,
plus live SeedLink for recent years). Promotion therefore mostly decides
between an existing LT day-file and a new staged one. `apply.py`'s
sample-count rule is not enough for that (Codex F1): an LT day can have the
right count with wrong timing or values, and a higher staged count does not
prove staging contains everything LT has.

## The rule

Before promoting a station-year, run the comparison (read-only, on the
staging VM or dev1):

    python3 scan/compare_lt.py --staging-root /mnt/seiscomp_staging/seiscomp_archive \
        --lt-root /mnt/seiscomp_archive --net VW --sta LOCU --year 2016 \
        --workers 6 --out <queue>/compare/VW.LOCU.2016.jsonl

One verdict per staged day-file, by exact sample time and value, each bound to
the sha256 of the staged and the LT file it was computed from:

| verdict | action |
|---|---|
| `write` (no LT file) | write |
| `identical` | skip |
| `superset` (staging holds every LT sample, same time and value, plus more) | replace: LT file renamed (`.pre-eqserver-v3`), never deleted; record the decision |
| `conflict` (an LT sample missing from staging, or a differing value) | **hold** for review |
| `unreadable` | **hold** |

**Implemented (Codex 2026-11-24 F4 and 2026-11-26 F1–F5), awaiting Codex re-review:**
- Comparator: eqserver `scan/compare_lt.py` at 105957d (2026-12-01: midnight spill-over check with live-neighbour dependencies, Codex 2026-12-01 F1-F4; earlier pins c18f0a3b, 62bd1809, f59853d2 superseded, their results in `eqserver_vwvx_compare/superseded_*/`). VM release folder `~/projects/SubSurfObs_releases/compare_v3`. **Pinned sha256:
  `763674645722c5d01e49f67300b9c16a1c20003822a04377a771d406355d7efb`.** apply.py: `sds_staging_ledger` branch `verdict-mode` at or after the 2026-12-01 spill-dependency commit (required: older apply.py ignores `spill_dependencies`). Staged files are validated before any verdict, including `write`.
- `sds_staging_ledger` branch `verdict-mode` (latest commit on that branch):
  `apply.py --verdicts F --comparator-sha <pin>`. Refuses a verdict file with
  duplicate paths or any other comparator. `identical` requires LT present and
  unchanged. Every file action is idempotent: a file this run already
  installed is recognised from its bytes and backup, and only its missing
  ledger event is written. Any held or failed file makes a commit exit
  non-zero. Tests: `tests/test_apply_verdicts.py` (17).
- eqserver branch `promote-verdicts` (d4a0520): `run_production_promote.py
  --verdicts-dir D --comparator-sha <pin>`. Two-way inventory with recorded
  sizes; the comparison file must cover exactly the manifest's files, once
  each, from the pinned comparator; a unit is recorded promoted only when its
  commit exits 0 with held = 0 and fail = 0. Tests:
  `scan/test_promote_verdicts.py` (10).

**2026-11-30 (Codex F1 race, live years):** `apply.py` (verdict-mode 26fa890)
installs `write` files without clobbering (hard-link into place) and, for
`superset`, moves LT aside first and re-verifies the moved bytes, restoring and
holding on any change. The promoter (promote-verdicts 4f01e29) **holds every
station-year from 2025 on** (`--live-from-year`, default 2025): live SeedLink
writes to those day-files, and they need an explicit union procedure.
Older years have one writer only and can proceed.

**2025–26 (live SeedLink years, Codex F2):** existing live LT files are
authoritative by default. Only `superset` may replace them; `conflict` is held
and the staged copy kept for a later explicit union. Never decide by raw count.

## Queues

`/mnt/seiscomp_staging/eqserver_sweep_vwvx_v3_r0` (VX) and `_r1`, `_r2`, `_r3`
(VW, station-disjoint). Same `convert_done` / accepted-by-ruling record format
as DU (`staging_root`, `run_manifest_path` present). Promote only after Codex
has spot-checked the queue.

## Clean-up rulings (Dan) to apply after the re-sweep copy is in

Retire, renamed and never deleted: DL\* (BRIG 2020, LOCU 2021), SUM (BRTH,
LRNW, LRSH, LRWS 2021), CDO (WLSH/WDSD 2018, HOGN 2019: noise-only fourth
channel), HQ\*/CQ\* (one-minute labels 2019), CLIF 2025 blank-location files.

## 2026-12-01: v1 day-files that run past midnight

The first pipeline's early-June VW day-files hold samples past midnight (BEST
2017: 101 of 129 day-files), and their neighbour days lack those seconds (the
original midnight-loss bug). `compare_lt` sets an LT file's out-of-day samples
apart and, per direction, records a `spill_dependencies` entry: the neighbour
day's SDS path and the sha256 of every version of it that holds the spill —
the current LT file and/or the staged file that will replace it. If neither
holds it: `conflict`. apply.py replaces a spill-bearing file only while the live
LT neighbour is one of those exact versions (checked in the decision and again
just before the rename), works newest day first and retries spill-held files
after each pass that installed something, so a chain of spilling days clears in
one run; anything still unproven is held (non-zero exit). The dependencies are
copied into the ledger event. A Dec-31 file whose neighbour is in the next year
holds until that year is promoted; then rerun apply on the earlier year.
Staged files must still lie strictly within their day.
