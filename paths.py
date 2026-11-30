from __future__ import annotations

import os
import sys
from pathlib import Path


def resource_root() -> Path:
    bundled = getattr(sys, "_MEIPASS", None)
    return Path(bundled) if bundled else Path(__file__).resolve().parent


def data_root() -> Path:
    override = os.environ.get("NINJA_MARKET_DATA")
    if override:
        root = Path(override).expanduser().resolve()
    elif getattr(sys, "frozen", False) and os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        root = base / "Ninja Market"
    else:
        root = Path(__file__).resolve().parent / "data"
    root.mkdir(parents=True, exist_ok=True)
    return root
