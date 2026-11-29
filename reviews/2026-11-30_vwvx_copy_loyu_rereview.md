# Review: VW/VX copy-step fixes, LOYU surface channel, and adjustable day timeout  (2026-11-30, reviewer: Codex)

## Verdict
FIX-THEN-PROCEED.

The VW/VX conversion may continue. The comparator and most of the copy bookkeeping are now sound, and the LOYU conversion itself preserved the surface-sensor samples exactly. Two focused fixes remain before the affected data is promoted: close the live-LT check-to-write race, and make the auditor correctly validate LOYU's selected channel 4 and its previous-day tail. These require deterministic regressions and one LOYU proof day, not another conversion campaign.

If time is critical, promotion of pre-live years may proceed only under an explicit single-writer guarantee that those LT paths are immutable. Hold live 2025–26 files and LOYU until the fixes below are cleared.

## Findings

### F1 — blocker — LT can change after its hash check and still be overwritten
- Where: `../sds_staging_ledger/apply.py:171-213`, `../sds_staging_ledger/apply.py:441-450`, especially `cp_atomic` at lines 94-106
- Status: verified
- Scenario: `verdict_action` hashes LT and approves `write` or `superset`, then mutation happens later. For `write`, a live process can create the formerly absent LT path before `cp_atomic`; `os.replace` then overwrites that new file. For `superset`, live SeedLink can append samples after the approved hash but before line 443; the changed file is renamed to the backup without its hash being revalidated, and staging replaces it. The newly arrived LT samples are then absent from the active archive even though the ledger records the older approved hash. This is the no-clobber/revalidate part of the prior F3; the interruption recovery work did not close it.
- Smallest fix or check: use a no-clobber atomic install for `write`. For `superset`, either quiesce/lock the live writer for the day-file or rename first and verify the backup still has the approved LT hash before installing staging; on mismatch, restore the backup and hold. Add deterministic tests that create/change LT between `verdict_action` and installation. No waveform rerun is needed.

### F2 — blocker — LOYU's auditor cannot yet clear the new surface stream
- Where: `scan/qa_verify.py:154-197`, `scan/qa_verify.py:214-234`, `scan/qa_verify.py:842-888`, `scan/qa_verify.py:1017-1026`; evidence `~/v3_test/loyup/LOYU.2017/audit_2017-03-15.json` and `sel.sqlite` on the staging VM
- Status: verified
- Scenario: the real 2017-03-15 proof converted `VW.LOYU.10.HHZ`, but the audit verdict is `finding`, not clean. It reports 179.8 seconds of phantom channel-4 data, a topology break, channel 4 as unselected duplicate telemetry, and location 10 as an identity mismatch. All four are auditor artefacts:
  - the selected previous-day file is named `2017-03-14 2358 57 LOYU_004.mseed` and runs to 00:02:59.995, but `query_boundary_tail` only asks for files named 23:59 or a 23-hour bundle;
  - `split_populations` classifies the selected per-channel `004` population as `extra` whenever three-channel disk data exists, rather than using the component decisions;
  - the identity check permits only the registry's base location 00, not the plan-approved rename target 10.

  The output is not corrupt. The audit compared 16,869,791 channel-4 samples with zero bad values. I separately decoded the previous-day file and compared its 36,000 post-midnight samples with output: all 36,000 were present at the exact stated times with identical values. Together these cover the whole 16,905,746-sample surface output, including the reported 35,955-sample phantom interval. The three borehole channels also compared cleanly for the full day.
- Smallest fix or check: make the audit's expected source view selection-decision-aware for renamed orientations, read every selected previous-day decision intersecting the day rather than guessing from `23:59`, and include plan rename locations in the allowed output identities. Add a regression for a selected 23:58 channel-4 file crossing midnight, then rerun this one LOYU proof day. Do not reconvert the archive.

### F3 — should-fix — The timeout override accepts zero/invalid values and is absent from provenance
- Where: `scan/phase3_driver.py:1425-1438`
- Status: verified
- Scenario: the default remains 600 seconds and the intended larger integer works. However, `0` silently disables the alarm, while a negative or non-integer value fails inside a worker. The actual override is not recorded in the run manifest, so a later reviewer cannot distinguish a normal run from a deliberately extended one.
- Smallest fix or check: parse once at startup, require a positive integer, and record the effective day timeout in the run manifest. This is not a conversion blocker for the stated positive override.

## Checked and found OK

- Comparator F1 is closed. At `6bc289a`, staging is decoded and validated before LT existence is considered. The supplied 26 tests passed from the exact reviewed checkout, including all five absent-LT regressions. The file's SHA-256 is exactly `c18f0a3bbc5b3f9daa2e4db811f146a7059ce911f40b6db20004848a1b483ddf`.
- Prior copy findings F2, F4 and F5 are closed. `identical` requires present, unchanged LT bytes; the promoter checks the inventory in both directions and at recorded sizes; verdict paths must exactly match it; duplicate paths and the wrong comparator are refused.
- The supplied 17 ledger verdict tests and ten promoter tests passed. In the single-writer case, the tested crash states after backup rename, after install, and before the promotion marker recover idempotently, and a partial commit is not recorded as promoted. I found no irreversible single-writer crash window. The remaining issue is the concurrent LT mutation in F1; a crash after the old LT rename can also leave the active path absent until retry, although the backup remains recoverable.
- LOYU's conversion-side follow-up at `96c8516` is necessary and correct: the renamed `10.HHZ` trace retains source orientation 4 for matching the selection decisions. The selection contains 352 orientation-4 decisions on the proof day, and the run wrote the surface stream with no read error.
- The `rename_channels` mapping is applied before the converter's identity-collision check. LOYU's plan maps only exact `HH4` to `10.HHZ`, leaving `HH1`, `HH2` and the borehole `HHZ` at location 00.
- Adding orientation 4 globally has no current archive blast radius beyond LOYU. I read all 59 fresh VW/VX station databases and all 85 current DU databases: only `VW.LOYU` contains a channel suffix ending in 4 (134,742 `004` rows). The other RT130 stations also have none. A future station with channel 4 would now be accepted instead of blocked, so a plan-local allowlist would be cleaner, but this does not block the present, fully censused scope.
- The physical interpretation “surface sensor at location 10” is Dan's explicit station-identity ruling. The code and source headers establish the channel-4 mapping; the repository has no independent StationXML entry for LOYU that could establish the sensor's physical placement.
- `PHASE3_DAY_TIMEOUT_S` leaves the 600-second default unchanged and affects only failure timing, not sample selection or conversion semantics.

## Response

