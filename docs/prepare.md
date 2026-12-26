# Prepare

## Purpose

Turns one CFPB snapshot (the zip in `raw/` and its `.meta.json`) into the five sheet tables in
`data/sheets/`. The whole period is recounted from the snapshot every time, because CFPB edits old
complaints. Every number on the dashboard comes from here, so every definition below is the only one: the
tests recount them from raw rows with their own short queries.

## Location

- `src/prepare.py`: Python driver; `python -m src.prepare` prepares the snapshot in `raw/` into `data/sheets/`.
- `sql/*.sql`: every query as its own file, run by DuckDB; parameters are bound (`$name`) or come from
  temporary tables loaded from `config/settings.yaml` and `tests/reference/`, never pasted constants.
- Settings: `config/settings.yaml` (`period`, `months`, `compare`, `spikes`, `states`, `prepare`).
- Mapping tables: `tests/reference/` (`docs/reference.md`).

## API

| Name | Signature | What it does |
|---|---|---|
| `prepare` | `prepare(cfg, zip_path, meta, run_id, now, reference_dir=None, signals=False) -> dict[str, DataFrame]` | Unzips the one member into a temporary folder, runs the SQL, returns the five tables in the order of `sheets.tables`; the temporary folder is removed. `meta` = the dict of the snapshot's `.meta.json`; `now` = timezone-aware datetime written to `meta.written_at`; `reference_dir` defaults to `tests/reference/`. With `signals=True` returns `(tables, signals)`: the same tables plus the signal lines of `docs/refresh.md` ("Signals"; new names, then new spike days), made in the same connection by `sql/unmapped_names.sql` and `sql/spike_days.sql`. |
| `write_tables` | `write_tables(tables, out_dir)` | One CSV per table (`<name>.csv`) into `out_dir` (created if missing), overwriting. |
| `snapshot_date` | `snapshot_date(meta) -> date` | The UTC calendar day of `meta["last_modified"]` (an HTTP date). |
| `PrepareError` | exception | Every refusal below; nothing is written. |
| `main(argv=None) -> int` | `python -m src.prepare [--raw-dir D] [--out-dir D]` | Reads `raw/complaints.csv.zip` and its JSON (default `download.raw_dir`), run id = UTC `YYYYMMDDTHHMMSSZ`, writes into `prepare.sheets_dir`; prints one line per table `name: rows`; exit 1 with `prepare: <message>` on `PrepareError`. |

CSV rules (the writer copied from rideshare types columns by name, `docs/write.md`): comma-separated,
UTF-8, header row; every count column ends in `_n` and is an integer; every float column ends in `_sum`
and round-trips exactly (`float(repr(x)) == x`); `year` is an integer; everything else is text (`month` as
`YYYY-MM`, `period` as `2020` … or `now`, `in_now` as `yes` / `no`). A count over nothing is `0`, a sum over
nothing `0.0`, never empty. Rows sorted by the grain columns in table order (text by code point, numbers
numerically); `meta` keeps the fixed key order below.

## Refusals (`PrepareError`)

- The CSV lacks one of the 15 columns of `prepare.columns` (names exact).
- A complaint of a listed bank (since `period.first_month`) has a product with no row in `product_groups.csv`
  (neither exact nor `*`): the message names the products.
- A `Date received` or `Date sent to company` that is not `YYYY-MM-DD`.

## Definitions (constants from `config/settings.yaml`)

**Snapshot day** `S` = `snapshot_date(meta)`. Every age below is counted from `S`, never from the day of the
run, so a second run on the same snapshot gives the same numbers.

**Rows kept:** `Company` is a `company` of `banks.csv` and `Date received` ≥ `period.first_month`-01. A kept
complaint's `bank` is that row's `bank` (SunTrust and BB&T become Truist). Everything else is only counted
in `cleaning_log`.

Per kept complaint:

- `month` = `YYYY-MM` of `Date received`; `year` = its year.
- **Month status** (per month, from `S`): let `end` = the last day of the month. `closed` when
  `S − end ≥ months.closed_after_days` (100), else `complete` when `S − end ≥ months.complete_after_days` (30),
  else `recent`. The **last closed month** `L` = the latest month that is `closed`; the **last complete month**
  `C` = the latest month that is `closed` or `complete`. `in_now` = `yes` for the `months.now_months` (12) months
  ending with `L`, else `no`. Months after `L` are kept in `by_bank` (volumes) with their status.
- `product_group` = the `product_groups.csv` row of (product, sub-product) if there is one, else the product's
  `*` row. An empty sub-product is the empty string.
- `theme` = the `themes.csv` row of (product, issue, sub-issue), empty issue or sub-issue = empty string; no row →
  `prepare.unmapped_theme` (`Unmapped`).
- **Response** (`Company response to consumer`): `closed` = one of `Closed with explanation`, `Closed with
  monetary relief`, `Closed with non-monetary relief`, `Untimely response`; `money` = monetary relief;
  `nonmoney` = non-monetary relief; `relief` = money or nonmoney; `explanation`; `in_progress` = `In progress`;
  `no_response` = empty. The response values are in `prepare.responses`.
- `late` = `Timely response?` is `No`.
- `state` = `State` when it is one of `states.keep` (50 states + DC), else off the map (`no_state`).
- **Spike day** = (bank, date) inside one of the `spikes.excluded` ranges (bank by its short name, dates
  inclusive). Spike complaints stay in every count; they are only left out of the comparisons.
