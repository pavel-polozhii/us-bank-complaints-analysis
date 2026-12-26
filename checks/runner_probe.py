"""One-off measurement: can a GitHub runner download, unzip and read the CFPB archive?

Prints one `probe key=value` line per measurement. Run by `.github/workflows/probe.yml` (button only) or by
hand: `.venv/bin/python -m checks.runner_probe`.
"""
import resource
import shutil
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import duckdb

from src import download, settings

GIB = 1024 ** 3


def _peak_rss_gib():
    # ru_maxrss is bytes on macOS and KiB on Linux
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / GIB if sys.platform == "darwin" else peak * 1024 / GIB


def main():
    cfg = settings.load()
    out = lambda k, v: print(f"probe {k}={v}", flush=True)
    out("disk_free_gib_start", round(shutil.disk_usage(settings.REPO_ROOT).free / GIB, 1))
    t = time.time()
    snap = download.fetch(cfg)
    out("download_s", round(time.time() - t, 1))
    out("snapshot", f"{snap.state} size={snap.size} etag={snap.etag} last_modified={snap.last_modified!r}")
    with tempfile.TemporaryDirectory() as tmp:
        t = time.time()
        with zipfile.ZipFile(snap.path) as z:
            csv_path = Path(z.extract(cfg["source"]["member"], tmp))
        out("unzip_s", round(time.time() - t, 1))
        out("disk_free_gib_unzipped", round(shutil.disk_usage(tmp).free / GIB, 1))
        t = time.time()
        con = duckdb.connect()
        rows, since_2020 = con.execute(
            "SELECT count(*), count(*) FILTER (WHERE \"Date received\" >= '2020-01-01') "
            "FROM read_csv(?, header=true, all_varchar=true)", [str(csv_path)]).fetchone()
        out("read_csv_s", round(time.time() - t, 1))
        out("rows", rows)
        out("rows_since_2020", since_2020)
    out("peak_memory_gib", round(_peak_rss_gib(), 2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
