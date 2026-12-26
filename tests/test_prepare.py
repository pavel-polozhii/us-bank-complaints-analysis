"""Contract tests for src/prepare.py (docs/prepare.md).

Written before the code; the code is written to them and may not change them.
Two kinds of expected numbers: the whole tables from the independent pandas recount (`tests/oracle.py`), and short
direct counts over the raw sample rows for the control slices. `compare.min_cell_n` is 3 here (30 in
the real settings) so that the 6 738-row sample has comparisons at all.
"""
import copy
import csv
import datetime as dt
import io
import json
import math
import tempfile
import zipfile
from pathlib import Path

import pandas as pd
import pytest

from src import prepare, settings
from tests import oracle

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "raw"
ZIP = FIXTURE / "complaints.csv.zip"
META = json.loads((FIXTURE / "complaints.csv.zip.meta.json").read_text())
NOW = dt.datetime(2026, 11, 11, 20, 0, 0, tzinfo=dt.timezone.utc)
RUN = "20261111T200000Z"
KEPT_FROM = "2020-01-01"


@pytest.fixture(scope="module")
def cfg():
    c = copy.deepcopy(settings.load())
    c["compare"]["min_cell_n"] = 3
    return c


def sample_rows():
    with zipfile.ZipFile(ZIP) as z:
        text = z.read("complaints.csv").decode("utf-8")
    return list(csv.DictReader(io.StringIO(text)))


def raw_frame(rows=None):
    rows = sample_rows() if rows is None else rows
    return pd.DataFrame(rows, dtype=str).fillna("")


def make_zip(path, rows, columns=None):
    columns = columns or list(rows[0].keys())
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("complaints.csv", buf.getvalue())
    return path


@pytest.fixture(scope="module")
def got(cfg):
    return prepare.prepare(cfg, ZIP, META, RUN, NOW)


@pytest.fixture(scope="module")
def want(cfg):
    return oracle.recount(raw_frame(), cfg, META, RUN, NOW)


@pytest.fixture(scope="module")
def raw():
    r = raw_frame()
    banks = {row["company"]: row["bank"] for row in csv.DictReader(open(oracle.REFERENCE_DIR / "banks.csv"))}
    k = r[r["Company"].isin(banks) & (r["Date received"] >= KEPT_FROM)].copy()
    k["bank"] = k["Company"].map(banks)
    return r, k


def assert_same(a: pd.DataFrame, b: pd.DataFrame, name):
    assert list(a.columns) == list(b.columns), name
    assert len(a) == len(b), f"{name}: {len(a)} rows, expected {len(b)}"
    a, b = a.reset_index(drop=True), b.reset_index(drop=True)
    for col in a.columns:
        if col.endswith("_sum"):
            for i, (x, y) in enumerate(zip(a[col], b[col])):
                assert math.isclose(float(x), float(y), rel_tol=1e-9, abs_tol=1e-9), f"{name}.{col} row {i}: {x} != {y}"
        elif col.endswith("_n") or col == "year":
            assert [int(x) for x in a[col]] == [int(y) for y in b[col]], f"{name}.{col}"
        else:
            assert [str(x) for x in a[col]] == [str(y) for y in b[col]], f"{name}.{col}"


# --- shape -------------------------------------------------------------------------------------------------------

def test_five_tables_in_settings_order(got, cfg):
    assert list(got) == cfg["sheets"]["tables"] == ["by_bank", "by_state", "banks", "cleaning_log", "meta"]


def test_columns_exactly_as_the_contract(got):
    assert list(got["by_bank"].columns) == oracle.BY_BANK_COLS
    assert list(got["by_state"].columns) == oracle.BY_STATE_COLS
    assert list(got["banks"].columns) == ["bank", "cfpb_names", "first_month", "last_month", "ended"]
    assert list(got["cleaning_log"].columns) == oracle.LOG_COLS
    assert list(got["meta"].columns) == ["key", "value"]
    assert list(got["meta"]["key"]) == oracle.META_KEYS


