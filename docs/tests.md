# Tests

## Purpose

What each test file checks and how to run them. The tests are written before the code; the
code author may not change them.

## Location and files

| File | What it checks |
|---|---|
| `tests/conftest.py` | Fake archive host (scripted answers, `ETag`, changes mid-download); no real network |
| `tests/test_download.py` | Every rule of `docs/download.md` (32 tests) |
| `tests/oracle.py` | Not tests: the independent pandas recount of `docs/prepare.md`, used by the prepare tests and `checks/full.py` |
| `tests/test_prepare.py` | Prepare against the recount on the sample; slices by short direct counts (all, one bank, one group, one month, one state, bank × group × theme); month status and `now` from the snapshot day, the exact 100-day edge; peer and own expected shares on hand-made cells with known answers; refusals; CSV rules; CLI |
| `tests/fake_sheets.py`, `tests/test_write.py` | The writer against a fake Google Sheet (copied from rideshare, this project's tables) |
| `checks/full.py` | Not a test: after `python -m src.prepare`, recounts the whole snapshot with `tests/oracle.py` (CSV streamed in 500 000-row chunks) and compares every cell; `.venv/bin/python -m checks.full` |
| `checks/sheet_live.py` | Not a test: the writer on the real TEST sheet, by hand (`SHEET_ID_TEST=<id> .venv/bin/python -m checks.sheet_live`) |
| `tests/fixtures/make_sample.py` | Builds `tests/fixtures/raw/` from `raw/` (fixed rule, real rows only) |
| `tests/test_signals.py` | Prepare's signals: tables unchanged by the flag, new-name lines on the substituted snapshots, the spike rule on a hand-made snapshot with known days |
| `tests/test_refresh.py` | The weekly run (`docs/refresh.md`): every substituted snapshot red or green naming its one check, dry run and test write keep nothing, live write keeps tables and report, temporary download folder, CLI key rule |
| `tests/fixtures/make_broken.py`, `tests/fixtures/broken/` | The substituted snapshots: the sample + 5 real TD Bank complaints of 2026-09, one change each, own previous meta and run day |
| `tests/reference/` | The mapping tables; the tests read the same files as prepare |

`compare.min_cell_n` is 3 in the prepare tests (30 in the settings), so the sample has comparisons.

## How to run

```bash
.claude/check.sh                       # all tests, in the working folder
.venv/bin/python -m tests.fixtures.make_sample   # rebuild the sample after a new snapshot
.venv/bin/python -m tests.fixtures.make_broken   # rebuild the substituted snapshots
```

## How the tests were checked

The prepare tests were first run against a stand-in built from `tests/oracle.py` (all green, then removed); the
hand-made cells pin the comparison arithmetic independently of the recount. Downloader checks were each removed
from the code once on purpose, and the tests caught every one.
