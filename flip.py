"""Пары перекупа: онлайн-покупка и онлайн-продажа одного и того же предмета."""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone

import catalog
from inbox import Inbox
from market import MarketClient, MarketError, set_lane
from orders import OrderScanner
from store import Store

ONLINE = {"online", "ingame"}
RECHECK_SECONDS = 120
# Сколько предметов с находками ставим в начало очереди при старте.
PRIME_LIMIT = 50
# Потолок предметов в одном трейде по правилам игры.
PER_TRADE_CAP = 6
# Сколько самых дешёвых продавцов перебираем для каждого покупателя:
# количество в сделке зависит от пары, поэтому минимальной цены за штуку
# недостаточно — дешевле одна штука, но выгоднее партия у более дорогого.
SELLER_CANDIDATES = 5
# Скрытая пара не показывается до конца сессии, но не дольше этого таймаута.
HIDE_TTL_SECONDS = 3600
# Открытый попап сделки придерживает сканер не дольше этого срока
# (на случай, если вкладку закрыли, не отпустив удержание).
HOLD_SECONDS = 900
# Мистики (arcane_enhancement) и моды разлома в этот список не входят.
SKIP_TAGS = {"arcane_enhancement", "riven", "riven_mod", "veiled_riven"}
CATALOG_REV = "3"
RULES_REV = "5"


def find_pairs(orders: list[dict], slug: str, name: str, name_en: str = "") -> list[dict]:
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
                "perTrade": max(1, _whole(order.get("perTrade")) or 1),
                "userId": str(user.get("id") or ""),
                "name": user.get("ingameName") or "",
            }
        )
    pairs = []
    for (rank, subtype, sockets), sides in grouped.items():
        sells = sorted(sides["sell"], key=lambda item: (item["price"], -item["quantity"]))
        label = _variant(rank, subtype, sockets)
        for buy in sides["buy"]:
            pair = _pair_for_buy(buy, sells, slug, name, name_en, label)
            if pair and pair["profit"] > 0:
                pairs.append(pair)
    if not pairs:
        return []
    return [max(pairs, key=lambda pair: (pair["profit"], pair["buyerPrice"]))]


