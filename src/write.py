"""Writes the sheet tables into a Google Sheet, switching them in atomically (docs/write.md)."""
import argparse
import csv
import json
import os
import sys
from pathlib import Path

import gspread
import requests

from src import settings

# CSV rules of docs/prepare.md: which columns are counts (int); `*_sum*`, lon and lat are floats.
COUNT_COLUMNS = {"trips", "trips_with_tip", "rows", "hour", "dow", "zone_id", "year"}
COUNT_SUFFIXES = ("_n", "_over_10m")
FLOAT_COLUMNS = {"lon", "lat"}
FLOAT_MARK = "_sum"
RUN_ID_KEY = "run_id"
META_TABLE = "meta"
UNFORMATTED = {"valueRenderOption": "UNFORMATTED_VALUE"}
NETWORK_ERRORS = (requests.exceptions.Timeout, requests.exceptions.ConnectionError)


class WriteError(Exception):
    """Every refusal of the writer; the working tabs are untouched unless the message says otherwise."""


def _column_type(name):
    if name in COUNT_COLUMNS or name.endswith(COUNT_SUFFIXES):
        return int
    if name in FLOAT_COLUMNS or FLOAT_MARK in name:
        return float
    return str


def read_tables(cfg, sheets_dir=None):
    """The CSVs of `src.build` as rows: header first, typed values, empty cells as ''."""
    sheets_dir = Path(sheets_dir or settings.REPO_ROOT / cfg["prepare"]["sheets_dir"])
    tables = {}
    for name in cfg["sheets"]["tables"]:
        path = sheets_dir / f"{name}.csv"
        if not path.is_file():
            raise WriteError(f"missing table file {path}")
        with open(path, encoding="utf-8", newline="") as f:
            rows = list(csv.reader(f))
        if not rows:
            raise WriteError(f"{path} is empty")
        types = [_column_type(col) for col in rows[0]]
        tables[name] = [rows[0]] + [[typ(v) if v != "" else "" for typ, v in zip(types, row)]
                                    for row in rows[1:]]
    return tables


def meta_run_id(tables):
    """The value of the `run_id` row of the meta table."""
    for row in tables[META_TABLE][1:]:
        if row and row[0] == RUN_ID_KEY and len(row) > 1:
            return row[1]
    raise WriteError("the meta table has no run_id row")


def _trimmed(rows):
    """Rows as values_get returns them: trailing empty cells and rows dropped."""
    out = []
    for row in rows:
        row = list(row)
        while row and row[-1] == "":
            row.pop()
        out.append(row)
    while out and not out[-1]:
        out.pop()
    return out


def _chunks(rows, limit):
    """Consecutive row blocks whose JSON-encoded `values` are at most `limit` bytes."""
    block, size = [], 2
    for row in rows:
        row_size = len(json.dumps(row).encode("utf-8"))
        if 2 + row_size > limit:
            raise WriteError(f"one row is {row_size} bytes, over the {limit}-byte request limit")
        added = row_size + (2 if block else 0)
        if block and size + added > limit:
            yield block
            block, size, added = [], 2, row_size
        block.append(row)
        size += added
    if block:
        yield block


def _ids(book):
    return {ws.title: ws.id for ws in book.worksheets()}


def _ensure_tab(book, title, rows, cols):
    if title not in _ids(book):
        book.add_worksheet(title, rows, cols)


def _size(rows):
    return {"rowCount": len(rows), "columnCount": len(rows[0])}


def _prepare_drafts(book, tables, cfg):
    prefix = cfg["sheets"]["stage_prefix"]
    for name in tables:
        _ensure_tab(book, name, 1, 1)
    for name, rows in tables.items():
        _ensure_tab(book, prefix + name, len(rows), len(rows[0]))
    ids, requests_ = _ids(book), []
    for name, rows in tables.items():
        sheet_id = ids[prefix + name]
        requests_.append({"updateSheetProperties": {
            "properties": {"sheetId": sheet_id, "gridProperties": _size(rows), "hidden": True},
            "fields": "gridProperties,hidden"}})
        requests_.append({"updateCells": {"range": {"sheetId": sheet_id}, "fields": "userEnteredValue"}})
    book.batch_update({"requests": requests_})


def _fill_drafts(book, tables, cfg):
    prefix, limit = cfg["sheets"]["stage_prefix"], cfg["sheets"]["chunk_bytes"]
    for name, rows in tables.items():
        row_no = 1
        for block in _chunks(rows, limit):
            book.values_update(f"'{prefix}{name}'!A{row_no}", params={"valueInputOption": "RAW"},
                               body={"values": block})
            row_no += len(block)


def _check_drafts(book, tables, cfg):
    prefix = cfg["sheets"]["stage_prefix"]
    for name, rows in tables.items():
        got = book.values_get(f"'{prefix}{name}'", params=dict(UNFORMATTED)).get("values", [])
        if _trimmed(got) != _trimmed(rows):
            raise WriteError(f"draft {prefix}{name} differs from the table after writing; nothing switched")


