# Downloader: `src/download.py`

## Purpose

Fetches the whole CFPB complaints archive into `raw/` and records which snapshot it is. The archive is
republished whole (and changes) every day, so it is never resumed: one complete GET, checked against the
size and `etag` the host announced before and after. Design taken from the rideshare downloader
(`nyc-rideshare-analysis/src/download.py`: retry helper, own user agent); the code is
new because that one resumes partial files.

## Location

`src/download.py`; settings in `config/settings.yaml` (`source`, `download`); tests `tests/test_download.py`
with the fake host in `tests/conftest.py`.

## API

| Name | What it does |
|---|---|
| `fetch(cfg, sleep=time.sleep) -> Snapshot` | Runs the steps below; returns the snapshot on disk |
| `Snapshot` | dataclass: `path` (Path of the zip), `meta_path` (Path of the JSON), `size` (int), `etag` (str), `last_modified` (str, as the host sent it), `state` (`"downloaded"` or `"unchanged"`) |
| `read_meta(cfg) -> dict \| None` | The JSON next to the zip, or `None` when there is none |
| `DownloadError` | Every refusal; the message says why |
| `main(argv=None) -> int`, `python -m src.download` | Loads the settings with `settings.load()` and calls `fetch`; prints one line `downloaded|unchanged size=<n> etag=<etag> last_modified=<value>`, exit 0; on `DownloadError` prints `download: <message>` to stderr, exit 1 |

Choices the contract left open: an unreadable JSON counts as no snapshot (`read_meta` returns `None`, so the
archive is downloaded again); a `200`-class answer other than `200` is treated like any other status (fatal);
the JSON is written through a `.tmp` file and `os.replace`; an absolute `raw_dir` is used as it is.

File names: the zip is `<raw_dir>/<last path part of archive_url>` (`raw/complaints.csv.zip`); the JSON is the
same name plus `.meta.json`; the temporary file is the same name plus `.part`. `raw_dir` is relative to the
repo root, not the working directory.

## Steps of `fetch`

1. **HEAD** `archive_url`. Every request (HEAD and GET) carries `User-Agent: <source.user_agent>` and never
   a `Range` header. A `200` must carry `Content-Length`, `ETag` and `Last-Modified`; a missing one is a
   retryable error ("host answer without …").
2. **Already have it:** the JSON exists, its `etag` and `size` equal the HEAD's, and the zip on disk has that
   size → return `state="unchanged"` without a GET.
3. **GET** the whole archive into the `.part` file, `chunk_bytes` at a time. The answer must be `200`
   (anything else, see Answers), its `Content-Length` and `ETag` equal the HEAD's, and the received bytes
   equal `Content-Length`. Otherwise retryable.
4. **HEAD again:** its `ETag` equals the first HEAD's. Otherwise the archive changed during the download:
   retryable ("archive changed during download"); the next attempt starts again from step 1.
5. **Zip check:** the `.part` file opens as a zip and its members are exactly `[source.member]`. Otherwise
   retryable ("not a valid archive").
6. **Switch:** the `.part` file replaces the zip in one `os.replace`, then the JSON is written:
   `{"url", "size", "etag", "last_modified", "fetched_at" (UTC ISO 8601, `Z`), "member", "member_size"}`.
   Return `state="downloaded"`.

On any failure the old zip and its JSON stay as they were and the `.part` file is removed.

## Answers of the host and retries

| Answer | Meaning | What happens |
|---|---|---|
| `200` | normal | continue |
| `403` | blocked (Akamai answers a browser user agent this way, verified 2026-11-11) | retryable |
| `429`, `5xx` | busy or broken | retryable |
| no answer, timeout (`timeout_s`), dropped connection | network | retryable |
| any other status (`404`, `410`, …) | the archive is gone or moved | `DownloadError` at once, no retry |

One attempt = steps 1–5. A retryable error waits `retry_pause_s` (through `sleep`) and starts a new attempt
from step 1; after `retries` retries (so `retries + 1` attempts) → `DownloadError` that names the last
reason and says "gave up after N retries". A persistent `403` is never worked around with a browser user
agent: the run goes red and the signature is changed in the settings.

## Example

```bash
.venv/bin/python -m src.download
# downloaded size=365564894 etag="b04b33d8655bbccfb3208b21133d211e-44" last_modified=Wed, 11 Nov 2026 10:18:01 GMT
```

## Dependencies and links

`src/settings.py` (`load`). Used by the weekly run (`src/refresh.py`, later) and by hand.
