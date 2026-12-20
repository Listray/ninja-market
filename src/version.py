from __future__ import annotations

import os
import subprocess
from functools import lru_cache

from paths import resource_root


@lru_cache(maxsize=1)
def app_version() -> str:
    override = os.environ.get("NINJA_MARKET_VERSION")
    if override:
        return override
    try:
        return (resource_root() / "src" / "web" / "version.txt").read_text(encoding="utf-8").strip()
    except OSError:
        pass
    try:
        return subprocess.check_output(
            ["git", "describe", "--tags", "--abbrev=0"],
            cwd=resource_root(),
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return "dev"
