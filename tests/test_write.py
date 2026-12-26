"""Contract tests for docs/write.md (src/write.py) against the fake book in tests/fake_sheets.py.

Copied from nyc-rideshare-analysis/tests/test_write.py; only the sample tables are this
project's five sheet tables (docs/prepare.md).
"""
import copy

import pytest

from src import settings
from src import write as w
from tests.fake_sheets import FakeBook

RUN1, RUN2 = "run-1", "run-2"
NAMES = ["by_bank", "by_state", "banks", "cleaning_log", "meta"]


@pytest.fixture
def cfg():
    return copy.deepcopy(settings.load())


def tables(run_id, n_area=5, zone_rows=None):
    """Small typed tables in the shape read_tables returns (n_area = rows of by_bank)."""
    by_bank = [["bank", "product_group", "theme", "month", "year", "month_status", "in_now", "complaints_n",
                "closed_n", "relief_money_n", "peer_n", "expected_peer_money_sum"]]
    for i in range(n_area):
        by_bank.append(["Chase", "Credit card", "Purchase dispute", "2026-07", 2026, "closed", "yes", 10 + i, 9 + i,
                        2, 8 + i, 1.25 + i / 7])
    return {
        "by_bank": by_bank,
        "by_state": [["bank", "state", "product_group", "period", "complaints_n", "own_n", "expected_own_money_sum"],
                     ["PNC", "PA", "Mortgage", "2024", 12, 10, 1.5], ["PNC", "PA", "Mortgage", "now", 7, 5, 0.75]],
        "banks": zone_rows or [["bank", "cfpb_names", "first_month", "last_month", "ended"],
                               ["Discover", "DISCOVER BANK", "2020-01", "2026-03", "2026-03"],
                               ["HSBC", "HSBC NORTH AMERICA HOLDINGS INC.", "2020-01", "2026-10", ""]],
        "cleaning_log": [["month", "arrived_n", "kept_n", "dropped_other_company_n"], ["2026-07", 20, 15, 5]],
        "meta": [["key", "value"], ["snapshot_day", "2026-11-11"], ["run_id", run_id]],
    }


def trimmed(rows):
    out = []
    for row in rows:
        row = list(row)
        while row and row[-1] == "":
            row.pop()
        out.append(row)
    while out and not out[-1]:
        out.pop()
    return out


def working(book):
    return {n: book.tab(n).grid() for n in NAMES}


def assert_working_equals(book, t):
    for n in NAMES:
        tab = book.tab(n)
        assert tab.grid() == trimmed(t[n]), n
        assert (tab.row_count, tab.col_count) == (len(t[n]), len(t[n][0])), (n, "exact size, no tail")


def switch_calls(book):
    return [d for m, d in book.calls if m == "batch_update" and d["switch"]]


# ---------- read_tables ----------

def test_read_tables_types_and_order(cfg, tmp_path):
    files = {
        "by_bank": "bank,product_group,theme,month,year,month_status,in_now,complaints_n,expected_peer_money_sum\n"
                   "Chase,Credit card,Purchase dispute,2026-07,2026,closed,yes,12,3.4285714285714284\n",
        "by_state": "bank,state,product_group,period,complaints_n,own_n,expected_own_money_sum\nPNC,PA,Mortgage,2024,12,10,1.5\n",
        "banks": "bank,cfpb_names,first_month,last_month,ended\nDiscover,DISCOVER BANK,2020-01,2026-03,2026-03\n"
                 "HSBC,HSBC NORTH AMERICA HOLDINGS INC.,2020-01,2026-10,\n",
        "cleaning_log": "month,arrived_n,kept_n\n2026-07,20,15\n",
        "meta": "key,value\nsnapshot_day,2026-11-11\nrun_id,r1\n",
    }
    for name, text in files.items():
        (tmp_path / f"{name}.csv").write_text(text, encoding="utf-8")
    t = w.read_tables(cfg, str(tmp_path))
    assert list(t) == cfg["sheets"]["tables"]
    assert t["by_bank"][1] == ["Chase", "Credit card", "Purchase dispute", "2026-07", 2026, "closed", "yes", 12,
                               3.4285714285714284]
    assert type(t["by_bank"][1][4]) is int and type(t["by_bank"][1][7]) is int and type(t["by_bank"][1][8]) is float
    assert t["by_state"][1] == ["PNC", "PA", "Mortgage", "2024", 12, 10, 1.5]
    assert type(t["by_state"][1][3]) is str, "period stays text"
    assert t["banks"][2] == ["HSBC", "HSBC NORTH AMERICA HOLDINGS INC.", "2020-01", "2026-10", ""]
    assert t["cleaning_log"][1] == ["2026-07", 20, 15]
    assert t["meta"][1] == ["snapshot_day", "2026-11-11"]


