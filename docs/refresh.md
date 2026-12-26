# Refresh (the weekly scheduled run)

## Purpose

Once a week on GitHub (and by a button) downloads the CFPB snapshot, checks it against the previous committed one,
prepares the five sheet tables, recounts them independently, and, only with a key, writes them to the Google
Sheet; only a scheduled live write is kept in `data/sheets/` and committed. Any failed check → nothing is written,
kept or committed and the run is red (GitHub sends an e-mail). New names and new spike days do not make the run
red: they are signals.
Frame copied from rideshare (`src/refresh.py`, `.github/workflows/refresh.yml`); the work inside
is new.

## Location

- `src/refresh.py`: `run(cfg, today, *, target, write_enabled, case=None, deps=None) -> Result`;
  CLI `python -m src.refresh [--case NAME] [--target test|live]` (default `test`).
- `src/prepare.py`: `prepare(..., signals=True)` also returns the signal lines; `sql/unmapped_names.sql`,
  `sql/spike_days.sql` read `kept` (which carries `sub_issue` and `day` for them).
- `tests/fixtures/broken/<case>/`: substituted snapshots for the button, built by `tests/fixtures/make_broken.py`.
- `.github/workflows/refresh.yml`: the button and (after acceptance) the schedule. It lives in the private working
  repository only; a published snapshot does not carry it.

## API

| Name | What it does |
|---|---|
| `RefreshError` | Every red outcome; the CLI prints `refresh: <message>` to stderr and exits 1. |
| `Result` | dataclass: `state` (`"nothing_new"`, `"dry_run"`, `"written"`), `message` (str), `signals` (list of str). |
| `stale(snapshot_day, today, cfg) -> str or None` | `None` when `today − snapshot_day ≤ checks.max_snapshot_age_days`; otherwise one line starting `freshness:` and naming both dates and the age. |
| `check_snapshot(meta_now, tables, meta_before, cfg, today) -> list[str]` | Problems, empty = fine, see "Checks". `meta_now` = the snapshot JSON (`last_modified`, …); `tables` = the prepared tables (pandas, as `prepare` returns them); `meta_before` = the previous committed `meta` as a `{key: value}` dict of strings, or `None`. |
| `run(...)` | The steps below. `deps` replaces the outside world in tests: `fetch` (default `src.download.fetch`), `open_book` (`src.write.open_book`), `write` (`src.write.write`). |

## Checks (`check_snapshot`; thresholds in `config/settings.yaml`, `checks`)

Each problem is one line that starts with the name of its check:

1. `freshness:` `stale(snapshot day, today)`; snapshot day = `prepare.snapshot_date(meta_now)`.
2. `rows:` `rows_in_snapshot < previous rows_in_snapshot × (1 − max_rows_drop_share)`.
3. `last complaint:` `max_date_received` earlier than the previous one, or `snapshot day − max_date_received >
   max_last_complaint_age_days`.
4. `every bank:` a `bank` of `tests/reference/banks.csv` whose rows all have an empty `ended` has no complaints
   (`complaints_n` sum 0 or no row) in `by_bank` for `meta.last_complete_month`; one line per missing bank. Counted
   by bank, not by company row (Truist and U.S. Bank have several companies).
5. `unmapped:` `unmapped_last_complete_n / kept_last_complete_n > max_unmapped_share` (last complete month).

