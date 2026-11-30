"""Дисковый кэш каталога предметов warframe.market.

Каталог большой (мегабайты JSON) и меняется только при обновлениях игры,
поэтому держим его на диске сутками и не тянем при каждом старте.
"""

from __future__ import annotations

import json
import threading
import time

from market import MarketClient
from paths import data_root

CACHE_PATH = data_root() / "items_catalog.json"
TTL_SECONDS = 24 * 3600

_lock = threading.Lock()


def items(client: MarketClient) -> list[dict]:
    """Каталог предметов: из кэша, если свежий, иначе с маркета."""
    now = time.time()
    with _lock:
        if CACHE_PATH.exists():
            try:
                payload = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                payload = None
            if isinstance(payload, dict) and now - payload.get("fetched_at", 0) < TTL_SECONDS:
                cached = payload.get("items")
                if isinstance(cached, list):
                    return cached
        data = client.items()
        CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE_PATH.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"fetched_at": now, "items": data}, ensure_ascii=False),
            encoding="utf-8",
        )
        tmp.replace(CACHE_PATH)
        return data
