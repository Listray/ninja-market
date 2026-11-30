"""Самый дешёвый восфор: онлайн-продажа мистификаторов в пересчёте на ранг 0."""

from __future__ import annotations

import json
import threading
import time

import catalog as items_catalog
from market import MarketClient, MarketError, set_lane
from store import Store

# Ранг мистика разбирается в мистики нулевого ранга.
COPIES = {0: 1, 1: 3, 2: 6, 3: 10, 4: 15, 5: 21}
# Глубина буфера: столько лучших предметов держим с полными ордерами.
# Для остального каталога храним только лучшую цену восфора (perPlat).
BUFFER = 30
TOP_KEY = "vosfor_top"
ONLINE = {"online", "ingame"}
IDLE_SECONDS = 25
PASS_SECONDS = 180
# Скрытый ордер не показываем до конца сессии, но не дольше этого таймаута.
HIDE_TTL_SECONDS = 3600
# «Пак»: мистик 5 ранга, шесть и больше штук в одном ордере.
PACK_RANK = 5
PACK_QUANTITY = 6


class VosforBook:
    def __init__(self, client: MarketClient, store: Store) -> None:
        self._client = client
        self._store = store
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._seen = 0.0
        self._catalog: list[tuple[str, str, str]] = []
        self._queue: list[tuple[str, str, str]] = []
        self._ready = False
        self._cursor = 0
        self._offers: dict[str, list[dict]] = {}
        # Лучшая цена восфора по каждому просмотренному предмету (slug -> perPlat).
        self._best: dict[str, float] = {}
        # Предметы, где встречались паки 6×5 — их держим в приоритете очереди.
        self._packs: set[str] = set()
        # Когда предмет просматривался последний раз (slug -> monotonic).
        self._seen_at: dict[str, float] = {}
        # Скрытые ордера (order id -> monotonic момента скрытия).
        self._hidden: dict[str, float] = {}
        self._saved: list[str] = []
        self._saved_packs: list[str] = []
        self._done = 0
        self._error: str | None = None
        self._busy = False
        self._pass_at = 0.0
        # Режим: off — выключен, all — все трейды, packs — только паки 6×5.
        self._mode = store.meta_get("vosfor_mode") or "all"
        if self._mode not in ("off", "all", "packs"):
            self._mode = "all"
        self._load_cache()
        threading.Thread(target=self._loop, name="vosfor", daemon=True).start()

    def watch(self) -> None:
        with self._lock:
            self._seen = time.monotonic()
        self._wake.set()

    def hide(self, order_id: str) -> None:
        if not order_id:
            return
        with self._lock:
            self._hidden[order_id] = time.monotonic()

    def unhide_all(self) -> None:
        with self._lock:
            self._hidden.clear()

    def set_mode(self, mode: str) -> None:
        if mode not in ("off", "all", "packs"):
            return
        with self._lock:
            self._mode = mode
        self._store.meta_set("vosfor_mode", mode)
        print(f"Восфоронатор: режим {mode}", flush=True)
        self._wake.set()

    def mode(self) -> str:
        with self._lock:
            return self._mode

    def snapshot(self) -> dict:
        self.watch()
        with self._lock:
            now = time.monotonic()
            self._hidden = {
                order_id: at
                for order_id, at in self._hidden.items()
                if now - at <= HIDE_TTL_SECONDS
            }
            hidden_ids = set(self._hidden)
            offers = [
                item
                for rows in self._offers.values()
                for item in rows
                if item["id"] not in hidden_ids
            ]
            total = len(self._catalog)
            done = self._done
            fresh = now - self._seen <= IDLE_SECONDS
            running = self._busy or (fresh and (not self._ready or done < total))
            error = self._error
            seen_at = dict(self._seen_at)
        offers.sort(key=_rank)
        for row in offers:
            row["age"] = max(0, int(now - seen_at.get(row["slug"], now)))
        mode = self._mode
        return {
            "mode": mode,
            "running": running and mode != "off",
            "done": done,
            "total": total,
            "error": error,
            "hidden": len(hidden_ids),
            "rows": offers,
        }

    def _loop(self) -> None:
        set_lane("vosfor")
        while True:
            self._wake.wait()
            self._wake.clear()
            while True:
                with self._lock:
                    if self._mode == "off" or time.monotonic() - self._seen > IDLE_SECONDS:
                        self._busy = False
                        break
                    if not self._ready:
                        slug = ""
                        name = ""
                        name_en = ""
                        loading = True
                    elif not self._catalog:
                        self._pass_at = time.monotonic() + PASS_SECONDS
                        self._busy = False
                        break
                    elif self._cursor >= len(self._queue):
                        if time.monotonic() < self._pass_at:
                            self._busy = False
                            break
                        self._queue = _ordered(self._catalog, self._priority())
                        self._done = 0
                        _announce(self._catalog, self._queue)
                        slug, name, name_en = self._queue[0]
                        self._cursor = 1
                        self._busy = True
                        loading = False
                    else:
                        slug, name, name_en = self._queue[self._cursor]
                        self._cursor += 1
                        self._busy = True
                        loading = False
                if loading:
                    try:
                        catalog = _catalog(items_catalog.items(self._client))
                    except MarketError as exc:
                        with self._lock:
                            self._error = str(exc)
                            self._busy = False
                        break
                    with self._lock:
                        self._catalog = catalog
                        self._queue = _ordered(catalog, self._priority())
                        _announce(catalog, self._queue)
                        self._ready = True
                        self._cursor = 0
                        self._done = 0
                        self._error = None
                    print(f"Восфоронатор: мистиков {len(catalog)}", flush=True)
                    continue
                try:
                    found = _offers(self._client.orders(slug), slug, name, name_en)
                    failure = None
                except MarketError as exc:
                    found = None
                    failure = str(exc)
                with self._lock:
                    if found is not None:
                        self._offers[slug] = found
                        self._best[slug] = max((row["perPlat"] for row in found), default=0.0)
                        self._seen_at[slug] = time.monotonic()
                        if _has_pack(found):
                            self._packs.add(slug)
                        else:
                            self._packs.discard(slug)
                        self._trim_buffer()
                    self._error = failure
                    self._done += 1
                    finished = self._cursor >= len(self._queue)
                    if self._done == 1 or self._done % 25 == 0 or finished:
                        print(f"Восфоронатор: {self._done}/{len(self._queue)}", flush=True)
                    if finished:
                        self._pass_at = time.monotonic() + PASS_SECONDS
                        self._busy = False
                if found is not None:
                    self._remember()
                if finished:
                    break


    def _load_cache(self) -> None:
        raw = self._store.meta_get(TOP_KEY, "")
        if not raw:
            return
        try:
            saved = json.loads(raw)
        except json.JSONDecodeError:
            return
        offers = saved.get("offers")
        slugs = saved.get("slugs")
        if not isinstance(offers, dict) or not isinstance(slugs, list):
            return
        kept = {
            slug: rows
            for slug, rows in offers.items()
            if isinstance(slug, str) and isinstance(rows, list)
        }
        self._offers = kept
        now = time.monotonic()
        for slug, rows in kept.items():
            self._best[slug] = max((row["perPlat"] for row in rows), default=0.0)
            self._seen_at[slug] = now
        saved_packs = saved.get("packs")
        if isinstance(saved_packs, list):
            self._packs = {slug for slug in saved_packs if isinstance(slug, str)}
        self._saved = [slug for slug in slugs if isinstance(slug, str) and slug in kept]

    def _trim_buffer(self) -> None:
        # Полные ордера держим только для BUFFER лучших предметов;
        # у остальных остаётся только _best для ранжирования.
        if len(self._offers) <= BUFFER:
            return
        top = set(_top_slugs(self._best)[:BUFFER])
        self._offers = {
            slug: rows for slug, rows in self._offers.items() if slug in top
        }

    def _priority(self) -> list[str]:
        # Сначала лучшие по цене восфора, следом предметы с паками 6×5
        # (переключатель «все/паки» на клиенте), потом остальные.
        head = _top_slugs(self._best)[:BUFFER]
        seen = set(head)
        tail = [slug for slug in sorted(self._packs) if slug not in seen]
        return head + tail

    def _remember(self) -> None:
        with self._lock:
            slugs = self._priority()
            packs = sorted(self._packs)
            if slugs == self._saved and packs == self._saved_packs:
                return
            payload = {
                "slugs": slugs,
                "packs": packs,
                "offers": {slug: self._offers.get(slug, []) for slug in slugs if slug in self._offers},
            }
            self._saved = list(slugs)
            self._saved_packs = packs
        self._store.meta_set(TOP_KEY, json.dumps(payload, ensure_ascii=False))