def test_counts_are_integers_and_sums_floats(got):
    for name, t in got.items():
        for col in t.columns:
            if col.endswith("_n") or col == "year":
                assert pd.api.types.is_integer_dtype(t[col]), f"{name}.{col} is {t[col].dtype}"
            if col.endswith("_sum"):
                assert pd.api.types.is_float_dtype(t[col]), f"{name}.{col} is {t[col].dtype}"
        if name != "meta":
            assert not t.isna().any().any(), f"{name} has empty cells"


# --- whole tables against the independent recount ------------------------------------------------------------------

@pytest.mark.parametrize("name", ["by_bank", "by_state", "banks", "cleaning_log", "meta"])
def test_table_equals_independent_recount(got, want, name):
    assert_same(got[name], want[name], name)


# --- slices by short direct counts over raw rows ----------------------------------------------------

def test_slice_all(got, raw):
    _, k = raw
    assert got["by_bank"]["complaints_n"].sum() == len(k)
    assert got["by_bank"]["relief_money_n"].sum() == (k["Company response to consumer"] == "Closed with monetary relief").sum()
    assert got["by_bank"]["late_n"].sum() == (k["Timely response?"] == "No").sum()
    assert got["by_bank"]["in_progress_n"].sum() == (k["Company response to consumer"] == "In progress").sum()


def test_slice_one_bank(got, raw):
    _, k = raw
    mine = k[k["bank"] == "Truist"]                     # three CFPB names
    t = got["by_bank"][got["by_bank"]["bank"] == "Truist"]
    assert t["complaints_n"].sum() == len(mine)
    assert t["relief_nonmoney_n"].sum() == (mine["Company response to consumer"] == "Closed with non-monetary relief").sum()
    assert t["explanation_n"].sum() == (mine["Company response to consumer"] == "Closed with explanation").sum()


def test_slice_one_product_group(got, raw):
    _, k = raw
    card = (k["Product"] == "Credit card") | ((k["Product"] == "Credit card or prepaid card")
                                              & k["Sub-product"].isin(["General-purpose credit card or charge card",
                                                                       "Store credit card"]))
    t = got["by_bank"][got["by_bank"]["product_group"] == "Credit card"]
    assert t["complaints_n"].sum() == card.sum()


def test_slice_one_month(got, raw):
    _, k = raw
    t = got["by_bank"][got["by_bank"]["month"] == "2024-03"]
    assert t["complaints_n"].sum() == (k["Date received"].str[:7] == "2024-03").sum()
    assert (t["year"] == 2024).all()


def test_slice_one_state(got, raw):
    _, k = raw
    ca = k[(k["State"] == "CA") & (k["Date received"].str[:4] == "2024")]
    t = got["by_state"][(got["by_state"]["state"] == "CA") & (got["by_state"]["period"] == "2024")]
    assert t["complaints_n"].sum() == len(ca)


def test_slice_bank_group_theme(got, raw):
    _, k = raw
    dispute = "Credit card company isn't resolving a dispute about a purchase on your statement"
    n = ((k["bank"] == "Capital One") & (k["Sub-issue"] == dispute) & (k["Date received"].str[:4] == "2024")).sum()
    t = got["by_bank"]
    t = t[(t["bank"] == "Capital One") & (t["product_group"] == "Credit card") & (t["theme"] == "Purchase dispute")
          & (t["year"] == 2024)]
    assert n > 0 and t["complaints_n"].sum() == n


def test_predecessors_are_truist(got):
    assert "SunTrust" not in set(got["by_bank"]["bank"])
    assert set(got["by_bank"]["bank"]) == set(got["banks"]["bank"])
    assert len(set(got["banks"]["bank"])) == 16


