"""Independent recount of the five sheet tables from raw rows, with pandas (prepare uses DuckDB SQL).

Written from docs/prepare.md, before prepare exists, and never from prepare's code. Used by
tests/test_prepare.py on the sample and by checks/full.py on a whole snapshot.
"""
import calendar
import csv
import datetime as dt
import email.utils
from pathlib import Path

import pandas as pd

REFERENCE_DIR = Path(__file__).resolve().parent / "reference"

BY_BANK_KEYS = ["bank", "product_group", "theme", "month", "year", "month_status", "in_now"]
BY_BANK_COLS = BY_BANK_KEYS + ["complaints_n", "closed_n", "relief_money_n", "relief_nonmoney_n", "explanation_n",
                               "late_n", "in_progress_n", "spike_n", "peer_n", "peer_money_n", "peer_relief_n",
                               "expected_peer_money_sum", "expected_peer_relief_sum"]
BY_STATE_KEYS = ["bank", "state", "product_group", "period"]
BY_STATE_COLS = BY_STATE_KEYS + ["complaints_n", "closed_n", "relief_money_n", "relief_nonmoney_n", "own_n",
                                 "own_money_n", "own_relief_n", "expected_own_money_sum", "expected_own_relief_sum"]
LOG_COLS = ["month", "arrived_n", "kept_n", "dropped_other_company_n", "dropped_before_period_n", "no_state_n",
            "no_response_n", "in_progress_n", "unmapped_n", "spike_n", "not_compared_n", "no_peer_n", "no_own_n"]
META_KEYS = ["run_id", "source", "snapshot_url", "snapshot_last_modified", "snapshot_etag", "snapshot_size",
             "snapshot_day", "rows_in_snapshot", "max_date_received", "last_closed_month", "last_complete_month",
             "now_from", "now_to", "unmapped_last_complete_n", "kept_last_complete_n", "written_at"]


def read_raw(csv_path) -> pd.DataFrame:
    """Every column as text; empty fields as ''."""
    return pd.read_csv(csv_path, dtype=str, keep_default_na=False)


def references(reference_dir=None):
    d = Path(reference_dir or REFERENCE_DIR)
    read = lambda name: list(csv.DictReader(open(d / name, encoding="utf-8", newline="")))
    return read("banks.csv"), read("product_groups.csv"), read("themes.csv")


def snapshot_day(meta) -> dt.date:
    return email.utils.parsedate_to_datetime(meta["last_modified"]).astimezone(dt.timezone.utc).date()


def _month_end(month):
    y, m = map(int, month.split("-"))
    return dt.date(y, m, calendar.monthrange(y, m)[1])


def add_months(month, k):
    y, m = map(int, month.split("-"))
    i = y * 12 + (m - 1) + k
    return f"{i // 12}-{i % 12 + 1:02d}"


def month_status(month, day, cfg):
    age = (day - _month_end(month)).days
    if age >= cfg["months"]["closed_after_days"]:
        return "closed"
    if age >= cfg["months"]["complete_after_days"]:
        return "complete"
    return "recent"


def last_months(day, cfg):
    """(last closed month, last complete month) counted from the snapshot day."""
    m = f"{day.year}-{day.month:02d}"
    closed = complete = None
    while closed is None:
        s = month_status(m, day, cfg)
        if s in ("closed", "complete") and complete is None:
            complete = m
        if s == "closed":
            closed = m
        m = add_months(m, -1)
    return closed, complete


def _spike(bank, date, cfg):
    return any(bank == r["bank"] and r["from"] <= date <= r["to"] for r in cfg["spikes"]["excluded"])


