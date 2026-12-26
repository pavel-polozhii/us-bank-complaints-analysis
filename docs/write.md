# Write to the Google Sheet

Copied as is from `nyc-rideshare-analysis` (`src/write.py`, `tests/fake_sheets.py`, this description). Only the sample tables in `tests/test_write.py` and the table names below
are this project's. The column-type rule works here because every count of `docs/prepare.md` ends in `_n` and every
float in `_sum`; the rideshare names left in `COUNT_COLUMNS` (`trips`, `hour`, …) do not occur here and are harmless.

## Purpose

Puts the five sheet tables from `data/sheets/` into a Google Sheet so that a reader (the Tableau
dashboard) never sees a half-written state: everything is first written to hidden draft tabs, checked,
and then switched into the working tabs by one `batchUpdate`, which Google applies entirely or not at
all. A failure before that request leaves the working tabs exactly as they were.

## Location

- `src/write.py`; CLI `python -m src.write --target test|live [--sheets-dir DIR]`.
- Uses `gspread` (pinned) only for authentication and raw calls on a `gspread.Spreadsheet`:
  `worksheets()`, `add_worksheet(title, rows, cols)`, `values_update(range, params, body)`,
  `values_get(range, params)`, `batch_update(body)`. Tests pass a fake object with the same methods.

## API

| Name | Signature | What it does |
|---|---|---|
| `WriteError` | exception | Every refusal below. |
| `read_tables` | `read_tables(cfg, sheets_dir=None) -> dict[str, list[list]]` | Reads the five CSVs written by `src.prepare` (`prepare.sheets_dir` by default) into rows: header row first; values typed: counts `int`, sums and `lon`/`lat` `float`, empty cells `""`, everything else `str` (so `2026-07` and the `period` `2024` stay text). Table order: `sheets.tables`. |
| `write` | `write(book, tables, cfg, run_id) -> list[str]` | The whole write below. `run_id` must equal the `run_id` row of the `meta` table, else `WriteError` before any call to `book`. Returns warnings (empty when all went well). |
| `open_book` | `open_book(cfg, target) -> gspread.Spreadsheet` | Key file from env `GOOGLE_KEY_FILE` (default `sheets.key_file`), sheet id from env named in `sheets.targets[target]`; a missing key or id → `WriteError`. |

## The write, step by step

1. **Working tabs exist.** For each table name missing as a tab, `add_worksheet(name, 1, 1)`, an
   empty tab, no data changes.
2. **Drafts.** For each table: tab `sheets.stage_prefix + name` (created if missing). One `batch_update`
   sets the draft's size to exactly (rows, columns) of the table, hides it, and clears it
   (`updateSheetProperties` with `gridProperties` and `hidden: true`, then `updateCells` with
   `fields: "userEnteredValue"` on the whole draft).
3. **Values.** `values_update` on the draft in consecutive row blocks, each request body at most
   `sheets.chunk_bytes` bytes (JSON-encoded `values`), with `params={"valueInputOption": "RAW"}`. A
   single row larger than the limit → `WriteError`.
4. **Check the drafts.** `values_get` of every draft with
   `params={"valueRenderOption": "UNFORMATTED_VALUE"}`; it must equal the table exactly (same rows,
   same values; empty cells may come back missing at the end of a row). Any difference → `WriteError`,
   the working tabs untouched.
5. **Switch.** One `batch_update` with, for every table: `updateSheetProperties` setting the working
   tab's size to the table's size, then `copyPaste` (`PASTE_NORMAL`) of the whole draft onto the
   working tab at A1. The `meta` tab therefore carries the new `run_id`.
6. **Drafts removed.** After the switch is applied (step 5, or confirmed by step 7), one `batch_update`
   with a `deleteSheet` for every draft tab: drafts exist only during a write, so the sheet a reader
   downloads holds the working tabs only. A failure here does not undo anything, the working tabs are
   already the new ones, so it is not raised; `write` returns the failure as a warning string.
7. **Unclear outcome.** If the switch raises a timeout or connection error: read `meta` (`values_get`).
   Its `run_id` row equals ours → applied, done. Otherwise repeat step 5 once; a second failure →
   `WriteError`. Any other error of the switch → `WriteError` (the request applied nothing).

Ranges: writes go to `'<tab>'!A<row>` (row 1 = header), reads to `'<tab>'` (the whole tab); every
`values_get` passes `params={"valueRenderOption": "UNFORMATTED_VALUE"}`. Counts are the columns named
as counts in `docs/prepare.md` (CSV rules); `*_sum*`, `lon`, `lat` are floats. Sheet ids for
`batch_update` come from `worksheets()` (`.id`, `.title`). "Timeout or connection error" means
`requests.exceptions.Timeout` or `requests.exceptions.ConnectionError` (`requests` is pinned in
`requirements.txt`); any other exception from the book is "any other error".

Details the code fixed: a draft is created with the table's exact size and the working tab as a 1x1 tab;
a row block's size is the length of `json.dumps(block)` in bytes (default separators), a row whose block
of one is over the limit is refused; the switch's `copyPaste` source is the whole draft (`sheetId` only);
a failed read of `meta` in step 7 is an unclear outcome and → `WriteError`; any exception from the book
before the switch (drafts, values, check) → `WriteError`; `open_book` also sets the client timeout to
`sheets.request_timeout_s`, and any failure to sign in or open the sheet → `WriteError`; an unknown
`target` → `WriteError`. The count/float column rule lives in `src/write.py` (`COUNT_COLUMNS`,
`COUNT_SUFFIXES`, `FLOAT_COLUMNS`) because `prepare` keeps no such list in code. Draft tabs are found by title (`stage_prefix` + table name); a draft already gone is skipped, nothing to delete → no call. The CLI prints each warning to stderr as `write: warning: ...` and then
`wrote <target> run_id=<id>: <table>:<data rows>, ...`.

Every request of one write uses the same `book`; nothing else writes in between (the scheduled run is
serialized by GitHub `concurrency`).

## Settings (`config/settings.yaml`, `sheets`)

`tables` (order), `stage_prefix`, `chunk_bytes`, `request_timeout_s`, `key_file`, `targets` (`test`/`live` → env var holding
the sheet id).

## Examples

```bash
GOOGLE_KEY_FILE=~/.secrets/nyc-rideshare-sheets.json SHEET_ID_TEST=<id> \
  .venv/bin/python -m src.write --target test
```

## Dependencies

`gspread`, `google-auth`; `data/sheets/` from `src.prepare`.

## Links

Called by the weekly GitHub run after the snapshot checks; the live sheet is read by Tableau Public.
