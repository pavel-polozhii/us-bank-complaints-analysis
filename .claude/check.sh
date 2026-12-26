#!/bin/bash
# Test runner: pytest with the project's virtualenv. A plain `unittest discover` does not find
# the pytest tests (and exits 5 on "0 tests" under Python 3.14).
cd "$(dirname "$0")/.." || exit 1
PY=.venv/bin/python; [ -x "$PY" ] || PY=python3
exec "$PY" -m pytest -q