def annotate(raw, cfg, refs, day):
    """The kept complaints with every per-complaint field of docs/prepare.md."""
    banks, groups, themes = refs
    bank_of = {r["company"]: r["bank"] for r in banks}
    exact = {(r["product"], r["sub_product"]): r["product_group"] for r in groups if r["sub_product"] != "*"}
    default = {r["product"]: r["product_group"] for r in groups if r["sub_product"] == "*"}
    theme_of = {(r["product"], r["issue"], r["sub_issue"]): r["theme"] for r in themes}
    first = cfg["period"]["first_month"] + "-01"
    k = raw[raw["Company"].isin(bank_of) & (raw["Date received"] >= first)].copy()
    resp, p = k["Company response to consumer"], cfg["prepare"]["responses"]
    k["bank"] = k["Company"].map(bank_of)
    k["month"] = k["Date received"].str[:7]
    k["year"] = k["Date received"].str[:4].astype(int)
    k["product_group"] = [exact.get((a, b), default.get(a)) for a, b in zip(k["Product"], k["Sub-product"])]
    assert k["product_group"].notna().all(), "unknown product in the oracle input"
    k["theme"] = [theme_of.get(t, cfg["prepare"]["unmapped_theme"])
                  for t in zip(k["Product"], k["Issue"], k["Sub-issue"])]
    k["money"] = resp == p["money"]
    k["nonmoney"] = resp == p["nonmoney"]
    k["relief"] = k["money"] | k["nonmoney"]
    k["explanation"] = resp == p["explanation"]
    k["closed"] = resp.isin([p["explanation"], p["money"], p["nonmoney"], p["untimely"]])
    k["in_progress"] = resp == p["in_progress"]
    k["no_response"] = resp == ""
    k["late"] = k["Timely response?"] == cfg["prepare"]["late_value"]
    k["state"] = k["State"].where(k["State"].isin(cfg["states"]["keep"]), "")
    k["spike"] = [_spike(b, d, cfg) for b, d in zip(k["bank"], k["Date received"])]
    k["month_status"] = [month_status(m, day, cfg) for m in k["month"]]
    closed, _ = last_months(day, cfg)
    now = {add_months(closed, -i) for i in range(cfg["months"]["now_months"])}
    k["in_now"] = ["yes" if m in now else "no" for m in k["month"]]
    k["not_compared"] = k["product_group"].isin(cfg["compare"]["not_compared_groups"])
    k["comparable"] = k["closed"] & (k["month_status"] == "closed") & ~k["not_compared"] & ~k["spike"]
    _comparisons(k, cfg)
    return k


def _comparisons(k, cfg):
    """Adds in_peer, exp_peer_money, exp_peer_relief, in_own, exp_own_money, exp_own_relief per complaint."""
    n_min = cfg["compare"]["min_cell_n"]
    c = k[k["comparable"]]
    cell = ["product_group", "Issue", "year"]
    per_bank = c.groupby(cell + ["bank"]).agg(n=("money", "size"), m=("money", "sum"), r=("relief", "sum"))
    per_cell = c.groupby(cell).agg(N=("money", "size"), M=("money", "sum"), R=("relief", "sum"))
    j = per_bank.reset_index().merge(per_cell.reset_index(), on=cell)
    j["on"], j["om"], j["or_"] = j["N"] - j["n"], j["M"] - j["m"], j["R"] - j["r"]
    stats = {tuple(r[col] for col in cell + ["bank"]): r for r in j.to_dict("records")}
    in_peer, in_own = [], []
    e_pm, e_pr, e_om, e_or = [], [], [], []
    for key, comp in zip(zip(*(k[col] for col in cell + ["bank"])), k["comparable"]):
        row = stats.get(key) if comp else None
        peer = row is not None and row["on"] >= n_min
        own = row is not None and row["n"] >= n_min
        in_peer.append(peer)
        in_own.append(own)
        e_pm.append(row["om"] / row["on"] if peer else 0.0)
        e_pr.append(row["or_"] / row["on"] if peer else 0.0)
        e_om.append(row["m"] / row["n"] if own else 0.0)
        e_or.append(row["r"] / row["n"] if own else 0.0)
    k["in_peer"], k["in_own"] = in_peer, in_own
    k["exp_peer_money"], k["exp_peer_relief"] = e_pm, e_pr
    k["exp_own_money"], k["exp_own_relief"] = e_om, e_or


def _table(df, keys, cols):
    d = df.assign(
        complaints_n=1, closed_n=df["closed"], relief_money_n=df["money"], relief_nonmoney_n=df["nonmoney"],
        explanation_n=df["explanation"], late_n=df["late"], in_progress_n=df["in_progress"], spike_n=df["spike"],
        peer_n=df["in_peer"], peer_money_n=df["in_peer"] & df["money"], peer_relief_n=df["in_peer"] & df["relief"],
        expected_peer_money_sum=df["exp_peer_money"], expected_peer_relief_sum=df["exp_peer_relief"],
        own_n=df["in_own"], own_money_n=df["in_own"] & df["money"], own_relief_n=df["in_own"] & df["relief"],
        expected_own_money_sum=df["exp_own_money"], expected_own_relief_sum=df["exp_own_relief"])
    measures = [c for c in cols if c not in keys]
    out = d.groupby(keys, as_index=False)[measures].sum()
    for c in measures:
        out[c] = out[c].astype(float if c.endswith("_sum") else int)
    return out[cols].sort_values(keys).reset_index(drop=True)