def test_sum_over_banks_is_the_log_total(got):
    per_month = got["by_bank"].groupby("month")["complaints_n"].sum()
    log = got["cleaning_log"].set_index("month")["kept_n"]
    assert (per_month == log[log > 0]).all()
    assert per_month.sum() == log.sum()


def test_log_balances(got, raw):
    r, _ = raw
    log = got["cleaning_log"]
    assert (log["arrived_n"] == log["kept_n"] + log["dropped_other_company_n"] + log["dropped_before_period_n"]).all()
    assert log["arrived_n"].sum() == len(r)
    assert list(log["month"]) == sorted(set(r["Date received"].str[:7]))


# --- months --------------------------------------------------------------------------------------------------------

def test_month_status_and_now_from_the_snapshot_day(got):
    t = got["by_bank"].drop_duplicates("month").set_index("month")
    assert t.loc["2026-07", "month_status"] == "closed"     # ends 07-31, 103 days before 2026-11-11
    assert t.loc["2026-08", "month_status"] == "complete"   # 72 days
    assert t.loc["2026-09", "month_status"] == "complete"   # 42 days
    assert t.loc["2026-10", "month_status"] == "recent"     # 11 days
    now = sorted(t.index[t["in_now"] == "yes"])
    assert now == [oracle.add_months("2025-08", i) for i in range(12)]
    assert set(t["in_now"]) == {"yes", "no"}
    m = dict(zip(got["meta"]["key"], got["meta"]["value"]))
    assert (m["last_closed_month"], m["last_complete_month"], m["now_from"], m["now_to"]) == \
           ("2026-07", "2026-09", "2025-08", "2026-07")


@pytest.mark.parametrize("last_modified, july", [("Sun, 08 Nov 2026 00:05:00 GMT", "closed"),
                                                 ("Sat, 07 Nov 2026 23:55:00 GMT", "complete")])
def test_closed_threshold_is_exactly_100_days(cfg, last_modified, july):
    meta = dict(META, last_modified=last_modified)
    t = prepare.prepare(cfg, ZIP, meta, RUN, NOW)["by_bank"]
    assert set(t[t["month"] == "2026-07"]["month_status"]) == {july}


def test_snapshot_date_is_the_utc_day(cfg):
    assert prepare.snapshot_date(META) == dt.date(2026, 11, 11)


def test_numbers_do_not_depend_on_the_run_day(cfg, got):
    later = prepare.prepare(cfg, ZIP, META, "other-run", NOW + dt.timedelta(days=40))
    for name in ("by_bank", "by_state", "banks", "cleaning_log"):
        assert_same(later[name], got[name], name)
    a, b = dict(zip(later["meta"]["key"], later["meta"]["value"])), dict(zip(got["meta"]["key"], got["meta"]["value"]))
    assert {k for k in a if a[k] != b[k]} == {"run_id", "written_at"}


def test_by_state_now_equals_direct_count(got, raw):
    _, k = raw
    keep = set(settings.load()["states"]["keep"])
    months = {oracle.add_months("2025-08", i) for i in range(12)}
    d = k[k["State"].isin(keep) & k["Date received"].str[:7].isin(months)]
    s = got["by_state"]
    assert s[s["period"] == "now"]["complaints_n"].sum() == len(d)


def test_by_state_years_are_closed_months_with_a_state(got, raw, cfg):
    _, k = raw
    keep = set(cfg["states"]["keep"])
    s = got["by_state"]
    assert set(s["state"]) <= keep
    assert set(s["period"]) == {str(y) for y in range(2020, 2027)} | {"now"}
    d = k[k["State"].isin(keep) & (k["Date received"].str[:4] == "2026") & (k["Date received"].str[:7] <= "2026-07")]
    assert s[s["period"] == "2026"]["complaints_n"].sum() == len(d)


# --- comparisons ---------------------------------------------------------------------------------------------------

