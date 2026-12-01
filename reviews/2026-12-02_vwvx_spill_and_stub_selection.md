# Review: VW/VX spill promotion and stub selection  (2026-12-02, reviewer: Codex)

## Verdict

- Item 1 — midnight spill-over: **FIX-THEN-PROCEED**.
- Item 2 — stub selection diagnosis and fix direction: **FIX-THEN-PROCEED**.

Item 1 still has the copied-but-unlogged crash case reported on 2026-12-01; the ledger branch has not changed since that review. Item 2's BEST diagnosis is correct, but the proposed flatness rule and current scope table are not safe decision mechanisms. Use strict source-coverage claims as the primary ranking evidence, retain all alternatives as lower-priority fill, regenerate and diff selections to obtain the exact rebuild list, then reconvert only those station-years. Do not run another general waveform campaign.

## Findings

### F1 — blocker — Post-copy crash recovery still bypasses the spill dependency
- Where: `../sds_staging_ledger/apply.py:249-268`, especially `:258-260`; branch `verdict-mode` at `450af71`; `../sds_staging_ledger/tests/test_apply_verdicts.py:246-257`
- Status: verified
- Scenario: a spill-bearing replacement passes its neighbour check, the old day-file is renamed to its backup, the staged replacement is copied into LT, and the process stops before the ledger event. If the neighbour then changes or disappears, restart sees `lt_now == staged_sha` plus a valid backup and returns `record` without calling `spill_deps_problem`. I reproduced this exact state on 2026-12-01: the dependency check failed while `verdict_action` returned success for recording. The supplied interruption regression stops before the new target is copied, so all 30 tests pass without exercising this branch.
- Smallest fix or check: before the installed-but-unlogged `superset` returns `record`, recheck every spill dependency. If one fails, preserve the newly copied bytes under a recovery name, restore the old target from its backup, hold, and exit non-zero. Add that one regression. The comparator results do not need to be regenerated.

### F2 — blocker — Generous read reach, not proved coverage, made the flat BEST file authoritative
- Where: `scan/coverage_planner.py:534-574`, `:669-684`, `:713-739`; selection `/mnt/seiscomp_staging/eqserver_v3_selections/vwvx_v3/VW.BEST/VW.BEST.2018.selection.sqlite.gz`
- Status: verified
- Scenario: the planner deliberately computes two facts: `reach`, a generous interval in which a file may be read, and `claim`, the nominal minute it proves exists. But `claim` is never used after it is returned. Population ranking uses only the union of `reach`. A sparse long telemetry population therefore appears more complete than BEST's dense three-channel disk population. The file `2018-03-30 1436 21 BEST_DHZ.mseed.zip` receives priority 0 from 14:35 through 07:20 next day; contemporaneous disk Z files receive priority 2. The resolver consequently lets the telemetry samples occupy Z and prevents the real disk samples from contributing.
- Smallest fix or check: rank populations first by the union of their strict `claim` slots for that orientation/day, then by reach, with the existing disk and size tie-breakers after those. Continue authorising every other population for full reach at lower priority. This gives BEST's complete minute-by-minute disk population precedence for Z, lets telemetry fill a real disk hole, still lets WLSH telemetry win N/E when disk does not carry those orientations, and still lets BEGA's 1,438-minute telemetry population beat its three-minute disk population. Add focused tests for all three shapes.

### F3 — blocker — Flatness is suitable as an alarm, not as a selection rule
- Where: proposed fix in the review request; BEST raw file and staged/LT day-file evidence below
- Status: verified
- Scenario: demoting any long flat trace makes waveform values themselves an identity/quality rule. A real dead, clipped, calibration or genuinely quiet channel can be flat, while a bad copy can contain plausible noise. Threshold choice would silently change which physical recording is authoritative. Conversely, “single-channel” cannot itself mean junk: this project already recovered legitimate single-channel telemetry that the old workflow omitted.
- Smallest fix or check: implement the structural coverage rule in F2. Use long flatness only to flag or scope suspicious output when a competing source carries different values; never make it the sole precedence decision.