# ---------- the write ----------

def test_first_write_creates_tabs_and_equals_tables(cfg):
    book, t = FakeBook(), tables(RUN1)
    w.write(book, t, cfg, RUN1)
    assert_working_equals(book, t)
    assert [x.title for x in book.tabs if not x.title.startswith(cfg["sheets"]["stage_prefix"])] == NAMES


def test_drafts_hidden_sized_and_removed(cfg):
    book, t = FakeBook(), tables(RUN1)
    warnings = w.write(book, t, cfg, RUN1)
    assert warnings == []
    prefix = cfg["sheets"]["stage_prefix"]
    assert [x.title for x in book.tabs] == NAMES, "only the working tabs remain after a write"
    assert all(not x.hidden for x in book.tabs)
    first = next(d for m, d in book.calls if m == "batch_update" and not d["switch"])
    props = [r["updateSheetProperties"]["properties"] for r in first["requests"] if "updateSheetProperties" in r]
    sized = {p["sheetId"]: (p["gridProperties"]["rowCount"], p["gridProperties"]["columnCount"], p.get("hidden"))
             for p in props}
    assert len(sized) == len(NAMES)
    assert sorted(v for v in sized.values()) == sorted((len(t[n]), len(t[n][0]), True) for n in NAMES)
    deletes = [r for m, d in book.calls if m == "batch_update" for r in d["requests"] if "deleteSheet" in r]
    assert len(deletes) == len(NAMES)
    assert book.calls[-1][0] == "batch_update" and "deleteSheet" in book.calls[-1][1]["requests"][0]
    assert not any(x.title.startswith(prefix) for x in book.tabs)


def test_draft_removal_failure_is_a_warning(cfg):
    book, t = FakeBook(), tables(RUN1)
    book.fail_delete = True
    warnings = w.write(book, t, cfg, RUN1)
    assert len(warnings) == 1
    assert_working_equals(book, t)


def test_second_write_does_not_duplicate(cfg):
    book, t = FakeBook(), tables(RUN1)
    w.write(book, t, cfg, RUN1)
    t2 = tables(RUN2)
    w.write(book, t2, cfg, RUN2)
    assert_working_equals(book, t2)
    assert len(book.tabs) == len(NAMES), "no extra tabs"


def test_shorter_table_leaves_no_tail(cfg):
    book = FakeBook()
    w.write(book, tables(RUN1, n_area=40), cfg, RUN1)
    t2 = tables(RUN2, n_area=3)
    w.write(book, t2, cfg, RUN2)
    assert_working_equals(book, t2)
    assert book.tab("by_bank").row_count == 4


def test_every_value_write_is_raw_to_a_draft_and_within_chunk(cfg):
    cfg["sheets"]["chunk_bytes"] = 400
    book, t = FakeBook(), tables(RUN1, n_area=60)
    w.write(book, t, cfg, RUN1)
    updates = [d for m, d in book.calls if m == "values_update"]
    assert len(updates) > len(NAMES), "a big table must be split into several requests"
    prefix = cfg["sheets"]["stage_prefix"]
    for d in updates:
        assert d["params"] == {"valueInputOption": "RAW"}
        assert d["bytes"] <= 400
        assert d["range"].startswith(f"'{prefix}"), "values go only to drafts"
    assert_working_equals(book, t)


def test_single_row_over_chunk_raises(cfg):
    cfg["sheets"]["chunk_bytes"] = 40
    book = FakeBook()
    with pytest.raises(w.WriteError):
        w.write(book, tables(RUN1), cfg, RUN1)


def test_reads_are_unformatted(cfg):
    book = FakeBook()
    w.write(book, tables(RUN1), cfg, RUN1)
    reads = [d for m, d in book.calls if m == "values_get"]
    assert reads and all(d["params"].get("valueRenderOption") == "UNFORMATTED_VALUE" for d in reads)


