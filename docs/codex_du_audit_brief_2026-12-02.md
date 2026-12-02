# Codex brief — independent post-conversion audit of DU (2026-12-02)

**Asked by Dan.** DU conversion and promotion are complete: every in-scope DU
station-year is now in the long-term archive (LT). Before we call DU finished,
we want a sceptical, independent audit: **go back to the raw EqServer archive,
see what data actually exists, and check that LT holds it, correctly.** This is
long-running work: hours to a week is fine. Thoroughness matters more than
speed.

You are the reviewer, not the converter. The whole value of this audit is that
it does **not** reuse the conversion pipeline's logic. If it re-ran our
pipeline, it would reproduce our mistakes and call them correct.

## 1. Goals, in order

1. **Glaring errors.** Anything that slipped through and is plainly wrong in LT:
   - missing station-years, days or channels where EqServer has readable data;
   - samples in LT that exist in no source file (fabricated, shifted or
     flat-lined; the VW BEST 2018-03-30 stub case is the archetype, see §6);
   - wrong identity (network, station, location, channel, band code, rate);
   - time shifts;
   - duplicated or overlapping data inside an LT day-file;
   - samples outside their SDS day;
   - mixed stream IDs in one file.
2. **Potential problems.** Patterns that are not yet proven errors but could
   hide loss or corruption:
   - EqServer files the index excluded or never saw that contain unique data;
   - disk and telemetry copies that disagree, where LT followed the worse copy;
   - midnight and year-boundary handling;
   - recorder and rate transitions;
   - five-minute files;
   - PiesMo single-channel streams;
   - Echo/EchoPro channel naming;
   - triggered or accelerometer files leaking into continuous data;
   - clock drift;
   - truncated or CRC-damaged files.
3. **A recovery figure** per station-year and overall: the fraction of
   available, readable source data present unchanged in LT. Dan's target is
   more than 99% of available data. Report the distribution, not just the
   mean.

## 2. Independence: required

- **Do not use** the converter or its selection logic: `scan/phase3_driver.py`,
  `scan/coverage_planner.py`, `scan/lib/resolver.py`, `scan/lib/selection.py`,
  `disk_to_sds` (`suds_convert.py`, `write_sds`), or `scan/qa_verify.py`.
- **Do not trust the Level-1 index** as the list of what exists. The index
  (`~/station_dbs/*.db`, share `eqserver_station_dbs/du_final_2026-11-24/`) is
  pipeline output: it classified files as `wrong_station`, `single_channel`,
  `unparsed`, `.N.dmx` and so on. Enumerate source files yourself by walking
  `/mnt/eqserver_archive/shared/data/repository/archive/<STA>/continuous/`, at
  least for every sampled day. You may use the index to *find* candidate days
  quickly, but every conclusion must rest on your own enumeration.
- **Readers.**
  - miniSEED: obspy/libmseed read directly from the bytes (unzip `.ms.zip` in
    memory).
  - PC-SUDS: your own independent witness `scan/suds_witness.py` (merged from
    `codex-break` 07d6e91). Where a sampled day is decoded by both the witness
    and sudspy, report any disagreement; sudspy is shared with the converter,
    so it is a common-mode risk.
- **Time arithmetic:** exact integer nanoseconds, sample times
  t0 + round(i × 1e9 / rate) in rational arithmetic. Never compare with float
  tolerances that could hide a shifted sample.
- Your own existing tools from the earlier closing recovery audit
  (`~/codex_sandbox/du_closing_recovery/`) may be reused, but **that audit
  compared against authorised files and excluded unconverted stations**. This
  one must close both gaps: compare against everything on disk, and check LT,
  not staging.

## 3. Scope

- **Network DU only.** Stations with `include: true` and `target_network: DU`
  in `metadata/station_registry.yaml`, including the ones Dan moved into DU on
  2026-11-24: DNL3, DNL4, NNP3, PLY3, BNDL, RNDA2, GLNLG, BRSA.
  - WALM, BRAD, PEGU and PEGM went to **VW**, so they are out of scope here.
  - Also out of scope: S88M, RDK04/06, NAME and the 32 negligible directories
    (Dan's rulings).
- **Years 2012 onward** (Dan's floor; earlier-dated directories are bogus-date
  artefacts). Still report how much readable pre-2012-dated data exists per
  station, so the ruling can be revisited with numbers.
- **The promoted set.**
  - Derive it yourself from the DU queues' `convert_done.jsonl`,
    `promote_done.jsonl` and `held.jsonl` under `/mnt/seiscomp_staging/`. The
    queues are `eqserver_sweep_du_v1_s*`, `_du_v2_s*`, `_du_v2_rebuild_s0..s9`,
    `_w2_s*`, `_v3`, `_v3_r2`.
  - Never-promote runs: `_rebuild_s5`; s8's superseded DNL3/DNL4/NNP3/BNDL and
    s8's BRSA/PLY3; anything held `SUPERSEDED`.
  - The 6 `_rebuild_s4` station-years (ADE2 2023, GLN 2017, MPTV 2017–18,
    MVM1Y 2021, MYP 2014) were copied today by `seiscomp_server_uom`.
  - Cross-check the derived set against LT itself and against the ledger
    (`sds_staging_ledger`, `seiscomp_archive/<YEAR>/DU/<STA>.events.jsonl`). Any
    disagreement among the three is itself a finding.
- **LT layout:** `/mnt/seiscomp_archive/<YEAR>/DU/<STA>/<CHA>.D/<NET>.<STA>.<LOC>.<CHA>.D.<YEAR>.<DOY>`.
  Ignore renamed backups (`*.pre-eqserver-*`) except to note their existence.

## 4. Method (suggested; improve it if you see better)

1. **Full-coverage pass, cheap, every station-day.** From your own directory
   walk and file headers (record start/end per channel, no full decode where
   avoidable), build the union of source time coverage per channel per day.
   Compare it with LT per day-file coverage, also from headers. Flag:
   - day-channels where source coverage is much larger than LT's (loss
     candidates);
   - LT coverage with no source at all (foreign or fabricated candidates);
   - identity, rate or location anomalies.
