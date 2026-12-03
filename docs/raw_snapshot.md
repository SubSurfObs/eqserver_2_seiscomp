# PRODUCT: EqServer raw-archive snapshot (thin sample of original files)

**Status:** complete and checksum-verified, 2026-12-02. First-order product of
this project, alongside the converted SDS archive.

## What it is

A small, self-describing sample of the **original, unconverted EqServer files**,
kept so that the information only the originals carry survives EqServer's
decommission (about January 2027). That information includes PC-SUDS headers,
Gecko `.ss` settings snapshots, recorder state-of-health logs, original file
naming and packaging.

- **Waveform:** for every in-scope station (registry `include: true`), every day
  from 2012 onward and every recorder type present that day, **one original
  file**. The disk copy is preferred over telemetry; the file nearest 12:00 is
  taken (ties broken by path). Files are byte-for-byte copies, never converted.
- **Metadata / ancillary:** **every** file of these kinds for those stations,
  not a sample:
  - Gecko `.ss` settings snapshots, including the several-per-day ones written
    when a recorder misbehaved;
  - gzipped settings (`.ss.gz`, TPSOP);
  - state-of-health (`.soh`: HMV1, HODL);
  - `.csv` / `.dat` / `.ka2` logs.
- **Not included:**
  - rsync temporary files, garbled names, unparsed waveform (`.msd`, unknown
    `.zip`);
  - pre-2012 bogus-date directories;
  - stations outside the conversion scope.

## Where it is

`/mnt/seiscomp_staging/eqserver_raw_snapshot/` (Mediaflux staging share
`proj-6700_seiscomp_staging-1128.4.1649`; soft-delete and offsite-replicated).

| File | Size (bytes) | Contents |
|---|---:|---|
| `eqserver_raw_snapshot_VW.tar` | 5,986,529,280 | 45 stations: 112,618 waveform files (4.51 GB) + 414,528 metadata files (0.90 GB) |
| `eqserver_raw_snapshot_DU.tar` | 2,013,378,560 | 70 stations: 75,820 waveform files (1.89 GB) + 3,656 metadata files |
| `eqserver_raw_snapshot_VX.tar` | 303,155,200 | 18 stations: 5,193 waveform files (0.29 GB); no metadata files exist |
| `SHA256SUMS` | | sha256 of the three tarballs; `verify.txt` = all OK on the share |
| `plan2.tsv` | 86,740,671 | the selection: one row per file (network, station, kind, date, recorder, source, original path, size) |
| `plan2_summary.json` | | per-network counts and sizes |

**Total: 8,303,063,040 bytes (8.3 GB, 7.7 GiB) in three tarballs**:
133 stations, 611,815 files (193,631 waveform + 418,184 metadata).

Inside each tarball, files keep their original archive path:
`<NET>/<STA>/continuous/<YEAR>/<MONTH>/<DAY>/<original name>`. Each tarball also
holds `<NET>/MANIFEST.tsv`, with one row per file: original archive path,
snapshot path, size, sha256 (verified at copy time), kind, date, recorder and
source (disk/telemetry).

## How it was made (reproducible)

`scan/raw_snapshot.py` (eqserver branch `du-release-v2.5`, commit after
f3d7ad8 that added the ancillary file types). It selects from the Level-1
indexes (`~/station_dbs`, share `eqserver_station_dbs/vwvx_2026-11-19` and
`du_final_2026-11-24`); it does not re-walk the archive.

    python3 scan/raw_snapshot.py --registry metadata/station_registry.yaml --plan-tsv plan2.tsv
    python3 scan/raw_snapshot.py --registry metadata/station_registry.yaml --plan-tsv plan2.tsv --copy-to OUT
    (cd OUT && tar -cf eqserver_raw_snapshot_<NET>.tar <NET>)

It is read-only on EqServer. Every copy is sha256-checked against its source.

## Known limits

- The snapshot reflects EqServer **as indexed** (VW/VX indexes 2026-11-19, DU
  2026-11-24). EqServer is still receiving data, at LKHRT. A final top-up near
  switch-off should add the newest days.
- Files the index never classified as waveform or metadata are not sampled. The
  2026-12-02 census of those is in the commit message of the ancillary-types
  change.
- "One file per day" means one per station, day and recorder type, so a day
  with two recorder types has two.

## Possible next steps (Dan, open)

- Zenodo deposit (considering restricted access for DU citizen-science
  stations).
- A copy on long-term storage beside the SDS archive.
