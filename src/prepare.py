"""Turns one CFPB snapshot (the zip in raw/ and its .meta.json) into the five sheet tables.

Contract: docs/prepare.md. Python only orchestrates: it unzips, binds parameters from config/settings.yaml, runs the
queries of sql/ in DuckDB, checks the refusals and builds `meta`. Every count is made in SQL.
"""
import argparse
import datetime as dt
import email.utils
import json
import re
import sys
import tempfile
import zipfile
from pathlib import Path

import duckdb
import pandas as pd

from src import settings

REPO_ROOT = Path(__file__).resolve().parent.parent
SQL_DIR = REPO_ROOT / "sql"
REFERENCE_DIR = REPO_ROOT / "tests" / "reference"
META_KEYS = ["run_id", "source", "snapshot_url", "snapshot_last_modified", "snapshot_etag", "snapshot_size",
             "snapshot_day", "rows_in_snapshot", "max_date_received", "last_closed_month", "last_complete_month",
             "now_from", "now_to", "unmapped_last_complete_n", "kept_last_complete_n", "written_at"]


class PrepareError(Exception):
    """Every refusal; the message says why."""


def snapshot_date(meta) -> dt.date:
    """The UTC calendar day of the snapshot's Last-Modified."""
    return email.utils.parsedate_to_datetime(meta["last_modified"]).astimezone(dt.timezone.utc).date()


def _run(con, name, params):
    """Run sql/<name>.sql, binding the `$name` parameters it mentions (and only those)."""
    sql = (SQL_DIR / f"{name}.sql").read_text(encoding="utf-8")
    used = set(re.findall(r"\$(\w+)", sql))
    return con.execute(sql, {k: v for k, v in params.items() if k in used})


def _query(con, name, params) -> pd.DataFrame:
    return _run(con, name, params).fetchdf()


def _params(cfg, csv_path, ref_dir, day):
    r = cfg["prepare"]["responses"]
    return {
        "csv": str(csv_path),
        "banks_csv": str(ref_dir / "banks.csv"),
        "groups_csv": str(ref_dir / "product_groups.csv"),
        "themes_csv": str(ref_dir / "themes.csv"),
        "first_date": cfg["period"]["first_month"] + "-01",
        "snapshot_day": day.isoformat(),
        "closed_after_days": cfg["months"]["closed_after_days"],
        "complete_after_days": cfg["months"]["complete_after_days"],
        "now_months": cfg["months"]["now_months"],
        "min_cell_n": cfg["compare"]["min_cell_n"],
        "unmapped": cfg["prepare"]["unmapped_theme"],
        "default_sub_product": cfg["prepare"]["default_sub_product"],
        "late_value": cfg["prepare"]["late_value"],
        "r_explanation": r["explanation"], "r_money": r["money"], "r_nonmoney": r["nonmoney"],
        "r_untimely": r["untimely"], "r_in_progress": r["in_progress"],
        "window_days": cfg["spikes"]["find"]["window_days"],
        "multiple": cfg["spikes"]["find"]["multiple"],
        "min_complaints": cfg["spikes"]["find"]["min_complaints"],
    }


def _register_config(con, cfg):
    """The small settings tables the queries join to."""
    con.register("cfg_states", pd.DataFrame({"state": cfg["states"]["keep"]}))
    sp = cfg["spikes"]["excluded"]
    con.register("cfg_spikes", pd.DataFrame({"bank": [s["bank"] for s in sp], "from_day": [s["from"] for s in sp],
                                             "to_day": [s["to"] for s in sp]}, dtype=object))
    con.register("cfg_not_compared", pd.DataFrame({"product_group": cfg["compare"]["not_compared_groups"]}))


def prepare(cfg, zip_path, meta, run_id, now, reference_dir=None, signals=False):
    """Run the SQL over the snapshot and return the five tables in the order of `sheets.tables`.

    With `signals=True` return `(tables, signal_lines)` (docs/refresh.md, "Signals"); the tables are the same.
    """
    ref_dir = Path(reference_dir) if reference_dir else REFERENCE_DIR
    day = snapshot_date(meta)
    with tempfile.TemporaryDirectory() as tmp:
        try:
            with zipfile.ZipFile(zip_path) as z:
                csv_path = z.extract(cfg["source"]["member"], tmp)
        except (zipfile.BadZipFile, KeyError) as e:
            raise PrepareError(f"cannot read {cfg['source']['member']} from {zip_path}: {e}") from e
        con = duckdb.connect()
        try:
            con.execute("SET preserve_insertion_order = false")
            con.execute("SET temp_directory = ?", [str(Path(tmp) / "spill")])
            return _prepare(con, cfg, csv_path, ref_dir, meta, day, run_id, now, signals)
        finally:
            con.close()