def recount(raw, cfg, meta, run_id, now, reference_dir=None, arrivals=None):
    """The five tables of docs/prepare.md from raw rows (DataFrame of the CSV, all text).

    `arrivals` (for a whole snapshot that does not fit in memory, checks/full.py): `raw` then holds only the listed
    companies' rows, and `arrivals` = {"per_month": DataFrame month, arrived_n, dropped_other_company_n;
    "rows": rows in the CSV; "max_date": max Date received} counted while streaming the CSV.
    """
    refs = references(reference_dir)
    day = snapshot_day(meta)
    k = annotate(raw, cfg, refs, day)
    by_bank = _table(k, BY_BANK_KEYS, BY_BANK_COLS)
    s = k[(k["month_status"] == "closed") & (k["state"] != "")]
    s_year = s.assign(period=s["year"].astype(str))
    s_now = s[s["in_now"] == "yes"].assign(period="now")
    by_state = _table(pd.concat([s_year, s_now]), BY_STATE_KEYS, BY_STATE_COLS)
    banks_rows = []
    for name in dict.fromkeys(r["bank"] for r in refs[0]):
        mine = k[k["bank"] == name]
        companies = [r["company"] for r in refs[0] if r["bank"] == name]
        ended = next((r["ended"] for r in refs[0] if r["bank"] == name and r["ended"]), "")
        banks_rows.append({"bank": name, "cfpb_names": " | ".join(companies), "first_month": mine["month"].min(),
                           "last_month": mine["month"].max(), "ended": ended})
    banks = pd.DataFrame(banks_rows).sort_values("bank").reset_index(drop=True)
    log = _log(raw, k, cfg, refs, arrivals)
    closed, complete = last_months(day, cfg)
    last = k[k["month"] == complete]
    meta_rows = [
        ("run_id", run_id), ("source", cfg["source"]["description"]), ("snapshot_url", meta["url"]),
        ("snapshot_last_modified", meta["last_modified"]), ("snapshot_etag", meta["etag"]),
        ("snapshot_size", str(meta["size"])), ("snapshot_day", day.isoformat()), ("rows_in_snapshot", str(arrivals["rows"] if arrivals else len(raw))),
        ("max_date_received", arrivals["max_date"] if arrivals else raw["Date received"].max()), ("last_closed_month", closed),
        ("last_complete_month", complete), ("now_from", add_months(closed, 1 - cfg["months"]["now_months"])),
        ("now_to", closed),
        ("unmapped_last_complete_n", str(int((last["theme"] == cfg["prepare"]["unmapped_theme"]).sum()))),
        ("kept_last_complete_n", str(len(last))),
        ("written_at", now.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")),
    ]
    meta_t = pd.DataFrame(meta_rows, columns=["key", "value"])
    return {"by_bank": by_bank, "by_state": by_state, "banks": banks, "cleaning_log": log, "meta": meta_t}


def _log(raw, k, cfg, refs, arrivals=None):
    listed = {r["company"] for r in refs[0]}
    first = cfg["period"]["first_month"] + "-01"
    a = raw.assign(month=raw["Date received"].str[:7])
    a["other"] = ~a["Company"].isin(listed)
    a["before"] = ~a["other"] & (a["Date received"] < first)
    base = a.groupby("month").agg(arrived_n=("other", "size"), dropped_other_company_n=("other", "sum"),
                                  dropped_before_period_n=("before", "sum"))
    if arrivals is not None:
        streamed = arrivals["per_month"].set_index("month")
        base = streamed[["arrived_n", "dropped_other_company_n"]].join(base[["dropped_before_period_n"]], how="left")
        base = base.fillna(0)
    kk = k.assign(no_state=k["state"] == "", unmapped=k["theme"] == cfg["prepare"]["unmapped_theme"],
                  no_peer=k["comparable"] & ~k["in_peer"], no_own=k["comparable"] & ~k["in_own"])
    kept = kk.groupby("month").agg(kept_n=("bank", "size"), no_state_n=("no_state", "sum"),
                                   no_response_n=("no_response", "sum"), in_progress_n=("in_progress", "sum"),
                                   unmapped_n=("unmapped", "sum"), spike_n=("spike", "sum"),
                                   not_compared_n=("not_compared", "sum"), no_peer_n=("no_peer", "sum"),
                                   no_own_n=("no_own", "sum"))
    log = base.join(kept, how="left").fillna(0).reset_index()
    log = log[LOG_COLS]
    for c in LOG_COLS[1:]:
        log[c] = log[c].astype(int)
    return log.sort_values("month").reset_index(drop=True)
