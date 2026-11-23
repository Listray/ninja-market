"""Цены своих ордеров продажи: молниеносная, быстрая и сбалансированная."""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone

from inbox import Inbox
from market import MarketClient, MarketError
from orders import OrderScanner
from session import Sessions
from store import Store

ONLINE = {"online", "ingame"}
STRATEGIES = {"manual", "lightning", "fast", "balanced"}
PASS_SECONDS = 60
STATS_SECONDS = 600


def advise(
    price: int,
    competitor_prices: list[int],
    daily_wa: float | None,
    long_wa: float | None,
    day_volume: int,
    floor: int,
    strategy: str,
    stable: float | None = None,
) -> dict:
    prices = sorted(item for item in competitor_prices if item > 0)
    result = {
        "volume": _volume_note(day_volume),
        "frozen": False,
        "hold": False,
        "target": None,
        "status": "вручную",
    }
    if strategy == "manual":
        return result
    cheapest = prices[0] if prices else None
    if strategy == "balanced" and stable is not None:
        target = max(floor, int(stable + 0.5))
        result["target"] = target
        result["status"] = "цена уже такая" if target == price else f"до обвала {target}"
        return result
    if long_wa and cheapest is not None and cheapest * 2 < long_wa:
        result["frozen"] = True
        result["status"] = "замер: онлайн-цена ниже половины 90 дней"
        return result
    if strategy == "lightning":
        if cheapest is None:
            result["status"] = "нет конкурентов"
            return result
        target = max(floor, cheapest - 1)
    elif strategy == "fast":
        if sum(1 for item in prices if item < price) < 3:
            result["hold"] = True
            result["status"] = "в топ-3"
            return result
        if len(prices) < 3:
            result["status"] = "меньше трёх продавцов"
            return result
        target = max(floor, prices[2])
    elif strategy == "balanced":
        if daily_wa is None:
            result["status"] = "нет суточной цены"
            return result
        usable = list(prices)
        if (
            len(usable) >= 2
            and usable.count(usable[0]) == 1
            and usable[0] < daily_wa <= usable[1]
        ):
            usable = usable[1:]
        target = int(daily_wa + 0.5)
        if usable and target > usable[0]:
            target = usable[0]
        target = max(floor, target)
    else:
        return result
    result["target"] = target
    result["status"] = "цена уже такая" if target == price else f"цель {target}"
    return result


def statistics_of(
    payload: dict,
    subtype: str | None,
    rank: int | None = None,
) -> tuple[float | None, float | None, int, float | None]:
    closed = payload.get("statistics_closed") or {}
    rows = closed.get("90days") or []
    daily_wa, day_volume = _weighted(closed.get("48hours") or [], subtype, rank, hours=24)
    long_wa, _ = _weighted(rows, subtype, rank, hours=None)
    return daily_wa, long_wa, day_volume, stable_before_crash(rows, subtype, rank)


def competitor_prices(orders: list[dict], mine: dict, user_id: str) -> list[int]:
    rank = mine.get("rank") if isinstance(mine.get("rank"), int) else None
    subtype = mine.get("subtype") or ""
    sockets = _sockets(mine)
    prices = []
    for order in orders:
        if order.get("id") == mine.get("id") or order.get("type") != "sell":
            continue
        if order.get("visible") is False:
            continue
        user = order.get("user") or {}
        if user.get("id") == user_id or user.get("status") not in ONLINE:
            continue
        other_rank = order.get("rank") if isinstance(order.get("rank"), int) else None
        if (other_rank, order.get("subtype") or "", _sockets(order)) != (rank, subtype, sockets):
            continue
        price = _whole(order.get("platinum"))
        if price:
            prices.append(price)
    return prices


def _volume_note(day_volume: int) -> str:
    if day_volume <= 0:
        return "за сутки сделок нет"
    minutes = 5 * 60 / day_volume
    if minutes >= 60:
        return f"{day_volume} шт/сут · топ-3 ≈ {max(1, round(minutes / 60))} ч"
    return f"{day_volume} шт/сут · топ-3 ≈ {max(1, round(minutes))} мин"


