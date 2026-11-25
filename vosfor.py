"""Самый дешёвый восфор: онлайн-продажа мистификаторов в пересчёте на ранг 0."""

from __future__ import annotations

import json
import threading
import time

from market import MarketClient, MarketError
from store import Store

# Ранг мистика разбирается в мистики нулевого ранга.
COPIES = {0: 1, 1: 3, 2: 6, 3: 10, 4: 15, 5: 21}
PACK_RANK = 5
PACK_QUANTITY = 6
TOP = 10
TOP_KEY = "vosfor_top"
ONLINE = {"online", "ingame"}
IDLE_SECONDS = 25
PASS_SECONDS = 180


class VosforBook:
    def __init__(self, client: MarketClient, store: Store) -> None:
        self._client = client
        self._store = store
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._seen = 0.0
        self._catalog: list[tuple[str, str]] = []
        self._queue: list[tuple[str, str]] = []
        self._ready = False
        self._cursor = 0
        self._offers: dict[str, list[dict]] = {}
        self._saved: list[str] = []
        self._done = 0
        self._error: str | None = None
        self._busy = False
        self._pass_at = 0.0
        self._load_cache()
        threading.Thread(target=self._loop, name="vosfor", daemon=True).start()

    def watch(self) -> None:
        with self._lock:
            self._seen = time.monotonic()
        self._wake.set()

    def snapshot(self) -> dict:
        self.watch()
        with self._lock:
            offers = [item for rows in self._offers.values() for item in rows]
            total = len(self._catalog)
            done = self._done
            fresh = time.monotonic() - self._seen <= IDLE_SECONDS
            running = self._busy or (fresh and (not self._ready or done < total))
            error = self._error
        offers.sort(key=_rank)
        packs = [row for row in offers if row["rank"] == PACK_RANK and row["quantity"] >= PACK_QUANTITY]
        return {
            "running": running,
            "done": done,
            "total": total,
            "error": error,
            "rows": offers[:TOP],
            "packs": packs[:TOP],
        }

    def _loop(self) -> None:
        while True:
            self._wake.wait()
            self._wake.clear()
            while True:
                with self._lock:
                    if time.monotonic() - self._seen > IDLE_SECONDS:
                        self._busy = False
                        break
                    if not self._ready:
                        slug = ""
                        name = ""
                        loading = True
                    elif not self._catalog:
                        self._pass_at = time.monotonic() + PASS_SECONDS
                        self._busy = False
                        break
                    elif self._cursor >= len(self._queue):
                        if time.monotonic() < self._pass_at:
                            self._busy = False
                            break
                        self._queue = _ordered(self._catalog, _top_slugs(self._offers))
                        self._done = 0
                        _announce(self._catalog, self._queue)
                        slug, name = self._queue[0]
                        self._cursor = 1
                        self._busy = True
                        loading = False
                    else:
                        slug, name = self._queue[self._cursor]
                        self._cursor += 1
                        self._busy = True
                        loading = False
                if loading:
                    try:
                        catalog = _catalog(self._client.items())
                    except MarketError as exc:
                        with self._lock:
                            self._error = str(exc)
                            self._busy = False
                        break
                    with self._lock:
                        self._catalog = catalog
                        self._queue = _ordered(catalog, _top_slugs(self._offers))
                        _announce(catalog, self._queue)
                        self._ready = True
                        self._cursor = 0
                        self._done = 0
                        self._error = None
                    print(f"Восфоронатор: мистиков {len(catalog)}", flush=True)
                    continue
                try:
                    found = _offers(self._client.orders(slug), slug, name)
                    failure = None
                except MarketError as exc:
                    found = None
                    failure = str(exc)
                with self._lock:
                    if found is not None:
                        self._offers[slug] = found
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
        self._saved = [slug for slug in slugs if isinstance(slug, str) and slug in kept]

    def _remember(self) -> None:
        with self._lock:
            slugs = _top_slugs(self._offers)
            if slugs == self._saved:
                return
            payload = {
                "slugs": slugs,
                "offers": {slug: self._offers.get(slug, []) for slug in slugs},
            }
            self._saved = list(slugs)
        self._store.meta_set(TOP_KEY, json.dumps(payload, ensure_ascii=False))


def _rank(row: dict) -> tuple:
    return (-row["perPlat"], row["price"], row["name"])


def _top_slugs(offers: dict[str, list[dict]]) -> list[str]:
    rows = [item for group in offers.values() for item in group]
    rows.sort(key=_rank)
    packs = [row for row in rows if row["rank"] == PACK_RANK and row["quantity"] >= PACK_QUANTITY]
    slugs: list[str] = []
    seen: set[str] = set()
    for row in rows[:TOP] + packs[:TOP]:
        slug = row["slug"]
        if slug in seen:
            continue
        seen.add(slug)
        slugs.append(slug)
    return slugs


def _announce(catalog: list[tuple[str, str]], queue: list[tuple[str, str]]) -> None:
    if not queue or not catalog or queue[0][0] == catalog[0][0]:
        return
    names = ", ".join(name for _slug, name in queue[:8])
    print(f"Восфоронатор: начинаю с топа — {names}", flush=True)


def _ordered(catalog: list[tuple[str, str]], priority: list[str]) -> list[tuple[str, str]]:
    names = {slug: name for slug, name in catalog}
    head = [(slug, names[slug]) for slug in priority if slug in names]
    skip = {slug for slug, _name in head}
    tail = [(slug, name) for slug, name in catalog if slug not in skip]
    return head + tail


def _catalog(items: list[dict]) -> list[tuple[str, str]]:
    rows = []
    for raw in items:
        tags = set(raw.get("tags") or [])
        slug = raw.get("slug") or ""
        if not slug or "arcane_enhancement" not in tags:
            continue
        i18n = raw.get("i18n") or {}
        russian = (i18n.get("ru") or {}).get("name")
        english = (i18n.get("en") or {}).get("name")
        rows.append((slug, russian or english or slug))
    rows.sort(key=lambda item: item[1])
    return rows


def _offers(orders: list[dict], slug: str, name: str) -> list[dict]:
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
                "rank": rank,
                "quantity": quantity,
                "price": price,
                "perPlat": copies / price,
                "seller": user.get("ingameName") or "",
            }
        )
    return rows