def test_not_compared_groups_and_spikes_have_no_comparison(got, cfg):
    b = got["by_bank"]
    nc = b[b["product_group"].isin(cfg["compare"]["not_compared_groups"])]
    assert len(nc) > 0 and nc[["peer_n", "expected_peer_money_sum"]].sum().sum() == 0
    s = got["by_state"]
    assert s[s["product_group"].isin(cfg["compare"]["not_compared_groups"])]["own_n"].sum() == 0
    assert b[b["month_status"] != "closed"]["peer_n"].sum() == 0
    assert b["spike_n"].sum() > 0


def test_spike_days_leave_the_comparison_but_stay_in_counts(cfg, got):
    c = copy.deepcopy(cfg)
    c["spikes"]["excluded"] = []
    t = prepare.prepare(c, ZIP, META, RUN, NOW)
    assert t["by_bank"]["complaints_n"].sum() == got["by_bank"]["complaints_n"].sum()
    assert t["by_bank"]["spike_n"].sum() == 0
    assert t["by_bank"]["peer_n"].sum() > got["by_bank"]["peer_n"].sum()


def _hand_rows(spec, month="2024-03-10"):
    """Complaints in one cell (checking, "Managing an account", 2024): spec = {company: (complaints, with money)}."""
    rows, n = [], 0
    for company, (total, money) in spec.items():
        for i in range(total):
            n += 1
            rows.append({"Date received": month, "Product": "Checking or savings account", "Sub-product": "Checking account",
                         "Issue": "Managing an account", "Sub-issue": "Deposits and withdrawals",
                         "Company public response": "", "Company": company, "State": "NY", "ZIP code": "10001",
                         "Tags": "", "Submitted via": "Web", "Date sent to company": month,
                         "Company response to consumer": "Closed with monetary relief" if i < money else "Closed with explanation",
                         "Timely response?": "Yes", "Complaint ID": str(98000000 + n)})
    return rows


def test_peer_and_own_expected_by_hand(cfg, tmp_path):
    # A: 3 complaints, 1 with money; B: 4, 2 with money; C: 3, none. min_cell_n = 3.
    rows = _hand_rows({"CITIBANK, N.A.": (3, 1), "WELLS FARGO & COMPANY": (4, 2), "PNC Bank N.A.": (3, 0)})
    t = prepare.prepare(cfg, make_zip(tmp_path / "h.zip", rows), META, RUN, NOW)
    b = t["by_bank"].groupby("bank")[["peer_n", "peer_money_n", "expected_peer_money_sum", "complaints_n"]].sum()
    assert math.isclose(b.loc["Citibank", "expected_peer_money_sum"], 3 * 2 / 7)        # others: 7 complaints, 2 money
    assert math.isclose(b.loc["Wells Fargo", "expected_peer_money_sum"], 4 * 1 / 6)     # others: 6, 1 money
    assert math.isclose(b.loc["PNC", "expected_peer_money_sum"], 3 * 3 / 7)             # others: 7, 3 money
    assert list(b["peer_n"]) == list(b["complaints_n"])
    assert b.loc["Wells Fargo", "peer_money_n"] == 2
    s = t["by_state"]
    s = s[s["period"] == "2024"].groupby("bank")[["own_n", "own_money_n", "expected_own_money_sum"]].sum()
    assert math.isclose(s.loc["Citibank", "expected_own_money_sum"], 1.0)               # 3 x 1/3
    assert math.isclose(s.loc["Wells Fargo", "expected_own_money_sum"], 2.0)            # 4 x 2/4
    assert s.loc["PNC", "own_money_n"] == 0


def test_peer_threshold_by_hand(cfg, tmp_path):
    # C has only 2 complaints: for A the others are 2 + 3 = 5 (enough); C's own cell (2) is below 3.
    rows = _hand_rows({"CITIBANK, N.A.": (3, 1), "WELLS FARGO & COMPANY": (3, 0), "PNC Bank N.A.": (2, 2)})
    t = prepare.prepare(cfg, make_zip(tmp_path / "i.zip", rows), META, RUN, NOW)
    s = t["by_state"]
    s = s[s["period"] == "2024"].set_index("bank")
    assert s.loc["PNC", "own_n"] == 0 and s.loc["Citibank", "own_n"] == 3
    log = t["cleaning_log"].set_index("month").loc["2024-03"]
    assert log["no_own_n"] == 2 and log["no_peer_n"] == 0