def test_one_switch_with_every_table(cfg):
    book = FakeBook()
    w.write(book, tables(RUN1), cfg, RUN1)
    sw = switch_calls(book)
    assert len(sw) == 1
    ids = {x.title: x.id for x in book.tabs}
    pasted = {r["copyPaste"]["destination"]["sheetId"] for r in sw[0]["requests"] if "copyPaste" in r}
    assert pasted == {ids[n] for n in NAMES}


def test_month_stays_text(cfg):
    book = FakeBook()
    w.write(book, tables(RUN1), cfg, RUN1)
    assert book.tab("by_bank").cells[(1, 3)] == "2026-07"
    assert isinstance(book.tab("by_bank").cells[(1, 4)], int)
    assert book.tab("by_state").cells[(2, 3)] == "now" and book.tab("by_state").cells[(1, 3)] == "2024"


def test_run_id_must_match_meta(cfg):
    book = FakeBook()
    with pytest.raises(w.WriteError):
        w.write(book, tables(RUN1), cfg, RUN2)
    assert book.calls == [], "refused before touching the book"


# ---------- failures keep the working tabs ----------

def prepared_book(cfg):
    book = FakeBook()
    w.write(book, tables(RUN1), cfg, RUN1)
    book.calls.clear()
    book._values_updates = 0
    return book, working(book)


def test_failure_mid_values_keeps_working_tabs(cfg):
    book, before = prepared_book(cfg)
    book.fail_values_update_at = 3
    with pytest.raises(w.WriteError):
        w.write(book, tables(RUN2, n_area=10), cfg, RUN2)
    assert working(book) == before
    assert not switch_calls(book)


def test_corrupted_draft_is_caught_before_switch(cfg):
    book, before = prepared_book(cfg)
    book.corrupt_values_update_at = 2
    with pytest.raises(w.WriteError):
        w.write(book, tables(RUN2), cfg, RUN2)
    assert working(book) == before
    assert not switch_calls(book)


def test_switch_error_keeps_working_tabs(cfg):
    book, before = prepared_book(cfg)
    book.switch_fault = "error"
    with pytest.raises(w.WriteError):
        w.write(book, tables(RUN2), cfg, RUN2)
    assert working(book) == before
    assert len(switch_calls(book)) == 1, "no retry after a non-network error"


def test_switch_timeout_after_apply_is_success_without_retry(cfg):
    book, _ = prepared_book(cfg)
    book.switch_fault = "timeout_after"
    t2 = tables(RUN2)
    w.write(book, t2, cfg, RUN2)
    assert_working_equals(book, t2)
    assert len(switch_calls(book)) == 1
    assert ("values_get", {"range": "'meta'", "params": {"valueRenderOption": "UNFORMATTED_VALUE"}}) in book.calls


def test_switch_timeout_before_apply_retries_once(cfg):
    book, _ = prepared_book(cfg)
    book.switch_fault = "timeout_before"
    t2 = tables(RUN2)
    w.write(book, t2, cfg, RUN2)
    assert_working_equals(book, t2)
    assert len(switch_calls(book)) == 2


def test_switch_timeout_twice_raises_and_keeps_working(cfg):
    book, before = prepared_book(cfg)
    book.switch_fault, book.switch_fault_times = "timeout_before", 2
    with pytest.raises(w.WriteError):
        w.write(book, tables(RUN2), cfg, RUN2)
    assert working(book) == before
    assert len(switch_calls(book)) == 2


# ---------- open_book ----------

def test_open_book_without_key_or_id_raises(cfg, monkeypatch, tmp_path):
    monkeypatch.setenv("GOOGLE_KEY_FILE", str(tmp_path / "missing.json"))
    monkeypatch.setenv(cfg["sheets"]["targets"]["test"], "some-id")
    with pytest.raises(w.WriteError):
        w.open_book(cfg, "test")
    key = tmp_path / "key.json"
    key.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("GOOGLE_KEY_FILE", str(key))
    monkeypatch.delenv(cfg["sheets"]["targets"]["test"], raising=False)
    with pytest.raises(w.WriteError):
        w.open_book(cfg, "test")
    with pytest.raises(w.WriteError):
        w.open_book(cfg, "staging")
