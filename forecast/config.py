"""Settings from the repository's .env file.

Variables already set in the shell win, and blank entries in .env are skipped
(a blank key makes some SDKs fail with 401s instead of staying disabled).
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"  # local cache, git-ignored

for _key, _value in dotenv_values(ROOT / ".env").items():
    if _value and not os.environ.get(_key):
        os.environ[_key] = _value


def env(name: str, default: str | None = None) -> str | None:
    """Return an environment variable, treating an empty value as unset."""
    value = os.getenv(name)
    return value if value else default


TIMESTRAL_MODEL = env("TIMESTRAL_MODEL", "mistralai/Timestral-28M")