### F4 — blocker — `stub_winners.tsv` is a candidate list, not a defensible blast-radius census
- Where: VM `/tmp/stubscope.py`; `~/v3_prod/stub_winners.tsv`
- Status: verified
- Scenario: the script calls a winner a stub when its population name contains `mixed_sep` **or any path ends in `.mseed.zip`**. That includes normal multi-channel miniSEED and legitimate RT130 per-channel input. It produced 76,232 rows; 27,534 (36.1%) have orientations `1`, `2`, `3` or `O`, so they cannot be BEST-style `DHZ` stubs. SGWU 2017 alone contributes 18,974 ordinary `_001.mseed` winner rows through the broad `mixed_sep` condition. The duration is also `max(window_end)-min(window_start)`, an envelope that counts gaps between separate windows. Therefore the table cannot identify affected station-years or support a rebuild decision. It also cannot protect the 14,674 `write` files, for which no LT value comparison exists.
- Smallest fix or check: after F2 is implemented, regenerate selections and mechanically diff old versus new `(path, orientation, window, priority)` decisions across all 299 station-years. Any station-year whose winning priority changes is the exact rebuild set, including years/files absent from LT. A flat-run scan may be retained as an independent alarm, using decoded duration and competing-source values rather than filename suffixes.

### F5 — blocker — June-2026 provenance alone is not an Option-B replacement gate
- Where: 33,113 `conflict` records under `/mnt/seiscomp_staging/eqserver_vwvx_compare/*.jsonl`; proposed Option B
- Status: verified
- Scenario: BEST 2018 is an LT conflict written by the June v1 run, yet LT is better: its Z values follow the varying disk source while v3 follows the flat telemetry winner. Thus “our old output” or a June mtime does not establish that the new output is safer. The same ranking defect can also be hidden in `identical`, `superset`, and especially `write` verdicts; conflict-only treatment is incomplete.
- Smallest fix or check: do not blanket-replace conflicts. First rebuild every station-year changed by the F2 selection diff and rerun `compare_lt`. For a remaining conflict, Option B may replace only when an independent all-source check proves, for that day-channel, that (1) every staged sample matches an original source at the same rate, time and value; (2) every uniquely covered interval from any readable, authorised source is present unless explicitly ruled out; (3) where source copies differ at the same time, staging follows the newly approved priority rule rather than silently omitting a copy; and (4) the result and source/selection hashes are recorded. Unresolved source-value conflicts stay held. Verify v1 provenance from a run record/hash where available; mtime alone is only a clue.

## Checked and found OK

- The comparator is unchanged at SHA-256 `763674645722c5d01e49f67300b9c16a1c20003822a04377a771d406355d7efb`; all 35 focused comparator tests passed locally.
- The ledger is still `verdict-mode` at `450af71`; all 30 focused apply tests passed locally, subject to F1's missing post-copy/pre-ledger case.
- The full comparison totals were independently reproduced from the 299 JSONL files: 210,330 day-files = 116,672 identical + 45,871 superset + 14,674 write + 33,113 conflict; 12,696 have spill dependencies and four spills are held by neither neighbour.
- Apart from F1, normal spill ordering is sound. Forward chains install newest first; backward dependencies defer until the older neighbour is live; an unresolvable cycle or broken chain makes no progress, is held, exits non-zero, and terminates. Accepting the staged neighbour's SHA is sound once those exact bytes are live.
- BEST's raw evidence confirms the diagnosis. The cited telemetry file is one Z trace, 14,011,211 samples at 250 Hz from 2018-03-30 14:36:21 to 2018-03-31 06:10:25.840; 14,004,101 samples (99.949%) equal `-356`. At 15:00:21 and 20:00:21 the staged Z minute equals that flat telemetry sample-for-sample, while LT and the raw disk `c03` minutes contain varying signal. The selection gives the telemetry priority 0 and the disk population priority 2 over those intervals.
- BEST 2018 itself shows why conflict-only scoping is insufficient: the heuristic table finds 621 long telemetry-winner files across 145 source dates, while the comparison has only 50 CHZ conflicts (54 conflicts over all channels). Other affected outputs can be labelled superset or have no LT witness.
- No additional blocker was found in spill partitioning, rate/duplicate handling, year rollover, dry-run chain simulation, or retry-loop termination. No should-fix item or nit was found beyond the blockers above.

## Response