def _weighted(
    rows: list[dict],
    subtype: str | None,
    rank: int | None,
    hours: int | None,
) -> tuple[float | None, int]:
    cutoff = None if hours is None else datetime.now(timezone.utc) - timedelta(hours=hours)
    numerator = 0.0
    volume = 0
    for row in rows:
        if (row.get("subtype") or None) != subtype or not _same_rank(row.get("mod_rank"), rank):
            continue
        if cutoff is not None:
            stamp = _stamp(row.get("datetime"))
            if stamp is None or stamp < cutoff:
                continue
        part = _whole(row.get("volume")) or 0
        wa = row.get("wa_price")
        if part <= 0 or not isinstance(wa, (int, float)):
            continue
        numerator += float(wa) * part
        volume += part
    if volume <= 0:
        return None, 0
    return numerator / volume, volume


def _sockets(order: dict) -> tuple[int, int] | None:
    if "amberStars" not in order and "cyanStars" not in order:
        return None
    amber = order.get("amberStars")
    cyan = order.get("cyanStars")
    return (
        amber if isinstance(amber, int) else 0,
        cyan if isinstance(cyan, int) else 0,
    )


def stable_before_crash(rows: list[dict], subtype: str | None, rank: int | None) -> float | None:
    """Уровень до последнего обвала: падение от пятой части, которое держится следующую неделю."""
    points: list[tuple[int, float]] = []
    for row in rows:
        if (row.get("subtype") or None) != subtype or not _same_rank(row.get("mod_rank"), rank):
            continue
        volume = _whole(row.get("volume")) or 0
        price = row.get("median")
        if not isinstance(price, (int, float)):
            price = row.get("wa_price")
        if volume <= 0 or not isinstance(price, (int, float)):
            continue
        points.append((volume, float(price)))
    crashes: list[int] = []
    index = 0
    while index < len(points):
        prior = points[max(0, index - 7):index]
        if len(prior) < 4:
            index += 1
            continue
        base = _wavg(prior)
        if base is None or points[index][1] > base * 0.80:
            index += 1
            continue
        nxt = points[index + 1:index + 8]
        if len(nxt) < 2:
            index += 1
            continue
        after = _wavg(nxt)
        if after is not None and after <= base * 0.85:
            crashes.append(index)
            index += 1 + len(nxt)
            continue
        index += 1
    if not crashes:
        return None
    last = crashes[-1]
    start = 0 if len(crashes) == 1 else min(len(points) - 1, crashes[-2] + 7)
    window = points[start:last]
    if len(window) < 3:
        window = points[max(0, last - 7):last]
    return _wavg(window)


def _wavg(points: list[tuple[int, float]]) -> float | None:
    volume = sum(volume for volume, _ in points)
    if volume <= 0:
        return None
    return sum(volume * price for volume, price in points) / volume


def _same_rank(raw: object, rank: int | None) -> bool:
    if rank is None:
        return raw in (None, "")
    return raw == rank


