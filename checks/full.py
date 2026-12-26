"""Independent recount of a whole snapshot against the prepared sheet tables.

Reads the snapshot in `raw/` as a stream (listed companies' rows kept, every row counted per month), recounts the
five tables with `tests/oracle.py` (pandas, not prepare's SQL) and compares them with `data/sheets/*.csv`. Writes
`checks/full-report.txt`: one line per table, then the three slices the published dashboard is compared with.
Exit 0 = green.

Run from the repo root after `python -m src.prepare`:  .venv/bin/python -m checks.full
"""
import argparse
import csv
import datetime as dt
import io
import json
import math
import sys
import zipfile
from pathlib import Path

import pandas as pd

from src import settings
from tests import oracle

CHUNK_ROWS = 500_000
REPORT = Path(__file__).resolve().parent / "full-report.txt"


def stream(zip_path, cfg, companies):
    """(listed companies' rows as a DataFrame of text, arrivals dict); the CSV is never held whole in memory."""
    kept, per_month, rows, max_date = [], {}, 0, ""
    with zipfile.ZipFile(zip_path) as z, z.open(cfg["source"]["member"]) as f:
        text = io.TextIOWrapper(f, encoding="utf-8", newline="")
        for chunk in pd.read_csv(text, dtype=str, keep_default_na=False, chunksize=CHUNK_ROWS):
            rows += len(chunk)
            max_date = max(max_date, chunk["Date received"].max())
            month = chunk["Date received"].str[:7]
            listed = chunk["Company"].isin(companies)
            for m, n in month.value_counts().items():
                per_month.setdefault(m, [0, 0])[0] += int(n)
            for m, n in month[~listed].value_counts().items():
                per_month[m][1] += int(n)
            kept.append(chunk[listed])
    pm = pd.DataFrame([(m, a, o) for m, (a, o) in sorted(per_month.items())],
                      columns=["month", "arrived_n", "dropped_other_company_n"])
    return pd.concat(kept, ignore_index=True), {"per_month": pm, "rows": rows, "max_date": max_date}


def read_sheets(sheets_dir, names):
    return {n: pd.read_csv(Path(sheets_dir) / f"{n}.csv", dtype=str, keep_default_na=False) for n in names}


def compare(name, got, want):
    """Problems of one table (empty = equal): same columns, rows, text, integers exactly, sums to 1e-9."""
    if list(got.columns) != list(want.columns):
        return [f"{name}: columns {list(got.columns)} != {list(want.columns)}"]
    if len(got) != len(want):
        return [f"{name}: {len(got)} rows, recount {len(want)}"]
    problems = []
    for col in got.columns:
        for i, (a, b) in enumerate(zip(got[col], want[col])):
            if col.endswith("_sum"):
                ok = math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-9)
            elif col.endswith("_n") or col == "year":
                ok = int(a) == int(b)
            else:
                ok = str(a) == str(b)
            if not ok:
                problems.append(f"{name}.{col} row {i + 2}: {a} != recount {b}")
                break
    return problems


def slices(t):
    """The three control slices, from the recount."""
    meta = dict(zip(t["meta"]["key"], t["meta"]["value"]))
    b = t["by_bank"]
    now = b[b["in_now"] == "yes"]
    last = meta["last_closed_month"]
    last_year = int(last[:4]) - (0 if last.endswith("-12") else 1)
    card = b[(b["bank"] == "Capital One") & (b["product_group"] == "Credit card") & (b["year"] == last_year)]
    s = t["by_state"]
    ca = s[(s["state"] == "CA") & (s["period"] == "now")]

    def line(label, df):
        closed, money = int(df["closed_n"].sum()), int(df["relief_money_n"].sum())
        text = (f"{label}: complaints {int(df['complaints_n'].sum())}, closed {closed}, "
                f"monetary relief {money} ({100 * money / closed:.1f}%)")
        if "late_n" in df:
            late = int(df["late_n"].sum())
            text += f", late {late} ({100 * late / closed:.1f}%)"
        return text

    return [f"snapshot {meta['snapshot_last_modified']} (day {meta['snapshot_day']}), "
            f"now = {meta['now_from']} … {meta['now_to']}",
            line("all banks, now", now),
            line(f"Capital One, credit cards, {last_year}", card),
            line("CA, all banks, now", ca)]


def main(argv=None):
    cfg = settings.load()
    p = argparse.ArgumentParser(prog="python -m checks.full")
    p.add_argument("--raw-dir", default=str(settings.REPO_ROOT / cfg["download"]["raw_dir"]))
    p.add_argument("--sheets-dir", default=str(settings.REPO_ROOT / cfg["prepare"]["sheets_dir"]))
    p.add_argument("--report", default=str(REPORT))
    a = p.parse_args(argv)
    zip_path = Path(a.raw_dir) / Path(cfg["source"]["archive_url"]).name
    meta = json.loads(zip_path.with_name(zip_path.name + ".meta.json").read_text())
    got = read_sheets(a.sheets_dir, cfg["sheets"]["tables"])
    sheet_meta = dict(zip(got["meta"]["key"], got["meta"]["value"]))
    written = dt.datetime.strptime(sheet_meta["written_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    companies = {r["company"] for r in csv.DictReader(open(oracle.REFERENCE_DIR / "banks.csv", encoding="utf-8"))}
    raw, arrivals = stream(zip_path, cfg, companies)
    want = oracle.recount(raw, cfg, meta, sheet_meta["run_id"], written, arrivals=arrivals)
    lines, bad = [], 0
    for name in cfg["sheets"]["tables"]:
        expected = want[name].fillna("").astype(str) if name in ("banks", "meta") else want[name]
        problems = compare(name, got[name], expected)
        bad += len(problems)
        lines.append(f"{'ok  ' if not problems else 'FAIL'} {name}: {len(want[name])} rows"
                     + ("" if not problems else ": " + "; ".join(problems[:5])))
    text = "\n".join(lines + [""] + slices(want) + ["", f"{'GREEN' if bad == 0 else 'RED'}: {bad} differences"]) + "\n"
    print(text, end="")
    Path(a.report).write_text(text, encoding="utf-8")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
