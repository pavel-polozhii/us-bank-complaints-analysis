"""Contract tests for docs/refresh.md (src/refresh.py).

Written before the code. The outside world (the CFPB host, Google) is replaced through `deps`;
prepare, the recount (`checks.full`, as a process) and the writer are the real code, run on the substituted
snapshots of `tests/fixtures/broken/` (built by `tests/fixtures/make_broken.py`). Every test points the settings
at temporary folders; the repository's `data/sheets/`, `checks/full-report.txt` and `raw/` are never touched.
"""
import copy
import datetime as dt
import filecmp
import json
import shutil
from pathlib import Path

import pandas as pd
import pytest

from checks import full
from src import download, refresh, settings, write
from tests.fake_sheets import FakeBook

HERE = Path(__file__).resolve().parent
BROKEN = HERE / "fixtures" / "broken"
NEW_SUB_ISSUE = "A sub-issue nobody has seen (test)"
CHECK_NAMES = ("freshness:", "rows:", "last complaint:", "every bank:", "unmapped:")
SNAPSHOT_DAY = dt.date(2026, 11, 11)

RED = {
    "truncated": "cannot read",
    "missing_column": "lacks columns",
    "unknown_product": "products with no row",
    "stale_15": "freshness:",
    "fewer_rows": "rows:",
    "old_last_complaint": "last complaint:",
    "unmapped_over": "unmapped:",
    "bank_missing": "every bank:",
}
GREEN = ("base", "fresh_13", "one_new_sub_issue")