def _pair_for_buy(buy: dict, sells: list[dict], slug: str, name: str, name_en: str, variant: str) -> dict | None:
    # Сделка одна: один трейд с продавцом и один с покупателем.
    # Количество — пересечение ограничений обеих сторон; перебираем несколько
    # самых дешёвых продавцов, потому что максимум профита даёт не всегда
    # самая низкая цена за штуку, а цена вместе с доступным количеством.
    best: dict | None = None
    for sell in sells[:SELLER_CANDIDATES]:
        if sell["userId"] == buy["userId"] or sell["price"] >= buy["price"]:
            continue
        quantity = min(buy["quantity"], buy["perTrade"], sell["quantity"], sell["perTrade"], PER_TRADE_CAP)
        if quantity < 1:
            continue
        cost = quantity * sell["price"]
        revenue = quantity * buy["price"]
        pair = {
            "id": f"{slug}|{variant}|{buy['id']}",
            "name": name,
            "nameEn": name_en or name,
            "variant": variant,
            "buyer": buy["name"],
            "buyerPrice": buy["price"],
            "buyerQty": buy["quantity"],
            "quantity": quantity,
            "cost": cost,
            "profit": revenue - cost,
            "multi": False,
            "fills": [
                {
                    "id": sell["id"],
                    "name": sell["name"],
                    "price": sell["price"],
                    "quantity": quantity,
                }
            ],
        }
        if best is None or (pair["profit"], pair["buyerPrice"]) > (best["profit"], best["buyerPrice"]):
            best = pair
    return best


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
        # Скрытые пары (id -> monotonic момента скрытия).
        self._hidden: dict[str, float] = {}
        # Пока попап сделки открыт, сканер не перезаписывает пары.
        self._held_until = 0.0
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
        # Приоритет находкам поднимаем, когда страницу открывают, а не на старте цикла.
        self._prime_recheck()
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
            now = time.monotonic()
            self._hidden = {
                pair_id: at for pair_id, at in self._hidden.items()
                if now - at <= HIDE_TTL_SECONDS
            }
            hidden_ids = set(self._hidden)
        slugs = self._store.flip_slugs()
        pairs = [pair for pair in self._store.flip_pairs() if pair["id"] not in hidden_ids]
        return {
            "enabled": enabled,
            "notify": notify,
            "notifyMin": notify_min,
            "checking": checking,
            "queued": queued,
            "seen": min(cursor, len(slugs)),
            "catalog": len(slugs),
            "error": error,
            "hidden": len(hidden_ids),
            "pairs": pairs,
        }

    def hide(self, pair_id: str) -> None:
        if not pair_id:
            return
        with self._lock:
            self._hidden[pair_id] = time.monotonic()

    def unhide_all(self) -> None:
        with self._lock:
            self._hidden.clear()

    def hold(self, on: bool) -> None:
        # Попап сделки открыт: сканер не перезаписывает пары, чтобы карточка
        # не исчезла у пользователя на глазах. Срок ограничен на случай
        # закрытой вкладки.
        with self._lock:
            self._held_until = time.monotonic() + HOLD_SECONDS if on else 0.0

    def check(
        self,
        slug: str,
        pair_id: str,
        known_profit: int | None = None,
        known_sell_id: str = "",
    ) -> dict:
        """Свежий запрос по предмету: что живо из старой пары и какая сейчас лучшая.

        known_profit/known_sell_id — то, что видит пользователь: фоновый сканер
        мог уже перезаписать пару в базе, и «было» должно считаться от экрана,
        а не от базы.
        """
        pair = None
        for row in self._store.flip_pairs():
            if row["id"] == pair_id:
                pair = row
                break
        if pair is None:
            return {"ok": False, "error": "Пара не найдена, возможно, уже пересчитана"}
        old_profit = pair["profit"] if known_profit is None else known_profit
        # Запрос идёт из потока обработчика: полоса interactive, пользователь ждёт.
        orders = self._client.orders(slug)
        found = find_pairs(
            orders, slug, self._store.flip_name(slug), self._store.flip_name_en(slug)
        )
        with self._lock:
            hidden_ids = {
                pid for pid, at in self._hidden.items()
                if time.monotonic() - at <= HIDE_TTL_SECONDS
            }
        found = [row for row in found if row["id"] not in hidden_ids]
        self._store.replace_flip_pairs(
            slug, found, datetime.now(timezone.utc).isoformat()
        )
        alive = {"buy": False, "sell": False}
        buy_id = pair_id.rsplit("|", 1)[-1]
        sell_id = known_sell_id or (
            str(pair["fills"][0].get("id") or "") if pair["fills"] else ""
        )
        for order in orders:
            order_id = str(order.get("id") or "")
            if order_id not in (buy_id, sell_id):
                continue
            user = order.get("user") or {}
            if order.get("visible") is False or user.get("status") not in ONLINE:
                continue
            if order_id == buy_id and order.get("type") == "buy":
                alive["buy"] = True
            if order_id == sell_id and order.get("type") == "sell":
                alive["sell"] = True
        new_pair = found[0] if found else None
        changed = (
            new_pair is None
            or new_pair["id"] != pair_id
            or new_pair["profit"] != old_profit
        )
        return {
            "ok": True,
            "pair": new_pair,
            "alive": alive,
            "changed": changed,
            "oldProfit": old_profit,
        }

    def _prime_recheck(self) -> None:
        # Свежий запуск: в первую очередь пересматриваем предметы,
        # по которым уже что-то находили (пары хранятся в базе).
        seen: set[str] = set()
        slugs: list[str] = []
        for pair in self._store.flip_pairs():
            slug = pair.get("slug") or ""
            if slug and slug not in seen:
                seen.add(slug)
                slugs.append(slug)
            if len(slugs) >= PRIME_LIMIT:
                break
        with self._lock:
            for slug in slugs:
                if slug not in self._recheck_set:
                    self._recheck.append(slug)
                    self._recheck_set.add(slug)
        if slugs:
            print(f"Перекуп: в приоритете {len(slugs)} предметов с находками", flush=True)

    def _loop(self) -> None:
        set_lane("flip")
        self._recheck_rules()
        while True:
            self._wake.wait(timeout=1.5)
            self._wake.clear()
            if self._orders.manual_pending():
                time.sleep(0.3)
                continue
            with self._lock:
                held = time.monotonic() < self._held_until
            if held:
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
        for raw in catalog.items(self._client):
            tags = set(raw.get("tags") or [])
            slug = raw.get("slug") or ""
            if not slug or tags & SKIP_TAGS or "riven" in slug:
                continue
            i18n = raw.get("i18n") or {}
            russian = (i18n.get("ru") or {}).get("name")
            english = (i18n.get("en") or {}).get("name")
            rows.append((slug, russian or english or slug, english or russian or slug))
        self._store.save_flip_items(rows)
        with self._lock:
            self._cursor = 0
            self._recheck.clear()
            self._recheck_set.clear()
        self._store.meta_set("flip_cursor", "0")
        print(f"Перекуп: каталог {len(rows)}, без мистиков и модов разлома", flush=True)

    def _scan_slug(self, slug: str, notify: bool = True) -> None:
        checked_at = datetime.now(timezone.utc).isoformat()
        pairs = find_pairs(
            self._client.orders(slug), slug,
            self._store.flip_name(slug), self._store.flip_name_en(slug),
        )
        with self._lock:
            hidden_ids = {
                pair_id: at for pair_id, at in self._hidden.items()
                if time.monotonic() - at <= HIDE_TTL_SECONDS
            }
        pairs = [pair for pair in pairs if pair["id"] not in hidden_ids]
        created = self._store.replace_flip_pairs(slug, pairs, checked_at)
        if not notify:
            return
        with self._lock:
            if not self._notify:
                return
            minimum = self._notify_min
        for pair in created:
            if pair["profit"] < minimum:
                continue
            self._inbox.push(
                "Перекуп",
                f"{pair['name']}: +{pair['profit']} п.",
                "/flip",
            )
