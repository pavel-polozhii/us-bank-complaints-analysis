"""Reads config/settings.yaml: every constant of the project lives there."""
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PATH = REPO_ROOT / "config" / "settings.yaml"


def load(path=None) -> dict:
    """Return the settings as a dict; the default path is relative to the repo root, not the cwd."""
    with open(path or DEFAULT_PATH, encoding="utf-8") as f:
        return yaml.safe_load(f)
