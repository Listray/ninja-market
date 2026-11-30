"""Самый дешёвый онлайн-ордер, в котором продают хотя бы 6 штук."""

from __future__ import annotations

import threading
from collections import deque
from datetime import datetime, timezone

from market import MarketClient, MarketError, set_lane
from store import Store

MIN_QUANTITY = 6
ONLINE = {"online", "ingame"}


def cheapest_bulk(orders: list[dict]) -> dict | None:
    best: dict | None = None
    for order in orders:
        if order.get("type") != "sell" or order.get("visible") is False:
            continue
        quantity = order.get("quantity") or 0
        if quantity < MIN_QUANTITY:
            continue
        user = order.get("user") or {}
        if user.get("status") not in ONLINE:
            continue
        price = order.get("platinum")
        if not isinstance(price, int):
            continue
        seller = user.get("ingameName") or ""
        if best is None or price < best["price"] or (price == best["price"] and quantity > best["quantity"]):
            best = {"price": price, "quantity": quantity, "seller": seller}
    return best


class OrderScanner:
    def __init__(self, client: MarketClient, store: Store, inbox=None) -> None:
        self._client = client
        self._store = store
        self._inbox = inbox
        self._queue: deque[str] = deque()
        self._queued: set[str] = set()
        self._retries: set[str] = set()
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._done = 0
        self._total = 0
        self._priority: set[str] = set()
        self._current: str | None = None
        self._current_manual = False
        self._busy = False
        self._error: str | None = None
        # Фоновый обход каталога можно выключить из мастер-панели; ручные
        # (front) запросы со страниц работают всегда.
        self._enabled = store.meta_get("orders_enabled") != "0"
        # Уведомления о выгодных ордерах: пороги по дукатам за трейд
        # (6 кусков) и по дукатам за платину. Ноль — критерий не учитывается.
        self._notify = store.meta_get("orders_notify") == "1"
        self._notify_ducats = int(store.meta_get("orders_notify_ducats") or 600)
        self._notify_ratio = float(store.meta_get("orders_notify_ratio") or 10)
        # slug -> цена, о которой уже сообщили, чтобы не спамить одно и то же.
        self._notified: dict[str, int] = {}
        threading.Thread(target=self._loop, name="orders", daemon=True).start()

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            self._enabled = enabled
            if not enabled:
                # Брошенные фоновые задачи выкидываем, ручные добегают.
                self._queue = deque(slug for slug in self._queue if slug in self._priority)
                self._queued = set(self._queue)
        self._store.meta_set("orders_enabled", "1" if enabled else "0")
        print("Ордера: фоновый обход включён" if enabled else "Ордера: фоновый обход выключен", flush=True)

    def set_notify(
        self,
        notify: bool,
        ducats: int | None = None,
        ratio: float | None = None,
    ) -> None:
        with self._lock:
            self._notify = notify
            if ducats is not None:
                self._notify_ducats = max(0, int(ducats))
            if ratio is not None:
                self._notify_ratio = max(0.0, float(ratio))
            if not notify:
                self._notified.clear()
        self._store.meta_set("orders_notify", "1" if notify else "0")
        self._store.meta_set("orders_notify_ducats", str(self._notify_ducats))
        self._store.meta_set("orders_notify_ratio", str(self._notify_ratio))

    def notify_settings(self) -> dict:
        with self._lock:
            return {
                "notify": self._notify,
                "notifyDucats": self._notify_ducats,
                "notifyRatio": self._notify_ratio,
            }

    def enqueue(self, slugs: list[str], *, front: bool = False) -> None:
        with self._lock:
            if not self._enabled and not front:
                return
            if not self._queue and not self._busy:
                self._done = 0
                self._total = 0
                self._error = None
                self._retries.clear()
            for slug in slugs:
                if not slug:
                    continue
                if slug in self._queued:
                    if front:
                        self._queue = deque(item for item in self._queue if item != slug)
                        self._queue.appendleft(slug)
                        self._priority.add(slug)
                    continue
                if front:
                    self._queue.appendleft(slug)
                    self._priority.add(slug)
                else:
                    self._queue.append(slug)
                self._queued.add(slug)
                self._total += 1
        self._wake.set()

    def manual_pending(self) -> bool:
        with self._lock:
            return self._current_manual or bool(self._priority)

    def status(self) -> dict:
        with self._lock:
            return {
                "enabled": self._enabled,
                "running": self._busy or bool(self._queue),
                "done": self._done,
                "total": self._total,
                "current": self._current,
                "error": self._error,
            }

    def _loop(self) -> None:
        set_lane("orders")
        while True:
            self._wake.wait()
            self._wake.clear()
            while True:
                with self._lock:
                    if not self._queue:
                        self._current = None
                        self._current_manual = False
                        self._busy = False
                        break
                    slug = self._queue.popleft()
                    self._current = slug
                    self._current_manual = slug in self._priority
                    self._priority.discard(slug)
                    self._busy = True
                try:
                    quote = cheapest_bulk(self._client.orders(slug))
                    fetched_at = datetime.now(timezone.utc).isoformat()
                    self._store.save_live(slug, quote, fetched_at)
                    self._maybe_notify(slug, quote)
                except MarketError as exc:
                    with self._lock:
                        self._error = str(exc)
                        if slug not in self._retries:
                            self._retries.add(slug)
                            self._queue.append(slug)
                            continue
                except Exception as exc:
                    with self._lock:
                        self._error = str(exc)
                with self._lock:
                    self._queued.discard(slug)
                    self._retries.discard(slug)
                    self._done += 1
                    if self._done == self._total or self._done % 25 == 0:
                        print(f"Ордера: {self._done}/{self._total}", flush=True)

    def _maybe_notify(self, slug: str, quote: dict | None) -> None:
        with self._lock:
            if not self._notify or self._inbox is None or not quote:
                return
            ducats_limit = self._notify_ducats
            ratio_limit = self._notify_ratio
            if ducats_limit <= 0 and ratio_limit <= 0:
                return
            if self._notified.get(slug) == quote["price"]:
                return
        info = self._store.ducat_info(slug)
        if not info:
            return
        name, ducats = info
        if not ducats:
            return
        trade_ducats = ducats * MIN_QUANTITY
        ratio = ducats / quote["price"]
        if ducats_limit > 0 and trade_ducats < ducats_limit:
            return
        if ratio_limit > 0 and ratio < ratio_limit:
            return
        with self._lock:
            self._notified[slug] = quote["price"]
        self._inbox.push(
            "Дуканатор: выгодный ордер",
            f"{name}: {trade_ducats} дукатов за {MIN_QUANTITY} шт., "
            f"{ratio:.1f} дук./пл. по {quote['price']} п.",
            "/",
        )
