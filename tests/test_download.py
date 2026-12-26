"""Contract tests for src/download.py: one test per rule of docs/download.md.

Written before the code; the code is written to them and may not change them.
Pauses and retry counts here differ from config/settings.yaml on purpose.
"""
import copy
import datetime as dt
import json
import random
import zipfile

import pytest

from src import download, settings
from tests.conftest import Change, Delay, Drop, Omit, Resource, Status, make_zip

PATH = "/ccdb/complaints.csv.zip"
PAUSE = 17


@pytest.fixture
def cfg(server, tmp_path):
    c = copy.deepcopy(settings.load())
    c["source"]["archive_url"] = server.url(PATH)
    c["download"].update(raw_dir=str(tmp_path / "raw"), retries=2, retry_pause_s=PAUSE, timeout_s=2,
                         chunk_bytes=1024)
    return c


def zip_path(cfg):
    from pathlib import Path
    return Path(cfg["download"]["raw_dir"]) / "complaints.csv.zip"


def meta_file(cfg):
    p = zip_path(cfg)
    return p.with_name(p.name + ".meta.json")


def part_file(cfg):
    p = zip_path(cfg)
    return p.with_name(p.name + ".part")


# Random hex does not compress well: the zip stays over 4 KB, so Drop(500) really cuts it short.
BIG = make_zip(text="Date received,Product\n" + random.Random(1).randbytes(4000).hex())
assert len(BIG) > 4000


def test_downloads_whole_archive_and_records_snapshot(server, cfg, sleeper):
    server.add(PATH, Resource(BIG, etag='"e-1"'))
    snap = download.fetch(cfg, sleep=sleeper)
    assert snap.state == "downloaded"
    assert snap.path == zip_path(cfg) and snap.meta_path == meta_file(cfg)
    assert zip_path(cfg).read_bytes() == BIG
    assert (snap.size, snap.etag, snap.last_modified) == (len(BIG), '"e-1"', "Wed, 11 Nov 2026 10:18:01 GMT")
    meta = json.loads(meta_file(cfg).read_text())
    assert set(meta) == {"url", "size", "etag", "last_modified", "fetched_at", "member", "member_size"}
    assert meta["url"] == cfg["source"]["archive_url"]
    assert (meta["size"], meta["etag"], meta["member"]) == (len(BIG), '"e-1"', "complaints.csv")
    with zipfile.ZipFile(zip_path(cfg)) as z:
        assert meta["member_size"] == z.getinfo("complaints.csv").file_size
    assert meta["fetched_at"].endswith("Z")
    dt.datetime.fromisoformat(meta["fetched_at"].replace("Z", "+00:00"))
    assert not part_file(cfg).exists()
    assert sleeper.calls == []
    assert download.read_meta(cfg) == meta


def test_read_meta_is_none_without_a_snapshot(cfg):
    assert download.read_meta(cfg) is None


def test_every_request_has_own_user_agent_and_no_range(server, cfg, sleeper):
    server.add(PATH, Resource(BIG, get_script=[Drop(100)]))
    download.fetch(cfg, sleep=sleeper)
    reqs = server.requests_for(PATH)
    assert {r.method for r in reqs} == {"HEAD", "GET"}
    for r in reqs:
        assert r.headers.get("user-agent") == cfg["source"]["user_agent"]
        assert "range" not in r.headers


def test_head_before_and_after_the_get(server, cfg, sleeper):
    server.add(PATH, Resource(BIG))
    download.fetch(cfg, sleep=sleeper)
    assert [r.method for r in server.requests_for(PATH)] == ["HEAD", "GET", "HEAD"]


def test_same_etag_and_size_is_unchanged_without_get(server, cfg, sleeper):
    server.add(PATH, Resource(BIG, etag='"e-1"'))
    download.fetch(cfg, sleep=sleeper)
    before = meta_file(cfg).read_text()
    server.requests.clear()
    snap = download.fetch(cfg, sleep=sleeper)
    assert snap.state == "unchanged" and snap.etag == '"e-1"'
    assert [r.method for r in server.requests_for(PATH)] == ["HEAD"]
    assert meta_file(cfg).read_text() == before


def test_new_etag_downloads_again(server, cfg, sleeper):
    res = server.add(PATH, Resource(BIG, etag='"e-1"'))
    download.fetch(cfg, sleep=sleeper)
    new = make_zip(text="Date received,Product\n2026-11-12,Mortgage\n")
    res.body, res.etag = new, '"e-2"'
    snap = download.fetch(cfg, sleep=sleeper)
    assert snap.state == "downloaded" and snap.etag == '"e-2"'
    assert zip_path(cfg).read_bytes() == new
    assert json.loads(meta_file(cfg).read_text())["etag"] == '"e-2"'