class Outside:
    """Fake host and Google: `fetch` serves a substituted snapshot, `open_book` hands out one FakeBook."""

    def __init__(self, serve="base"):
        self.serve = serve
        self.fetch_cfgs = []
        self.book = FakeBook()
        self.opened = []

    def fetch(self, cfg, sleep=None):
        self.fetch_cfgs.append(cfg)
        folder = download.REPO_ROOT / cfg["download"]["raw_dir"]
        folder.mkdir(parents=True, exist_ok=True)
        src = BROKEN / self.serve
        for name in ("complaints.csv.zip", "complaints.csv.zip.meta.json"):
            shutil.copy(src / name, folder / name)
        meta = json.loads((folder / "complaints.csv.zip.meta.json").read_text())
        return download.Snapshot(folder / "complaints.csv.zip", folder / "complaints.csv.zip.meta.json",
                                 meta["size"], meta["etag"], meta["last_modified"], "downloaded")

    def open_book(self, cfg, target):
        self.opened.append(target)
        return self.book

    def deps(self, **more):
        return {"fetch": self.fetch, "open_book": self.open_book, **more}


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Settings pointing at temporary folders. `sheets` holds a copy of the committed tables with the base case's
    previous meta (so the no-case run has a previous state); the recount report is a temporary file."""
    cfg = copy.deepcopy(settings.load())
    sheets = tmp_path / "sheets"
    shutil.copytree(settings.REPO_ROOT / cfg["prepare"]["sheets_dir"], sheets)
    shutil.copy(BROKEN / "base" / "previous_meta.csv", sheets / "meta.csv")
    cfg["prepare"]["sheets_dir"] = str(sheets)
    cfg["download"]["raw_dir"] = str(tmp_path / "raw-must-stay-empty")
    cfg["download"]["retry_pause_s"] = 0
    report = tmp_path / "full-report.txt"
    report.write_text("previous report\n", encoding="utf-8")
    monkeypatch.setattr(full, "REPORT", report)
    monkeypatch.delenv("SIGNALS_FILE", raising=False)
    monkeypatch.delenv("GOOGLE_KEY_FILE", raising=False)
    snapshot = tmp_path / "snapshot-of-sheets"
    shutil.copytree(sheets, snapshot)
    return {"cfg": cfg, "sheets": sheets, "report": report, "tmp": tmp_path, "before": snapshot}


def unchanged(world):
    same = filecmp.dircmp(world["sheets"], world["before"])
    return (not same.diff_files and not same.left_only and not same.right_only
            and world["report"].read_text() == "previous report\n")


def checks_in(message):
    return sum(message.count(name) for name in CHECK_NAMES)


# --- stale -----------------------------------------------------------------------------------------------------------

def test_stale_on_the_limit_is_fresh(world):
    limit = world["cfg"]["checks"]["max_snapshot_age_days"]
    assert refresh.stale(SNAPSHOT_DAY, SNAPSHOT_DAY + dt.timedelta(days=limit), world["cfg"]) is None


def test_stale_one_day_over_the_limit_names_both_dates(world):
    limit = world["cfg"]["checks"]["max_snapshot_age_days"]
    today = SNAPSHOT_DAY + dt.timedelta(days=limit + 1)
    reason = refresh.stale(SNAPSHOT_DAY, today, world["cfg"])
    assert reason.startswith("freshness:")
    assert SNAPSHOT_DAY.isoformat() in reason and today.isoformat() in reason


# --- substituted snapshots: each red case breaks exactly its one check -------------------------------------------

@pytest.mark.parametrize("name", sorted(RED))
def test_red_case_stops_the_run_naming_its_check(world, name):
    out = Outside()
    with pytest.raises(refresh.RefreshError) as e:
        refresh.run(world["cfg"], dt.date(2030, 1, 1), target="test", write_enabled=False, case=name,
                    deps=out.deps())
    message = str(e.value)
    assert RED[name] in message
    if RED[name] in CHECK_NAMES:
        assert checks_in(message) == 1, message
    else:
        assert checks_in(message) == 0, message
    assert out.fetch_cfgs == [] and out.opened == []
    assert unchanged(world)


def test_bank_missing_names_the_bank(world):
    with pytest.raises(refresh.RefreshError) as e:
        refresh.run(world["cfg"], SNAPSHOT_DAY, target="test", write_enabled=False, case="bank_missing")
    assert "TD Bank" in str(e.value)


@pytest.mark.parametrize("name", GREEN)
def test_green_case_is_a_dry_run_without_a_key(world, name):
    out = Outside()
    result = refresh.run(world["cfg"], dt.date(2030, 1, 1), target="test", write_enabled=False, case=name,
                         deps=out.deps())
    assert result.state == "dry_run"
    assert out.fetch_cfgs == [] and out.opened == []
    assert unchanged(world)


def test_case_uses_its_own_run_day_not_the_argument(world):
    # the argument is years late; the case's own today.txt (snapshot + 13 days) keeps it green
    result = refresh.run(world["cfg"], dt.date(2099, 1, 1), target="test", write_enabled=False, case="fresh_13")
    assert result.state == "dry_run"


def test_one_new_sub_issue_passes_and_reports_the_name(world):
    result = refresh.run(world["cfg"], SNAPSHOT_DAY, target="test", write_enabled=False, case="one_new_sub_issue")
    assert result.state == "dry_run"
    assert len(result.signals) == 1
    assert result.signals[0].startswith("new name: ") and result.signals[0].endswith(f"| {NEW_SUB_ISSUE}")


def test_base_has_no_signals(world):
    result = refresh.run(world["cfg"], SNAPSHOT_DAY, target="test", write_enabled=False, case="base")
    assert result.signals == []


def test_case_may_not_target_live(world):
    out = Outside()
    with pytest.raises(refresh.RefreshError):
        refresh.run(world["cfg"], SNAPSHOT_DAY, target="live", write_enabled=True, case="base", deps=out.deps())
    assert out.opened == [] and out.book.calls == []
    assert unchanged(world)


def test_unknown_case_is_refused(world):
    with pytest.raises(refresh.RefreshError):
        refresh.run(world["cfg"], SNAPSHOT_DAY, target="test", write_enabled=False, case="no_such_case")


# --- writing --------------------------------------------------------------------------------------------------------

def test_case_with_key_writes_only_the_test_sheet_and_keeps_nothing(world, monkeypatch):
    signals_file = world["tmp"] / "signals.txt"
    monkeypatch.setenv("SIGNALS_FILE", str(signals_file))
    out = Outside()
    result = refresh.run(world["cfg"], SNAPSHOT_DAY, target="test", write_enabled=True, case="one_new_sub_issue",
                         deps=out.deps())
    assert result.state == "written"
    assert out.opened == ["test"]
    titles = [t.title for t in out.book.worksheets()]
    for name in world["cfg"]["sheets"]["tables"]:
        assert name in titles
    assert unchanged(world)
    assert signals_file.read_text().splitlines() == result.signals


def test_dry_run_never_writes_the_signals_file(world, monkeypatch):
    signals_file = world["tmp"] / "signals.txt"
    monkeypatch.setenv("SIGNALS_FILE", str(signals_file))
    result = refresh.run(world["cfg"], SNAPSHOT_DAY, target="test", write_enabled=False, case="one_new_sub_issue")
    assert result.signals and not signals_file.exists()


def test_write_failure_is_red_and_keeps_nothing(world):
    out = Outside()

    def broken_write(book, tables, cfg, run_id):
        raise write.WriteError("drafts failed")

    with pytest.raises(refresh.RefreshError) as e:
        refresh.run(world["cfg"], SNAPSHOT_DAY, target="live", write_enabled=True,
                    deps=out.deps(write=broken_write))
    assert "drafts failed" in str(e.value)
    assert unchanged(world)


# --- the real path (no case): temporary download folder, previous state from the committed meta -----------------

def test_no_case_downloads_into_a_temporary_folder_never_raw(world):
    out = Outside()
    refresh.run(world["cfg"], SNAPSHOT_DAY, target="test", write_enabled=False, deps=out.deps())
    assert len(out.fetch_cfgs) == 1
    used = Path(out.fetch_cfgs[0]["download"]["raw_dir"])
    assert used != Path(world["cfg"]["download"]["raw_dir"])
    assert used.resolve() != (settings.REPO_ROOT / "raw").resolve()
    assert not Path(world["cfg"]["download"]["raw_dir"]).exists()


def test_no_case_dry_run_keeps_nothing(world):
    result = refresh.run(world["cfg"], SNAPSHOT_DAY, target="test", write_enabled=False, deps=Outside().deps())
    assert result.state == "dry_run"
    assert unchanged(world)


def test_same_etag_is_nothing_new(world):
    meta = pd.read_csv(world["sheets"] / "meta.csv", dtype=str)
    etag = json.loads((BROKEN / "base" / "complaints.csv.zip.meta.json").read_text())["etag"]
    meta.loc[meta["key"] == "snapshot_etag", "value"] = etag
    meta.to_csv(world["sheets"] / "meta.csv", index=False, lineterminator="\n")
    shutil.copy(world["sheets"] / "meta.csv", world["before"] / "meta.csv")
    out = Outside()
    result = refresh.run(world["cfg"], SNAPSHOT_DAY, target="test", write_enabled=True, deps=out.deps())
    assert result.state == "nothing_new"
    assert out.opened == []
    assert unchanged(world)


def test_same_etag_but_stale_is_red(world):
    meta = pd.read_csv(world["sheets"] / "meta.csv", dtype=str)
    etag = json.loads((BROKEN / "base" / "complaints.csv.zip.meta.json").read_text())["etag"]
    meta.loc[meta["key"] == "snapshot_etag", "value"] = etag
    meta.to_csv(world["sheets"] / "meta.csv", index=False, lineterminator="\n")
    limit = world["cfg"]["checks"]["max_snapshot_age_days"]
    with pytest.raises(refresh.RefreshError) as e:
        refresh.run(world["cfg"], SNAPSHOT_DAY + dt.timedelta(days=limit + 1), target="test", write_enabled=False,
                    deps=Outside().deps())
    assert "freshness:" in str(e.value)


def test_first_snapshot_without_previous_meta(world):
    (world["sheets"] / "meta.csv").unlink()
    result = refresh.run(world["cfg"], SNAPSHOT_DAY, target="test", write_enabled=False, deps=Outside().deps())
    assert result.state == "dry_run"
    assert "first snapshot" in result.message


def test_live_write_without_case_keeps_the_tables_and_the_report(world):
    out = Outside()
    result = refresh.run(world["cfg"], SNAPSHOT_DAY, target="live", write_enabled=True, deps=out.deps())
    assert result.state == "written"
    assert out.opened == ["live"]
    meta = dict(pd.read_csv(world["sheets"] / "meta.csv", dtype=str).values)
    base_etag = json.loads((BROKEN / "base" / "complaints.csv.zip.meta.json").read_text())["etag"]
    assert meta["snapshot_etag"] == base_etag
    assert world["report"].read_text().rstrip().endswith("GREEN: 0 differences")
    for name in world["cfg"]["sheets"]["tables"]:
        assert (world["sheets"] / f"{name}.csv").is_file()


def test_test_write_without_case_keeps_nothing(world):
    out = Outside()
    result = refresh.run(world["cfg"], SNAPSHOT_DAY, target="test", write_enabled=True, deps=out.deps())
    assert result.state == "written" and out.opened == ["test"]
    assert unchanged(world)


# --- check_snapshot directly ---------------------------------------------------------------------------------------

def test_check_snapshot_on_base_is_clean(world):
    from src import prepare
    meta_now = json.loads((BROKEN / "base" / "complaints.csv.zip.meta.json").read_text())
    tables = prepare.prepare(world["cfg"], BROKEN / "base" / "complaints.csv.zip", meta_now, "r",
                             dt.datetime(2026, 11, 11, tzinfo=dt.timezone.utc))
    before = dict(pd.read_csv(BROKEN / "base" / "previous_meta.csv", dtype=str).values)
    assert refresh.check_snapshot(meta_now, tables, before, world["cfg"], SNAPSHOT_DAY) == []
    assert refresh.check_snapshot(meta_now, tables, None, world["cfg"], SNAPSHOT_DAY) == []


# --- CLI ------------------------------------------------------------------------------------------------------------

def test_cli_without_key_variable_is_a_dry_run_even_with_the_fallback_key(world, monkeypatch, capsys, tmp_path):
    fallback = tmp_path / "fallback-key.json"
    fallback.write_text("{}")
    cfg = copy.deepcopy(world["cfg"])
    cfg["sheets"]["key_file"] = str(fallback)
    monkeypatch.setattr(settings, "load", lambda *a, **k: copy.deepcopy(cfg))
    assert refresh.main(["--case", "base"]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[-1] == "refresh-result state=dry_run signals=0"
    assert unchanged(world)


def test_cli_key_variable_naming_a_missing_file_is_a_dry_run(world, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(settings, "load", lambda *a, **k: copy.deepcopy(world["cfg"]))
    monkeypatch.setenv("GOOGLE_KEY_FILE", str(tmp_path / "missing.json"))
    assert refresh.main(["--case", "one_new_sub_issue"]) == 0
    assert capsys.readouterr().out.strip().splitlines()[-1] == "refresh-result state=dry_run signals=1"


def test_cli_red_exits_1_with_the_reason(world, monkeypatch, capsys):
    monkeypatch.setattr(settings, "load", lambda *a, **k: copy.deepcopy(world["cfg"]))
    assert refresh.main(["--case", "unmapped_over"]) == 1
    assert "refresh: " in capsys.readouterr().err


def test_cli_default_target_is_test(world, monkeypatch, capsys):
    monkeypatch.setattr(settings, "load", lambda *a, **k: copy.deepcopy(world["cfg"]))
    # a case may only target test: the default must let it run
    assert refresh.main(["--case", "base"]) == 0
