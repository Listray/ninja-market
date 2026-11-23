"""Пары перекупа: онлайн-покупка и онлайн-продажа одного и того же предмета."""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone

from inbox import Inbox
from market import MarketClient, MarketError
from orders import OrderScanner
from store import Store

ONLINE = {"online", "ingame"}
RECHECK_SECONDS = 120
TRADE = 6
# Мистики (arcane_enhancement) и моды разлома в этот список не входят.
SKIP_TAGS = {"arcane_enhancement", "riven", "riven_mod", "veiled_riven"}
CATALOG_REV = "2"
RULES_REV = "4"


def find_pairs(orders: list[dict], slug: str, name: str) -> list[dict]:
    grouped: dict[tuple, dict[str, list[dict]]] = {}
    for order in orders:
        if order.get("visible") is False or order.get("type") not in ("buy", "sell"):
            continue
        user = order.get("user") or {}
        if user.get("status") not in ONLINE:
            continue
        price = _whole(order.get("platinum"))
        quantity = _whole(order.get("quantity"))
        if price is None or quantity is None or quantity <= 0:
            continue
        key = (
            order.get("rank") if isinstance(order.get("rank"), int) else None,
            order.get("subtype") or "",
            _sockets(order),
        )
        side = grouped.setdefault(key, {"buy": [], "sell": []})
        side[order["type"]].append(
            {
                "id": str(order.get("id") or ""),
                "price": price,
                "quantity": quantity,
                "perTrade": _whole(order.get("perTrade")) or 1,
                "userId": str(user.get("id") or ""),
                "name": user.get("ingameName") or "",
            }
        )
    pairs = []
    for (rank, subtype, sockets), sides in grouped.items():
        sells = sorted(sides["sell"], key=lambda item: (item["price"], -item["quantity"]))
        label = _variant(rank, subtype, sockets)
        for buy in sides["buy"]:
            available = [item for item in sells if item["userId"] != buy["userId"]]
            pair = _pair_for_buy(buy, available, slug, name, label)
            if pair and pair["profit"] > 0:
                pairs.append(pair)
    if not pairs:
        return []
    return [max(pairs, key=lambda pair: (pair["profit"], pair["buyerPrice"]))]


def _pair_for_buy(buy: dict, sells: list[dict], slug: str, name: str, variant: str) -> dict | None:
    if buy["quantity"] < TRADE or buy["perTrade"] > TRADE:
        return None
    sells = [
        item for item in sells
        if item["price"] < buy["price"] and item["quantity"] >= TRADE and item["perTrade"] <= TRADE
    ]
    if not sells:
        return None
    sell = sells[0]
    quantity = TRADE
    cost = quantity * sell["price"]
    fills = [{"name": sell["name"], "price": sell["price"], "quantity": quantity}]
    revenue = quantity * buy["price"]
    return {
        "id": f"{slug}|{variant}|{buy['id']}",
        "name": name,
        "variant": variant,
        "buyer": buy["name"],
        "buyerPrice": buy["price"],
        "buyerQty": buy["quantity"],
        "quantity": quantity,
        "cost": cost,
        "profit": revenue - cost,
        "multi": False,
        "fills": fills,
    }


def _sockets(order: dict) -> tuple[int, int] | None:
    if "amberStars" not in order and "cyanStars" not in order:
        return None
    amber = order.get("amberStars")
    cyan = order.get("cyanStars")
    return (
        amber if isinstance(amber, int) else 0,
        cyan if isinstance(cyan, int) else 0,
    )


def _variant(rank: int | None, subtype: str, sockets: tuple[int, int] | None) -> str:
    parts = []
    if rank is not None:
        parts.append(f"ранг {rank}")
    if subtype:
        parts.append(subtype)
    if sockets == (0, 0):
        parts.append("без звёзд")
    elif sockets is not None:
        amber, cyan = sockets
        parts.append(f"янтарь {amber}, циан {cyan}")
    return ", ".join(parts)