def _stamp(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp


def _asset(path: str) -> str:
    if not path:
        return ""
    return "https://warframe.market/static/assets/" + path.lstrip("/")


def _whole(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


def _variant(order: dict) -> str:
    parts = []
    if isinstance(order.get("rank"), int):
        parts.append(f"ранг {order['rank']}")
    if order.get("subtype"):
        parts.append(str(order["subtype"]))
    sockets = _sockets(order)
    if sockets == (0, 0):
        parts.append("без звёзд")
    elif sockets is not None:
        parts.append(f"янтарь {sockets[0]}, циан {sockets[1]}")
    return ", ".join(parts)


class TradeBook:
    def __init__(
        self,
        client: MarketClient,
        store: Store,
        inbox: Inbox,
        orders: OrderScanner,
        sessions: Sessions,
    ) -> None:
        self._client = client
        self._store = store
        self._inbox = inbox
        self._orders = orders
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._token = sessions.any_token()
        self._user_id: str | None = None
        self._enabled = store.meta_get("trade_enabled") == "1"
        self._floor = max(1, int(store.meta_get("trade_floor") or "4"))
        self._mine: list[dict] = []
        self._names: dict[str, tuple[str, str]] = {}
        self._results: dict[str, dict] = {}
        self._stats: dict[str, tuple[float, tuple]] = {}
        self._queue: list[str] = []
        self._checking: str | None = None
        self._watch_until = 0.0
        self._pass_at = 0.0
        self._error: str | None = None
        self._frozen: set[str] = set()
        threading.Thread(target=self._loop, name="trade", daemon=True).start()

    def set_token(self, token: str | None) -> None:
        with self._lock:
            if token == self._token:
                return
            self._token = token
            self._user_id = None
            self._mine = []
            self._results = {}
            self._queue = []
            self._error = None
        self._wake.set()

    def update_settings(self, enabled: bool, floor: int) -> dict:
        floor = max(1, floor)
        with self._lock:
            self._enabled = enabled
            self._floor = floor
            self._error = None
            self._pass_at = 0.0
        self._store.meta_set("trade_enabled", "1" if enabled else "0")
        self._store.meta_set("trade_floor", str(floor))
        print("Портфель: ведение включено" if enabled else "Портфель: ведение выключено", flush=True)
        self._wake.set()
        return self.snapshot()

    def set_strategy(self, order_id: str, strategy: str) -> dict:
        if strategy not in STRATEGIES:
            strategy = "manual"
        self._store.save_trade_strategy(order_id, strategy)
        with self._lock:
            if order_id in self._queue:
                self._queue.remove(order_id)
            if strategy != "manual":
                self._queue.insert(0, order_id)
        self._wake.set()
        return self.snapshot()

    def create_group(self, name: str, parent_id: str) -> dict:
        created = self._store.create_trade_group(name, parent_id)
        snap = self.snapshot()
        snap["createdId"] = created
        return snap

    def rename_group(self, group_id: str, name: str) -> dict:
        self._store.rename_trade_group(group_id, name)
        return self.snapshot()

    def delete_group(self, group_id: str) -> dict:
        self._store.delete_trade_group(group_id)
        return self.snapshot()

    def move_order(self, order_id: str, group_id: str) -> dict:
        self._store.move_trade_order(order_id, group_id)
        return self.snapshot()

    def set_group_strategy(self, group_id: str, strategy: str) -> dict:
        if strategy not in STRATEGIES:
            return self.snapshot()
        if group_id:
            ids = self._store.order_ids_in_group(group_id)
        else:
            groups = {group["id"] for group in self._store.trade_groups()}
            placed = {
                order_id
                for order_id, group_id in self._store.trade_membership().items()
                if group_id in groups
            }
            with self._lock:
                ids = [
                    order["id"]
                    for order in self._mine
                    if order.get("type") == "sell" and order["id"] not in placed
                ]
        with self._lock:
            known = {order["id"] for order in self._mine if order.get("type") == "sell"}
        chosen = [order_id for order_id in ids if order_id in known]
        for order_id in chosen:
            self._store.save_trade_strategy(order_id, strategy)
        with self._lock:
            for order_id in chosen:
                if order_id in self._queue:
                    self._queue.remove(order_id)
                if strategy != "manual":
                    self._queue.insert(0, order_id)
        self._wake.set()
        return self.snapshot()

    def watch(self) -> None:
        with self._lock:
            self._watch_until = time.monotonic() + 5
        self._wake.set()

    def snapshot(self) -> dict:
        strategies = self._store.trade_strategies()
        groups = self._store.trade_groups()
        membership = self._store.trade_membership()
        valid = {group["id"] for group in groups}
        with self._lock:
            rows = []
            for order in self._mine:
                slug, name, thumb = self._names.get(order["itemId"], ("", "", ""))
                result = self._results.get(order["id"], {})
                group_id = membership.get(order["id"], "")
                rows.append(
                    {
                        "id": order["id"],
                        "slug": slug,
                        "name": name or "Загрузка",
                        "thumb": thumb,
                        "type": order.get("type") or "sell",
                        "visible": order.get("visible") is not False,
                        "price": order.get("platinum"),
                        "quantity": order.get("quantity"),
                        "variant": _variant(order),
                        "strategy": strategies.get(order["id"], "manual"),
                        "groupId": group_id if group_id in valid else "",
                        "target": result.get("target"),
                        "status": result.get("status") or "",
                        "volume": result.get("volume") or "",
                        "frozen": bool(result.get("frozen")),
                    }
                )
            return {
                "enabled": self._enabled,
                "floor": self._floor,
                "checking": self._checking,
                "queued": list(self._queue),
                "error": self._error,
                "groups": groups,
                "rows": rows,
            }

    def _loop(self) -> None:
        while True:
            self._wake.wait(timeout=1.5)
            self._wake.clear()
            if self._orders.manual_pending():
                time.sleep(0.3)
                continue
            with self._lock:
                token = self._token
                active = self._enabled or time.monotonic() < self._watch_until
                ready = bool(self._queue) or self._pass_at <= time.monotonic()
            if not token or not active or not ready:
                continue
            try:
                self._step(token)
            except MarketError as exc:
                with self._lock:
                    self._error = str(exc)
                    self._checking = None
            except Exception as exc:
                with self._lock:
                    self._error = str(exc)
                    self._checking = None

    def _step(self, token: str) -> None:
        with self._lock:
            need_list = not self._mine or not self._queue and self._pass_at <= time.monotonic()
        if need_list:
            self._load(token)
            return
        with self._lock:
            order_id = self._queue.pop(0) if self._queue else None
            order = next((item for item in self._mine if item["id"] == order_id), None)
            enabled = self._enabled
            floor = self._floor
            self._checking = order_id
        if order is None:
            with self._lock:
                self._checking = None
            return
        try:
            if order.get("type") == "sell":
                self._price(token, order, enabled, floor)
        finally:
            with self._lock:
                self._checking = None

    def _load(self, token: str) -> None:
        if self._user_id is None:
            self._user_id = str(self._client.me(token)["id"])
        mine = self._client.my_orders(token)
        strategies = self._store.trade_strategies()
        with self._lock:
            self._mine = mine
            self._error = None
            known = {order["id"] for order in mine}
            self._queue = [
                order["id"]
                for order in mine
                if order.get("type") == "sell"
                and strategies.get(order["id"], "manual") != "manual"
                and order["id"] not in self._queue
            ]
            self._results = {key: value for key, value in self._results.items() if key in known}
            self._pass_at = time.monotonic() + PASS_SECONDS
        print(f"Портфель: своих ордеров {len(mine)}", flush=True)
        for item_id in {order.get("itemId") for order in mine if order.get("itemId")}:
            self._describe(str(item_id))

    def _price(self, token: str, order: dict, enabled: bool, floor: int) -> None:
        slug, name, _thumb = self._describe(order["itemId"])
        book = self._client.orders(slug)
        user_id = self._user_id or ""
        prices = competitor_prices(book, order, user_id)
        subtype = order.get("subtype") or None
        rank = order.get("rank") if isinstance(order.get("rank"), int) else None
        daily_wa, long_wa, day_volume, stable = self._cached_stats(slug, subtype, rank)
        strategy = self._store.trade_strategies().get(order["id"], "manual")
        current = _whole(order.get("platinum")) or 0
        result = advise(current, prices, daily_wa, long_wa, day_volume, floor, strategy, stable)
        target = result["target"]
        if (
            enabled
            and strategy != "manual"
            and not result["frozen"]
            and not result["hold"]
            and isinstance(target, int)
            and target != current
            and order.get("visible") is not False
        ):
            self._client.update_price(token, order["id"], target)
            order["platinum"] = target
            result = advise(target, prices, daily_wa, long_wa, day_volume, floor, strategy, stable)
            result["status"] = f"обновили до {target}"
            self._inbox.push("Портфель", f"{name}: {current} → {target} п.", "/trade")
            print(f"Портфель: {name} {current} → {target}", flush=True)
        if result["frozen"] and order["id"] not in self._frozen:
            self._frozen.add(order["id"])
            self._inbox.push("Портфель", f"{name}: цена замерла", "/trade")
        elif not result["frozen"]:
            self._frozen.discard(order["id"])
        with self._lock:
            self._results[order["id"]] = result

    def _describe(self, item_id: str) -> tuple[str, str, str]:
        with self._lock:
            cached = self._names.get(item_id)
        if cached:
            return cached
        raw = self._client.item(item_id)
        i18n = raw.get("i18n") or {}
        russian = i18n.get("ru") or {}
        english = i18n.get("en") or {}
        name = russian.get("name") or english.get("name") or raw["slug"]
        thumb = _asset(russian.get("thumb") or english.get("thumb") or "")
        described = (raw["slug"], name, thumb)
        with self._lock:
            self._names[item_id] = described
        return described

    def _cached_stats(
        self,
        slug: str,
        subtype: str | None,
        rank: int | None,
    ) -> tuple[float | None, float | None, int, float | None]:
        key = f"{slug}|{subtype or ''}|{'' if rank is None else rank}"
        now = time.monotonic()
        with self._lock:
            cached = self._stats.get(key)
        if cached and now - cached[0] < STATS_SECONDS:
            return cached[1]
        summary = statistics_of(self._client.statistics(slug), subtype, rank)
        with self._lock:
            self._stats[key] = (now, summary)
        return summary
