"""A fake Google Sheet with the gspread.Spreadsheet methods docs/write.md allows.

Behaves like the real API where the writer depends on it: values land only inside a tab's grid,
`batch_update` applies all of its requests or none, `values_get` drops trailing empty cells and rows,
RAW keeps value types. Faults can be injected to prove the writer's guarantees.
"""
import copy
import json
import re

import requests

RANGE_WRITE = re.compile(r"^'(?P<title>[^']+)'!A(?P<row>\d+)$")
RANGE_READ = re.compile(r"^'(?P<title>[^']+)'$")


class APIError(Exception):
    """Stands for any non-network error of the real API (gspread.exceptions.APIError)."""


class Tab:
    def __init__(self, sheet_id, title, rows, cols):
        self.id, self.title, self.row_count, self.col_count = sheet_id, title, rows, cols
        self.hidden = False
        self.cells = {}  # (row, col) zero-based -> value

    def grid(self):
        """Values as values_get returns them: trailing empty cells and rows dropped."""
        rows = []
        for r in range(self.row_count):
            row = [self.cells.get((r, c), "") for c in range(self.col_count)]
            while row and row[-1] == "":
                row.pop()
            rows.append(row)
        while rows and not rows[-1]:
            rows.pop()
        return rows


class FakeBook:
    def __init__(self):
        self.tabs = []
        self.next_id = 100
        self.calls = []                       # (method, detail) in call order
        self.fail_values_update_at = None     # 1-based call number that raises APIError
        self.corrupt_values_update_at = None  # 1-based call number whose first value is altered
        self.switch_fault = None              # "error", "timeout_before", "timeout_after"
        self.switch_fault_times = 1           # how many switch calls the fault hits
        self.fail_delete = False              # a batch of deleteSheet requests raises APIError
        self._values_updates = 0

    # ---- helpers for tests ----
    def tab(self, title):
        for t in self.tabs:
            if t.title == title:
                return t
        raise KeyError(title)

    # ---- gspread.Spreadsheet subset ----
    def worksheets(self):
        return list(self.tabs)

    def add_worksheet(self, title, rows, cols, index=None):
        if any(t.title == title for t in self.tabs):
            raise APIError(f"tab exists: {title}")
        self.next_id += 1
        tab = Tab(self.next_id, title, rows, cols)
        self.tabs.append(tab)
        self.calls.append(("add_worksheet", title))
        return tab

    def values_update(self, range, params=None, body=None):
        self._values_updates += 1
        size = len(json.dumps(body["values"]).encode("utf-8"))
        self.calls.append(("values_update", {"range": range, "params": dict(params or {}), "bytes": size,
                                             "rows": len(body["values"])}))
        if self.fail_values_update_at == self._values_updates:
            raise APIError("injected failure on values_update")
        m = RANGE_WRITE.match(range)
        if not m:
            raise APIError(f"bad range {range!r}")
        if (params or {}).get("valueInputOption") != "RAW":
            raise APIError("valueInputOption must be RAW")
        tab, start = self.tab(m["title"]), int(m["row"]) - 1
        values = copy.deepcopy(body["values"])
        if self.corrupt_values_update_at == self._values_updates and values and values[0]:
            values[0][0] = "CORRUPTED"
        for r, row in enumerate(values):
            if start + r >= tab.row_count or len(row) > tab.col_count:
                raise APIError("range exceeds grid limits")
            for c, v in enumerate(row):
                tab.cells[(start + r, c)] = v
        return {}

    def values_get(self, range, params=None):
        self.calls.append(("values_get", {"range": range, "params": dict(params or {})}))
        m = RANGE_READ.match(range)
        if not m:
            raise APIError(f"bad range {range!r}")
        return {"range": range, "values": self.tab(m["title"]).grid()}

    def batch_update(self, body):
        reqs = body["requests"]
        is_switch = any("copyPaste" in r for r in reqs)
        self.calls.append(("batch_update", {"switch": is_switch, "requests": copy.deepcopy(reqs)}))
        if self.fail_delete and any("deleteSheet" in r for r in reqs):
            raise APIError("injected failure on deleting tabs")
        fault = self.switch_fault if is_switch and self.switch_fault_times > 0 else None
        if fault:
            self.switch_fault_times -= 1
        if fault == "error":
            raise APIError("injected failure on the switch")
        if fault == "timeout_before":
            raise requests.exceptions.ReadTimeout("injected timeout, nothing applied")
        state = copy.deepcopy(self.tabs)
        by_id = {t.id: t for t in state}
        for req in reqs:
            self._apply(req, by_id)
        gone = {r["deleteSheet"]["sheetId"] for r in reqs if "deleteSheet" in r}
        self.tabs = [t for t in state if t.id not in gone]
        if fault == "timeout_after":
            raise requests.exceptions.ReadTimeout("injected timeout, request applied")
        return {}

    def _apply(self, req, by_id):
        (kind, spec), = req.items()
        if kind == "updateSheetProperties":
            props = spec["properties"]
            fields = [f.strip() for f in spec["fields"].split(",")]
            tab = by_id[props["sheetId"]]
            grid = props.get("gridProperties", {})
            if "gridProperties" in fields or "gridProperties.rowCount" in fields:
                tab.row_count = grid["rowCount"]
            if "gridProperties" in fields or "gridProperties.columnCount" in fields:
                tab.col_count = grid["columnCount"]
            if "hidden" in fields:
                tab.hidden = props["hidden"]
            tab.cells = {k: v for k, v in tab.cells.items() if k[0] < tab.row_count and k[1] < tab.col_count}
        elif kind == "updateCells":
            if spec.get("fields") != "userEnteredValue" or spec.get("rows"):
                raise APIError("only clearing updateCells is expected")
            rng = spec["range"]
            tab = by_id[rng["sheetId"]]
            r0, r1 = rng.get("startRowIndex", 0), rng.get("endRowIndex", tab.row_count)
            c0, c1 = rng.get("startColumnIndex", 0), rng.get("endColumnIndex", tab.col_count)
            tab.cells = {k: v for k, v in tab.cells.items() if not (r0 <= k[0] < r1 and c0 <= k[1] < c1)}
        elif kind == "copyPaste":
            if spec.get("pasteType", "PASTE_NORMAL") != "PASTE_NORMAL":
                raise APIError("only PASTE_NORMAL is expected")
            src, dst = spec["source"], spec["destination"]
            s_tab, d_tab = by_id[src["sheetId"]], by_id[dst["sheetId"]]
            sr0, sr1 = src.get("startRowIndex", 0), src.get("endRowIndex", s_tab.row_count)
            sc0, sc1 = src.get("startColumnIndex", 0), src.get("endColumnIndex", s_tab.col_count)
            dr0, dc0 = dst.get("startRowIndex", 0), dst.get("startColumnIndex", 0)
            if dr0 + (sr1 - sr0) > d_tab.row_count or dc0 + (sc1 - sc0) > d_tab.col_count:
                raise APIError("paste exceeds grid limits")
            for r in range(sr0, sr1):
                for c in range(sc0, sc1):
                    key = (dr0 + r - sr0, dc0 + c - sc0)
                    if (r, c) in s_tab.cells:
                        d_tab.cells[key] = s_tab.cells[(r, c)]
                    else:
                        d_tab.cells.pop(key, None)
        elif kind == "deleteSheet":
            if spec["sheetId"] not in by_id:
                raise APIError("no such tab")
        else:
            raise APIError(f"unexpected request {kind}")