- **Comparable** = `closed`, its month `closed`, `product_group` not in `compare.not_compared_groups`
  (Credit reporting, Debt collection), not a spike day.

**Comparisons** (cell = `product_group` × `Issue` text (empty = empty string) × `year`, over comparable
complaints only):

- **Against the other banks** (`peer`): for a comparable complaint of bank B, `others` = comparable complaints
  of all other banks in the same cell. When `count(others) ≥ compare.min_cell_n` (30), the complaint is *in the
  peer comparison*: `peer_n` +1, `peer_money_n` +1 if money, `peer_relief_n` +1 if relief,
  `expected_peer_money_sum` += share of money among `others`, `expected_peer_relief_sum` += share of relief among
  `others`. Otherwise it is not in this comparison at all (log `no_peer_n`).
- **Against itself nationwide** (`own`): `own` = comparable complaints of the same bank in the same cell
  (including the complaint itself). When `count(own) ≥ compare.min_cell_n`, the complaint is in the own
  comparison: `own_n`, `own_money_n`, `own_relief_n`, `expected_own_money_sum`, `expected_own_relief_sum`
  likewise. Otherwise log `no_own_n`.

## Sheet tables

1. **`by_bank`**: grain `bank` × `product_group` × `theme` × `month`; also `year`, `month_status`, `in_now`.
   Columns in this order: `bank, product_group, theme, month, year, month_status, in_now, complaints_n,
   closed_n, relief_money_n, relief_nonmoney_n, explanation_n, late_n, in_progress_n, spike_n, peer_n,
   peer_money_n, peer_relief_n, expected_peer_money_sum, expected_peer_relief_sum`. Every kept complaint once.
   Only combinations that have complaints.
2. **`by_state`**: kept complaints of **closed** months with a `state`; grain `bank` × `state` ×
   `product_group` × `period`, where `period` = the year (`2020` …) and, for months with `in_now = yes`, also
   `now` (so a complaint of a `now` month is in two rows: its year and `now`). Columns: `bank, state,
   product_group, period, complaints_n, closed_n, relief_money_n, relief_nonmoney_n, own_n, own_money_n,
   own_relief_n, expected_own_money_sum, expected_own_relief_sum`.
3. **`banks`**: one row per `bank`: `bank, cfpb_names` (its `company` values joined with ` | ` in file
   order), `first_month, last_month` (of its kept complaints), `ended` (from `banks.csv`, empty if none).
4. **`cleaning_log`**: one row per month of every complaint in the CSV (all companies, all years): `month,
   arrived_n` (all rows of that month), `kept_n`, `dropped_other_company_n` (company not in `banks.csv`),
   `dropped_before_period_n` (listed bank, before `period.first_month`), and among kept: `no_state_n`,
   `no_response_n`, `in_progress_n`, `unmapped_n`, `spike_n`, `not_compared_n` (group in
   `compare.not_compared_groups`), `no_peer_n`, `no_own_n` (comparable but its cell too small). `arrived_n =
   kept_n + dropped_other_company_n + dropped_before_period_n` on every row. Sorted by month.
5. **`meta`**: two text columns `key, value`, rows in this order: `run_id`, `source` (`source.description`),
   `snapshot_url`, `snapshot_last_modified`, `snapshot_etag`, `snapshot_size`, `snapshot_day` (`S`, `YYYY-MM-DD`),
   `rows_in_snapshot`, `max_date_received` (over all rows), `last_closed_month` (`L`), `last_complete_month` (`C`),
   `now_from`, `now_to` (first and last `in_now` month), `unmapped_last_complete_n` (kept complaints of month `C`
   with theme `Unmapped`), `kept_last_complete_n` (kept complaints of month `C`), `written_at` (`now`, UTC ISO
   8601 with `Z`). Numbers are written as text.

## Decisions made while writing the code

- A date is good when it has 10 characters and parses as `YYYY-MM-DD`; an empty `Date received` or `Date sent to
  company` is bad, so refused. Checked over every row of the snapshot, before anything else is built.
- The marker of a product's default row (`*`) is `prepare.default_sub_product` in the settings.
- Empty CSV fields are read as `''`; `main` also exits 1 on a missing or unreadable file or meta JSON.
- `by_bank` and `by_state` rows are sorted by the grain columns in table order with DuckDB's binary text order.
- A bank with no kept complaints would get empty `first_month` / `last_month` in `banks`.
- `docs/sql.md` lists every query and the order they run in.
- Signals (`signals=True`): the spike thresholds are `spikes.find` (`window_days`, `multiple`, `min_complaints`); a
  median is written as Python `f"{m:g}"`. The signal queries read `kept` only, so the tables do not change.

## Example

```bash
.venv/bin/python -m src.download && .venv/bin/python -m src.prepare
# by_bank: 41246
# by_state: 35595
# banks: 16
# cleaning_log: 180
# meta: 16      (2026-11-11 snapshot, about 6 s on a laptop, verified)
```

## Dependencies and links

`src/settings.py`, DuckDB; reads what `src/download.py` wrote; its CSVs are read by `src/write.py` (copied
from rideshare) and checked by `tests/oracle.py` and `checks/full.py`.
