"""Downloads the whole CFPB complaints archive into raw/ and records which snapshot it is.

Contract: docs/download.md. The archive is republished whole every day, so it is never resumed: one
complete GET, checked against the size and `etag` the host announced before and after.

The retry helper `_with_retries` is copied from the rideshare project
(nyc-rideshare-analysis/src/download.py). The rest is new: that downloader resumes partial files.
"""
import dataclasses
import datetime as dt
import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from src import settings

REPO_ROOT = Path(__file__).resolve().parent.parent


class DownloadError(Exception):
    """Every refusal; the message says why."""


class _Retry(Exception):
    """A failure worth another attempt (block, busy host, network, changed or broken archive)."""


@dataclasses.dataclass
class Snapshot:
    path: Path
    meta_path: Path
    size: int
    etag: str
    last_modified: str
    state: str                            # "downloaded" or "unchanged"


def _with_retries(attempt, cfg, sleep):
    """Run `attempt()`; on _Retry wait `retry_pause_s` and run it again, at most `retries` times."""
    retries = cfg["download"]["retries"]
    for n in range(retries + 1):
        try:
            return attempt()
        except _Retry as e:
            if n == retries:
                raise DownloadError(f"{e} (gave up after {retries} retries)") from e
            sleep(cfg["download"]["retry_pause_s"])


def _paths(cfg):
    # raw_dir is relative to the repo root; an absolute raw_dir stays as it is (pathlib join).
    zip_path = REPO_ROOT / cfg["download"]["raw_dir"] / cfg["source"]["archive_url"].rsplit("/", 1)[-1]
    return (zip_path, zip_path.with_name(zip_path.name + ".meta.json"),
            zip_path.with_name(zip_path.name + ".part"))


def read_meta(cfg) -> dict | None:
    """The JSON next to the zip, or None when there is none (or it is unreadable)."""
    _, meta_path, _ = _paths(cfg)
    try:
        return json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _open(cfg, method):
    """One request with our own user agent and no Range header. Returns the open response (status 200)."""
    req = urllib.request.Request(cfg["source"]["archive_url"], method=method,
                                 headers={"User-Agent": cfg["source"]["user_agent"]})
    try:
        r = urllib.request.urlopen(req, timeout=cfg["download"]["timeout_s"])
    except urllib.error.HTTPError as e:
        e.close()
        if e.code == 403 or e.code == 429 or e.code >= 500:
            raise _Retry(f"{method} answered {e.code}") from e
        raise DownloadError(f"{method} answered {e.code}: the archive is gone or moved") from e
    except (OSError, http.client.HTTPException) as e:        # no answer, timeout, dropped connection
        raise _Retry(f"{method} failed: {e}") from e
    if r.status != 200:
        r.close()
        raise DownloadError(f"{method} answered {r.status}: the archive is gone or moved")
    return r


def _head(cfg):
    """HEAD the archive; return (size, etag, last_modified)."""
    r = _open(cfg, "HEAD")
    with r:
        size, etag, modified = r.headers.get("Content-Length"), r.headers.get("ETag"), \
            r.headers.get("Last-Modified")
    for name, value in (("Content-Length", size), ("ETag", etag), ("Last-Modified", modified)):
        if value is None:
            raise _Retry(f"host answer without {name}")
    try:
        return int(size), etag, modified
    except ValueError as e:
        raise _Retry(f"host answer with bad Content-Length {size!r}") from e


def _stream(cfg, part, size, etag):
    """GET the whole archive into `part`, chunk_bytes at a time; check headers and the byte count."""
    r = _open(cfg, "GET")
    received = 0
    try:
        with r, open(part, "wb") as f:
            if r.headers.get("Content-Length") != str(size) or r.headers.get("ETag") != etag:
                raise _Retry("archive changed between HEAD and GET")
            while chunk := r.read(cfg["download"]["chunk_bytes"]):
                f.write(chunk)
                received += len(chunk)
    except (OSError, http.client.HTTPException) as e:
        raise _Retry(f"GET failed: {e}") from e
    if received != size:
        raise _Retry(f"short download: {received} of {size} bytes")


def _check_zip(cfg, part) -> int:
    """The part file must be a zip whose members are exactly [source.member]; return the member size."""
    member = cfg["source"]["member"]
    try:
        with zipfile.ZipFile(part) as z:
            if z.namelist() != [member]:
                raise _Retry("not a valid archive: unexpected members")
            return z.getinfo(member).file_size
    except zipfile.BadZipFile as e:
        raise _Retry("not a valid archive") from e


def fetch(cfg, sleep=time.sleep) -> Snapshot:
    """Run the steps of docs/download.md; return the snapshot on disk."""
    zip_path, meta_path, part = _paths(cfg)

    def attempt() -> Snapshot:
        size, etag, modified = _head(cfg)
        meta = read_meta(cfg)
        if (meta and meta.get("etag") == etag and meta.get("size") == size
                and zip_path.is_file() and zip_path.stat().st_size == size):
            return Snapshot(zip_path, meta_path, size, etag, meta.get("last_modified", modified),
                            "unchanged")
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            _stream(cfg, part, size, etag)
            if _head(cfg)[1] != etag:
                raise _Retry("archive changed during download")
            member_size = _check_zip(cfg, part)
            os.replace(part, zip_path)
        finally:
            part.unlink(missing_ok=True)
        new_meta = {"url": cfg["source"]["archive_url"], "size": size, "etag": etag, "last_modified": modified,
                    "fetched_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "member": cfg["source"]["member"], "member_size": member_size}
        tmp = meta_path.with_name(meta_path.name + ".tmp")
        tmp.write_text(json.dumps(new_meta, indent=2), encoding="utf-8")
        os.replace(tmp, meta_path)
        return Snapshot(zip_path, meta_path, size, etag, modified, "downloaded")

    return _with_retries(attempt, cfg, sleep)


def main(argv=None) -> int:
    try:
        s = fetch(settings.load())
    except DownloadError as e:
        print(f"download: {e}", file=sys.stderr)
        return 1
    print(f"{s.state} size={s.size} etag={s.etag} last_modified={s.last_modified}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