def test_small_cells_get_no_expected_share(cfg, got):
    c = copy.deepcopy(cfg)
    c["compare"]["min_cell_n"] = 10 ** 6
    t = prepare.prepare(c, ZIP, META, RUN, NOW)
    assert t["by_bank"]["peer_n"].sum() == 0 and t["by_state"]["own_n"].sum() == 0
    assert t["cleaning_log"]["no_peer_n"].sum() == t["cleaning_log"]["no_own_n"].sum() > 0


# --- names, refusals -----------------------------------------------------------------------------------------------

def _first_row(rows, **match):
    return next(r for r in rows if all(r[k] == v for k, v in match.items()))


def _add(rows, base, **changes):
    r = dict(base)
    r.update(changes)
    rows.append(r)
    return r


def test_new_sub_issue_is_unmapped_and_counted(cfg, tmp_path):
    rows = sample_rows()
    base = _first_row(rows, Company="WELLS FARGO & COMPANY", Product="Checking or savings account")
    _add(rows, base, **{"Sub-issue": "A sub-issue CFPB invented tomorrow", "Date received": "2026-09-15",
                        "Complaint ID": "99000001"})
    t = prepare.prepare(cfg, make_zip(tmp_path / "a.zip", rows), META, RUN, NOW)
    b = t["by_bank"]
    assert b[(b["theme"] == "Unmapped") & (b["month"] == "2026-09")]["complaints_n"].sum() == 1
    assert t["cleaning_log"].set_index("month").loc["2026-09", "unmapped_n"] == 1
    m = dict(zip(t["meta"]["key"], t["meta"]["value"]))
    assert m["unmapped_last_complete_n"] == "1"
    assert_same(t["by_bank"], oracle.recount(raw_frame(rows), cfg, META, RUN, NOW)["by_bank"], "by_bank")


def test_new_sub_product_takes_the_product_default(cfg, tmp_path):
    rows = sample_rows()
    base = _first_row(rows, Company="CITIBANK, N.A.", Product="Credit card")
    _add(rows, base, **{"Sub-product": "A brand-new card kind", "Date received": "2025-05-05", "Complaint ID": "99000002"})
    t = prepare.prepare(cfg, make_zip(tmp_path / "b.zip", rows), META, RUN, NOW)
    assert_same(t["by_bank"], oracle.recount(raw_frame(rows), cfg, META, RUN, NOW)["by_bank"], "by_bank")


def test_unknown_product_of_a_listed_bank_is_refused(cfg, tmp_path):
    rows = sample_rows()
    base = _first_row(rows, Company="CITIBANK, N.A.")
    _add(rows, base, Product="Buy now, pay later", **{"Complaint ID": "99000003", "Date received": "2025-05-05"})
    with pytest.raises(prepare.PrepareError) as e:
        prepare.prepare(cfg, make_zip(tmp_path / "c.zip", rows), META, RUN, NOW)
    assert "Buy now, pay later" in str(e.value)


def test_unknown_product_of_another_company_is_fine(cfg, tmp_path):
    rows = sample_rows()
    base = _first_row(rows, Company="CITIBANK, N.A.")
    _add(rows, base, Product="Buy now, pay later", Company="SOME FINTECH INC",
         **{"Complaint ID": "99000004", "Date received": "2025-05-05"})
    t = prepare.prepare(cfg, make_zip(tmp_path / "d.zip", rows), META, RUN, NOW)
    assert t["cleaning_log"]["dropped_other_company_n"].sum() == \
           oracle.recount(raw_frame(rows), cfg, META, RUN, NOW)["cleaning_log"]["dropped_other_company_n"].sum()