2. **Deep value pass, sampled.**
   - Fully decode source and LT for a stratified random sample of station-days
     (by station, year, recorder type, disk/telemetry mix), plus **every**
     candidate flagged in step 1, plus targeted edge cases (§5).
   - For each LT sample, find it in a source file at the same exact time and
     rate with the same value. For each readable source sample, find it in LT.
   - Classify differences: missing, extra, value-differs, shifted (search
     ± a few samples and whole seconds), flat runs not in the source, and
     duplicates.
3. **Explain before you accuse.** For each discrepancy cluster, determine the
   cause from the raw files: a damaged file, two source copies disagreeing, a
   file outside the index, a boundary effect, a converter defect, or something
   else. A finding should say which.

## 5. Targeted cases to include

- **Five-minute files:** DAMM, NSTM (2025). NSTM has one known two-value sample,
  accepted; see rulings.
- **Mixed formats or cohorts:** TPSOP, TYHS-like mixed populations, CLV2
  (EchoPro EH\* at location 60 in the past, now 00), HMV1.
- **Clock drift:** LKHRT 2022–24, including 2023-10-27 (the auditor-artefact
  case Codex resolved on 2026-11-10).
- **`.pn.01` plain miniSEED:** GLDS and THS (SHZ/BHZ era split 2019-01-28).
- **PiesMo 2025 stations:** single-channel HHZ, location `0` in the headers,
  output at `00`.
- **The `<STA>.N.dmx` files** (181,740 excluded as wrong_station; HKER and
  CLV2 differed in our sample).
- **Overlap cohorts:** TPSOP, BLAT, LKHRT, LILH 2019 (earliest-start rule).
- **Midnight and New Year** days for a sample of stations.
- **Stations with both disk and telemetry**, especially where the telemetry is
  sparse and long. That is the VW BEST failure shape; check that DU never had
  it.
- **Year boundaries** between queues and releases (one station-year converted
  by v2.x, the next by a rebuild).

## 6. Known context, so you don't re-find it or mistake it for an error

- **VW BEST 2018-03-30:** a single long, flat telemetry stub outranked dense
  disk files because sources were ranked by generous reach rather than proven
  coverage. Fixed on 2026-12-02 (claim-first ranking) for VW/VX. **DU was
  converted with the reach-first ranking**, so check DU for the same failure
  shape: a sparse, long-reaching population winning over a dense one with
  different values. This is the highest-value specific check.
- **LT content that is not from EqServer:**
  - From 2025 onward, DU LT also contains live seedlink data.
  - Some earlier years had pre-existing DU data. The overlap rule was: staged
    supersedes when it has more data, and the old file is renamed.

  Samples in LT with no EqServer source are expected in those cases. Classify
  them using the ledger and file provenance; don't call them fabricated without
  checking.
- **Dan's rulings (accepted; report counts, not as defects):**
  - Location `00` everywhere.
  - Header channel names kept exactly as in the files.
  - Unreadable or damaged files skipped and named in the done records.
  - CRC-corrupt UTT/S88U minutes excluded.
  - NSTM 2025-08-21 00:11:00.000 two-value sample: the earlier trace's value is
    kept.
  - Timestamps converted as-is; no drift correction.
  - More than 99% recovery is the bar; tiny isolated losses get a note, not
    machinery.

## 7. Ground rules

- **Read-only** on `/mnt/eqserver_archive`, `/mnt/seiscomp_archive`,
  `/mnt/seiscomp_staging/seiscomp_archive`, the queues, the ledger, and this
  repo's code.
- **Write only to:**
  - your scripts: branch `codex-break`, commits prefixed `Codex: `;
  - working files on the VM: `~/codex_sandbox/du_audit/`;
  - bulky results: `/mnt/seiscomp_staging/codex_du_audit/`;
  - the report (below).
- **The VM is shared** with the VW/VX reconversion (6 conversions, 16 CPUs,
  62 GB). Use at most **4 processes**, run them under `nice -n 19` and
  `ionice -c3`, and keep the local disk under **20 GB**. If free disk on `/`
  drops below 45 GB, pause.
- **Resumable and incremental.** Write results as JSON lines as you go,
  checkpoint often, and survive SSH drops and share slowdowns (retry; don't
  abort the whole run).
- **Report:** `reviews/2026-12-0X_du_post_conversion_audit.md`.
  - Keep an **"Urgent"** section at the top, updated the moment you find a
    glaring error (anything that loses more than 1% of a station-year,
    fabricated or shifted data, or wrong identity in LT). Include enough
    evidence (paths, times, sample excerpts, a one-line reproduce command) that
    Claude can verify it in minutes.
  - Update a progress line at least every few hours: station-years audited out
    of the total, so far.
  - At the end:
    - headline recovery figures;
    - a per-station-year table;
    - findings ranked by severity, each with cause and evidence;
    - accepted-by-ruling items listed separately;
    - the method, an explicit independence statement, and limitations (what
      this audit could not see).

Verdict at the end: **DU-CLEAN**, **DU-CLEAN-WITH-NOTES**, or **DU-DEFECTS**
(with the list Claude must fix).