def _switch_body(book, tables, cfg):
    prefix = cfg["sheets"]["stage_prefix"]
    ids, requests_ = _ids(book), []
    for name, rows in tables.items():
        requests_.append({"updateSheetProperties": {
            "properties": {"sheetId": ids[name], "gridProperties": _size(rows)},
            "fields": "gridProperties"}})
        requests_.append({"copyPaste": {
            "source": {"sheetId": ids[prefix + name]},
            "destination": {"sheetId": ids[name], "startRowIndex": 0, "startColumnIndex": 0},
            "pasteType": "PASTE_NORMAL"}})
    return {"requests": requests_}


def _applied(book, run_id):
    """True when the working meta tab already carries this run_id."""
    rows = book.values_get(f"'{META_TABLE}'", params=dict(UNFORMATTED)).get("values", [])
    return any(len(r) > 1 and r[0] == RUN_ID_KEY and r[1] == run_id for r in rows)


def _switch(book, tables, cfg, run_id):
    body = _switch_body(book, tables, cfg)
    try:
        book.batch_update(body)
        return
    except NETWORK_ERRORS:
        pass
    except Exception as e:
        raise WriteError(f"the switch failed, working tabs unchanged: {e}") from e
    try:
        if _applied(book, run_id):
            return
        book.batch_update(body)
    except Exception as e:
        raise WriteError(f"the switch has an unclear outcome and could not be repeated: {e}") from e


def _remove_drafts(book, tables, cfg):
    """Delete the draft tabs in one batch; a failure is returned as a warning, never raised (docs/write.md, step 6)."""
    prefix = cfg["sheets"]["stage_prefix"]
    try:
        ids = _ids(book)
        gone = [{"deleteSheet": {"sheetId": ids[prefix + name]}} for name in tables if prefix + name in ids]
        if gone:
            book.batch_update({"requests": gone})
    except Exception as e:
        return [f"the new data is in the working tabs, but removing the draft tabs failed: {e}"]
    return []


def write(book, tables, cfg, run_id):
    """Drafts -> check -> one atomic switch -> drafts removed. Any failure before the switch leaves the working
    tabs as they were. Returns warnings (empty when all went well)."""
    if meta_run_id(tables) != run_id:
        raise WriteError(f"run_id {run_id!r} is not the meta table's {meta_run_id(tables)!r}")
    try:
        _prepare_drafts(book, tables, cfg)
        _fill_drafts(book, tables, cfg)
        _check_drafts(book, tables, cfg)
    except WriteError:
        raise
    except Exception as e:
        raise WriteError(f"writing the drafts failed, working tabs unchanged: {e}") from e
    _switch(book, tables, cfg, run_id)
    return _remove_drafts(book, tables, cfg)


def key_path(cfg) -> Path:
    """The service-account key file: env `GOOGLE_KEY_FILE`, else `sheets.key_file`."""
    return Path(os.environ.get("GOOGLE_KEY_FILE") or cfg["sheets"]["key_file"]).expanduser()


def open_book(cfg, target):
    """The Google Sheet of `target` (test|live), signed in with the service-account key."""
    s = cfg["sheets"]
    if target not in s["targets"]:
        raise WriteError(f"unknown target {target!r}; expected one of {list(s['targets'])}")
    key_file = key_path(cfg)
    if not key_file.is_file():
        raise WriteError(f"service-account key not found: {key_file}")
    id_var = s["targets"][target]
    sheet_id = os.environ.get(id_var)
    if not sheet_id:
        raise WriteError(f"environment variable {id_var} (sheet id of {target}) is not set")
    try:
        client = gspread.service_account(filename=str(key_file))
        client.set_timeout(s["request_timeout_s"])
        return client.open_by_key(sheet_id)
    except Exception as e:
        raise WriteError(f"cannot open the sheet of {target}: {e}") from e


def main(argv=None):
    cfg = settings.load()
    parser = argparse.ArgumentParser(prog="python -m src.write")
    parser.add_argument("--target", required=True, choices=list(cfg["sheets"]["targets"]))
    parser.add_argument("--sheets-dir")
    args = parser.parse_args(argv)
    try:
        tables = read_tables(cfg, args.sheets_dir)
        run_id = meta_run_id(tables)
        warnings = write(open_book(cfg, args.target), tables, cfg, run_id)
    except WriteError as e:
        print(f"write: {e}", file=sys.stderr)
        return 1
    for warning in warnings:
        print(f"write: warning: {warning}", file=sys.stderr)
    print(f"wrote {args.target} run_id={run_id}: "
          + ", ".join(f"{k}:{len(v) - 1}" for k, v in tables.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