def _prepare(con, cfg, csv_path, ref_dir, meta, day, run_id, now, signals=False):
    params = _params(cfg, csv_path, ref_dir, day)
    _register_config(con, cfg)
    for name in ("ref_banks", "ref_groups", "ref_themes"):
        _run(con, name, params)

    have = [d[0] for d in _run(con, "header", params).description]
    missing = [c for c in cfg["prepare"]["columns"] if c not in have]
    if missing:
        raise PrepareError("the CSV lacks columns: " + ", ".join(missing))

    _run(con, "scan_all", params)
    bad = con.execute("SELECT coalesce(sum(bad_dates_n), 0) FROM arrived").fetchone()[0]
    if bad:
        raise PrepareError(f"{bad} rows have a 'Date received' or 'Date sent to company' that is not YYYY-MM-DD")
    params["max_date"] = con.execute("SELECT max(max_date) FROM arrived").fetchone()[0]

    _run(con, "months", params)
    _run(con, "load_kept", params)
    unknown = _query(con, "unknown_products", params)["product"].tolist()
    if unknown:
        raise PrepareError("products with no row in product_groups.csv: " + "; ".join(unknown))
    _run(con, "comparisons", params)

    tables = {name: _query(con, name, params) for name in ("by_bank", "by_state", "banks", "cleaning_log")}
    v = _query(con, "meta_values", params).iloc[0]
    values = {
        "run_id": run_id, "source": cfg["source"]["description"], "snapshot_url": meta["url"],
        "snapshot_last_modified": meta["last_modified"], "snapshot_etag": meta["etag"],
        "snapshot_size": meta["size"], "snapshot_day": day.isoformat(),
        **{k: v[k] for k in ("rows_in_snapshot", "max_date_received", "last_closed_month", "last_complete_month",
                             "now_from", "now_to", "unmapped_last_complete_n", "kept_last_complete_n")},
        "written_at": now.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    tables["meta"] = pd.DataFrame({"key": META_KEYS, "value": [str(values[k]) for k in META_KEYS]})
    tables = {name: tables[name] for name in cfg["sheets"]["tables"]}
    if not signals:
        return tables
    return tables, _signals(con, params)


def _signals(con, params):
    """The signal lines: new names (sorted), then new spike days (by bank, then day); the SQL gives both orders."""
    names = [f"new name: {p} | {i} | {s}" for p, i, s in _run(con, "unmapped_names", params).fetchall()]
    spikes = [f"new spike day: {bank} {day.isoformat()} ({n}, median {m:g})"
              for bank, day, n, m in _run(con, "spike_days", params).fetchall()]
    return names + spikes


def write_tables(tables, out_dir):
    """One <name>.csv per table; floats are written with repr, so they round-trip exactly."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name, t in tables.items():
        t.to_csv(out / f"{name}.csv", index=False, encoding="utf-8", lineterminator="\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m src.prepare")
    ap.add_argument("--raw-dir")
    ap.add_argument("--out-dir")
    args = ap.parse_args(argv)
    cfg = settings.load()
    raw_dir = Path(args.raw_dir) if args.raw_dir else REPO_ROOT / cfg["download"]["raw_dir"]
    out_dir = Path(args.out_dir) if args.out_dir else REPO_ROOT / cfg["prepare"]["sheets_dir"]
    zip_path = raw_dir / cfg["source"]["archive_url"].rsplit("/", 1)[-1]
    try:
        meta = json.loads(zip_path.with_name(zip_path.name + ".meta.json").read_text(encoding="utf-8"))
        now = dt.datetime.now(dt.timezone.utc)
        tables = prepare(cfg, zip_path, meta, now.strftime("%Y%m%dT%H%M%SZ"), now)
    except (PrepareError, OSError, ValueError) as e:
        print(f"prepare: {e}", file=sys.stderr)
        return 1
    write_tables(tables, out_dir)
    for name, t in tables.items():
        print(f"{name}: {len(t)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
