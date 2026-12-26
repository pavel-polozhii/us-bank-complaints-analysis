"""Builds the substituted snapshots of the weekly run's button, `tests/fixtures/broken/<case>/` (docs/refresh.md).

Run once: `.venv/bin/python -m tests.fixtures.make_broken` (needs the 2026-11-11 snapshot in
`raw/`). Real rows only, changed by a fixed rule (no randomness). The base is the sample `tests/fixtures/raw/` plus the
`TD_BANK_ROWS` TD Bank complaints of the last complete month 2026-09 with the smallest Complaint IDs (the sample has
none there, and "every bank present" needs them).

Each folder holds `complaints.csv.zip`, its `.meta.json`, `previous_meta.csv` (the "previous committed snapshot" the
case is checked against) and `today.txt` (the run day). Each case breaks exactly one rule; `previous_meta.csv` is the
case's own prepared `meta` (only the etag differs), so the other checks pass, except where the case is about it.
This builder only builds; that each case breaks exactly its one check is held by `tests/test_refresh.py`.
"""
import copy
import csv
import datetime as dt
import io
import json
import math
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

import duckdb
import pandas as pd

from src import prepare, settings

HERE = Path(__file__).resolve().parent
SAMPLE = HERE / "raw"
OUT = HERE / "broken"
ZIP_NAME = "complaints.csv.zip"
TD_BANK_ROWS = 5
LAST_COMPLETE = "2026-09"          # the sample's last complete month (snapshot day 2026-11-11)
NEXT_MONTH = "2026-10"             # not complete: a new name here does not touch the unmapped share
NEW_SUB_ISSUE = "A sub-issue nobody has seen (test)"
NEW_PRODUCT = "A product nobody has seen (test)"
RUN = "20261111T000000Z"
NOW = dt.datetime(2026, 11, 11, tzinfo=dt.timezone.utc)

# case -> (days from the snapshot day to the run day)
TODAY_SHIFT = {"stale_15": 15, "fresh_13": 13}


def read_zip_rows(zip_path, member):
    with zipfile.ZipFile(zip_path) as z:
        text = z.read(member).decode("utf-8")
    return list(csv.DictReader(io.StringIO(text)))


def td_bank_rows(cfg, banks):
    """The TD Bank complaints of LAST_COMPLETE with the smallest Complaint IDs, from the real snapshot."""
    raw = settings.REPO_ROOT / cfg["download"]["raw_dir"] / ZIP_NAME
    company = banks["TD Bank"]
    cols = ", ".join(f'"{c}"' for c in cfg["prepare"]["columns"])
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(raw) as z:
            csv_path = z.extract(cfg["source"]["member"], tmp)
        df = duckdb.connect().execute(
            f"""SELECT {cols} FROM read_csv(?, header = true, all_varchar = true)
                WHERE Company = ? AND left("Date received", 7) = ?
                ORDER BY "Complaint ID"::BIGINT LIMIT {TD_BANK_ROWS}""", [csv_path, company, LAST_COMPLETE]).fetchdf()
    rows = df.fillna("").to_dict("records")
    if len(rows) != TD_BANK_ROWS:
        raise SystemExit(f"raw/ has {len(rows)} TD Bank complaints in {LAST_COMPLETE}, need {TD_BANK_ROWS}")
    return [{k: (v or "") for k, v in r.items()} for r in rows]


def write_case(name, rows, columns, sample_meta, cfg, *, today_shift=0, previous=None, transform_zip=None):
    folder = OUT / name
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    data = buf.getvalue().encode("utf-8")
    zip_path = folder / ZIP_NAME
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(cfg["source"]["member"], data)
    if transform_zip:
        transform_zip(zip_path)
    meta = dict(sample_meta, size=zip_path.stat().st_size, member_size=len(data),
                etag=f'"broken-{name}"')
    (folder / (ZIP_NAME + ".meta.json")).write_text(json.dumps(meta, indent=2), encoding="utf-8")
    if previous is None:
        tables = prepare.prepare(cfg, zip_path, meta, RUN, NOW)
        previous = dict(zip(tables["meta"]["key"], tables["meta"]["value"]))
    previous = dict(previous, snapshot_etag=f'"previous-of-{name}"')
    pd.DataFrame({"key": list(previous), "value": list(previous.values())}).to_csv(
        folder / "previous_meta.csv", index=False, lineterminator="\n")
    day = prepare.snapshot_date(meta) + dt.timedelta(days=today_shift)
    (folder / "today.txt").write_text(day.isoformat() + "\n", encoding="utf-8")
    return previous


