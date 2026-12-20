"""Интеграционная проверка прогрева: RivenBook/TradeBook на подменном клиенте маркета."""
import _bootstrap
import os
import tempfile
import threading
import time
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
os.environ["NINJA_MARKET_DATA"] = str(tmp)

from inbox import Inbox
from market import SCHEDULER
from orders import OrderScanner
from rivens import RivenBook
from session import Sessions
from store import Store
from trading import TradeBook


class FakeMarket:
    """Имитирует MarketClient: небольшие задержки, счётчики вызовов."""

    def __init__(self):
        self.calls = {}
        self._lock = threading.Lock()

    def _mark(self, name):
        with self._lock:
            self.calls[name] = self.calls.get(name, 0) + 1

    def _sleep(self, seconds=0.02):
        time.sleep(seconds)

    def riven_weapons(self):
        self._mark("riven_weapons")
        self._sleep()
        return [{"slug": "braton", "i18n": {"ru": {"name": "Братон", "icon": "/braton.png"}}}]

    def riven_attributes(self):
        self._mark("riven_attributes")
        self._sleep()
        return [{"slug": "damage", "i18n": {"ru": {"name": "Урон"}}}]

    def my_auctions(self, token):
        self._mark("my_auctions")
        self._sleep()
        return [
            {
                "id": "a1",
                "closed": False,
                "is_direct_sell": True,
                "buyout_price": 100,
                "note": "",
                "item": {
                    "type": "riven",
                    "weapon_url_name": "braton",
                    "name": "сис-таток",
                    "mod_rank": 8,
                    "attributes": [{"url_name": "damage", "positive": True}],
                },
            }
        ]

    def update_auction(self, token, auction_id, body):
        self._mark("update_auction")

    def close_auction(self, token, auction_id):
        self._mark("close_auction")

    def riven_auctions(self, weapon, positives=None, negative=""):
        self._mark("riven_auctions")
        return []

    def me(self, token):
        self._mark("me")
        self._sleep()
        return {"id": "u1", "status": "offline"}

    def current_status(self, token):
        return ""

    def my_orders(self, token):
        self._mark("my_orders")
        self._sleep()
        return [
            {"id": "o1", "itemId": "i1", "type": "sell", "platinum": 5, "quantity": 1, "visible": True},
            {"id": "o2", "itemId": "i2", "type": "sell", "platinum": 7, "quantity": 2, "visible": True},
        ]

    def item(self, item_id):
        self._mark(f"item:{item_id}")
        self._sleep()
        return {"slug": f"item-{item_id}", "i18n": {"ru": {"name": f"Предмет {item_id}"}}, "tags": []}

    def items(self):
        self._mark("items")
        return [
            {"id": item_id, "slug": f"item-{item_id}", "i18n": {"ru": {"name": f"Предмет {item_id}"}}, "tags": []}
            for item_id in ("i1", "i2")
        ]

    def orders(self, slug):
        self._mark("orders")
        return []


def wait_for(predicate, timeout=10, what=""):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    raise AssertionError(f"таймаут ожидания: {what}")


# Каталог в тестах пишем во временную папку, чтобы не травить настоящий кэш.
import catalog

catalog.CACHE_PATH = tmp / "items_catalog.json"
store = Store(tmp / "test.db")
inbox = Inbox()

fake = FakeMarket()
rivens = RivenBook(fake)
scanner = OrderScanner(fake, store)
sessions = Sessions(store)
trade = TradeBook(fake, store, inbox, scanner, sessions)

# --- RivenBook: прогрев, кэш, мутации
rivens.set_token("tok")
first = rivens.snapshot("tok")
assert first.get("warming") is True and first["rows"] == [], first
progress = rivens.progress()
assert progress["total"] == 3 and not progress["done"], progress

wait_for(lambda: rivens.progress()["done"], what="прогрев ривенов")
loaded = rivens.snapshot("tok")
assert not loaded.get("warming") and len(loaded["rows"]) == 1, loaded
assert loaded["rows"][0]["weapon"] == "Братон" and loaded["rows"][0]["price"] == 100

calls_after_load = fake.calls.get("my_auctions", 0)
again = rivens.snapshot("tok")
assert again["rows"][0]["price"] == 100
assert fake.calls.get("my_auctions", 0) == calls_after_load, "снапшот должен быть из кэша"

ok = rivens.update_price("tok", "a1", 150)
assert ok.get("ok") is True, ok
assert rivens.snapshot("tok")["rows"][0]["price"] == 150

bad = rivens.update_price("tok", "nope", 10)
assert "error" in bad
ok = rivens.remove("tok", "a1")
assert ok.get("ok") is True
assert rivens.snapshot("tok")["rows"] == []
print("1. RivenBook: прогрев, кэш, мутации — ок")

# --- TradeBook: счётчики прогресса
trade.set_token("tok")
trade.warmup()
wait_for(lambda: trade.progress()["done"], what="прогрев портфеля")
tp = trade.progress()
assert tp["total"] == 2 + 2 and tp["doneCount"] == tp["total"], tp  # orders + me + 2 карточки
snap = trade.snapshot()
names = [row["name"] for row in snap["rows"]]
assert "Предмет i1" in names and "Предмет i2" in names, names
print("2. TradeBook: прогресс 4/4, карточки на месте — ок")

# --- фокус планировщика во время прогрева
SCHEDULER.focus({"trade", "rivens"}, seconds=30)
stats = SCHEDULER.stats()
assert stats and isinstance(stats, dict)
SCHEDULER.focus(set(), seconds=0.01)
time.sleep(0.02)
print("3. focus планировщика — ок")

from unittest.mock import patch
import app

class FakeTrade:
    def set_token(self, token):
        self.token = token

    def warmup(self):
        pass

class FakeRivens:
    def set_token(self, token):
        self.token = token

with (
    patch.object(app, "trade", FakeTrade()),
    patch.object(app, "rivens", FakeRivens()),
    patch.object(app.client, "ensure_status_session", return_value=None),
    patch.object(app, "_drop_warmup_focus", return_value=None),
):
    session_id = app._activate_user_session("new-token", "Тест", False)
    assert session_id
    assert SCHEDULER._focus_active()
SCHEDULER.clear_focus()
print("4. Вход сам назначает приоритет загрузки без /api/warmup — ок")

print("все проверки прогрева прошли")
