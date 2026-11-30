# Review: fixes to the VW/VX copy step, LOYU audit, and day timeout  (2026-11-30, reviewer: Codex)

## Verdict
PROCEED.

Run `compare_lt` and promote the completed **pre-2025** VW/VX station-years, with one promoter and the new live-year hold left at its default of 2025. Do not promote 2025–26 through this procedure. No conversion rerun or additional waveform campaign is required.

## Findings

No blockers found.

### F1 — should-fix — Mediaflux hard-link support is not established, and the fallback is not atomic
- Where: `../sds_staging_ledger/apply.py:109-135`; dev1 `/mnt/seiscomp_archive`
- Status: verified
- Scenario: dev1 mounts the archive through SMB 3.1.1/CIFS with `nounix,mapposix`. The Linux CIFS client supports hard links in general, but neither those mount options nor the server's read-only file information proves that this Mediaflux endpoint accepts `link(2)`. Only an actual link operation can answer that. I did not create one because this review is read-only and LT writes are operator-only. If Mediaflux rejects the link, `cp_noclobber` uses an existence check followed by `os.replace`; a destination can still appear between those two calls. The code itself labels that fallback “not closed.” This does not block the proposed run: all live years are held, pre-2025 LT paths are immutable, and the protocol has one writer. It would become unsafe if the live hold were disabled or another writer touched an old path.
- Smallest fix or check: add an operator-run hard-link check beside the existing dev1 write preflight and record whether it succeeds. Prefer making unsupported hard links fail closed instead of using the racy fallback. The client capability is documented by the [Linux CIFS documentation](https://docs.kernel.org/admin-guide/cifs/usage.html), but server support still needs the mount-level check.

### F2 — should-fix — The live-year hold is the critical safety boundary but has no regression
- Where: `scan/run_production_promote.py` at `4f01e29`, argument around lines 214-218 and gate around lines 327-335; `scan/test_promote_verdicts.py`
- Status: verified
- Scenario: the implementation correctly holds every verdict-mode station-year from 2025 onward by default, before comparison or application. However, the ten promoter tests are unchanged and do not exercise this new main-path gate. The handoff also retains an older sentence saying a 2025–26 superset “may replace” LT, whereas the new rule holds all such years. A future invocation with `--live-from-year 0`, or an operator following the older sentence, would reopen the concurrent-writer case.
- Smallest fix or check: add one promoter regression proving that a 2025 unit is written to `held.jsonl` without invoking `apply.py`, and that a 2024 unit proceeds. Make the handoff state only the current rule: all 2025–26 units are held pending the separate union procedure. This does not block the explicitly pre-2025 promotion.

## Checked and found OK

- The original copy race is closed for the proposed pre-2025, single-writer run. A `write` uses atomic no-clobber installation when hard links work. A `superset` first renames LT to its preserved backup, hashes those moved bytes, restores and holds if they differ from the approved hash, then installs staging. The injected changed-LT test exercises the relevant interval.
- All 20 verdict-mode ledger tests passed locally from `26fa890`, including no-clobber, changed-LT restoration, interruption recovery, comparator pinning, and non-zero exit on holds.
- The hard-link operation is atomic when supported. The remaining fallback caveat is bounded by the default live-year hold and the single-writer rule; it is not a reason to delay immutable historical years.
- The LOYU auditor fix at `729b66c` selects source files independently from `component_decision` windows intersecting the day. It includes the selected 2017-03-14 23:58 channel-4 file, rather than guessing that only a file named 23:59 can cross midnight, and it treats location 10 as allowed by the reviewed plan.
- The real LOYU 2017-03-15 audit at `~/v3_test/loyup/LOYU.2017/audit2.json` is internally consistent and clean: verdict `ok`, no findings, no read errors, and 68,745,746 compared samples with zero bad. Channels 1, 2 and Z each have 17,280,000 exact samples; channel 4 has 16,905,746 exact samples, with source and output coverage both 84,528.73 seconds and no missing, selection-loss or phantom interval.
- The selection-aware reader currently admits whole selected files rather than clipping their samples to each decision window. That can conservatively produce a false missing interval for a partially authorised file, but it cannot make missing converted samples pass. It does not affect the clean LOYU proof.
- The full header/naming suite passed with the reviewed code, including the LOYU channel-4 rename and auditor orientation recognition.
- The day timeout is now validated once as a positive whole number before conversion and its effective value is stored as `eqserver.day_timeout_s` in the run manifest. The default remains 600 seconds.
- The comparator is byte-for-byte unchanged from `6bc289a`; its SHA-256 remains `c18f0a3bbc5b3f9daa2e4db811f146a7059ce911f40b6db20004848a1b483ddf`.

## Response

## Session handoff before software update

- Codex session ID: `01a14756-53eb-75a0-a8c3-a9bae0e54962`
- Resume from this repository with:

  ```bash
  cd /Users/DSAND/projects/SubSurfObs/eqserver_2_seiscomp
  codex resume 01a14756-53eb-75a0-a8c3-a9bae0e54962
  ```

- Repository branch at handoff: `du-release-v2.5`; current HEAD `f1b6b5b` (Claude committed the comparison launcher, acceptance tooling and updated `STATUS.md` while this handoff was being written).
- The review itself is committed at `61acd60`. The only remaining Codex change is this uncommitted session-handoff addition to that review file.
- Last decision: **PROCEED** with comparison and promotion of completed pre-2025 VW/VX station-years, using one promoter and leaving the default 2025 live-year hold enabled. Do not promote 2025–26 through this procedure.
- No production data, code, queue state or long-term archive file was changed. All VM/dev1 access in this review was read-only.
- Non-blocking follow-ups: operator-approved hard-link capability check during the existing dev1 preflight; preferably fail closed when hard links are unsupported; add a 2025-held/2024-proceeds promoter regression; remove the superseded handoff sentence suggesting a 2025–26 superset may be promoted.
- Existing unrelated untracked paths (`.claude/`, `docs/codex_brief_identity_fixes_2026-10-31.md`, `handoffs/disk_to_sds/2026-10-22_oz-korum-suds-ingest/`, `notebooks/`) were not touched.

