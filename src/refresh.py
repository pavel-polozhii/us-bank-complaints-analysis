"""The weekly scheduled run: downloads the CFPB snapshot, checks it against the previous committed one, prepares and
recounts the five sheet tables and, only with a key, writes them to the Google Sheet (docs/refresh.md).

The frame is copied from the rideshare project (nyc-rideshare-analysis/src/refresh.py):
`RefreshError`, `Result`, `deps` with defaults, `run`/`_run`, DownloadError/PrepareError/WriteError turned into
RefreshError, the CLI with its last line `refresh-result …`. The work inside is new.
"""
import argparse
import copy
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from checks import full
from src import download, prepare, settings, write

STATES = ("nothing_new", "dry_run", "written")
RESULT_PREFIX = "refresh-result"        # the CLI's last stdout line: `refresh-result state=<state> signals=<n>`
KEY_ENV = "GOOGLE_KEY_FILE"             # the only thing that enables writing (the settings' fallback key never does)
SIGNALS_ENV = "SIGNALS_FILE"
CASE_FILES = ("complaints.csv.zip", "complaints.csv.zip.meta.json", "previous_meta.csv", "today.txt")
ZIP_NAME, META_NAME, PREVIOUS_NAME, TODAY_NAME = CASE_FILES


class RefreshError(Exception):
    """Every red outcome of the weekly run; the CLI prints it and exits 1."""


@dataclass
class Result:
    state: str                          # one of STATES
    message: str = ""
    signals: list = field(default_factory=list)


# --- checks ----------------------------------------------------------------------------------------------------------

def stale(snapshot_day, today, cfg) -> str | None:
    """None while the snapshot is young enough; otherwise one line starting `freshness:`."""
    age = (today - snapshot_day).days
    limit = cfg["checks"]["max_snapshot_age_days"]
    if age <= limit:
        return None
    return f"freshness: snapshot day {snapshot_day} is {age} days old on {today}; allowed {limit} days"


def _day(value) -> dt.date:
    return dt.date.fromisoformat(str(value)[:10])


def _active_banks() -> list[str]:
    """Banks of banks.csv whose rows all have an empty `ended` (counted by bank, not by company row)."""
    ref = pd.read_csv(prepare.REFERENCE_DIR / "banks.csv", dtype=str, keep_default_na=False)
    ended = ref.groupby("bank")["ended"].apply(lambda s: (s != "").any())
    return sorted(ended[~ended].index)


def check_snapshot(meta_now, tables, meta_before, cfg, today) -> list[str]:
    """Problems of a prepared snapshot (empty = fine); see docs/refresh.md, "Checks"."""
    c = cfg["checks"]
    meta = dict(zip(tables["meta"]["key"], tables["meta"]["value"].astype(str)))
    day = prepare.snapshot_date(meta_now)
    problems = []

    reason = stale(day, today, cfg)
    if reason:
        problems.append(reason)

    if meta_before is not None:
        rows, rows_before = int(meta["rows_in_snapshot"]), int(meta_before["rows_in_snapshot"])
        if rows < rows_before * (1 - c["max_rows_drop_share"]):
            problems.append(f"rows: {rows} in the snapshot, {rows_before} in the previous one; "
                            f"allowed drop {c['max_rows_drop_share']:g}")

    last = _day(meta["max_date_received"])
    late = []                           # both halves of the check make one line: one check, one line
    if meta_before is not None and last < _day(meta_before["max_date_received"]):
        late.append(f"{last} is earlier than the previous {_day(meta_before['max_date_received'])}")
    age = (day - last).days
    if age > c["max_last_complaint_age_days"]:
        late.append(f"{last} is {age} days before the snapshot day {day}; allowed {c['max_last_complaint_age_days']}")
    if late:
        problems.append("last complaint: " + "; ".join(late))

    month = meta["last_complete_month"]
    by_bank = tables["by_bank"]
    in_month = by_bank[by_bank["month"].astype(str) == month]
    counts = in_month.groupby("bank")["complaints_n"].sum()
    for bank in _active_banks():
        if int(counts.get(bank, 0)) == 0:
            problems.append(f"every bank: {bank} has no complaints in {month}")

    unmapped, kept = int(meta["unmapped_last_complete_n"]), int(meta["kept_last_complete_n"])
    if unmapped > c["max_unmapped_share"] * kept:
        problems.append(f"unmapped: {unmapped} of {kept} complaints of {month} have no theme; "
                        f"allowed share {c['max_unmapped_share']:g}")
    return problems


# --- the run ---------------------------------------------------------------------------------------------------------

def _default_deps():
    return {"fetch": download.fetch, "open_book": write.open_book, "write": write.write}


def _read_meta_csv(path) -> dict:
    return dict(pd.read_csv(path, dtype=str, keep_default_na=False).values)


def _sheets_dir(cfg) -> Path:
    return settings.REPO_ROOT / cfg["prepare"]["sheets_dir"]     # an absolute path stays as it is


def _case_folder(cfg, case, target) -> Path:
    """The folder of a substituted snapshot; refused before any work when unknown or not aimed at test."""
    root = settings.REPO_ROOT / cfg["refresh"]["broken_dir"]
    names = {p.name for p in root.iterdir() if p.is_dir()} if root.is_dir() else set()
    folder = root / case
    if case not in names or not all((folder / n).is_file() for n in CASE_FILES):
        raise RefreshError(f"unknown case {case!r}; the cases are the folders of {root}")
    if target != "test":
        raise RefreshError(f"a case runs only against the test sheet, not {target!r}")
    return folder


