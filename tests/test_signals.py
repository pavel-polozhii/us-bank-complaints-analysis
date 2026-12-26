"""Contract tests for the signals of prepare (docs/refresh.md, "Signals"; docs/prepare.md).

Written before the code. `prepare(..., signals=True)` returns `(tables, signals)`; the tables
must be exactly those of `signals=False`. New names are checked on the substituted snapshots of
`tests/fixtures/broken/`; the spike rule on a hand-made snapshot with known answers.
"""
import copy
import csv
import datetime as dt
import io
import json
import zipfile
from pathlib import Path

import pandas as pd
import pytest

from src import prepare, settings

HERE = Path(__file__).resolve().parent
BROKEN = HERE / "fixtures" / "broken"
SAMPLE_ZIP = HERE / "fixtures" / "raw" / "complaints.csv.zip"
SAMPLE_META = json.loads((HERE / "fixtures" / "raw" / "complaints.csv.zip.meta.json").read_text())
NOW = dt.datetime(2026, 11, 11, 20, 0, 0, tzinfo=dt.timezone.utc)
RUN = "20261111T200000Z"
NEW_SUB_ISSUE = "A sub-issue nobody has seen (test)"
BANKS = {r["bank"]: r["company"] for r in csv.DictReader(open(HERE / "reference" / "banks.csv", encoding="utf-8"))}


@pytest.fixture(scope="module")
def cfg():
    return copy.deepcopy(settings.load())


def case(name):
    folder = BROKEN / name
    return folder / "complaints.csv.zip", json.loads((folder / "complaints.csv.zip.meta.json").read_text())


def rows_of(zip_path):
    with zipfile.ZipFile(zip_path) as z:
        return list(csv.DictReader(io.StringIO(z.read("complaints.csv").decode("utf-8"))))


# --- the flag ------------------------------------------------------------------------------------------------------

def test_without_flag_returns_only_the_tables(cfg):
    got = prepare.prepare(cfg, SAMPLE_ZIP, SAMPLE_META, RUN, NOW)
    assert isinstance(got, dict)
    assert list(got) == cfg["sheets"]["tables"]


def test_with_flag_the_tables_are_exactly_the_same(cfg):
    plain = prepare.prepare(cfg, SAMPLE_ZIP, SAMPLE_META, RUN, NOW)
    tables, signals = prepare.prepare(cfg, SAMPLE_ZIP, SAMPLE_META, RUN, NOW, signals=True)
    assert list(tables) == list(plain)
    for name in plain:
        pd.testing.assert_frame_equal(tables[name], plain[name], check_exact=True, obj=name)
    assert isinstance(signals, list)


# --- new names -----------------------------------------------------------------------------------------------------

def test_base_has_no_signals(cfg):
    zip_path, meta = case("base")
    _, signals = prepare.prepare(cfg, zip_path, meta, RUN, NOW, signals=True)
    assert signals == []


def test_one_new_sub_issue_is_one_new_name_line_without_a_count(cfg):
    zip_path, meta = case("one_new_sub_issue")
    row = next(r for r in rows_of(zip_path) if r["Sub-issue"] == NEW_SUB_ISSUE)
    _, signals = prepare.prepare(cfg, zip_path, meta, RUN, NOW, signals=True)
    assert signals == [f"new name: {row['Product']} | {row['Issue']} | {NEW_SUB_ISSUE}"]


def test_three_complaints_of_one_new_name_are_still_one_line(cfg):
    zip_path, meta = case("unmapped_over")
    renamed = [r for r in rows_of(zip_path) if r["Sub-issue"] == NEW_SUB_ISSUE]
    assert len(renamed) == 3
    _, signals = prepare.prepare(cfg, zip_path, meta, RUN, NOW, signals=True)
    want = sorted({f"new name: {r['Product']} | {r['Issue']} | {NEW_SUB_ISSUE}" for r in renamed})
    assert signals == want


def test_new_name_is_counted_as_unmapped_in_by_bank(cfg):
    zip_path, meta = case("one_new_sub_issue")
    tables, _ = prepare.prepare(cfg, zip_path, meta, RUN, NOW, signals=True)
    by_bank = tables["by_bank"]
    assert by_bank.loc[by_bank["theme"] == cfg["prepare"]["unmapped_theme"], "complaints_n"].sum() == 1


# --- spike days on a hand-made snapshot ---------------------------------------------------------------------------

