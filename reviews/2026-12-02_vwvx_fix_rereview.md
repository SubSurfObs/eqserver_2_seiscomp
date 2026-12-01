# Review: VW/VX spill, ranking and selection-diff fixes  (2026-12-02, reviewer: Codex)

## Verdict
FIX-THEN-PROCEED.

The population-ranking fix is correct. The ordinary copied-but-unlogged unwind is also fixed, but a deterministic recovery-name collision can still leave the unproven replacement active. “Zero changed decisions” is sufficient for this ranking defect only when the diff is fail-closed and bound to the exact production run being promoted; the current scripts do not yet enforce that contract. Both remaining changes are small bookkeeping/recovery changes. They require focused synthetic tests only—no additional conversion campaign or proving-day run.

## Findings

### F1 — blocker — A second unwind for the same run can fail to restore the old file
- Where: `../sds_staging_ledger/apply.py:480-490`, commit `0e3d470`
- Status: verified
- Scenario: the new F1 path correctly detects an installed-but-unlogged replacement whose spill neighbour is no longer acceptable. It moves the new target to the deterministic name `<file>.unwound-eqserver-v3.<run_id>` and restores the backup. If that recovery name already exists, however, it prints “nothing moved”, changes the action to `hold`, and exits non-zero while leaving the unproven new target active and the old target only in the backup. I reproduced this exact state: return code 1, `target_is_new=true`, `backup_still_old=true`. The state is reachable without manual interference: one unwind creates the recovery file; the same run later retries successfully, is interrupted after copying again, and then needs a second unwind after the neighbour changes.
- Smallest fix or check: choose an unused recovery name (`...<run_id>.1`, `.2`, etc.) before moving the active target, then restore the backup; never leave “nothing moved” as the unwind outcome. Add the same regression with the base recovery name pre-existing. No archive or waveform rerun is needed.

### F2 — blocker — `changed_decisions == 0` is not yet a fail-closed promotion receipt
- Where: VM `/tmp/seldiff_cmp.py`, `~/seldiff_unit.sh`, `~/v3_prod/seldiff/results.jsonl`
- Status: verified
- Scenario: the comparison script records `old_sha_ok`, but a false value does not stop the comparison or prevent a result with `changed_decisions: 0`. A downstream check that follows the proposed wording literally can therefore promote on “zero changed decisions” even though the archived old selection is not the one named by the run manifest. The script also discovers a globally latest done record by timestamp instead of receiving the exact done record/run ID that promotion will use. With rerun queues and held/superseded units, those are not an adequate identity binding. Finally, its decision tuple omits `selected_file.population` and `selected_file.source_format`, although `Selection.decisions_for_day()` supplies both to the converter. The result is therefore not yet an exact comparison of the converter-facing contract.
- Smallest fix or check: make the diff command take the exact done record or run ID selected for promotion; fail with no eligibility result unless the archived old selection hash matches that manifest; validate both selections' complete/provenance metadata; compare `(path, population, source_format, orientation, window_start_ns, window_end_ns, priority)`; record both selection hashes and the run ID; and emit an explicit `eligible_zero_change: true` only when every condition passes. Before promotion, require exactly one successful result for every expected station-year, with no duplicate or error rows. The promoter should consume that explicit receipt rather than a human reading `changed_decisions` alone.

## Checked and found OK

- Population ranking in `scan/coverage_planner.py` at `a4319b2` now uses the union of strict nominal `claim` minutes first, generous read `reach` second, then the existing disk and size tie-breakers. All alternative populations remain authorised for their full reach at lower priorities.
- The focused BEST regression fails under the old reach-first ranking and passes now: dense minute disk wins Z, while the long telemetry file remains available beyond disk coverage. The WLSH case still selects telemetry N when disk supplies only Z. The BEGA case still lets 1,438 telemetry claim minutes beat three disk claim minutes.
- `scan/test_spans.py`, `scan/test_convert_gates.py`, `scan/test_selection_tails.py`, and `scan/test_identity_fixes.py` all passed locally (the last with the required sibling `sudspy` on `PYTHONPATH`). No selection or conversion regression was observed.
- The normal F1 recovery case is fixed: with no recovery-name collision, the copied new bytes are retained under the unwind name, the old target is restored, the action is held, and commit exits non-zero. All 31 apply verdict tests passed locally.
- The spill comparator itself and its pin are unchanged. Existing JSONL comparison results therefore do not need regeneration for the apply-only F1 fix.
- Conceptually, an exact zero-change result is sufficient for this specific chooser fix: if every converter-facing decision row is identical to the hash-verified selection that produced the staged unit, the new ranking did not affect that unit. Existing inventory, manifest, comparator, spill-dependency and conflict-hold gates still apply independently.
- The v3.2 engine repositories match v3.1 (`sudspy` `753feaf`, `disk_to_sds` `84aee00`). The only output-selection change is the claim-first ranking; intervening `qa_verify` changes are auditor-side and the `phase3_driver` change only validates/records the day timeout.
- The initial streamed results demonstrate that the diff detects both outcomes: DDBE 2019/2020 report zero changed rows with matching old hashes, while CRJN 2019 and BRTH 2018 report changed winner day-orientations. The full run was still in progress during review, so no claim is made that the station-year inventory is complete.
- No additional blocker, should-fix item, or nit was found in the claim-first ranking logic, fallback priority preservation, or ordinary selection-set comparison.

## Response

