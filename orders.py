"""Самый дешёвый онлайн-ордер, в котором продают хотя бы 6 штук."""

from __future__ import annotations

import threading
from collections import deque
from datetime import datetime, timezone

from market import MarketClient, MarketError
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
    def __init__(self, client: MarketClient, store: Store) -> None:
        self._client = client
        self._store = store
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
        threading.Thread(target=self._loop, name="orders", daemon=True).start()

    def enqueue(self, slugs: list[str], *, front: bool = False) -> None:
        with self._lock:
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
                "running": self._busy or bool(self._queue),
                "done": self._done,
                "total": self._total,
                "current": self._current,
                "error": self._error,
            }

    def _loop(self) -> None:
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
