"""Цены своих ордеров продажи: молниеносная, быстрая и сбалансированная."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from statistics import median

import catalog
from inbox import Inbox
from market import MarketClient, MarketError, SCHEDULER, set_lane
from orders import OrderScanner
from session import Sessions
from store import Store

ONLINE = {"online", "ingame"}
STRATEGIES = {"manual", "lightning", "fast", "balanced"}
MAX_ORDER_PRICE = 9999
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
    recent_wa: float | None = None,
    price_pending: bool = False,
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
    # Замер при аномально низкой онлайн-цене — только для скоростных стратегий.
    # Сбалансированная обвалы разбирает сама: ставит уровень до обвала.
    if strategy in ("fast", "lightning") and long_wa and cheapest is not None and cheapest * 2 < long_wa:
        result["frozen"] = True
        result["status"] = "замер: онлайн-цена ниже половины 90 дней"
        return result
    if strategy == "lightning":
        if cheapest is None:
            result["status"] = "нет конкурентов"
            return result
        target = max(floor, cheapest - 1)
    elif strategy == "fast":
        if not price_pending and sum(1 for item in prices if item < price) < 3:
            result["hold"] = True
            result["status"] = "в топ-3"
            return result
        if len(prices) < 3:
            result["status"] = "меньше трёх продавцов"
            return result
        target = max(floor, prices[2])
    elif strategy == "balanced":
        base = recent_wa if recent_wa is not None else long_wa
        if daily_wa is None:
            # Сделок за сутки нет: открываем по статистике, а не ждём вечно.
            if base is None:
                result["status"] = "нет суточной цены"
                return result
            target = max(floor, int(base + 0.5))
            result["target"] = target
            result["status"] = "цена уже такая" if target == price else f"по статистике {target}"
            return result
        # Свежий обвал, которого ещё нет в закрытых дневных свечах: суточная
        # цена упала на пятую часть ниже недельной (или 90-дневной) базы.
        # Ставим уровень до обвала — как сделал бы детектор по свечам,
        # дождавшись закрытия дня.
        if base is not None and daily_wa < base * 0.80:
            target = max(floor, int(base + 0.5))
            result["target"] = target
            result["status"] = "цена уже такая" if target == price else f"до обвала {target} (по статистике)"
            return result
        target = max(floor, int(daily_wa + 0.5))
    else:
        return result
    result["target"] = target
    result["status"] = "цена уже такая" if target == price else f"цель {target}"
    return result


def release_action(result: dict) -> str:
    """show — открыть как есть, set — открыть по целевой цене, wait — оставить скрытым."""
    if result.get("frozen"):
        return "wait"
    if isinstance(result.get("target"), int):
        return "set"
    if result.get("hold"):
        return "show"
    return "wait"


def _points(rows: list[dict], subtype: str | None, rank: int | None) -> list[tuple[int, float]]:
    """Дневные точки (объём, цена) по нужному подтипу и рангу."""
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
    return points


def statistics_of(
    payload: dict,
    subtype: str | None,
    rank: int | None = None,
) -> tuple[float | None, float | None, int, float | None, float | None]:
    closed = payload.get("statistics_closed") or {}
    rows = closed.get("90days") or []
    daily_wa, day_volume = _weighted(closed.get("48hours") or [], subtype, rank, hours=24)
    long_wa, _ = _weighted(rows, subtype, rank, hours=None)
    points = _points(rows, subtype, rank)
    recent_wa = _wavg(points[-7:]) if points else None
    return daily_wa, long_wa, day_volume, stable_before_crash(rows, subtype, rank), recent_wa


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


def weekly_median(
    payload: dict,
    subtype: str | None = None,
    rank: int | None = None,
) -> float | None:
    closed = payload.get("statistics_closed") or {}
    points = _points(closed.get("90days") or [], subtype, rank)
    prices = [price for _, price in points[-7:]]
    return float(median(prices)) if prices else None


def cheapest_offer(
    orders: list[dict],
    user_id: str = "",
    own_ids: set[str] | None = None,
    excluded_ids: set[str] | None = None,
) -> dict | None:
    ignored = (own_ids or set()) | (excluded_ids or set())
    offers = []
    for order in orders:
        if order.get("type") != "sell" or order.get("visible") is False:
            continue
        if str(order.get("id") or "") in ignored:
            continue
        user = order.get("user") or {}
        if str(user.get("id") or "") == user_id and user_id:
            continue
        if user.get("status") not in ONLINE:
            continue
        price = _whole(order.get("platinum"))
        seller = user.get("ingameName") or user.get("ingame_name")
        if price is not None and price > 0 and isinstance(seller, str) and seller.strip():
            offers.append(order)
    return min(offers, key=lambda order: _whole(order.get("platinum")) or 0) if offers else None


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
    points = _points(rows, subtype, rank)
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


def _fmt(value: float | None) -> str:
    """Число для логов: без дробной части, прочерк вместо None."""
    return "—" if value is None else f"{value:.0f}"


def _count(value: object, minimum: int) -> int | None:
    if isinstance(value, str):
        text = value.strip()
        if not text.isdigit():
            return None
        number = int(text)
    elif isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    elif isinstance(value, float) and not value.is_integer():
        return None
    else:
        number = int(value)
    if number < minimum:
        return None
    return number


def link_candidates(
    orders: list[dict],
    cards: dict[str, dict],
    membership: dict[str, str],
    links: list[tuple[str, str]],
    rejected: set[tuple[str, str]],
) -> list[dict]:
    linked = {order_id for pair in links for order_id in pair}
    grouped: dict[tuple[str, int, str], dict[str, list[dict]]] = {}
    for order in orders:
        order_id = str(order.get("id") or "")
        item_id = str(order.get("itemId") or "")
        rank = order.get("rank")
        quantity = _whole(order.get("quantity"))
        card = cards.get(item_id) or {}
        max_rank = card.get("maxRank")
        if (
            not order_id
            or order_id in linked
            or order.get("type") != "sell"
            or not card.get("mod")
            or not isinstance(max_rank, int)
            or max_rank <= 0
            or quantity is None
            or quantity < 1
            or rank not in (0, max_rank)
        ):
            continue
        group_id = membership.get(order_id, "")
        key = (item_id, quantity, group_id)
        sides = grouped.setdefault(key, {"low": [], "high": []})
        sides["low" if rank == 0 else "high"].append(order)

    candidates = []
    for (item_id, quantity, _group_id), sides in grouped.items():
        if len(sides["low"]) != 1 or len(sides["high"]) != 1:
            continue
        low = sides["low"][0]
        high = sides["high"][0]
        low_id = str(low["id"])
        high_id = str(high["id"])
        if (low_id, high_id) in rejected:
            continue
        candidates.append(
            {
                "lowId": low_id,
                "highId": high_id,
                "name": cards[item_id].get("name") or cards[item_id].get("slug") or item_id,
                "maxRank": cards[item_id]["maxRank"],
                "quantity": quantity,
            }
        )
    return candidates


def _priced(order: dict, strategies: dict[str, str]) -> bool:
    return order.get("type") == "sell" and strategies.get(str(order.get("id") or ""), "manual") != "manual"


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
        # Уведомления портфеля по умолчанию включены: так было до появления тумблера.
        self._notify = store.meta_get("trade_notify") != "0"
        self._floor = max(1, int(store.meta_get("trade_floor") or "4"))
        self._mine: list[dict] = []
        self._names: dict[str, dict] = {}
        self._link_suggestions: set[str] = set()
        self._catalog_by_id: dict[str, dict] | None = None
        self._results: dict[str, dict] = {}
        self._stats: dict[str, tuple[float, tuple]] = {}
        self._queue: list[str] = []
        self._checking: str | None = None
        self._watch_until = 0.0
        self._pass_at = 0.0
        self._error: str | None = None
        self._frozen: set[str] = set()
        self._status = ""
        self._status_at = 0.0
        self._held_next: dict[str, float] = {}
        self._warm_done = 0
        self._warm_total = 0
        self._warm_base = 1
        # Сколько ордеров ждали переоценки при последнем выходе в сеть.
        self._reprice_total = 0
        self._reprice_done = 0
        self._reprice_started = 0.0
        self._reprice_finished = False
        # Фоновый выход в сеть: сначала скрываем ордера, потом ставим статус.
        self._intent = ""
        self._status_pending = 0
        self._online_busy = False
        self._online_job: tuple[str, str] | None = None
        self._online_wake = threading.Event()
        threading.Thread(target=self._loop, name="trade", daemon=True).start()
        threading.Thread(target=self._online_loop, name="trade-online", daemon=True).start()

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
            suggestions = list(self._link_suggestions)
            self._link_suggestions = set()
        for key in suggestions:
            self._inbox.discard(key)
        self._wake.set()

    def cancel_reprice(self) -> None:
        """Уход в невидимость/офлайн: отменяем только процессные удержания."""
        held = {
            order_id: reason
            for order_id, reason in self._store.held_orders().items()
            if reason in ("price", "presence")
        }
        if not held:
            with self._lock:
                self._reprice_total = 0
                self._reprice_done = 0
            return
        for order_id in list(held):
            self._store.release_order(order_id)
        with self._lock:
            self._queue = []
            self._checking = None
            self._reprice_total = 0
            self._reprice_done = 0
            for order_id in held:
                self._results.pop(order_id, None)
        print(f"Портфель: переоценка отменена, снято с удержания {len(held)}", flush=True)
        self._wake.set()

    def known_status(self) -> str:
        with self._lock:
            return self._status

    def note_status(self, status: str) -> None:
        with self._lock:
            changed = status != self._status
            self._status = status
            self._status_at = time.monotonic()
        if changed:
            self._wake.set()

    def set_intent(self, status: str) -> None:
        """Намерение пользователя: к какому статусу идём (в т.ч. в фоне)."""
        with self._lock:
            self._intent = status

    def begin_status(self, status: str) -> None:
        with self._lock:
            self._status_pending += 1
            self._intent = status

    def end_status(self) -> None:
        with self._lock:
            if self._status_pending:
                self._status_pending -= 1

    def autofollow(self) -> bool:
        with self._lock:
            return self._enabled

    def notify_enabled(self) -> bool:
        with self._lock:
            return self._notify

    def price_floor(self) -> int:
        with self._lock:
            return self._floor

    def online_pending(self) -> bool:
        with self._lock:
            return self._online_busy

    def start_online(self, token: str, status: str) -> bool:
        """Поставить фоновый выход в сеть. Повторный вызов меняет цель."""
        with self._lock:
            self._intent = status
            self._online_busy = True
            self._online_job = (token, status)
        self._online_wake.set()
        return True

    def pending_status(self) -> str:
        """Цель любого незавершённого изменения статуса на маркете."""
        with self._lock:
            if self._online_busy or self._status_pending:
                return self._intent
            return ""

    def _online_loop(self) -> None:
        while True:
            self._online_wake.wait()
            self._online_wake.clear()
            while True:
                with self._lock:
                    job = self._online_job
                    self._online_job = None
                    if not job:
                        self._online_busy = False
                        break
                token, status = job
                error = ""
                try:
                    self.hold_for_online(token)
                    with self._lock:
                        still_wanted = self._intent == status
                    if still_wanted:
                        # Полоса interactive: поток без set_lane, запрос уходит вне очереди.
                        self._client.set_status(token, status)
                        self.note_status(status)
                        print("Портфель: в сети", flush=True)
                except MarketError as exc:
                    error = str(exc)
                if error:
                    print(f"Портфель: выход в сеть не удался: {error}", flush=True)

    def hold_for_online(self, token: str) -> int:
        """Перед выходом из офлайна откладываем видимые ордера продажи.

        Пакетный запрос безопасен только для профиля без покупок: иначе
        скрываем продажи по одному. Уже скрытые без нашей пометки не трогаем.
        """
        mine = self._client.my_orders(token)
        strategies = self._store.trade_strategies()
        with self._lock:
            self._mine = mine
        visible = [
            order
            for order in mine
            if order.get("type") == "sell" and order.get("visible") is not False
        ]
        with self._lock:
            held_before = sum(
                1
                for order in mine
                if order.get("type") == "sell"
                and self._store.hold_reason(order["id"]) in ("price", "presence")
            )
            if self._reprice_done > 0:
                # Переоценка уже идёт (повторный выход в сеть посреди неё):
                # прогресс не сбрасываем, только расширяем план.
                self._reprice_total = max(self._reprice_total, self._reprice_done + held_before + len(visible))
            else:
                self._reprice_total = len(visible) + held_before
                self._reprice_done = 0
                self._reprice_started = time.monotonic()
            self._reprice_finished = False
        started = time.monotonic()
        bulk = False
        has_buys = any(order.get("type") == "buy" for order in mine)
        if visible and not has_buys:
            try:
                self._client.set_orders_visible(token, False)
                bulk = True
            except MarketError:
                bulk = False
        if bulk:
            for order in visible:
                order["visible"] = False
                reason = "price" if _priced(order, strategies) else "presence"
                self._note_concealed(order, reason)
            print(f"Портфель: перед сетью отложено {len(visible)} (пакетно)", flush=True)
        else:
            def hide(order: dict) -> None:
                reason = "price" if _priced(order, strategies) else "presence"
                self._conceal(token, order, reason)

            with ThreadPoolExecutor(max_workers=4, thread_name_prefix="hide") as pool:
                list(pool.map(hide, visible))
            if visible:
                print(f"Портфель: перед сетью отложено {len(visible)} (по одному)", flush=True)
        print(f"Портфель: скрытие перед сетью заняло {time.monotonic() - started:.1f} с", flush=True)
        self._wake.set()
        return len(visible)

    def set_enabled(self, enabled: bool) -> None:
        """Тумблер из мастер-панели: только вкл/выкл, мин. цену не трогаем."""
        with self._lock:
            self._enabled = enabled
            self._error = None
            if not enabled:
                self._queue = []
                self._checking = None
        self._store.meta_set("trade_enabled", "1" if enabled else "0")
        print("Портфель: ведение включено" if enabled else "Портфель: ведение выключено", flush=True)
        self._wake.set()

    def set_notify(self, notify: bool) -> None:
        with self._lock:
            self._notify = notify
        self._store.meta_set("trade_notify", "1" if notify else "0")

    def _notify_push(self, module: str, text: str, href: str) -> None:
        with self._lock:
            if not self._notify:
                return
        self._inbox.push(module, text, href)

    def update_settings(self, enabled: bool, floor: int) -> dict:
        floor = max(1, floor)
        with self._lock:
            self._enabled = enabled
            self._floor = floor
            self._error = None
            self._pass_at = 0.0
            if not enabled:
                self._queue = []
                self._checking = None
        self._store.meta_set("trade_enabled", "1" if enabled else "0")
        self._store.meta_set("trade_floor", str(floor))
        print("Портфель: ведение включено" if enabled else "Портфель: ведение выключено", flush=True)
        self._wake.set()
        return self.snapshot()

    def set_strategy(self, order_id: str, strategy: str) -> dict:
        if strategy not in STRATEGIES:
            strategy = "manual"
        previous = self._store.trade_strategies().get(order_id, "manual")
        self._store.save_trade_strategy(order_id, strategy)
        with self._lock:
            token = self._token
            if order_id in self._queue:
                self._queue.remove(order_id)
            if strategy != "manual":
                self._queue.insert(0, order_id)
        if token:
            try:
                if strategy != "manual" and previous == "manual":
                    self._conceal_id(token, order_id, "price")
                elif strategy == "manual":
                    self._restore_id(token, order_id)
            except MarketError as exc:
                with self._lock:
                    self._error = str(exc)
        self._sync_pins()
        self._wake.set()
        return self.snapshot()

    def item_options(self) -> dict:
        try:
            items = catalog.items(self._client)
        except MarketError as exc:
            return {"error": str(exc)}
        options = []
        for item in items:
            tags = set(item.get("tags") or [])
            if "riven_mod" in tags or "riven" in tags:
                continue
            item_id = str(item.get("id") or "")
            slug = str(item.get("slug") or "")
            if not item_id or not slug:
                continue
            i18n = item.get("i18n") if isinstance(item.get("i18n"), dict) else {}
            russian = i18n.get("ru") if isinstance(i18n.get("ru"), dict) else {}
            english = i18n.get("en") if isinstance(i18n.get("en"), dict) else {}
            name_en = english.get("name") if isinstance(english.get("name"), str) else slug
            name = russian.get("name") if isinstance(russian.get("name"), str) else name_en
            max_rank = item.get("maxRank")
            subtypes = item.get("subtypes")
            options.append({
                "id": item_id,
                "slug": slug,
                "name": name,
                "nameEn": name_en,
                "maxRank": max_rank if isinstance(max_rank, int) else None,
                "mod": "mod" in tags,
                "subtypes": [value for value in subtypes if isinstance(value, str)] if isinstance(subtypes, list) else [],
                "sculpture": "ayatan_sculpture" in tags,
                "perTradeAllowed": item.get("bulkTradable") is True,
            })
        options.sort(key=lambda item: (item["nameEn"].casefold(), item["name"].casefold()))
        return {"items": options}

    def buy_quote(self, item_id: str, excluded_ids: set[str] | None = None) -> dict:
        options = self.item_options()
        if options.get("error"):
            return {"error": options["error"]}
        item = next((entry for entry in options["items"] if entry["id"] == item_id), None)
        if item is None:
            return {"error": "Предмет не найден"}
        with self._lock:
            user_id = self._user_id or ""
            own_ids = {str(order.get("id") or "") for order in self._mine}
        try:
            offer = cheapest_offer(self._client.orders(item["slug"]), user_id, own_ids, excluded_ids)
            subtype = (offer.get("subtype") or None) if offer else None
            rank = offer.get("rank") if offer and isinstance(offer.get("rank"), int) else None
            week_median = weekly_median(self._client.statistics(item["slug"]), subtype, rank)
        except MarketError as exc:
            return {"error": str(exc)}
        result = {
            "item": {key: item[key] for key in ("id", "slug", "name", "nameEn")},
            "offer": None,
            "weekMedian": week_median,
        }
        if offer:
            user = offer.get("user") or {}
            result["offer"] = {
                "id": str(offer.get("id") or ""),
                "seller": user.get("ingameName") or user.get("ingame_name"),
                "status": user.get("status") or "online",
                "price": _whole(offer.get("platinum")),
                "quantity": _whole(offer.get("quantity")) or 1,
                "rank": rank,
                "variant": _variant(offer),
            }
        return result

    @staticmethod
    def _order_body(
        item_id: str,
        platinum: int,
        quantity: int,
        strategy: str,
        raw: dict | None = None,
    ) -> dict:
        body = {
            "itemId": item_id,
            "type": "sell",
            "platinum": platinum,
            "quantity": quantity,
            "visible": strategy == "manual",
        }
        for key in ("rank", "subtype", "amberStars", "cyanStars"):
            if raw and raw.get(key) is not None:
                body[key] = raw[key]
        return body

    def _create_order_record(self, token: str, body: dict) -> str:
        created = self._client.create_order(token, body)
        data = created.get("data") if isinstance(created, dict) else None
        if not isinstance(data, dict):
            data = created if isinstance(created, dict) else {}
        return str(data.get("id") or "")

    def _register_order(
        self,
        order_id: str,
        body: dict,
        strategy: str,
        group_id: str,
        pinned: bool = False,
        price_pending: bool = False,
    ) -> None:
        self._store.save_trade_strategy(order_id, strategy)
        self._store.move_trade_order(order_id, group_id)
        if price_pending:
            self._store.mark_price_unknown(order_id)
        if pinned:
            self._store.save_trade_pin(order_id, self._pin_body({**body, "id": order_id}))
        with self._lock:
            if strategy != "manual":
                self._store.hold_order(order_id, "price")
                if order_id not in self._queue:
                    self._queue.insert(0, order_id)

    def create_order(self, payload: dict) -> dict:
        with self._lock:
            token = self._token
            previous = [dict(item) for item in self._mine]
        if not token:
            return self._fail("Нужен вход")
        try:
            items = catalog.items(self._client)
        except MarketError as exc:
            return self._fail(str(exc))
        item_id = payload.get("itemId")
        item = next((row for row in items if row.get("id") == item_id), None) if isinstance(item_id, str) else None
        if item is None or {"riven_mod", "riven"} & set(item.get("tags") or []):
            return self._fail("Выберите предмет из каталога")
        strategy = payload.get("strategy")
        if strategy not in STRATEGIES:
            return self._fail("Неизвестная стратегия")
        price = MAX_ORDER_PRICE if strategy != "manual" else _count(payload.get("price"), 1)
        quantity = _count(payload.get("quantity"), 1)
        per_trade_allowed = item.get("bulkTradable") is True
        per_trade = _count(payload.get("perTrade"), 1) if per_trade_allowed else None
        if price is None or quantity is None:
            return self._fail("Цена и количество — целые числа от 1")
        if per_trade_allowed and (per_trade is None or per_trade > 6 or quantity % per_trade):
            return self._fail("За одну сделку — целое число от 1 до 6, на которое делится общее количество")
        body = self._order_body(item_id, price, quantity, strategy)
        if per_trade_allowed:
            body["perTrade"] = per_trade
        max_rank = item.get("maxRank")
        if isinstance(max_rank, int):
            rank = _count(payload.get("rank"), 0)
            if rank is None or rank > max_rank:
                return self._fail(f"Ранг — целое число от 0 до {max_rank}")
            body["rank"] = rank
        subtypes = item.get("subtypes")
        if isinstance(subtypes, list) and subtypes:
            subtype = payload.get("subtype")
            if subtype not in subtypes:
                return self._fail("Выберите вариант предмета")
            body["subtype"] = subtype
        if "ayatan_sculpture" in set(item.get("tags") or []):
            cyan = _count(payload.get("cyanStars"), 0)
            amber = _count(payload.get("amberStars"), 0)
            if cyan is None or cyan > 3 or amber is None or amber > 2:
                return self._fail("У скульптуры: циановых звёзд 0–3, янтарных 0–2")
            body["cyanStars"] = cyan
            body["amberStars"] = amber
        new_id = ""
        group_id = payload.get("groupId") or ""
        groups = {group["id"] for group in self._store.trade_groups()}
        if not isinstance(group_id, str) or group_id not in groups | {""}:
            return self._fail("Выберите существующую группу")
        try:
            new_id = self._create_order_record(token, body)
            self._reload(token)
            if not new_id:
                known = {row["id"] for row in previous}
                with self._lock:
                    fresh = [row["id"] for row in self._mine if row["id"] not in known and row.get("itemId") == item_id]
                new_id = fresh[0] if fresh else ""
            if not new_id:
                return self._fail("Маркет создал ордер, но его номер не пришёл")
            self._register_order(new_id, body, strategy, group_id, price_pending=strategy != "manual")
            if payload.get("pinned"):
                self._apply_pinned(new_id, True)
            if payload.get("linked"):
                linked = self.link_max(new_id)
                if linked.get("error"):
                    with self._lock:
                        self._error = linked["error"]
            with self._lock:
                if not payload.get("linked") or not self._error:
                    self._error = None
        except MarketError as exc:
            self._reload_quiet(token)
            with self._lock:
                self._error = str(exc)
        snapshot = self.snapshot()
        if new_id:
            snapshot["createdId"] = new_id
        return snapshot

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
        peer = self._peer_of(order_id)
        if peer:
            self._store.move_trade_order(peer, group_id)
        self._sync_pins()
        return self.snapshot()

    def _pin_body(self, order: dict, completed: bool = False, link_id: str | None = None) -> dict:
        order_id = str(order["id"])
        return {
            "order": dict(order),
            "strategy": self._store.trade_strategies().get(order_id, "manual"),
            "groupId": self._store.trade_membership().get(order_id, ""),
            "linkId": self._peer_of(order_id) if link_id is None else link_id,
            "completed": completed,
        }

    def _apply_pinned(self, order_id: str, pinned: bool) -> None:
        pair = self._link_pair(order_id)
        order_ids = [order_id]
        if pair:
            order_ids.extend(item for item in pair if item != order_id)
        else:
            pin = self._store.trade_pins().get(order_id) or {}
            peer_id = str(pin.get("linkId") or "")
            if peer_id:
                order_ids.append(peer_id)
        for item_id in order_ids:
            if not pinned:
                self._store.delete_trade_pin(item_id)
                continue
            with self._lock:
                order = dict(self._find(item_id) or {})
            if order:
                self._store.save_trade_pin(item_id, self._pin_body(order))

    def set_pinned(self, order_id: str, pinned: bool) -> dict:
        self._apply_pinned(order_id, pinned)
        self._wake.set()
        return self.snapshot()

    def _sync_pins(self) -> None:
        with self._lock:
            mine = {order["id"]: dict(order) for order in self._mine}
        for order_id, body in self._store.trade_pins().items():
            if body.get("completed"):
                continue
            order = mine.get(order_id)
            if order:
                self._store.save_trade_pin(order_id, self._pin_body(order))
            else:
                body["completed"] = True
                self._store.save_trade_pin(order_id, body)

    def sell(self, order_id: str) -> dict:
        with self._lock:
            token = self._token
            order = dict(self._find(order_id) or {})
        if not token:
            return self._fail("Нужен вход")
        if not order or order.get("type") != "sell":
            return self._fail("Ордер не найден")
        quantity = _whole(order.get("quantity")) or 0
        if quantity < 1:
            return self._fail("В ордере нечего продавать")
        try:
            pins = self._store.trade_pins()
            peer_id = self._peer_of(order_id)
            with self._lock:
                peer = dict(self._find(peer_id) or {}) if peer_id else {}
            self._client.close_order(token, order_id, 1)
            peer_gone = self._reduce_stock(token, peer) if peer_id else False
            if quantity <= 1 and order_id in pins:
                self._store.save_trade_pin(order_id, self._pin_body(order, completed=True, link_id=peer_id))
            if peer_gone and peer_id in pins:
                self._store.save_trade_pin(peer_id, self._pin_body(peer, completed=True, link_id=order_id))
            if quantity <= 1 or peer_gone:
                self._store.delete_trade_link(order_id)
            self._reload(token)
            self._sync_pins()
            with self._lock:
                self._error = None
        except MarketError as exc:
            self._reload_quiet(token)
            with self._lock:
                self._error = str(exc)
        return self.snapshot()

    def resolve_link_suggestion(self, item_id: str, accept: bool) -> dict:
        item = self._inbox.get(item_id)
        action = (item or {}).get("action") or {}
        if not item or action.get("type") != "trade-link":
            return {"ok": False, "error": "Предложение уже не актуально", "items": self._inbox.list()}
        low_id = str(action.get("lowId") or "")
        high_id = str(action.get("highId") or "")
        key = str(item.get("key") or "")
        if not accept:
            self._store.reject_trade_link(low_id, high_id)
            self._inbox.discard(key)
            self._link_suggestions.discard(key)
            return {"ok": True, "items": self._inbox.list()}
        candidate = next(
            (
                row
                for row in self._current_link_candidates()
                if row["lowId"] == low_id and row["highId"] == high_id
            ),
            None,
        )
        if candidate is None:
            self._inbox.discard(key)
            self._link_suggestions.discard(key)
            return {"ok": False, "error": "Ордера изменились, связать их уже нельзя", "items": self._inbox.list()}
        self._store.save_trade_link(low_id, high_id)
        self._inbox.discard(key)
        self._link_suggestions.discard(key)
        return {"ok": True, "items": self._inbox.list()}

    def link_max(self, order_id: str) -> dict:
        with self._lock:
            token = self._token
            order = dict(self._find(order_id) or {})
            mine = [dict(item) for item in self._mine]
        if not token:
            return self._fail("Нужен вход")
        if not order or order.get("type") != "sell":
            return self._fail("Ордер не найден")
        if self._peer_of(order_id):
            return self._fail("Связь уже есть")
        try:
            card = self._card(str(order.get("itemId") or ""))
        except MarketError as exc:
            return self._fail(str(exc))
        rank = order.get("rank") if isinstance(order.get("rank"), int) else None
        max_rank = card.get("maxRank")
        if not card.get("mod") or rank != 0 or not isinstance(max_rank, int) or max_rank <= 0:
            return self._fail("Связать можно мод нулевого ранга")
        if any(
            item.get("itemId") == order.get("itemId")
            and item.get("type") == "sell"
            and item.get("rank") == max_rank
            for item in mine
        ):
            return self._fail("Ордер максимального ранга на этот мод уже стоит")
        price = _whole(order.get("platinum")) or 0
        quantity = _whole(order.get("quantity")) or 0
        if price < 1 or quantity < 1:
            return self._fail("У ордера нет цены или количества")
        strategy = self._store.trade_strategies().get(order_id, "manual")
        try:
            created = self._client.create_order(
                token,
                {
                    "itemId": order["itemId"],
                    "type": "sell",
                    "platinum": price,
                    "quantity": quantity,
                    "visible": strategy == "manual",
                    "rank": max_rank,
                },
            )
            data = created.get("data") if isinstance(created, dict) else None
            if not isinstance(data, dict):
                data = created if isinstance(created, dict) else {}
            new_id = str(data.get("id") or "")
            self._reload(token)
            if not new_id:
                with self._lock:
                    fresh = [
                        item["id"]
                        for item in self._mine
                        if item.get("itemId") == order.get("itemId")
                        and item.get("type") == "sell"
                        and item.get("rank") == max_rank
                        and item["id"] not in {row["id"] for row in mine}
                    ]
                new_id = fresh[0] if fresh else ""
            if not new_id:
                return self._fail("Маркет создал ордер, но его номер не пришёл")
            self._store.save_trade_link(order_id, new_id)
            self._store.move_trade_order(new_id, self._store.trade_membership().get(order_id, ""))
            self._sync_link_suggestions()
            if strategy != "manual":
                self._store.save_trade_strategy(new_id, strategy)
                self._store.hold_order(new_id, "price")
            if order_id in self._store.trade_pins():
                self._apply_pinned(order_id, True)
            if order_id in self._store.unknown_price_orders():
                self._store.mark_price_unknown(new_id)
            with self._lock:
                self._error = None
                if strategy != "manual" and new_id not in self._queue:
                    self._queue.insert(0, new_id)
        except MarketError as exc:
            self._reload_quiet(token)
            with self._lock:
                self._error = str(exc)
        return self.snapshot()

    def edit_order(
        self,
        order_id: str,
        price: object,
        quantity: object,
        rank: object,
        strategy: object = None,
        pinned: object = None,
    ) -> dict:
        with self._lock:
            token = self._token
            order = dict(self._find(order_id) or {})
        if not token:
            return self._fail("Нужен вход")
        if not order or order.get("type") != "sell":
            return self._fail("Ордер не найден")
        if strategy is None:
            chosen = self._store.trade_strategies().get(order_id, "manual")
        else:
            chosen = str(strategy)
            if chosen not in STRATEGIES:
                return self._fail("Неизвестная стратегия")
        previous = self._store.trade_strategies().get(order_id, "manual")
        conceal = chosen != "manual" and (previous == "manual" or self._store.hold_reason(order_id) == "price")
        if chosen == "manual":
            platinum = _count(price, 1)
            visible = True
        else:
            platinum = _whole(order.get("platinum")) or 1
            visible = False if conceal else order.get("visible") is not False
        amount = _count(quantity, 1)
        if platinum is None or amount is None:
            return self._fail("Цена и количество — целые числа от 1")
        current_rank = order.get("rank") if isinstance(order.get("rank"), int) else None
        next_rank = current_rank
        if current_rank is not None:
            if rank is None or rank == "":
                return self._fail("Нужен ранг")
            next_rank = _count(rank, 0)
            if next_rank is None:
                return self._fail("Ранг — целое число от нуля")
            try:
                card = self._card(str(order.get("itemId") or ""))
            except MarketError as exc:
                return self._fail(str(exc))
            max_rank = card.get("maxRank")
            if not isinstance(max_rank, int) or next_rank > max_rank:
                return self._fail("Ранг вне диапазона этого предмета")
            pair = self._link_pair(order_id)
            if pair is not None:
                expected = 0 if order_id == pair[0] else max_rank
                if next_rank != expected:
                    return self._fail("Ранг связанной пары не меняется. Сначала снимите связь.")
        body = {
            "platinum": platinum,
            "quantity": amount,
            "visible": visible,
        }
        if next_rank is not None:
            body["rank"] = next_rank
        if order.get("subtype"):
            body["subtype"] = order["subtype"]
        sockets = _sockets(order)
        if sockets is not None:
            body["amberStars"] = sockets[0]
            body["cyanStars"] = sockets[1]
        peer_id = self._peer_of(order_id)
        with self._lock:
            peer = dict(self._find(peer_id) or {}) if peer_id else {}
        peer_body = None
        if peer:
            peer_body = {
                "platinum": _whole(peer.get("platinum")) or 1,
                "quantity": amount,
                "visible": peer.get("visible") is not False,
            }
            if isinstance(peer.get("rank"), int):
                peer_body["rank"] = peer["rank"]
            if peer.get("subtype"):
                peer_body["subtype"] = peer["subtype"]
            peer_sockets = _sockets(peer)
            if peer_sockets is not None:
                peer_body["amberStars"] = peer_sockets[0]
                peer_body["cyanStars"] = peer_sockets[1]
        try:
            self._client.update_order(token, order_id, body)
            if peer_body is not None:
                self._client.update_order(token, peer_id, peer_body)
            self._store.save_trade_strategy(order_id, chosen)
            if chosen == "manual":
                self._store.resolve_price_unknown(order_id)
                self._store.release_order(order_id)
            elif conceal:
                self._store.hold_order(order_id, "price")
            self._reload(token)
            if pinned is not None:
                self._apply_pinned(order_id, bool(pinned))
            self._sync_pins()
            with self._lock:
                if order_id in self._queue:
                    self._queue.remove(order_id)
                if chosen != "manual":
                    self._queue.insert(0, order_id)
                self._error = None
            self._wake.set()
        except MarketError as exc:
            self._reload_quiet(token)
            with self._lock:
                self._error = str(exc)
        return self.snapshot()

    def set_visibility(self, order_id: str, visible: bool) -> dict:
        with self._lock:
            token = self._token
            order = dict(self._find(order_id) or {})
        if not token:
            return self._fail("Нужен вход")
        if not order or order.get("type") != "sell":
            return self._fail("Ордер не найден")
        try:
            if visible:
                self._show(token, order, None)
            else:
                self._conceal(token, order, "manual")
                with self._lock:
                    if order_id in self._queue:
                        self._queue.remove(order_id)
            self._sync_pins()
            with self._lock:
                self._error = None
                if visible:
                    self._results.pop(order_id, None)
            self._wake.set()
        except MarketError as exc:
            with self._lock:
                self._error = str(exc)
        return self.snapshot()

    def repeat_order(self, order_id: str, price: object, quantity: object, strategy: object) -> dict:
        with self._lock:
            token = self._token
        if not token:
            return self._fail("Нужен вход")
        pin = self._store.trade_pins().get(order_id)
        if not pin or not pin.get("completed"):
            return self._fail("Завершённый закреп не найден")
        chosen = str(strategy)
        if chosen not in STRATEGIES:
            return self._fail("Неизвестная стратегия")
        amount = _count(quantity, 1)
        platinum = _count(price, 1) if chosen == "manual" else None
        if amount is None or (chosen == "manual" and platinum is None):
            return self._fail("Цена и количество — целые числа от 1")

        entries = [(order_id, pin)]
        peer_id = str(pin.get("linkId") or "")
        peer = self._store.trade_pins().get(peer_id) if peer_id else None
        if peer and peer.get("completed"):
            entries.append((peer_id, peer))
        entries.sort(key=lambda item: (item[1].get("order") or {}).get("rank") or 0)
        with self._lock:
            active = [dict(order) for order in self._mine]
        for _pin_id, body in entries:
            raw = body.get("order") or {}
            for order in active:
                if (
                    order.get("itemId") == raw.get("itemId")
                    and order.get("type") == raw.get("type")
                    and order.get("rank") == raw.get("rank")
                    and order.get("subtype") == raw.get("subtype")
                    and _sockets(order) == _sockets(raw)
                ):
                    return self._fail("Такой ордер уже есть в активных. Сначала измените или удалите его")

        bodies = []
        for _pin_id, body in entries:
            raw = body.get("order") or {}
            saved_price = _whole(raw.get("platinum")) or MAX_ORDER_PRICE
            order_body = self._order_body(
                str(raw.get("itemId") or ""),
                platinum if chosen == "manual" else saved_price,
                amount,
                chosen,
                raw,
            )
            item = self._catalog_item(str(raw.get("itemId") or "")) or {}
            per_trade = raw.get("perTrade")
            if item.get("bulkTradable") is True:
                if not isinstance(per_trade, int) or per_trade < 1:
                    per_trade = 1
                order_body["perTrade"] = per_trade if amount % per_trade == 0 else 1
            bodies.append(order_body)

        created_ids = []
        try:
            for order_body in bodies:
                new_id = self._create_order_record(token, order_body)
                if not new_id:
                    raise MarketError("Маркет не вернул номер нового ордера")
                created_ids.append(new_id)
        except MarketError as exc:
            for new_id in created_ids:
                try:
                    self._client.delete_order(token, new_id)
                except MarketError:
                    pass
            return self._fail(f"Не удалось повторить ордер: {exc}")

        if len(entries) == 2:
            self._store.save_trade_link(created_ids[0], created_ids[1])
        for (old_id, body), new_id, order_body in reversed(list(zip(entries, created_ids, bodies))):
            self._register_order(
                new_id,
                order_body,
                chosen,
                str(body.get("groupId") or ""),
                pinned=True,
            )
            self._store.delete_trade_pin(old_id)
        self._reload_quiet(token)
        self._sync_pins()
        with self._lock:
            self._error = None
        self._wake.set()
        snap = self.snapshot()
        snap["createdIds"] = created_ids
        return snap

    def remove_order(self, order_id: str) -> dict:
        with self._lock:
            token = self._token
            order = dict(self._find(order_id) or {})
        if not token:
            return self._fail("Нужен вход")
        if not order:
            return self._fail("Ордер не найден")
        try:
            try:
                self._client.delete_order(token, order_id)
            except MarketError as exc:
                if "404" not in str(exc):
                    raise
            self._store.delete_trade_link(order_id)
            self._store.delete_trade_pin(order_id)
            self._store.resolve_price_unknown(order_id)
            self._store.release_order(order_id)
            self._reload(token)
            with self._lock:
                self._error = None
        except MarketError as exc:
            self._reload_quiet(token)
            with self._lock:
                self._error = str(exc)
        return self.snapshot()

    def unlink(self, order_id: str) -> dict:
        with self._lock:
            token = self._token
        pair = self._link_pair(order_id)
        if not token:
            return self._fail("Нужен вход")
        if pair is None:
            pin = self._store.trade_pins().get(order_id)
            peer_id = str(pin.get("linkId") or "") if pin else ""
            if not pin or not pin.get("completed") or not peer_id:
                return self._fail("Связи нет")
            pin["linkId"] = ""
            self._store.save_trade_pin(order_id, pin)
            peer = self._store.trade_pins().get(peer_id)
            if peer:
                peer["linkId"] = ""
                self._store.save_trade_pin(peer_id, peer)
            with self._lock:
                self._error = None
            return self.snapshot()
        _low, high = pair
        try:
            try:
                self._client.delete_order(token, high)
            except MarketError as exc:
                if "404" not in str(exc):
                    raise
            self._store.delete_trade_link(high)
            self._store.delete_trade_pin(high)
            pin = self._store.trade_pins().get(_low)
            if pin and pin.get("linkId") == high:
                pin["linkId"] = ""
                self._store.save_trade_pin(_low, pin)
            self._store.resolve_price_unknown(high)
            self._store.release_order(high)
            self._reload(token)
            with self._lock:
                self._error = None
        except MarketError as exc:
            self._reload_quiet(token)
            with self._lock:
                self._error = str(exc)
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
            token = self._token
        chosen = [order_id for order_id in ids if order_id in known]
        previous = self._store.trade_strategies()
        for order_id in chosen:
            self._store.save_trade_strategy(order_id, strategy)
        if token:
            try:
                for order_id in chosen:
                    was = previous.get(order_id, "manual")
                    if strategy != "manual" and was == "manual":
                        self._conceal_id(token, order_id, "price")
                    elif strategy == "manual":
                        self._restore_id(token, order_id)
            except MarketError as exc:
                with self._lock:
                    self._error = str(exc)
        with self._lock:
            for order_id in chosen:
                if order_id in self._queue:
                    self._queue.remove(order_id)
                if strategy != "manual":
                    self._queue.insert(0, order_id)
        self._sync_pins()
        self._wake.set()
        return self.snapshot()

    def warmup(self) -> None:
        """Поднять цикл после входа: загрузка пойдёт в фоне."""
        self._wake.set()

    def watch(self) -> None:
        with self._lock:
            self._watch_until = time.monotonic() + 5
        self._wake.set()

    def progress(self) -> dict:
        with self._lock:
            total = self._warm_total
            done_count = self._warm_done
            base = self._warm_base
            loaded = bool(self._mine)
            error = self._error or ""
        complete = total > 0 and done_count >= total
        if not loaded:
            stage = "orders"
        elif complete:
            stage = "done"
        else:
            stage = "items"
        return {
            "done": complete or bool(error),
            "loaded": loaded,
            "stage": stage,
            "total": total,
            "doneCount": min(done_count, total) if total else 0,
            "itemsTotal": max(0, total - base),
            "itemsDone": max(0, min(done_count, total) - base),
            "error": error,
        }

    def snapshot(self) -> dict:
        strategies = self._store.trade_strategies()
        groups = self._store.trade_groups()
        membership = self._store.trade_membership()
        pins = self._store.trade_pins()
        price_unknown = self._store.unknown_price_orders()
        peers: dict[str, str] = {}
        for low, high in self._store.trade_links():
            peers[low] = high
            peers[high] = low
        for order_id, body in pins.items():
            if body.get("completed") and body.get("linkId"):
                peers[order_id] = body["linkId"]
        valid = {group["id"] for group in groups}
        held = self._store.held_orders()
        with self._lock:
            rows = []
            for order in self._mine:
                card = self._names.get(order["itemId"], {})
                result = self._results.get(order["id"], {})
                group_id = membership.get(order["id"], "")
                reason = held.get(order["id"], "")
                status = result.get("status") or ""
                if reason == "manual":
                    status = "скрыт"
                elif not status and reason == "price":
                    status = "отложен, ждёт цену"
                elif not status and reason == "presence":
                    status = "отложен до выхода в сеть"
                elif not status and order.get("visible") is False:
                    status = "скрыт"
                rows.append(
                    {
                        "id": order["id"],
                        "slug": card.get("slug") or "",
                        "name": card.get("name") or "Загрузка",
                        "nameEn": card.get("nameEn") or "",
                        "thumb": card.get("thumb") or "",
                        "icon": card.get("icon") or "",
                        "mod": bool(card.get("mod")),
                        "maxRank": card.get("maxRank"),
                        "rank": order.get("rank") if isinstance(order.get("rank"), int) else None,
                        "linkId": peers.get(order["id"], ""),
                        "type": order.get("type") or "sell",
                        "visible": order.get("visible") is not False,
                        "price": None if order["id"] in price_unknown else order.get("platinum"),
                        "pricePending": order["id"] in price_unknown,
                        "quantity": order.get("quantity"),
                        "variant": _variant(order),
                        "strategy": strategies.get(order["id"], "manual"),
                        "groupId": group_id if group_id in valid else "",
                        "held": reason,
                        "target": result.get("target"),
                        "status": status,
                        "volume": result.get("volume") or "",
                        "frozen": bool(result.get("frozen")),
                        "pinned": order["id"] in pins and not pins[order["id"]].get("completed"),
                        "completed": False,
                    }
                )
            for order_id, body in pins.items():
                if not body.get("completed"):
                    continue
                order = body.get("order") or {}
                card = self._names.get(order.get("itemId"), {})
                group_id = body.get("groupId") or ""
                rows.append(
                    {
                        "id": order_id,
                        "slug": card.get("slug") or "",
                        "name": card.get("name") or "Загрузка",
                        "nameEn": card.get("nameEn") or "",
                        "thumb": card.get("thumb") or "",
                        "icon": card.get("icon") or "",
                        "mod": bool(card.get("mod")),
                        "maxRank": card.get("maxRank"),
                        "rank": order.get("rank") if isinstance(order.get("rank"), int) else None,
                        "linkId": body.get("linkId") or "",
                        "type": order.get("type") or "sell",
                        "visible": False,
                        "price": order.get("platinum"),
                        "pricePending": False,
                        "quantity": 0,
                        "variant": _variant(order),
                        "strategy": body.get("strategy") or "manual",
                        "groupId": group_id if group_id in valid else "",
                        "held": "",
                        "target": None,
                        "status": "закреплено",
                        "volume": "",
                        "frozen": False,
                        "pinned": True,
                        "completed": True,
                    }
                )
            # Бар переоценки показываем только для живой процедуры этого сеанса
            # (после выхода в сеть). Удержанные с прошлых запусков ордера видны
            # по статусам строк, висящий «0/N» без движения только путает.
            reprice_active = self._reprice_total > 0 or self._reprice_done > 0
            held_left = sum(1 for why in held.values() if why in ("price", "presence"))
            reprice_total = max(self._reprice_total, self._reprice_done) if reprice_active else 0
            return {
                "enabled": self._enabled,
                "notify": self._notify,
                "floor": self._floor,
                "checking": self._checking,
                "queued": list(self._queue),
                "reprice": {
                    "total": reprice_total,
                    "done": min(self._reprice_done, reprice_total),
                    "left": held_left if reprice_active else 0,
                },
                "error": self._error,
                "groups": groups,
                "rows": rows,
            }

    def _loop(self) -> None:
        set_lane("trade")
        while True:
            self._wake.wait(timeout=1.5)
            self._wake.clear()
            if self._orders.manual_pending():
                time.sleep(0.3)
                continue
            with self._lock:
                token = self._token
                enabled = self._enabled
                watching = time.monotonic() < self._watch_until
                have = bool(self._mine)
            if not token:
                continue
            if not have:
                # Портфель ещё не загружен (вход/перезапуск) — тянем в фоне,
                # не блокируя HTTP-запросы.
                try:
                    self._load(token, False)
                except MarketError as exc:
                    with self._lock:
                        self._error = str(exc)
                continue
            held = {
                order_id: reason
                for order_id, reason in self._store.held_orders().items()
                if reason in ("price", "presence")
            }
            if not enabled and not watching and not held:
                continue
            online = bool(self._ensure_status(token))
            try:
                self._step(token, enabled, watching, held, online)
            except MarketError as exc:
                with self._lock:
                    self._error = str(exc)
                    self._checking = None
            except Exception as exc:
                with self._lock:
                    self._error = str(exc)
                    self._checking = None

    def _ensure_status(self, token: str) -> str:
        """Пустая строка означает: цены не трогаем (офлайн или невидимость)."""
        status = self._client.current_status(token)
        if status:
            self.note_status(status)
            return "" if status in ("offline", "invisible") else status
        with self._lock:
            if self._status and time.monotonic() - self._status_at < 30:
                return "" if self._status in ("offline", "invisible") else self._status
        try:
            me = self._client.me(token)
        except MarketError:
            with self._lock:
                return "" if self._status in ("", "offline", "invisible") else self._status
        status = me.get("status") if isinstance(me.get("status"), str) else ""
        if not status:
            slug = me.get("slug")
            if isinstance(slug, str) and slug:
                try:
                    got = self._client.user(slug).get("status")
                    status = got if isinstance(got, str) else ""
                except MarketError:
                    status = ""
        if not status:
            with self._lock:
                return "" if self._status in ("", "offline", "invisible") else self._status
        self.note_status(status)
        return "" if status in ("offline", "invisible") else status

    def _step(self, token: str, enabled: bool, watching: bool, held: dict[str, str], online: bool) -> None:
        with self._lock:
            have = bool(self._mine)
            refresh = (enabled or watching) and not held and not self._queue and self._pass_at <= time.monotonic()
        if not have or refresh:
            self._load(token, enabled and online)
            return
        if not online:
            return
        presence = self._due(held, "presence")
        if presence:
            self._release_presence(token, presence)
            return
        priced = self._due(held, "price")
        if priced:
            self._release_priced(token, priced)
            return
        if not enabled:
            with self._lock:
                self._queue = []
                self._checking = None
            return
        with self._lock:
            order_id = self._queue.pop(0) if self._queue else None
            order = next((item for item in self._mine if item["id"] == order_id), None)
            floor = self._floor
            self._checking = order_id
        if order is None:
            with self._lock:
                self._checking = None
            return
        try:
            reason = self._store.hold_reason(order["id"])
            if order.get("type") == "sell" and reason not in ("price", "manual"):
                self._price(token, order, True, floor, reveal=False)
        finally:
            with self._lock:
                self._checking = None

    def _due(self, held: dict[str, str], reason: str) -> str:
        now = time.monotonic()
        for order_id, why in held.items():
            if why == reason and self._held_next.get(order_id, 0) <= now:
                return order_id
        return ""

    def _reprice_tick(self, label: str, started: float) -> None:
        """Учёт попытки переоценки + лог длительности + итог по завершении."""
        took = time.monotonic() - started
        left = sum(
            1
            for reason in self._store.held_orders().values()
            if reason in ("price", "presence")
        )
        with self._lock:
            self._reprice_done += 1
            done = self._reprice_done
            total = max(self._reprice_total, done)
            since = self._reprice_started
            finish = total > 0 and done >= total and not left and not self._reprice_finished
            if finish:
                self._reprice_finished = True
        print(f"Портфель: переоценка {min(done, total)}/{total}: {label} — {took:.1f} с", flush=True)
        if finish:
            print(f"Портфель: переоценка завершена за {time.monotonic() - since:.1f} с", flush=True)

    def _release_presence(self, token: str, order_id: str) -> None:
        started = time.monotonic()
        order = self._copy(token, order_id)
        if order is None:
            self._store.release_order(order_id)
            self._wake.set()
            return
        if order.get("type") != "sell":
            self._store.release_order(order_id)
            self._reprice_tick(self._label(order), started)
            self._wake.set()
            return
        self._show(token, order, None)
        self._reprice_tick(self._label(order), started)
        print(f"Портфель: открыли {self._label(order)}", flush=True)
        self._wake.set()

    def _release_priced(self, token: str, order_id: str) -> None:
        started = time.monotonic()
        with self._lock:
            order = dict(self._find(order_id) or {})
            floor = self._floor
            if order_id in self._queue:
                self._queue.remove(order_id)
            self._checking = order_id
        if not order or order.get("type") != "sell":
            self._store.release_order(order_id)
            self._reprice_tick(order_id, started)
            with self._lock:
                self._checking = None
            self._wake.set()
            return
        try:
            self._price(token, order, True, floor, reveal=True)
        finally:
            self._reprice_tick(self._label(order), started)
            with self._lock:
                self._checking = None

    def _load(self, token: str, price: bool) -> None:
        need_me = self._user_id is None
        with self._lock:
            # Ранний total: бар показывает движение с первых секунд, а не 0/0.
            base = 2 if need_me else 1
            self._warm_base = base
            self._warm_total = base
            self._warm_done = 0
        if need_me:
            self._user_id = str(self._client.me(token)["id"])
        mine = self._client.my_orders(token)
        strategies = self._store.trade_strategies()
        held = self._store.held_orders()
        for order in mine:
            order_id = str(order.get("id") or "")
            if order.get("visible") is not False and held.get(order_id) == "manual":
                self._store.release_order(order_id)
                held.pop(order_id, None)
        item_ids = {str(order["itemId"]) for order in mine if order.get("itemId")}
        for body in self._store.trade_pins().values():
            order = body.get("order") or {}
            if body.get("completed") and order.get("itemId"):
                item_ids.add(str(order["itemId"]))
        with self._lock:
            self._warm_total = len(item_ids) + base
            self._warm_done = base
            self._mine = mine
            self._error = None
            known = {order["id"] for order in mine}
            if price:
                self._queue = [
                    order["id"]
                    for order in mine
                    if order.get("type") == "sell"
                    and strategies.get(order["id"], "manual") != "manual"
                    and order["id"] not in held
                    and order["id"] not in self._queue
                ]
            else:
                self._queue = []
            self._results = {key: value for key, value in self._results.items() if key in known}
            self._pass_at = time.monotonic() + PASS_SECONDS
        self._store.release_unknown(known)
        self._prune_links(known, token, mine)
        print(f"Портфель: своих ордеров {len(mine)}", flush=True)
        first_error = ""
        for item_id in sorted(item_ids):
            try:
                self._card(item_id)
            except MarketError as exc:
                if not first_error:
                    first_error = str(exc)
            finally:
                with self._lock:
                    self._warm_done += 1
        self._sync_pins()
        self._sync_link_suggestions()
        if first_error:
            raise MarketError(first_error)

    def _price(self, token: str, order: dict, enabled: bool, floor: int, reveal: bool) -> None:
        slug, name, _thumb = self._describe(order["itemId"])
        book = self._client.orders(slug)
        user_id = self._user_id or ""
        prices = competitor_prices(book, order, user_id)
        subtype = order.get("subtype") or None
        rank = order.get("rank") if isinstance(order.get("rank"), int) else None
        daily_wa, long_wa, day_volume, stable, recent_wa = self._cached_stats(slug, subtype, rank)
        strategy = self._store.trade_strategies().get(order["id"], "manual")
        current = _whole(order.get("platinum")) or 0
        price_pending = order["id"] in self._store.unknown_price_orders()
        result = advise(current, prices, daily_wa, long_wa, day_volume, floor, strategy, stable, recent_wa, price_pending)
        target = result["target"]
        print(
            f"Портфель: {name}: {current} п., цель {target}, "
            f"сутки {_fmt(daily_wa)}, неделя {_fmt(recent_wa)}, 90д {_fmt(long_wa)}, до-обвал {_fmt(stable)}",
            flush=True,
        )
        if reveal or self._store.hold_reason(order["id"]) == "price":
            action = release_action(result)
            if action == "wait":
                with self._lock:
                    self._held_next[order["id"]] = time.monotonic() + 45
                if result["frozen"]:
                    result["status"] = "отложен: замер"
                elif "отложен" not in result["status"]:
                    result["status"] = f"{result['status']}, отложен"
            elif action == "set" and isinstance(target, int):
                changed = target != current
                self._show(token, order, target if changed else None)
                if changed:
                    result = advise(target, prices, daily_wa, long_wa, day_volume, floor, strategy, stable, recent_wa, price_pending)
                    result["status"] = f"открыли за {target}"
                    self._notify_push("Портфель", f"{name}: {current} → {target} п.", "/trade")
                    print(f"Портфель: {name} {current} → {target}", flush=True)
                else:
                    result["status"] = f"открыли за {target}"
                    print(f"Портфель: открыли {name} за {target}", flush=True)
                with self._lock:
                    self._held_next.pop(order["id"], None)
                self._wake.set()
            else:
                self._show(token, order, None)
                result["status"] = "открыли"
                print(f"Портфель: открыли {name}", flush=True)
                with self._lock:
                    self._held_next.pop(order["id"], None)
                self._wake.set()
        elif (
            enabled
            and strategy != "manual"
            and not result["frozen"]
            and not result["hold"]
            and isinstance(target, int)
            and target != current
            and order.get("visible") is not False
        ):
            self._client.update_price(token, order["id"], target)
            self._store.resolve_price_unknown(order["id"])
            order["platinum"] = target
            self._remember(order)
            result = advise(target, prices, daily_wa, long_wa, day_volume, floor, strategy, stable, recent_wa, price_pending)
            result["status"] = f"обновили до {target}"
            self._notify_push("Портфель", f"{name}: {current} → {target} п.", "/trade")
            print(f"Портфель: {name} {current} → {target}", flush=True)
        if result["frozen"] and order["id"] not in self._frozen:
            self._frozen.add(order["id"])
            label = name
            variant = _variant(order)
            if variant:
                label = f"{name}, {variant}"
            self._notify_push(
                "Портфель",
                f"{label}: онлайн-цена ниже половины за 90 дней, ордер не трогаем",
                "/trade",
            )
        elif not result["frozen"]:
            self._frozen.discard(order["id"])
        with self._lock:
            self._results[order["id"]] = result

    def _conceal(self, token: str, order: dict, reason: str) -> None:
        if order.get("visible") is not False:
            self._client.update_order(token, order["id"], {"visible": False})
        order["visible"] = False
        self._note_concealed(order, reason)

    def _note_concealed(self, order: dict, reason: str) -> None:
        self._store.hold_order(order["id"], reason)
        self._remember(order)
        with self._lock:
            self._held_next.pop(order["id"], None)
            status = "скрыт"
            if reason == "price":
                status = "отложен, ждёт цену"
            elif reason == "presence":
                status = "отложен до выхода в сеть"
            self._results[order["id"]] = {
                "volume": "",
                "frozen": False,
                "hold": False,
                "target": None,
                "status": status,
            }

    def _conceal_id(self, token: str, order_id: str, reason: str) -> None:
        order = self._copy(token, order_id)
        if order is None:
            self._store.hold_order(order_id, reason)
            return
        self._conceal(token, order, reason)

    def _restore_id(self, token: str, order_id: str) -> None:
        if not self._store.hold_reason(order_id):
            return
        order = self._copy(token, order_id)
        if order is None:
            self._store.release_order(order_id)
            return
        self._show(token, order, None)

    def _show(self, token: str, order: dict, platinum: int | None) -> None:
        body: dict = {"visible": True}
        if platinum is not None:
            body["platinum"] = platinum
            order["platinum"] = platinum
        self._client.update_order(token, order["id"], body)
        order["visible"] = True
        self._store.resolve_price_unknown(order["id"])
        self._store.release_order(order["id"])
        self._remember(order)

    def _remember(self, order: dict) -> None:
        with self._lock:
            current = self._find(order["id"])
            if current is None:
                return
            current["visible"] = order.get("visible") is not False
            if order.get("platinum") is not None:
                current["platinum"] = order["platinum"]

    def _copy(self, token: str, order_id: str) -> dict | None:
        with self._lock:
            found = self._find(order_id)
            if found:
                return dict(found)
        mine = self._client.my_orders(token)
        with self._lock:
            self._mine = mine
        found = next((item for item in mine if item.get("id") == order_id), None)
        return dict(found) if found else None

    def _label(self, order: dict) -> str:
        card = self._names.get(str(order.get("itemId") or ""), {})
        return card.get("name") or str(order.get("id") or "")

    def _describe(self, item_id: str) -> tuple[str, str, str]:
        card = self._card(item_id)
        return card["slug"], card["name"], card["thumb"]

    def _card(self, item_id: str) -> dict:
        with self._lock:
            cached = self._names.get(item_id)
        if cached:
            return cached
        # Карточка предмета: из общего каталога (один запрос на всех,
        # дисковый кэш сутками) — поштучный запрос только если предмета
        # нет в кэше каталога.
        raw = self._catalog_item(item_id) or self._client.item(item_id)
        i18n = raw.get("i18n") or {}
        russian = i18n.get("ru") or {}
        english = i18n.get("en") or {}
        name = russian.get("name") or english.get("name") or raw["slug"]
        thumb = _asset(russian.get("thumb") or english.get("thumb") or "")
        icon = _asset(russian.get("icon") or english.get("icon") or "")
        max_rank = raw.get("maxRank")
        card = {
            "slug": raw["slug"],
            "name": name,
            "nameEn": english.get("name") or name,
            "thumb": thumb,
            "icon": icon or thumb,
            "mod": "mod" in set(raw.get("tags") or []),
            "maxRank": max_rank if isinstance(max_rank, int) else None,
        }
        with self._lock:
            self._names[item_id] = card
        return card

    def _catalog_item(self, item_id: str) -> dict | None:
        with self._lock:
            index = self._catalog_by_id
        if index is None:
            try:
                index = {
                    str(row.get("id") or ""): row
                    for row in catalog.items(self._client)
                    if isinstance(row, dict) and row.get("id")
                }
            except MarketError:
                index = {}
            with self._lock:
                self._catalog_by_id = index
        return index.get(item_id)

    def _find(self, order_id: str) -> dict | None:
        return next((item for item in self._mine if item["id"] == order_id), None)

    def _peer_of(self, order_id: str) -> str:
        pair = self._link_pair(order_id)
        if pair is None:
            return ""
        low, high = pair
        return high if order_id == low else low

    def _link_pair(self, order_id: str) -> tuple[str, str] | None:
        for low, high in self._store.trade_links():
            if order_id in (low, high):
                return low, high
        return None

    def _prune_links(self, known: set[str], token: str, mine: list[dict]) -> None:
        orders = {order["id"]: order for order in mine}
        for low, high in self._store.trade_links():
            if low not in known or high not in known:
                self._store.delete_trade_link(low)
                continue
            low_order = orders[low]
            high_order = orders[high]
            low_quantity = _whole(low_order.get("quantity"))
            high_quantity = _whole(high_order.get("quantity"))
            if low_quantity is None or high_quantity is None or low_quantity == high_quantity:
                continue
            quantity = min(low_quantity, high_quantity)
            order = low_order if low_quantity > high_quantity else high_order
            body = {
                "platinum": _whole(order.get("platinum")) or 1,
                "quantity": quantity,
                "visible": order.get("visible") is not False,
            }
            if isinstance(order.get("rank"), int):
                body["rank"] = order["rank"]
            self._client.update_order(token, order["id"], body)
            order["quantity"] = quantity

    def _current_link_candidates(self) -> list[dict]:
        with self._lock:
            mine = [dict(order) for order in self._mine]
            cards = {key: dict(value) for key, value in self._names.items()}
        return link_candidates(
            mine,
            cards,
            self._store.trade_membership(),
            self._store.trade_links(),
            self._store.trade_link_rejections(),
        )

    def _sync_link_suggestions(self) -> None:
        candidates = self._current_link_candidates()
        active = set()
        for candidate in candidates:
            low_id = candidate["lowId"]
            high_id = candidate["highId"]
            key = f"trade-link:{low_id}:{high_id}"
            active.add(key)
            self._inbox.push(
                "Связать ордера?",
                f"{candidate['name']} · ранги 0 и {candidate['maxRank']} · ×{candidate['quantity']}",
                "/trade",
                key=key,
                action={"type": "trade-link", "lowId": low_id, "highId": high_id},
            )
        with self._lock:
            stale = self._link_suggestions - active
            self._link_suggestions = active
        for key in stale:
            self._inbox.discard(key)

    def _reduce_stock(self, token: str, peer: dict) -> bool:
        if not peer or not peer.get("id"):
            return True
        quantity = _whole(peer.get("quantity")) or 0
        if quantity <= 1:
            self._client.delete_order(token, peer["id"])
            return True
        body = {
            "quantity": quantity - 1,
            "platinum": _whole(peer.get("platinum")) or 1,
            "visible": peer.get("visible") is not False,
        }
        if isinstance(peer.get("rank"), int):
            body["rank"] = peer["rank"]
        self._client.update_order(token, peer["id"], body)
        return False

    def _reload(self, token: str) -> None:
        mine = self._client.my_orders(token)
        known = {order["id"] for order in mine}
        self._prune_links(known, token, mine)
        with self._lock:
            self._mine = mine
            self._queue = [item for item in self._queue if item in known]
            self._results = {key: value for key, value in self._results.items() if key in known}
        item_ids = {order.get("itemId") for order in mine if order.get("itemId")}
        for body in self._store.trade_pins().values():
            order = body.get("order") or {}
            if body.get("completed") and order.get("itemId"):
                item_ids.add(str(order["itemId"]))
        for item_id in item_ids:
            self._card(str(item_id))
        self._sync_pins()
        self._sync_link_suggestions()

    def _reload_quiet(self, token: str) -> None:
        try:
            self._reload(token)
        except MarketError:
            return

    def _fail(self, message: str) -> dict:
        with self._lock:
            self._error = message
        return self.snapshot()

    def _cached_stats(
        self,
        slug: str,
        subtype: str | None,
        rank: int | None,
    ) -> tuple[float | None, float | None, int, float | None, float | None]:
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