def _rank(row: dict) -> tuple:
    return (-row["perPlat"], row["price"], row["name"])


def _top_slugs(best: dict[str, float]) -> list[str]:
    return sorted(best, key=lambda slug: (-best[slug], slug))


def _has_pack(rows: list[dict]) -> bool:
    return any(row["rank"] == PACK_RANK and row["quantity"] >= PACK_QUANTITY for row in rows)


def _announce(catalog: list[tuple[str, str, str]], queue: list[tuple[str, str, str]]) -> None:
    if not queue or not catalog or queue[0][0] == catalog[0][0]:
        return
    names = ", ".join(name for _slug, name, _en in queue[:8])
    print(f"Восфоронатор: начинаю с топа — {names}", flush=True)


def _ordered(catalog: list[tuple[str, str, str]], priority: list[str]) -> list[tuple[str, str, str]]:
    names = {slug: (name, name_en) for slug, name, name_en in catalog}
    head = [(slug, *names[slug]) for slug in priority if slug in names]
    skip = {slug for slug, _name, _en in head}
    tail = [(slug, name, name_en) for slug, name, name_en in catalog if slug not in skip]
    return head + tail


def _catalog(items: list[dict]) -> list[tuple[str, str, str]]:
    rows = []
    for raw in items:
        tags = set(raw.get("tags") or [])
        slug = raw.get("slug") or ""
        if not slug or "arcane_enhancement" not in tags:
            continue
        i18n = raw.get("i18n") or {}
        russian = (i18n.get("ru") or {}).get("name")
        english = (i18n.get("en") or {}).get("name")
        rows.append((slug, russian or english or slug, english or russian or slug))
    rows.sort(key=lambda item: item[1])
    return rows


def _offers(orders: list[dict], slug: str, name: str, name_en: str) -> list[dict]:
    rows = []
    for order in orders:
        if order.get("type") != "sell" or order.get("visible") is False:
            continue
        user = order.get("user") or {}
        if user.get("status") not in ONLINE:
            continue
        price = order.get("platinum")
        quantity = order.get("quantity")
        rank = order.get("rank")
        if not isinstance(rank, int):
            rank = order.get("mod_rank")
        if not isinstance(price, int) or price < 1:
            continue
        if not isinstance(quantity, int) or quantity < 1:
            continue
        copies = COPIES.get(rank)
        if copies is None:
            continue
        rows.append(
            {
                "id": str(order.get("id") or ""),
                "slug": slug,
                "name": name,
                "nameEn": name_en or name,
                "rank": rank,
                "quantity": quantity,
                "price": price,
                "perPlat": copies / price,
                "seller": user.get("ingameName") or "",
            }
        )
    return rows
