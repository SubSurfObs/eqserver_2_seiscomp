# Review: VW/VX rank check and v3.2 reconversion plan  (2026-12-02, reviewer: Codex)

## Verdict
FIX-THEN-PROCEED.

The fast check is a sufficient gate for copying the 53 unchanged station-years, and reconverting the other 247 whole station-years is the right recovery plan. No further proving-day campaign is needed. Before starting, fix the live disk keeper and load the superseding holds in the safe order described below.

## Findings

### F1 — blocker — the live disk keeper does not yet cover the v3.2 file lists
- Where: `ops/du_v2/disk_keeper.py:19-20,57-87`; live VM `/home/unimelb.edu.au/dsand/disk_keeper.py:19-20` and process PID 15377
- Status: verified
- Scenario: six v3.2 runners create new selection databases, but the keeper currently running on the VM watches only `~/v3_prod/selections_vwvx_v3_1` and archives only to `.../vwvx_v3_1`. If v3.2 uses a new selection directory, none of its lists are removed and the local disk can fill again. Reusing the v3.1 directory/archive is also unsafe: when an archive of the same name already exists but differs, the keeper reports `MISMATCH` and keeps the new local list indefinitely.
- Smallest fix or check: give v3.2 its own local and archive roots, extend or parameterise the keeper to process them, commit/deploy it, restart the live keeper, and confirm its log archives one harmless v3.2 test list before launching all six runners. This is an operational check, not another data-conversion campaign.

### F2 — blocker — superseding holds must be loaded before any old-queue promoter runs
- Where: `scan/run_production_promote.py:182-217`
- Status: verified
- Scenario: the promoter reads `held.jsonl` into its in-memory handled set only at startup. If the 247 `SUPERSEDED` holds are appended while an old-queue promoter is already running, that process does not reload them and can still attempt the old done records. Staged-hash checks provide a later safety net after files change, but they do not replace correct provenance routing.
- Smallest fix or check: append and verify all 247 holds first, then start or restart the promoter. Feed it only the 53 unchanged run IDs until each affected station-year has a new v3.2 done record and fresh comparison. Do not release the superseded holds.

### F3 — should-fix — rankcheck is exact for the go/no-go classification, not every diagnostic count
- Where: `ops/du_v2/rankcheck.py:5-18,43-72`; VM `~/v3_prod/rankcheck_all.jsonl` and `~/v3_prod/seldiff/results.jsonl`
- Status: verified
- Scenario: the fast check and full rebuild agree on changed versus unchanged for all 57 station-years now present in the full-rebuild results. They do not give identical diagnostic counts in every changed unit: one unit differs in changed-day count and eight differ in changed day-orientation count. This does not endanger the 53-unit allowlist because every discrepancy remains on the conservative “changed/reconvert” side, and the plan reconverts whole station-years.
- Smallest fix or check: describe `rankcheck.py` as an exact unchanged/changed classifier for this ranking change, with its counts diagnostic rather than an exact replacement for a full decision diff. Do not use those counts to limit reconversion to individual days.

## Checked and found OK

- `rankcheck.py` reconstructs the old population order from stored priorities and applies the new claim-first key as a stable re-sort. That is equivalent to the ranking change because reach, disk preference and size were already encoded in the old order and remain the later tie-breakers.
- It fails closed on multiple done runs, missing or corrupt selections, selection hashes that do not match the run manifest, incomplete/wrong-identity selections, and populations whose order cannot be reconstructed. Such units cannot enter the unchanged set.
- The all-unit result contains 300 pre-2025 station-years: 53 unchanged, 245 changed and two errors. BRIG 2023 and CLIF 2024 are the two errors and are correctly included in the reconversion set rather than cleared.
- The independent full rebuild has progressed beyond the 22 units stated in the prompt. Across the 57 available results, the fast check's changed/unchanged classification agrees 57/57; I found no false-unchanged unit.
- Release pin `dc0f9f5` resolves to eqserver `513b640`, disk_to_sds `84aee00` and sudspy `753feaf`. The conversion-affecting change from the prior release is the claim-first population ranking; the extra eqserver commit adds the read-only rank checker.
- Reconverting whole affected station-years, creating fresh selections, re-comparing every result against long-term, and holding every new conflict is safer and simpler than attempting day-level repairs.
- Leaving 2025-26 live-feed years held is correct.
- Copying the 53 unchanged station-years under the existing pinned-comparator verdicts is acceptable after F2. Their source decisions are unchanged; the existing comparator/apply checks still decide whether each actual SDS file is identical, a safe superset, a write, or a conflict.
- Promotion should use the current verdict-mode ledger code including commit `4e2946f` or later, which safely restores the old file if a copied-but-unlogged spill-dependent replacement must be unwound.
- No additional proving days or broad test campaign is warranted before this reconversion. The appropriate evidence is the fresh per-station-year comparison already in the plan.

## Response