def test_same_etag_but_wrong_file_size_downloads_again(server, cfg, sleeper):
    server.add(PATH, Resource(BIG, etag='"e-1"'))
    download.fetch(cfg, sleep=sleeper)
    zip_path(cfg).write_bytes(BIG[:-10])
    snap = download.fetch(cfg, sleep=sleeper)
    assert snap.state == "downloaded"
    assert zip_path(cfg).read_bytes() == BIG


@pytest.mark.parametrize("header", ["ETag", "Content-Length", "Last-Modified"])
def test_head_without_a_needed_header_is_retried(server, cfg, sleeper, header):
    server.add(PATH, Resource(BIG, head_script=[Omit(header)]))
    snap = download.fetch(cfg, sleep=sleeper)
    assert snap.state == "downloaded"
    assert sleeper.calls == [PAUSE]


def test_short_get_is_retried_and_part_file_removed(server, cfg, sleeper):
    server.add(PATH, Resource(BIG, get_script=[Drop(500)]))
    snap = download.fetch(cfg, sleep=sleeper)
    assert snap.state == "downloaded"
    assert zip_path(cfg).read_bytes() == BIG
    assert sleeper.calls == [PAUSE]
    assert not part_file(cfg).exists()
    gets = server.requests_for(PATH, "GET")
    assert len(gets) == 2 and all("range" not in g.headers for g in gets)


def test_archive_replaced_between_head_and_get_is_retried(server, cfg, sleeper):
    new = make_zip(text="Date received,Product\n2026-11-12,Mortgage\n")
    server.add(PATH, Resource(BIG, etag='"e-1"', get_script=[Change(new, '"e-2"')]))
    snap = download.fetch(cfg, sleep=sleeper)
    assert snap.state == "downloaded" and snap.etag == '"e-2"'
    assert zip_path(cfg).read_bytes() == new
    assert sleeper.calls == [PAUSE]


def test_archive_replaced_during_get_is_retried(server, cfg, sleeper):
    # HEAD, GET answer as e-1; the second HEAD already sees e-2.
    new = make_zip(text="Date received,Product\n2026-11-12,Mortgage\n")
    server.add(PATH, Resource(BIG, etag='"e-1"', head_script=[None, Change(new, '"e-2"')]))
    snap = download.fetch(cfg, sleep=sleeper)
    assert snap.state == "downloaded" and snap.etag == '"e-2"'
    assert zip_path(cfg).read_bytes() == new
    assert sleeper.calls == [PAUSE]
    assert json.loads(meta_file(cfg).read_text())["etag"] == '"e-2"'


def test_not_a_zip_fails_after_retries_and_keeps_old_snapshot(server, cfg, sleeper):
    res = server.add(PATH, Resource(BIG, etag='"e-1"'))
    download.fetch(cfg, sleep=sleeper)
    old_zip, old_meta = zip_path(cfg).read_bytes(), meta_file(cfg).read_text()
    res.body, res.etag = b"<html>maintenance</html>", '"e-2"'
    with pytest.raises(download.DownloadError) as e:
        download.fetch(cfg, sleep=sleeper)
    assert "not a valid archive" in str(e.value) and "gave up after 2 retries" in str(e.value)
    assert sleeper.calls == [PAUSE, PAUSE]
    assert zip_path(cfg).read_bytes() == old_zip and meta_file(cfg).read_text() == old_meta
    assert not part_file(cfg).exists()


def test_zip_with_other_members_is_not_valid(server, cfg, sleeper):
    server.add(PATH, Resource(make_zip(extra={"readme.txt": "x"})))
    with pytest.raises(download.DownloadError) as e:
        download.fetch(cfg, sleep=sleeper)
    assert "not a valid archive" in str(e.value)
    assert not zip_path(cfg).exists() and not meta_file(cfg).exists()


def test_zip_with_wrong_member_name_is_not_valid(server, cfg, sleeper):
    server.add(PATH, Resource(make_zip(member="complaints-2026.csv")))
    with pytest.raises(download.DownloadError):
        download.fetch(cfg, sleep=sleeper)
    assert not zip_path(cfg).exists()


@pytest.mark.parametrize("code", [403, 429, 500, 503])
def test_block_busy_and_server_errors_are_retried(server, cfg, sleeper, code):
    server.add(PATH, Resource(BIG, head_script=[Status(code)]))
    snap = download.fetch(cfg, sleep=sleeper)
    assert snap.state == "downloaded"
    assert sleeper.calls == [PAUSE]


def test_error_on_get_is_retried(server, cfg, sleeper):
    server.add(PATH, Resource(BIG, get_script=[Status(503)]))
    assert download.fetch(cfg, sleep=sleeper).state == "downloaded"
    assert sleeper.calls == [PAUSE]


