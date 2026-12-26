"""Live check of the sheet writer on the real TEST Google Sheet.

Copied from nyc-rideshare-analysis/checks/sheet_live.py with this project's tables, plus what the
rideshare check never did on the real API: after every write the draft tabs are gone and no warning came back.

Needs the key and SHEET_ID_TEST. Proves on the real API what tests/test_write.py proves on the fake:
an exact copy, no duplicates on a repeat, no tail after a shorter table, a write that fails midway leaves
the working tabs as they were, months stay text. Report: checks/sheet-live-report.txt.
Run from the repo root:  SHEET_ID_TEST=<id> .venv/bin/python -m checks.sheet_live
"""
import copy
import os
import sys
import time

from src import settings
from src import write as w

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGET = "test"   # never the live sheet


class FailingBook:
    """The real book, but the n-th values_update raises: a write broken midway."""

    def __init__(self, book, fail_at):
        self._book, self._fail_at, self._n = book, fail_at, 0

    def __getattr__(self, name):
        return getattr(self._book, name)

    def values_update(self, *args, **kwargs):
        self._n += 1
        if self._n == self._fail_at:
            raise RuntimeError("injected failure midway through the drafts")
        return self._book.values_update(*args, **kwargs)


def with_run_id(tables, run_id):
    t = copy.deepcopy(tables)
    t["meta"] = [row if row[0] != w.RUN_ID_KEY else [w.RUN_ID_KEY, run_id] for row in t["meta"]]
    return t


def working(book, names):
    out = {}
    for name in names:
        rows = book.values_get(f"'{name}'", params=w.UNFORMATTED).get("values", [])
        tab = next(x for x in book.worksheets() if x.title == name)
        out[name] = (tab.row_count, tab.col_count, rows)
    return out


def main():
    cfg = settings.load()
    names = cfg["sheets"]["tables"]
    tables = w.read_tables(cfg)
    book = w.open_book(cfg, TARGET)
    lines, bad = [], 0

    def report(ok, text):
        nonlocal bad
        bad += 0 if ok else 1
        lines.append(("ok   " if ok else "FAIL ") + text)

    def pause():
        """One step reads every tab; wait so the next step stays under Google's per-minute read quota."""
        time.sleep(cfg["sheets"]["quota_pause_s"])

    def no_drafts(warnings, label):
        prefix = cfg["sheets"]["stage_prefix"]
        report(warnings == [], f"{label}: no warnings from the writer ({warnings})")
        left = [x.title for x in book.worksheets() if x.title.startswith(prefix)]
        report(left == [], f"{label}: draft tabs removed ({left})")

    def same_as(state, t, label):
        for name in names:
            rows, cols = len(t[name]), len(t[name][0])
            got_rows, got_cols, values = state[name]
            report((got_rows, got_cols) == (rows, cols), f"{label}: {name} size {got_rows}x{got_cols} = {rows}x{cols}")
            report(w._trimmed(values) == w._trimmed(t[name]), f"{label}: {name} values equal the table")

    full = with_run_id(tables, "live-check-full")
    no_drafts(w.write(book, full, cfg, "live-check-full"), "first write")
    state = working(book, names)
    same_as(state, full, "first write")
    month_col = full["by_bank"][0].index("month")
    report(all(isinstance(r[month_col], str) for r in state["by_bank"][2][1:]), "months stay text")
    period_col = full["by_state"][0].index("period")
    report(all(isinstance(r[period_col], str) for r in state["by_state"][2][1:]), "periods (2024, now) stay text")

    pause()
    again = with_run_id(tables, "live-check-again")
    no_drafts(w.write(book, again, cfg, "live-check-again"), "repeat write")
    same_as(working(book, names), again, "repeat write")

    pause()
    short = with_run_id(tables, "live-check-short")
    short["by_bank"] = short["by_bank"][:101]
    no_drafts(w.write(book, short, cfg, "live-check-short"), "shorter write")
    same_as(working(book, names), short, "shorter by_bank")

    pause()
    before = working(book, names)
    broken = with_run_id(tables, "live-check-broken")
    try:
        w.write(FailingBook(book, fail_at=3), broken, cfg, "live-check-broken")
        report(False, "a write failing midway must raise WriteError")
    except w.WriteError:
        report(True, "a write failing midway raised WriteError")
    pause()
    report(working(book, names) == before, "after the failed write the working tabs are unchanged")

    pause()
    restore = with_run_id(tables, "live-check-restore")
    no_drafts(w.write(book, restore, cfg, "live-check-restore"), "restore")
    same_as(working(book, names), restore, "restore")

    text = "\n".join(lines) + f"\n\n{'GREEN' if bad == 0 else 'RED'}: {bad} failures\n"
    print(text)
    with open(os.path.join(ROOT, "checks", "sheet-live-report.txt"), "w", encoding="utf-8") as fh:
        fh.write(text)
    sys.exit(0 if bad == 0 else 1)


if __name__ == "__main__":
    main()