FIRST, LAST = dt.date(2020, 1, 1), dt.date(2020, 7, 31)
SPIKE_META = dict(SAMPLE_META, last_modified="Fri, 31 Jul 2020 12:00:00 GMT", etag='"spikes"')


def days():
    d = FIRST
    while d <= LAST:
        yield d
        d += dt.timedelta(days=1)


@pytest.fixture(scope="module")
def spike_zip(tmp_path_factory):
    """Three banks with known daily counts (days not listed have the base count):
    - TD Bank: 1 a day; 2020-02-15 → 60 (inside the first 90 days: not a candidate); 2020-06-15 → 60 (spike,
      median 1); 2020-06-25 → 49 (under the minimum); 2020-07-10 → 60 (inside an excluded range).
    - Truist: 11 a day; 2020-05-05 → 55 (= 5 × 11, not more); 2020-05-20 → 56 (spike, median 11).
    - Wells Fargo: 2 on every third day, 0 otherwise (median 0); 2020-06-20 → 50 (spike: exactly the minimum).
    """
    template = next(r for r in rows_of(SAMPLE_ZIP)
                    if r["Company"] in BANKS.values() and r["Date received"] >= "2020-01-01" and r["Issue"])
    special = {
        ("TD Bank", "2020-02-15"): 60, ("TD Bank", "2020-06-15"): 60, ("TD Bank", "2020-06-25"): 49,
        ("TD Bank", "2020-07-10"): 60, ("Truist", "2020-05-05"): 55, ("Truist", "2020-05-20"): 56,
        ("Wells Fargo", "2020-06-20"): 50,
    }
    truist_company = next(r["company"] for r in csv.DictReader(open(HERE / "reference" / "banks.csv"))
                          if r["bank"] == "Truist" and "TRUIST" in r["company"].upper())
    company = {"TD Bank": BANKS["TD Bank"], "Truist": truist_company, "Wells Fargo": BANKS["Wells Fargo"]}
    rows, cid = [], 1
    for i, d in enumerate(days()):
        base = {"TD Bank": 1, "Truist": 11, "Wells Fargo": 2 if i % 3 == 0 else 0}
        for bank in company:
            n = special.get((bank, d.isoformat()), base[bank])
            for _ in range(n):
                r = dict(template, Company=company[bank], **{"Date received": d.isoformat(),
                                                            "Date sent to company": d.isoformat(),
                                                            "Complaint ID": str(cid)})
                rows.append(r)
                cid += 1
    path = tmp_path_factory.mktemp("spikes") / "complaints.csv.zip"
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(template), lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("complaints.csv", buf.getvalue())
    return path


def spike_cfg(cfg, excluded):
    c = copy.deepcopy(cfg)
    c["spikes"]["excluded"] = excluded
    return c


def test_spike_rule_finds_exactly_the_known_days(cfg, spike_zip):
    c = spike_cfg(cfg, [{"bank": "TD Bank", "from": "2020-07-10", "to": "2020-07-10"}])
    _, signals = prepare.prepare(c, spike_zip, SPIKE_META, RUN, NOW, signals=True)
    assert signals == [
        "new spike day: TD Bank 2020-06-15 (60, median 1)",
        "new spike day: Truist 2020-05-20 (56, median 11)",
        "new spike day: Wells Fargo 2020-06-20 (50, median 0)",
    ]


def test_excluded_range_is_the_only_reason_a_day_is_left_out(cfg, spike_zip):
    c = spike_cfg(cfg, [])
    _, signals = prepare.prepare(c, spike_zip, SPIKE_META, RUN, NOW, signals=True)
    assert "new spike day: TD Bank 2020-07-10 (60, median 1)" in signals
    assert len(signals) == 4


def test_spike_thresholds_come_from_the_settings(cfg, spike_zip):
    c = spike_cfg(cfg, [])
    c["spikes"]["find"]["min_complaints"] = 51       # Wells Fargo's 50 drops out
    c["spikes"]["find"]["multiple"] = 6              # Truist's 56 <= 6 x 11 drops out
    _, signals = prepare.prepare(c, spike_zip, SPIKE_META, RUN, NOW, signals=True)
    assert signals == ["new spike day: TD Bank 2020-06-15 (60, median 1)",
                       "new spike day: TD Bank 2020-07-10 (60, median 1)"]