def _recount(snapshot_dir, tables_dir, report):
    """checks.full as a separate process: prepare's and the recount's memory never add up in one process."""
    done = subprocess.run([sys.executable, "-m", "checks.full", "--raw-dir", str(snapshot_dir),
                           "--sheets-dir", str(tables_dir), "--report", str(report)],
                          cwd=settings.REPO_ROOT, capture_output=True, text=True)
    if done.returncode != 0:
        text = report.read_text(encoding="utf-8") if report.is_file() else done.stderr
        lines = [line for line in text.splitlines() if line.strip()]
        raise RefreshError(f"the recount failed: {lines[-1] if lines else f'exit {done.returncode}'}")


def _keep(tables_dir, report, cfg):
    """The temporary tables replace the committed ones, the report replaces checks.full.REPORT."""
    target = _sheets_dir(cfg)
    target.mkdir(parents=True, exist_ok=True)
    for path in sorted(Path(tables_dir).glob("*.csv")):
        part = target / f".{path.name}.part"
        shutil.copyfile(path, part)
        os.replace(part, target / path.name)
    destination = Path(full.REPORT)     # read at call time: the attribute may be pointed elsewhere
    part = destination.with_name(f".{destination.name}.part")
    shutil.copyfile(report, part)
    os.replace(part, destination)


def _write_signals(signals):
    path = os.environ.get(SIGNALS_ENV)
    if path and signals:
        Path(path).write_text("\n".join(signals) + "\n", encoding="utf-8")


def _run(cfg, today, target, write_enabled, case, d, tmp) -> Result:
    tmp = Path(tmp)
    if case is not None:
        folder = _case_folder(cfg, case, target)
        snapshot_dir, zip_path = folder, folder / ZIP_NAME
        meta_now = json.loads((folder / META_NAME).read_text(encoding="utf-8"))
        meta_before = _read_meta_csv(folder / PREVIOUS_NAME)
        today = dt.date.fromisoformat((folder / TODAY_NAME).read_text(encoding="utf-8").strip())
    else:
        fetch_cfg = copy.deepcopy(cfg)
        fetch_cfg["download"]["raw_dir"] = str(tmp / "raw")      # the repository's raw/ is never touched
        snapshot = d["fetch"](fetch_cfg)
        zip_path = Path(snapshot.path)
        snapshot_dir = zip_path.parent
        meta_now = json.loads(Path(snapshot.meta_path).read_text(encoding="utf-8"))
        previous = _sheets_dir(cfg) / "meta.csv"
        meta_before = _read_meta_csv(previous) if previous.is_file() else None
        if meta_before is not None and meta_before.get("snapshot_etag") == meta_now["etag"]:
            reason = stale(prepare.snapshot_date(meta_now), today, cfg)
            if reason:
                raise RefreshError(f"no new snapshot and it is too old: {reason}")
            return Result("nothing_new", f"snapshot {prepare.snapshot_date(meta_now)} is the committed one "
                                         f"(etag {meta_now['etag']}); nothing to do")

    day = prepare.snapshot_date(meta_now)
    now = dt.datetime.now(dt.timezone.utc)
    run_id = now.strftime("%Y%m%dT%H%M%SZ")
    tables, signals = prepare.prepare(cfg, zip_path, meta_now, run_id, now, signals=True)
    problems = check_snapshot(meta_now, tables, meta_before, cfg, today)
    if problems:
        raise RefreshError(f"snapshot {day} failed its checks, nothing written: " + "; ".join(problems))

    tables_dir, report = tmp / "sheets", tmp / "full-report.txt"
    prepare.write_tables(tables, tables_dir)
    _recount(snapshot_dir, tables_dir, report)

    first = " (first snapshot: no previous one to compare with)" if meta_before is None else ""
    if not write_enabled:
        return Result("dry_run", f"snapshot {day} prepared, checked and recounted; nothing written "
                                 f"(no key){first}", signals)
    rows = write.read_tables(cfg, tables_dir)
    for warning in d["write"](d["open_book"](cfg, target), rows, cfg, run_id) or []:
        print(f"refresh: warning: {warning}", file=sys.stderr)
    _write_signals(signals)
    kept = target == "live" and case is None
    if kept:
        _keep(tables_dir, report, cfg)
    return Result("written", f"snapshot {day} written to the {target} sheet, run_id {run_id}"
                             f"{'; tables and report kept' if kept else ''}{first}", signals)


def run(cfg, today, *, target, write_enabled, case=None, deps=None) -> Result:
    """The steps of docs/refresh.md. `deps` replaces the outside world (tests)."""
    d = {**_default_deps(), **(deps or {})}
    try:
        with tempfile.TemporaryDirectory(prefix="refresh-") as tmp:
            return _run(cfg, today, target, write_enabled, case, d, tmp)
    except (download.DownloadError, prepare.PrepareError, write.WriteError) as e:
        raise RefreshError(str(e)) from e


def main(argv=None) -> int:
    cfg = settings.load()
    parser = argparse.ArgumentParser(prog="python -m src.refresh")
    parser.add_argument("--case", help=f"a substituted snapshot of {cfg['refresh']['broken_dir']}")
    parser.add_argument("--target", default="test", choices=list(cfg["sheets"]["targets"]))
    args = parser.parse_args(argv)
    key = os.environ.get(KEY_ENV)
    write_enabled = bool(key) and Path(key).expanduser().is_file()
    try:
        result = run(cfg, dt.datetime.now(dt.timezone.utc).date(), target=args.target,
                     write_enabled=write_enabled, case=args.case)
    except RefreshError as e:
        print(f"refresh: {e}", file=sys.stderr)
        return 1
    print(result.message)
    for line in result.signals:
        print(line)
    print(f"{RESULT_PREFIX} state={result.state} signals={len(result.signals)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