Without `meta_before` (the first snapshot) checks 2 and the first half of 3 are skipped; the message of the run
says "first snapshot". A missing column, an unknown product and an unreadable zip are refused earlier by prepare
(`PrepareError` → `RefreshError` with prepare's message: `cannot read …`, `the CSV lacks columns …`, `products
with no row …`).

## Signals (made by prepare from `kept`)

- **New names:** every (product, issue, sub-issue) of `kept` with the theme `prepare.unmapped_theme`, sorted:
  `new name: <product> | <issue> | <sub-issue>` (no count: the line must not change every week).
- **New spike days:** a (bank, day) from `period.first_month` + `spikes.find.window_days` days on, with more than
  `spikes.find.multiple` × the median of the bank's daily counts over the `window_days` days before it (days
  without complaints count as 0) and at least `spikes.find.min_complaints` complaints, **not** inside a
  `spikes.excluded` range: `new spike day: <bank> <YYYY-MM-DD> (<n>, median <m>)`, `<m>` written as Python
  `f"{m:g}"` (1, 11, 0, 2.5). On the 2026-11-11 snapshot
  without the excluded list the rule finds exactly the 22 days of `docs/data-notes.md`; with it, none.

Order: the new names (sorted), then the spike days (sorted by bank, then day).

Signals never change the numbers: a new name shows as `Unmapped`, a new spike day stays in the comparisons until
it is added to the settings by hand.

## Steps of `run`

1. **Snapshot.** `case` given → it must be a folder of `refresh.broken_dir` (else `RefreshError` before any work),
   and `target` must be `test` (else `RefreshError`). The snapshot = that folder's zip and `.meta.json`; the previous
   state = its `previous_meta.csv`; `today` = its `today.txt` (the argument is ignored). No `case` → `fetch` with a
   copy of the settings whose `download.raw_dir` is a new temporary folder (the repository's `raw/` is never
   touched); the previous state = the committed `<prepare.sheets_dir>/meta.csv` (absent = first snapshot).
2. **Nothing new:** no `case`, a previous state exists and its `snapshot_etag` equals the snapshot's etag →
   `Result("nothing_new")` after the freshness check (stale → red).
3. **Prepare** with `signals=True` (`run_id` = UTC `YYYYMMDDTHHMMSSZ`) into a temporary folder;
   `check_snapshot`; any problem → `RefreshError` listing them all, joined by `; `.
4. **Recount** in a separate process (`sys.executable`, working folder = the repository root): `<python> -m checks.full --raw-dir <the snapshot's folder> --sheets-dir
   <the temporary tables> --report <a temporary file>`; exit not 0 → `RefreshError` with the report's last line.
5. **Signals** go into `Result.signals` and are printed; when `write_enabled` and the state is `written`, and the
   environment variable `SIGNALS_FILE` is set, into that file, one line each (not created when there are none).
6. **Write:** `write_enabled` false → `Result("dry_run")`. True → `write.read_tables(cfg, <temporary tables>)`,
   `open_book(cfg, target)`, `write(book, tables, cfg, run_id)` → `Result("written")`; a `WriteError` →
   `RefreshError`.
7. **Keep:** only `written` + target `live` + no `case`: the temporary tables replace
   `<prepare.sheets_dir>/*.csv` and the report replaces `checks.full.REPORT`. Any other outcome leaves the
   repository as it was.

The CLI passes UTC today and sets `write_enabled` **only** when the environment variable `GOOGLE_KEY_FILE` is set
and names an existing file. The fallback key path of the settings (for a local run) never enables writing here.
It prints `result.message`, each signal, and as its last line `refresh-result state=<state> signals=<number>`.

## The workflow (`.github/workflows/refresh.yml`, working repository only)

- Triggers: `workflow_dispatch` with input `case` (free text, empty = the real snapshot); since the tester's
  acceptance also `schedule` on Friday 06:23 UTC (rideshare Wednesday, King Saturday; one Google robot).
- Target: a button run always `test`; the schedule `live`. `GOOGLE_KEY_FILE` is exported (key from secret
  `GOOGLE_SHEETS_KEY` into `$RUNNER_TEMP/key.json`) only when the secret is set **and** (a button run, or a
  scheduled run with repository variable `LIVE_WRITE` = `on`). The key goes in first; `LIVE_WRITE` is switched on
  after a test run. Rollback = `LIVE_WRITE` `off` and the previous sheet version from Google's history.
- `concurrency: { group: refresh, cancel-in-progress: false }`; `permissions: contents: write, issues: write`;
  the refresh step runs under `/usr/bin/time -v` (peak memory in the log).
- Commit (as `github-actions[bot]`): only a scheduled run with state `written`, and no `case`: `data/sheets/` and
  `checks/full-report.txt`; on a rejected push, fetch, rebase, push once more.
- Signals: when the signals file exists and no `case`: label `refresh-signals` is created if missing; the open
  issue with that label has the same lines → nothing; different or none open → the open one is closed and a new
  one is created (title "Refresh signals <date>"): GitHub emails on a new issue, not on an edited one.
  Whether that e-mail arrives is checked on the first run with the key.

## Example

```bash
.venv/bin/python -m src.refresh --case one_new_sub_issue   # locally: no GOOGLE_KEY_FILE -> dry run, repo untouched
.venv/bin/python -m tests.fixtures.make_broken             # rebuild the substituted snapshots (needs raw/ of 2026-11-11)
```

## Dependencies and links

`src.download`, `src.prepare`, `src.write`, `checks.full` (as a process), `tests/oracle.py` (through
`checks.full`).