def first_kept(rows, companies, month):
    """Rows of the listed banks in `month`, by Complaint ID."""
    hit = [r for r in rows if r["Company"] in companies and r["Date received"][:7] == month]
    return sorted(hit, key=lambda r: int(r["Complaint ID"]))


def main():
    cfg = copy.deepcopy(settings.load())
    member = cfg["source"]["member"]
    columns = cfg["prepare"]["columns"]
    sample_meta = json.loads((SAMPLE / (ZIP_NAME + ".meta.json")).read_text())
    ref = list(csv.DictReader(open(settings.REPO_ROOT / "tests/reference/banks.csv", encoding="utf-8")))
    banks = {r["bank"]: r["company"] for r in ref}
    companies = {r["company"] for r in ref}

    base = read_zip_rows(SAMPLE / ZIP_NAME, member) + td_bank_rows(cfg, banks)
    base.sort(key=lambda r: int(r["Complaint ID"]))
    OUT.mkdir(exist_ok=True)

    # the base as its own case: everything passes (the reference the others differ from)
    base_prev = write_case("base", base, columns, sample_meta, cfg)

    # green
    write_case("fresh_13", base, columns, sample_meta, cfg, today_shift=TODAY_SHIFT["fresh_13"])
    rows = copy.deepcopy(base)
    first_kept(rows, companies, NEXT_MONTH)[0]["Sub-issue"] = NEW_SUB_ISSUE
    write_case("one_new_sub_issue", rows, columns, sample_meta, cfg)

    # red: refused by prepare
    write_case("truncated", base, columns, sample_meta, cfg, previous=base_prev,
               transform_zip=lambda p: p.write_bytes(p.read_bytes()[: p.stat().st_size // 2]))
    write_case("missing_column", base, [c for c in columns if c != "Tags"], sample_meta, cfg, previous=base_prev)
    rows = copy.deepcopy(base)
    first_kept(rows, companies, LAST_COMPLETE)[0]["Product"] = NEW_PRODUCT
    write_case("unknown_product", rows, columns, sample_meta, cfg, previous=base_prev)

    # red: one check of the weekly run each
    write_case("stale_15", base, columns, sample_meta, cfg, today_shift=TODAY_SHIFT["stale_15"])
    bigger = dict(base_prev)
    bigger["rows_in_snapshot"] = str(math.ceil(int(base_prev["rows_in_snapshot"]) / (1 - 2 * cfg["checks"]["max_rows_drop_share"])))
    write_case("fewer_rows", base, columns, sample_meta, cfg, previous=bigger)
    day = prepare.snapshot_date(sample_meta)
    cut = (day - dt.timedelta(days=cfg["checks"]["max_last_complaint_age_days"] + 1)).isoformat()
    write_case("old_last_complaint", [r for r in base if r["Date received"] <= cut], columns, sample_meta, cfg)
    rows = copy.deepcopy(base)
    for r in first_kept(rows, companies, LAST_COMPLETE)[:3]:
        r["Sub-issue"] = NEW_SUB_ISSUE
    write_case("unmapped_over", rows, columns, sample_meta, cfg)
    td = banks["TD Bank"]
    write_case("bank_missing", [r for r in base if not (r["Company"] == td and r["Date received"][:7] == LAST_COMPLETE)],
               columns, sample_meta, cfg)

    for folder in sorted(OUT.iterdir()):
        print(folder.name, (folder / "today.txt").read_text().strip(), (folder / ZIP_NAME).stat().st_size)
    return 0


if __name__ == "__main__":
    sys.exit(main())
