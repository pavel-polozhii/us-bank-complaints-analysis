"""Shared test fixtures: a scripted local HTTP server that stands in for the CFPB archive host.

Adapted from nyc-rideshare-analysis/tests/conftest.py: same scripted-server design,
plus `ETag`, an archive that changes between requests (`Change`) and a header left out (`Omit`).

The real host is never contacted: every URL in the test config points at 127.0.0.1, and a guard refuses
any outgoing connection to another address.

How the fake host answers:
- a known path: HEAD -> 200 with Content-Length, ETag, Last-Modified; GET -> 200 with the whole body
  (a `Range` header is recorded and ignored; the client must never send one);
- an unknown path -> 404.
Each resource can queue one-off answers per method (`head_script` / `get_script`), consumed in order:
`Status(code)`, `Drop(after)` (send the headers of a normal answer, `after` body bytes, then close),
`Delay(seconds)` (wait, then answer normally), `Change(body, etag, last_modified)` (replace the resource,
then answer normally with the new one), `Omit(header)` (answer normally without that header).
`None` in a script = answer normally.
Every request is recorded with its method, path, headers (names lower-cased), the status sent back and
how many body bytes were sent.
"""
import io
import socket
import sys
import threading
import time
import zipfile
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def make_zip(member="complaints.csv", text="Date received,Product\n2026-01-01,Mortgage\n", extra=None) -> bytes:
    """A real zip archive in memory with one member (plus `extra` = {name: text} members)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(member, text)
        for name, body in (extra or {}).items():
            z.writestr(name, body)
    return buf.getvalue()


@dataclass
class Status:
    """Answer with this status code and an empty body."""
    code: int


@dataclass
class Drop:
    """Start a normal answer, send `after` body bytes, then close the connection."""
    after: int


@dataclass
class Delay:
    """Wait `seconds`, then answer normally (used to trigger the client timeout)."""
    seconds: float


@dataclass
class Change:
    """Replace the resource's body, etag and Last-Modified, then answer normally with the new version."""
    body: bytes
    etag: str
    last_modified: str = "Thu, 12 Nov 2026 10:18:01 GMT"


@dataclass
class Omit:
    """Answer normally but leave out this header (e.g. "ETag")."""
    header: str


@dataclass
class Resource:
    body: bytes
    etag: str = '"aaaa-1"'
    last_modified: str = "Wed, 11 Nov 2026 10:18:01 GMT"
    head_script: list = field(default_factory=list)
    get_script: list = field(default_factory=list)


@dataclass
class Request:
    method: str
    path: str
    headers: dict                         # lower-cased name -> value
    status: int | None = None
    sent: int = 0                         # body bytes sent


class _HTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False

    def handle_error(self, request, client_address):
        # A client that timed out or a connection dropped on purpose: not a test failure.
        pass


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    host = None                           # the ScriptedServer, set on a subclass

    def log_message(self, format, *args):
        pass

    def do_HEAD(self):
        self._serve(head=True)

    def do_GET(self):
        self._serve(head=False)

    def _start(self, rec, code, headers):
        self.send_response_only(code)
        for name, value in headers:
            self.send_header(name, str(value))
        self.end_headers()
        rec.status = code

    def _serve(self, head):
        rec = Request(self.command, self.path, {k.lower(): v for k, v in self.headers.items()})
        with self.host.lock:
            self.host.requests.append(rec)
        res = self.host.routes.get(self.path)
        if res is None:
            self._start(rec, 404, [("Content-Length", 0)])
            return
        script = res.head_script if head else res.get_script
        action = script.pop(0) if script else None
        # Dispatch on the class name, not isinstance: pytest imports this file as `conftest`, the test
        # module as `tests.conftest`, so the same class exists twice.
        kind = type(action).__name__
        omit = None
        if kind == "Delay":
            time.sleep(action.seconds)
        elif kind == "Change":
            res.body, res.etag, res.last_modified = action.body, action.etag, action.last_modified
        elif kind == "Omit":
            omit = action.header.lower()
        elif kind == "Status":
            self._start(rec, action.code, [("Content-Length", 0)])
            return
        headers = [("Content-Type", "application/zip"), ("Content-Length", len(res.body)),
                   ("ETag", res.etag), ("Last-Modified", res.last_modified), ("Accept-Ranges", "bytes")]
        headers = [(n, v) for n, v in headers if n.lower() != omit]
        self._start(rec, 200, headers)
        if head:
            return
        payload = res.body[:action.after] if kind == "Drop" else res.body
        self.wfile.write(payload)
        self.wfile.flush()
        rec.sent = len(payload)
        self.close_connection = True


class ScriptedServer:
    def __init__(self):
        self.routes: dict[str, Resource] = {}
        self.requests: list[Request] = []
        self.lock = threading.Lock()
        handler = type("Handler", (_Handler,), {"host": self})
        self._httpd = _HTTPServer(("127.0.0.1", 0), handler)
        self.base = f"http://127.0.0.1:{self._httpd.server_address[1]}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, kwargs={"poll_interval": 0.05},
                                        daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._httpd.shutdown()
        self._httpd.server_close()

    def url(self, path: str) -> str:
        return self.base + path

    def add(self, path: str, resource: Resource) -> Resource:
        self.routes[path] = resource
        return resource

    def requests_for(self, path: str | None = None, method: str | None = None) -> list[Request]:
        return [r for r in self.requests
                if (path is None or r.path == path) and (method is None or r.method == method)]


class SleepRecorder:
    """Stands in for time.sleep: records the pause lengths, never sleeps."""

    def __init__(self):
        self.calls: list = []

    def __call__(self, seconds):
        self.calls.append(seconds)


@pytest.fixture
def server():
    s = ScriptedServer()
    s.start()
    yield s
    s.stop()


@pytest.fixture
def sleeper():
    return SleepRecorder()


@pytest.fixture
def free_port():
    """A local port with nothing listening on it (connection refused)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


_LOOPBACK = {"127.0.0.1", "localhost", "::1"}


@pytest.fixture(autouse=True)
def _local_network_only(monkeypatch):
    """No proxies, and no connection to anything but this machine."""
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    real = socket.create_connection

    def guarded(address, *args, **kwargs):
        if address[0] not in _LOOPBACK:
            raise OSError(f"test guard: no network access to {address[0]}")
        return real(address, *args, **kwargs)

    monkeypatch.setattr(socket, "create_connection", guarded)