def test_persistent_403_gives_up_after_retries(server, cfg, sleeper):
    server.add(PATH, Resource(BIG, head_script=[Status(403)] * 5))
    with pytest.raises(download.DownloadError) as e:
        download.fetch(cfg, sleep=sleeper)
    assert "gave up after 2 retries" in str(e.value)
    assert sleeper.calls == [PAUSE, PAUSE]
    assert len(server.requests_for(PATH, "HEAD")) == 3
    assert server.requests_for(PATH, "GET") == []


@pytest.mark.parametrize("code", [404, 410])
def test_gone_archive_fails_at_once(server, cfg, sleeper, code):
    server.add(PATH, Resource(BIG, head_script=[Status(code)]))
    with pytest.raises(download.DownloadError):
        download.fetch(cfg, sleep=sleeper)
    assert sleeper.calls == []
    assert len(server.requests_for(PATH)) == 1


def test_unknown_url_fails_at_once(server, cfg, sleeper):
    cfg["source"]["archive_url"] = server.url("/ccdb/nothing.zip")
    with pytest.raises(download.DownloadError):
        download.fetch(cfg, sleep=sleeper)
    assert sleeper.calls == []


def test_timeout_is_retried(server, cfg, sleeper):
    cfg["download"]["timeout_s"] = 0.3
    server.add(PATH, Resource(BIG, head_script=[Delay(1.0)]))
    assert download.fetch(cfg, sleep=sleeper).state == "downloaded"
    assert sleeper.calls == [PAUSE]


def test_no_host_gives_up_after_retries(cfg, sleeper, free_port):
    cfg["source"]["archive_url"] = f"http://127.0.0.1:{free_port}{PATH}"
    with pytest.raises(download.DownloadError) as e:
        download.fetch(cfg, sleep=sleeper)
    assert "gave up after 2 retries" in str(e.value)
    assert sleeper.calls == [PAUSE, PAUSE]


def test_failed_attempt_keeps_old_snapshot(server, cfg, sleeper):
    res = server.add(PATH, Resource(BIG, etag='"e-1"'))
    download.fetch(cfg, sleep=sleeper)
    old_zip, old_meta = zip_path(cfg).read_bytes(), meta_file(cfg).read_text()
    res.etag = '"e-2"'
    res.get_script = [Drop(10)] * 3
    with pytest.raises(download.DownloadError):
        download.fetch(cfg, sleep=sleeper)
    assert zip_path(cfg).read_bytes() == old_zip and meta_file(cfg).read_text() == old_meta
    assert not part_file(cfg).exists()


def test_cli_prints_one_line_and_exits_0(server, cfg, monkeypatch, capsys):
    server.add(PATH, Resource(BIG, etag='"e-1"'))
    monkeypatch.setattr(settings, "load", lambda path=None: cfg)
    assert download.main([]) == 0
    out = capsys.readouterr().out.strip().splitlines()
    assert out == [f'downloaded size={len(BIG)} etag="e-1" last_modified=Wed, 11 Nov 2026 10:18:01 GMT']
    assert download.main([]) == 0
    assert capsys.readouterr().out.strip().startswith("unchanged size=")


def test_cli_error_exits_1(server, cfg, monkeypatch, capsys):
    server.add(PATH, Resource(BIG, head_script=[Status(404)]))
    monkeypatch.setattr(settings, "load", lambda path=None: cfg)
    assert download.main([]) == 1
    assert capsys.readouterr().err.startswith("download: ")


def test_get_with_other_etag_than_head_is_retried_even_if_second_head_matches(server, cfg, sleeper):
    # HEAD says e-1, the GET already serves e-2, the second HEAD is back on e-1: only the GET's own ETag
    # shows that the bytes on disk are not the e-1 archive.
    # Same length as BIG (one byte inside the compressed data differs), so the byte count cannot tell.
    middle = len(BIG) // 2
    new = BIG[:middle] + bytes([BIG[middle] ^ 0xFF]) + BIG[middle + 1:]
    server.add(PATH, Resource(BIG, etag='"e-1"', get_script=[Change(new, '"e-2"')],
                              head_script=[None, Change(BIG, '"e-1"')]))
    snap = download.fetch(cfg, sleep=sleeper)
    assert snap.etag == '"e-1"' and zip_path(cfg).read_bytes() == BIG
    assert sleeper.calls == [PAUSE]


def test_short_get_that_still_opens_as_zip_is_retried(server, cfg, sleeper):
    # A zip reader tolerates bytes after the archive's end, so cutting only those still opens as a zip:
    # only the byte count catches the short download.
    body = BIG + b"\0" * 2000
    server.add(PATH, Resource(body, get_script=[Drop(len(BIG) + 100)]))
    snap = download.fetch(cfg, sleep=sleeper)
    assert snap.state == "downloaded" and zip_path(cfg).read_bytes() == body
    assert sleeper.calls == [PAUSE]