def _whole(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


class FlipScanner:
    def __init__(self, client: MarketClient, store: Store, inbox: Inbox, orders: OrderScanner) -> None:
        self._client = client
        self._store = store
        self._inbox = inbox
        self._orders = orders
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._recheck: list[str] = []
        self._recheck_set: set[str] = set()
        self._checking: str | None = None
        self._enabled = store.meta_get("flip_enabled") == "1"
        self._notify = store.meta_get("flip_notify") == "1"
        self._notify_min = int(store.meta_get("flip_notify_min") or "8")
        self._cursor = int(store.meta_get("flip_cursor") or "0")
        self._error: str | None = None
        threading.Thread(target=self._loop, name="flip", daemon=True).start()

    def settings(self) -> dict:
        with self._lock:
            return {
                "enabled": self._enabled,
                "notify": self._notify,
                "notifyMin": self._notify_min,
            }

    def update_settings(self, enabled: bool, notify: bool, notify_min: int) -> dict:
        with self._lock:
            self._enabled = enabled
            self._notify = notify
            self._notify_min = max(0, notify_min)
            self._error = None
        print("Перекуп: поиск включён" if enabled else "Перекуп: поиск выключен", flush=True)
        self._store.meta_set("flip_enabled", "1" if enabled else "0")
        self._store.meta_set("flip_notify", "1" if notify else "0")
        self._store.meta_set("flip_notify_min", str(max(0, notify_min)))
        self._wake.set()
        return self.snapshot()

    def watch(self, min_profit: int) -> None:
        cutoff = (datetime.now(timezone.utc) - timedelta(seconds=RECHECK_SECONDS)).isoformat()
        slugs = self._store.stale_flip_slugs(max(0, min_profit), cutoff)
        with self._lock:
            for slug in slugs:
                if slug not in self._recheck_set:
                    self._recheck.append(slug)
                    self._recheck_set.add(slug)
        self._wake.set()

    def snapshot(self) -> dict:
        with self._lock:
            queued = list(self._recheck)
            checking = self._checking
            enabled = self._enabled
            notify = self._notify
            notify_min = self._notify_min
            cursor = self._cursor
            error = self._error
        slugs = self._store.flip_slugs()
        return {
            "enabled": enabled,
            "notify": notify,
            "notifyMin": notify_min,
            "checking": checking,
            "queued": queued,
            "seen": min(cursor, len(slugs)),
            "catalog": len(slugs),
            "error": error,
            "pairs": self._store.flip_pairs(),
        }

    def _loop(self) -> None:
        self._recheck_rules()
        while True:
            self._wake.wait(timeout=1.5)
            self._wake.clear()
            if self._orders.manual_pending():
                time.sleep(0.3)
                continue
            slug = self._next_slug()
            if not slug:
                continue
            with self._lock:
                self._checking = slug
            try:
                self._scan_slug(slug)
            except MarketError as exc:
                with self._lock:
                    self._error = str(exc)
            except Exception as exc:
                with self._lock:
                    self._error = str(exc)
            with self._lock:
                self._checking = None
                self._recheck_set.discard(slug)

    def _recheck_rules(self) -> None:
        if self._store.meta_get("flip_rules") == RULES_REV:
            return
        slugs: list[str] = []
        seen: set[str] = set()
        for pair in self._store.flip_pairs():
            slug = pair["slug"]
            if slug not in seen:
                seen.add(slug)
                slugs.append(slug)
        with self._lock:
            for slug in slugs:
                if slug not in self._recheck_set:
                    self._recheck.append(slug)
                    self._recheck_set.add(slug)
        self._store.meta_set("flip_rules", RULES_REV)
        if slugs:
            print(f"Перекуп: пересчёт {len(slugs)} предметов по одной сделке", flush=True)

    def _next_slug(self) -> str | None:
        if self._store.meta_get("flip_catalog") != CATALOG_REV or not self._store.flip_slugs():
            self._load_catalog()
            self._store.meta_set("flip_catalog", CATALOG_REV)
        with self._lock:
            if self._recheck:
                return self._recheck.pop(0)
            enabled = self._enabled
            cursor = self._cursor
        if not enabled:
            return None
        slugs = self._store.flip_slugs()
        if not slugs:
            return None
        if cursor >= len(slugs):
            cursor = 0
        slug = slugs[cursor]
        cursor += 1
        with self._lock:
            self._cursor = cursor
        if cursor == 1 or cursor % 25 == 0:
            print(f"Перекуп: {cursor}/{len(slugs)}", flush=True)
        self._store.meta_set("flip_cursor", str(cursor))
        return slug

    def _load_catalog(self) -> None:
        rows = []
        for raw in self._client.items():
            tags = set(raw.get("tags") or [])
            slug = raw.get("slug") or ""
            if not slug or tags & SKIP_TAGS or "riven" in slug:
                continue
            i18n = raw.get("i18n") or {}
            russian = (i18n.get("ru") or {}).get("name")
            english = (i18n.get("en") or {}).get("name")
            rows.append((slug, russian or english or slug))
        self._store.save_flip_items(rows)
        with self._lock:
            self._cursor = 0
            self._recheck.clear()
            self._recheck_set.clear()
        self._store.meta_set("flip_cursor", "0")
        print(f"Перекуп: каталог {len(rows)}, без мистиков и модов разлома", flush=True)

    def _scan_slug(self, slug: str) -> None:
        checked_at = datetime.now(timezone.utc).isoformat()
        pairs = find_pairs(self._client.orders(slug), slug, self._store.flip_name(slug))
        created = self._store.replace_flip_pairs(slug, pairs, checked_at)
        with self._lock:
            notify = self._notify
            minimum = self._notify_min
        if not notify:
            return
        for pair in created:
            if pair["profit"] < minimum:
                continue
            self._inbox.push(
                "Перекуп",
                f"{pair['name']}: +{pair['profit']} п.",
                "/flip",
            )
