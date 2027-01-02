from __future__ import annotations

import json
import os
import sys
from pathlib import Path

STORAGE_POINTER = "storage-location.json"


def resource_root() -> Path:
    bundled = getattr(sys, "_MEIPASS", None)
    return Path(bundled) if bundled else Path(__file__).resolve().parent.parent


def default_data_root() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "Ninja Market"
    return resource_root() / "data"


def storage_pointer_path() -> Path:
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent
    else:
        base = resource_root()
    return base / STORAGE_POINTER


def write_data_root(path: Path) -> None:
    pointer = storage_pointer_path()
    pointer.parent.mkdir(parents=True, exist_ok=True)
    temporary = pointer.with_suffix(".tmp")
    temporary.write_text(
        json.dumps({"dataRoot": str(path.expanduser().resolve())}, ensure_ascii=False),
        encoding="utf-8",
    )
    temporary.replace(pointer)


def _configured_data_root() -> Path | None:
    try:
        payload = json.loads(storage_pointer_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    configured = payload.get("dataRoot") if isinstance(payload, dict) else None
    if not isinstance(configured, str) or not configured.strip():
        return None
    return Path(configured).expanduser().resolve()


def data_root() -> Path:
    override = os.environ.get("NINJA_MARKET_DATA")
    if override:
        root = Path(override).expanduser().resolve()
    else:
        root = _configured_data_root() or default_data_root()
    root.mkdir(parents=True, exist_ok=True)
    return root
