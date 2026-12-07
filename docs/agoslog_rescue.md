# PRODUCT: EqServer system rescue (agoslog)

**Status:** complete, 2026-12-08. A first-order product of this project,
alongside the converted SDS archive and the raw-archive snapshot
(`docs/raw_snapshot.md`).

## What it is

`agoslog.earthsci.unimelb.edu.au` (internal 172.23.69.188, external
128.250.59.212, alias `uom.kelunji.net`) is the RHEL 6 virtual machine that ran
EqServer's ingest. It holds things that are not in the waveform archive and
would be lost when it, or the NFS share, is switched off:
- the event database;
- the automatic detector's history;
- an upload inbox of files that were never ingested;
- the triggered-event archive.

All copies were made read-only from agoslog or the NFS share, with no table
locks and nothing changed on the live server. Dan approved the database export
on 2026-12-05.

## Where it is

`/mnt/seiscomp_staging/eqserver_agoslog_rescue/` (Mediaflux staging share).

| Path | Size | Contents |
|---|---:|---|
| `database/eqsuite_catalogue_and_reference_2026-12-05.sql.gz` | 16 MB | MySQL `eqsuite`, all tables except the two big ones: **37,772 events, 53,639 locations**, 380,386 location-magnitudes, location arrivals, places, `site` (1,403 station rows), `response`, `triggers`, networks, IASPEI tables, Gecko health |
| `database/eqsuite_arrival_health_2026-12-05.sql.gz` | 769 MB | `arrival` (36.8 M automatic picks) and `health` (4.8 M station-health records) |
| `eqwatch_logs/eqwatch_log_2012-2026.tar.gz` | 613 MB | the detector's (eqwatch) monthly logs 2012 to 2026: every automatic pick, amplitude and "testing for event" decision |
| `SHA256SUMS_db_logs` | | checksums of the three files above; each passed `gzip -t`, and both dumps end with "Dump completed" |
| `dotin_mirror/` | 16 GB, 382,157 files | agoslog `/var/ftp/incoming/eqlogger/.in`: uploads **never ingested** into the archive (see below) |
| `trigarchive/` | 103 GB, 1,008,247 files | NFS `repository/trigarchive`: triggered-event waveforms by year (2001–2017) and station |

The database dump is plain SQL. Restore it with
`mysql eqsuite < <(zcat …sql.gz)` into MySQL/MariaDB; the tables are MyISAM.

## The never-ingested upload inbox: real, unconverted data

- **TRPU:** 184,341 one-minute files, 2016-02-24 to 2016-07-01, placed in
  August 2020. These fill about 9,800 minutes the archive lacks; most are
  1–2 h/day gaps, with 5–15 h/day around 2016-05-01..11 (filename-level
  estimate).
- **STBK:** 194,572 minute files plus 3,241 Gecko `.ss` settings files,
  2021-03-01 to 2021-07-14, placed in August 2021. **2021-06-11 to 07-13 (33
  full days) exist only here.**
- **To do:** convert these in the end-of-December cleanup sweep as an extra
  source for STBK 2021 and TRPU 2016, then compare and copy as usual.

## Deliberately not saved

- **`repository/mseed`** (1.8 TB): daily miniSEED written by the legacy
  EqConvert pipeline in 2019–20 (network `AB`, channels `DLZ/DLN/DLE`, `DHZ`),
  derived from the same raw files we converted. It includes 58 GB and 53 GB
  BEST/BRIG tarballs.
- **eqwatch `out_0`** (28 GB): about 617,000 relay copies of archived data.
- Website display and histogram images; the crustal velocity models and
  response templates (Dan: not needed).

## Facts about the host worth keeping

- **Inputs** (from Greg's email and the live port list):
  - FTP (vsftpd, port 21) for older EchoPros;
  - SeedLink pulls (`slinktool`, from IRIS, AusPASS and two others);
  - **the Kelunji Gecko hub on ports 58772–58776**;
  - USB drops into `/var/ftp/incoming/eqlogger/in`;
  - also a relay to IRIS (`miniseed2dmc`).
- **Still ingesting as of 2026-12-03:** 25 stations. Of these, 20 are
  Geoscience Australia (AU) stations and 4 are AUSiS (S1) schools; **LKHRT** is
  the only in-scope station. LKHRT's Gecko (serial 02000719, firmware 6.8,
  Telstra APN) sends to `data_server=hub.kelunji.net`, which resolves to
  103.27.33.157; agoslog's own hub is the only one LKHRT connects to.
- David Love was alerted on 2026-12-05 that EqServer is still receiving data.