def test_missing_column_is_refused(cfg, tmp_path):
    rows = sample_rows()
    cols = [c for c in rows[0] if c != "Timely response?"]
    with pytest.raises(prepare.PrepareError) as e:
        prepare.prepare(cfg, make_zip(tmp_path / "e.zip", rows, cols), META, RUN, NOW)
    assert "Timely response?" in str(e.value)


@pytest.mark.parametrize("column, value", [("Date received", "11/05/2026"), ("Date sent to company", "2026-13-01x")])
def test_bad_date_is_refused(cfg, tmp_path, column, value):
    rows = sample_rows()
    rows[5][column] = value
    with pytest.raises(prepare.PrepareError):
        prepare.prepare(cfg, make_zip(tmp_path / "f.zip", rows), META, RUN, NOW)


def test_empty_issue_has_a_theme(got, raw):
    _, k = raw
    assert (k["Issue"] == "").sum() >= 1
    assert "Unmapped" not in set(got["by_bank"]["theme"])


def test_temporary_folder_is_removed(cfg, tmp_path, monkeypatch):
    t = tmp_path / "tmp"
    t.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(t))
    prepare.prepare(cfg, ZIP, META, RUN, NOW)
    assert list(t.iterdir()) == []


# --- CSV and CLI ---------------------------------------------------------------------------------------------------

def test_write_tables_csv_rules(got, tmp_path):
    prepare.write_tables(got, tmp_path / "out")
    for name in got:
        assert (tmp_path / "out" / f"{name}.csv").is_file()
    with open(tmp_path / "out" / "by_bank.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == len(got["by_bank"])
    for r in rows[:500]:
        for col, v in r.items():
            if col.endswith("_n") or col == "year":
                assert v.isdigit(), (col, v)
            if col.endswith("_sum"):
                float(v)
        assert r["in_now"] in ("yes", "no") and len(r["month"]) == 7
    sums = [float(r["expected_peer_money_sum"]) for r in rows]
    assert sums == [float(x) for x in got["by_bank"]["expected_peer_money_sum"]]   # full precision
    with open(tmp_path / "out" / "meta.csv", newline="") as f:
        assert [r["key"] for r in csv.DictReader(f)] == oracle.META_KEYS


def test_rows_sorted_by_grain(got):
    for name, keys in (("by_bank", oracle.BY_BANK_KEYS), ("by_state", oracle.BY_STATE_KEYS), ("banks", ["bank"]),
                       ("cleaning_log", ["month"])):
        t = got[name]
        assert t.equals(t.sort_values(keys).reset_index(drop=True)), name
        assert not t.duplicated(keys).any(), name


def test_cli(tmp_path, monkeypatch, capsys, cfg):
    monkeypatch.setattr(settings, "load", lambda path=None: cfg)
    assert prepare.main(["--raw-dir", str(FIXTURE), "--out-dir", str(tmp_path / "s")]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert [line.split(":")[0] for line in out] == cfg["sheets"]["tables"]
    assert all((tmp_path / "s" / f"{n}.csv").is_file() for n in cfg["sheets"]["tables"])


def test_cli_error(tmp_path, monkeypatch, capsys, cfg):
    monkeypatch.setattr(settings, "load", lambda path=None: cfg)
    rows = sample_rows()
    d = tmp_path / "raw"
    d.mkdir()
    make_zip(d / "complaints.csv.zip", rows, [c for c in rows[0] if c != "State"])
    (d / "complaints.csv.zip.meta.json").write_text(json.dumps(META))
    assert prepare.main(["--raw-dir", str(d), "--out-dir", str(tmp_path / "s")]) == 1
    assert capsys.readouterr().err.startswith("prepare: ")
    assert not (tmp_path / "s").exists() or list((tmp_path / "s").iterdir()) == []
