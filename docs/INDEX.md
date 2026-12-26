# Index

| Path | What it is |
|---|---|
| `README.md` | Public description: question, data, definitions, cleaning, findings, terms, roles |
| `LICENSE` | MIT |
| `config/settings.yaml` | Every threshold and constant |
| `src/__init__.py` | Empty; makes `src/` one package (`python -m src.download`) |
| `src/settings.py` | `load()`, reads `config/settings.yaml` (copied from nyc-rideshare-analysis) |
| `src/download.py` | Fetches the whole CFPB archive into `raw/` with size and `etag` checks; `docs/download.md` |
| `docs/download.md` | Downloader contract: steps, answers of the host, retries |
| `docs/data-notes.md` | Facts measured on the snapshot; why the definitions are what they are |
| `tests/__init__.py`, `checks/__init__.py` | Empty package files |
| `tests/conftest.py` | Scripted fake archive host for the tests; no real network |
| `tests/test_download.py` | Contract tests for the downloader |
| `src/prepare.py` | Snapshot -> the five sheet tables; `python -m src.prepare`; `docs/prepare.md` |
| `sql/*.sql` | The 14 prepare queries, one per file (reference tables, scan, months, kept complaints, comparisons, the five outputs); `docs/sql.md` |
| `sql/unmapped_names.sql` | Signal query: new names (product, issue, sub-issue with the theme `Unmapped`) from `kept`; `docs/sql.md`, `docs/refresh.md` |
| `sql/spike_days.sql` | Signal query: new spike days by the `spikes.find` rule from `kept`; `docs/sql.md`, `docs/refresh.md` |
| `docs/sql.md` | What each SQL file needs and makes, run order, open decisions |
| `docs/prepare.md` | Prepare contract: definitions, comparisons, the five sheet tables |
| `tests/oracle.py` | Independent pandas recount of the five tables from raw rows |
| `tests/test_prepare.py` | Contract tests for prepare on the sample and on hand-made cells |
| `tests/fixtures/make_sample.py` | Builds the sample `tests/fixtures/raw/` from the real snapshot by a fixed rule |
| `tests/fixtures/raw/` | The sample: 6 738 real complaints and the snapshot's JSON |
| `tests/fixtures/__init__.py` | Empty package file |
| `docs/tests.md` | Every test file and how the tests are run |
| `src/write.py` | Sheet tables -> Google Sheet through hidden drafts and one atomic switch (copied from rideshare); `docs/write.md` |
| `docs/write.md` | Sheet writer contract |
| `tests/fake_sheets.py` | Fake Google Sheet for the writer tests (copied from rideshare) |
| `tests/test_write.py` | Contract tests for the sheet writer |
| `tests/reference/` | Mapping tables (product groups, themes, banks); `docs/reference.md` |
| `checks/runner_probe.py` | One-off measurement on a GitHub runner: download, unzip, CSV read, disk, memory |
| `.github/workflows/probe.yml` | Button-only run of `checks/runner_probe.py` |
| `docs/reference.md` | What each mapping table holds and the rules behind it |
| `docs/refresh.md` | Weekly run contract |
| `src/refresh.py` | The weekly run: snapshot into a temporary folder, checks against the previous meta, prepare with signals, recount as a process, write only with `GOOGLE_KEY_FILE`; frame copied from nyc-rideshare-analysis; `docs/refresh.md` |
| `tests/fixtures/make_broken.py` | Builds the substituted snapshots of `tests/fixtures/broken/` from the sample and `raw/` of 2026-11-11 |
| `tests/fixtures/broken/` | Substituted snapshots for the button and the refresh tests: one folder per case (zip, its JSON, `previous_meta.csv`, `today.txt`) |
| `checks/full.py` | Whole-snapshot recount (pandas, streamed) against `data/sheets/`; report `checks/full-report.txt` with the three control slices |
| `checks/sheet_live.py` | Writer guarantees on the real TEST Google Sheet, incl. draft removal; report `checks/sheet-live-report.txt` |
| `.claude/check.sh` | Test runner (copied from nyc-rideshare-analysis) |
