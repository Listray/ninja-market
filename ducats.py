"""Сборка таблицы Дуканатора из каталога и официального среза."""

from __future__ import annotations

from datetime import datetime, timezone

import catalog
from market import MarketClient, MarketError
from store import Store

BUCKETS = (15, 25, 45, 65, 100)


def bucket_for(ducats: int | None) -> str:
    if ducats in BUCKETS:
        return str(ducats)
    return "other"


def refresh(client: MarketClient, store: Store) -> dict:
    print("Дуканатор: загружаю каталог…", flush=True)
    items = catalog.items(client)
    print(f"Дуканатор: каталог {len(items)} предметов, статистика дукатов…", flush=True)
    payload = client.ducats()
    hour = _entries(payload.get("previous_hour"))
    day = _entries(payload.get("previous_day"))
    wanted = {entry["item"] for entry in hour} | {entry["item"] for entry in day}
    items = [_item_row(raw) for raw in items if raw.get("id") in wanted]
    found = {row[0] for row in items}
    known = {entry["item"]: entry for entry in hour + day}
    for item_id in wanted - found:
        entry = known.get(item_id) or {}
        items.append((item_id, "", "Без названия", entry.get("ducats"), 0, 0))
    print(f"Дуканатор: обновляю таблицу ({len(items)} строк)…", flush=True)
    fetched_at = datetime.now(timezone.utc).isoformat()
    store.save_refresh(
        items,
        hour,
        day,
        _taken_at(hour),
        _taken_at(day),
        fetched_at,
    )
    return board(store)


def board(store: Store) -> dict:
    source = store.board_source()
    items = source["items"]
    snapshots = source["snapshots"]
    hour_index = _index((snapshots.get("hour") or {}).get("entries") or [])
    day_index = _index((snapshots.get("day") or {}).get("entries") or [])
    rows = []
    for item_id, item in items.items():
        hour = _frame_fields(hour_index.get(item_id))
        day = _frame_fields(day_index.get(item_id))
        if hour is None and day is None:
            continue
        ducats = item["ducats"]
        if ducats is None:
            ducats = (day or hour or {}).get("ducats")
        rows.append(
            {
                "id": item_id,
                "slug": item["slug"],
                "name": item["name"],
                "nameEn": item.get("name_en") or item["name"],
                "ducats": ducats,
                "bucket": bucket_for(ducats),
                "isSet": bool(item["is_set"]),
                "vaulted": bool(item["vaulted"]),
                "hour": hour,
                "day": day,
            }
        )
    _assign_ranks(rows, "hour")
    _assign_ranks(rows, "day")
    rows.sort(key=lambda row: ((row["day"] or {}).get("ratio") is None, -((row["day"] or {}).get("ratio") or 0), row["name"]))
    meta = source["meta"]
    return {
        "fetchedAt": meta.get("fetched_at"),
        "error": meta.get("last_error"),
        "frames": {
            "hour": (snapshots.get("hour") or {}).get("taken_at"),
            "day": (snapshots.get("day") or {}).get("taken_at"),
        },
        "rows": rows,
    }


def _entries(value: object) -> list[dict]:
    if not isinstance(value, list):
        raise MarketError("В срезе Дуканатора нет списка предметов")
    return value


def _item_row(raw: dict) -> tuple:
    i18n = raw.get("i18n") or {}
    russian = (i18n.get("ru") or {}).get("name")
    english = (i18n.get("en") or {}).get("name")
    tags = raw.get("tags") or []
    return (
        raw["id"],
        raw.get("slug") or "",
        russian or english or raw.get("slug") or "Без названия",
        english or russian or raw.get("slug") or "",
        raw.get("ducats"),
        1 if "set" in tags else 0,
        1 if raw.get("vaulted") else 0,
    )


def _taken_at(entries: list[dict]) -> str | None:
    stamps = [entry.get("datetime") for entry in entries if entry.get("datetime")]
    return max(stamps) if stamps else None


def _index(entries: list[dict]) -> dict[str, dict]:
    return {entry["item"]: entry for entry in entries if entry.get("item")}


def _frame_fields(entry: dict | None) -> dict | None:
    if entry is None:
        return None
    return {
        "ratio": entry.get("ducats_per_platinum_wa"),
        "volume": entry.get("volume"),
        "price": entry.get("wa_price"),
        "ducats": entry.get("ducats"),
        "changeDay": entry.get("position_change_day"),
        "changeMonth": entry.get("position_change_month"),
        "rank": None,
    }


def _assign_ranks(rows: list[dict], frame: str) -> None:
    ranked = [row for row in rows if row.get(frame) and row[frame].get("ratio") is not None]
    ranked.sort(key=lambda row: (-row[frame]["ratio"], -(row[frame].get("volume") or 0), row["name"]))
    for index, row in enumerate(ranked, start=1):
        row[frame]["rank"] = index
