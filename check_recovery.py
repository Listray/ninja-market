"""Проверки общей базы, восстановления линковки и истёкшей сессии без сети."""
import http.client
import io
import json
import logging
import os
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

root = Path(tempfile.mkdtemp())
os.environ["NINJA_MARKET_DATA"] = str(root)

from inbox import Inbox
from market import MarketAuthError, MarketClient, MarketError, set_auth_error_handler
from orders import OrderScanner
from paths import data_root
from session import Sessions
from store import Store
from trading import TradeBook, link_candidates


def order(order_id, rank=0, quantity=3, item_id="mod", kind="sell"):
    return {
        "id": order_id,
        "itemId": item_id,
        "type": kind,
        "rank": rank,
        "quantity": quantity,
        "platinum": 10,
        "visible": True,
    }


with patch.dict(os.environ, {"NINJA_MARKET_DATA": "", "LOCALAPPDATA": str(root)}):
    source = data_root()
    with patch("paths.sys.frozen", True, create=True):
        bundled = data_root()
    assert source == bundled, (source, bundled)
print("1. браузерный и desktop-запуск используют одну базу — ок")

cards = {"mod": {"mod": True, "maxRank": 5, "name": "Усилитель пистолета"}}
orders = [order("low"), order("high", rank=5)]
groups = {"low": "same", "high": "same"}
found = link_candidates(orders, cards, groups, [], set())
assert len(found) == 1 and found[0]["lowId"] == "low" and found[0]["highId"] == "high", found
assert not link_candidates(orders, cards, {"low": "one", "high": "two"}, [], set())
assert not link_candidates([orders[0], order("high", rank=5, quantity=2)], cards, groups, [], set())
assert not link_candidates(orders, cards, groups, [("low", "high")], set())
assert not link_candidates(orders, cards, groups, [], {("low", "high")})
assert not link_candidates([orders[0], order("high", rank=5, kind="buy")], cards, groups, [], set())
assert not link_candidates(orders + [order("low-2")], cards, {**groups, "low-2": "same"}, [], set())
print("2. предмет, тип, ранги, количество, группа и однозначность — ок")


class NoCallsMarket:
    def __getattr__(self, name):
        raise AssertionError(f"неожиданный запрос к маркету: {name}")


store = Store(root / "links.db")
inbox = Inbox()
sessions = Sessions(store)
scanner = OrderScanner(NoCallsMarket(), store)
trade = TradeBook(NoCallsMarket(), store, inbox, scanner, sessions)
store.create_trade_group("Одинаковая", "")
group_id = store.trade_groups()[0]["id"]
store.move_trade_order("low", group_id)
store.move_trade_order("high", group_id)
store.save_trade_strategy("low", "fast")
trade._mine = [dict(row) for row in orders]
trade._names = {key: dict(value) for key, value in cards.items()}
trade._sync_link_suggestions()
first = inbox.list()
assert len(first) == 1 and first[0]["action"]["type"] == "trade-link", first
trade._sync_link_suggestions()
assert inbox.list()[0]["id"] == first[0]["id"] and len(inbox.list()) == 1
inbox.read(first[0]["id"])
trade._sync_link_suggestions()
assert inbox.list()[0]["read"] is True
result = trade.resolve_link_suggestion(first[0]["id"], True)
assert result["ok"] and result["items"] == [], result
assert store.trade_links() == [("low", "high")]
assert store.trade_membership() == {"low": group_id, "high": group_id}
assert store.trade_strategies() == {"low": "fast"}
print("3. галочка связывает существующие ордера без API и меняет только связь — ок")

rejected_orders = [order("low-2"), order("high-2", rank=5)]
trade._mine = rejected_orders
store.move_trade_order("low-2", group_id)
store.move_trade_order("high-2", group_id)
trade._sync_link_suggestions()
proposal = next(item for item in inbox.list() if item["action"]["lowId"] == "low-2")
result = trade.resolve_link_suggestion(proposal["id"], False)
assert result["ok"] and not inbox.list(), result
trade._sync_link_suggestions()
assert not inbox.list()
reopened = Store(root / "links.db")
assert ("low-2", "high-2") in reopened.trade_link_rejections()
assert not link_candidates(rejected_orders, cards, {"low-2": group_id, "high-2": group_id}, [], reopened.trade_link_rejections())
print("4. крестик скрывает предложение и запоминает отказ после переоткрытия БД — ок")


class CreateMarket:
    def __init__(self, mine, created_id):
        self.mine = [dict(row) for row in mine]
        self.created_id = created_id
        self.bodies = []

    def me(self, token):
        return {"id": "user", "status": "offline"}

    def my_orders(self, token):
        return [dict(row) for row in self.mine]

    def create_order(self, token, body):
        self.bodies.append(dict(body))
        created = dict(body)
        created["id"] = self.created_id
        self.mine.append(created)
        return {"data": {"id": self.created_id}}


link_store = Store(root / "link-create.db")
link_inbox = Inbox()
link_sessions = Sessions(link_store)
link_scanner = OrderScanner(NoCallsMarket(), link_store)
low = order("low-create")
low["perTrade"] = 1
link_market = CreateMarket([low], "high-create")
link_trade = TradeBook(link_market, link_store, link_inbox, link_scanner, link_sessions)
link_trade._token = "token"
link_trade._mine = [dict(low)]
link_trade._names = {key: dict(value) for key, value in cards.items()}
linked = link_trade.link_max("low-create")
assert not linked.get("error"), linked
assert "perTrade" not in link_market.bodies[0], link_market.bodies
assert link_market.bodies[0]["rank"] == 5 and link_market.bodies[0]["quantity"] == 3
assert link_store.trade_links() == [("low-create", "high-create")]
assert not link_inbox.list(), link_inbox.list()
print("4.1. линковка мода не отправляет perTrade и не создаёт лишнее уведомление — ок")

mod_item = {
    "id": "mod",
    "slug": "pistol_gambit",
    "tags": ["mod"],
    "maxRank": 5,
    "i18n": {"ru": {"name": "Усилитель пистолета"}},
}
create_market = CreateMarket([], "created-mod")
create_store = Store(root / "order-create.db")
create_inbox = Inbox()
create_sessions = Sessions(create_store)
create_scanner = OrderScanner(NoCallsMarket(), create_store)
create_trade = TradeBook(create_market, create_store, create_inbox, create_scanner, create_sessions)
create_trade._token = "token"
with patch("trading.catalog.items", return_value=[mod_item]):
    created = create_trade.create_order(
        {"itemId": "mod", "price": 10, "quantity": 3, "perTrade": 1, "rank": 0, "strategy": "manual"}
    )
assert created.get("createdId") == "created-mod", created
assert "perTrade" not in create_market.bodies[0], create_market.bodies

sculpture = {
    "id": "sculpture",
    "slug": "anasa",
    "tags": ["ayatan_sculpture"],
    "i18n": {"ru": {"name": "Анаса"}},
}
sculpture_market = CreateMarket([], "created-sculpture")
create_trade._client = sculpture_market
create_trade._mine = []
create_trade._catalog_by_id = None
with patch("trading.catalog.items", return_value=[sculpture]):
    created = create_trade.create_order(
        {
            "itemId": "sculpture",
            "price": 10,
            "quantity": 3,
            "perTrade": 1,
            "cyanStars": 0,
            "amberStars": 0,
            "strategy": "manual",
        }
    )
assert created.get("createdId") == "created-sculpture", created
assert sculpture_market.bodies[0]["perTrade"] == 1, sculpture_market.bodies
print("4.2. обычное создание: у мода perTrade не отправляется, у скульптуры сохранён — ок")

session_store = Store(root / "sessions.db")
session_manager = Sessions(session_store)
session_id = session_manager.user("expired-token", "Тест", True)
session_manager.drop_token("expired-token")
assert session_manager.get(session_id) is None
assert session_manager.is_expired(session_id)
assert session_manager.any_token() is None
assert session_store.remembered_sessions() == []
print("5. истёкший токен удаляется из памяти и сохранённых сессий — ок")

seen = []
set_auth_error_handler(seen.append)
client = MarketClient(timeout=0.01, attempts=1)
unauthorized = urllib.error.HTTPError("https://example.test", 401, "Unauthorized", None, io.BytesIO(b"{}"))
with patch.object(urllib.request, "urlopen", side_effect=unauthorized):
    try:
        client.me("token-401")
        raise AssertionError("401 должен давать MarketAuthError")
    except MarketAuthError:
        pass
assert seen == ["token-401"], seen
for failure in (
    urllib.error.HTTPError("https://example.test", 503, "Unavailable", None, io.BytesIO(b"{}")),
    urllib.error.URLError("offline"),
):
    with patch.object(urllib.request, "urlopen", side_effect=failure):
        try:
            client.me("token-network")
            raise AssertionError("ошибка должна быть MarketError")
        except MarketAuthError:
            raise AssertionError("сбой сети/5xx не должен считаться истёкшей сессией")
        except MarketError:
            pass
assert seen == ["token-401"], seen
set_auth_error_handler(None)
print("6. только подтверждённый HTTP 401 инициирует выход — ок")

import app

server = app.QuietServer((app.HOST, 0), app.Handler)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
port = server.server_address[1]


def request(path, session=None):
    connection = http.client.HTTPConnection(app.HOST, port, timeout=5)
    headers = {"Cookie": f"nm_session={session}"} if session else {}
    connection.request("GET", path, headers=headers)
    response = connection.getresponse()
    body = response.read()
    result = (response.status, dict(response.getheaders()), body)
    connection.close()
    return result


class FakeProfileMarket:
    error = None

    @classmethod
    def me(cls, token):
        if isinstance(cls.error, MarketAuthError):
            app._expire_market_token(token)
        if cls.error:
            raise cls.error
        return {"id": "user", "ingameName": "Тест", "status": "offline"}


app.client = FakeProfileMarket()
FakeProfileMarket.error = MarketError("Нет сети")
network_id = app.sessions.user("network-token", "Тест", True)
status, headers, body = request("/api/me", network_id)
payload = json.loads(body)
assert status == 200 and payload["error"] == "Нет сети", (status, payload)
assert app.sessions.get(network_id) is not None
app.sessions.drop(network_id)

FakeProfileMarket.error = MarketAuthError("Сессия маркета истекла")
expired_id = app.sessions.user("http-expired-token", "Тест", True)
status, headers, body = request("/api/me", expired_id)
payload = json.loads(body)
assert status == 401 and payload["expired"] is True, (status, payload)
assert "Max-Age=0" in headers.get("Set-Cookie", "")
assert app.sessions.get(expired_id) is None

app.sessions.user("desktop-expired-token", "Тест", True)
status, headers, _body = request("/desktop/resume")
assert status == 302 and headers.get("Location") == "/login?expired=1", (status, headers)
assert "Max-Age=0" in headers.get("Set-Cookie", "")

FakeProfileMarket.error = MarketError("Нет сети")
resume_id = app.sessions.user("resume-token", "Тест", True)
status, headers, _body = request("/desktop/resume")
assert status == 302 and headers.get("Location") == "/home", (status, headers)
assert f"nm_session={resume_id}" in headers.get("Set-Cookie", "")
assert app.sessions.get(resume_id) is not None
server.shutdown()
server.server_close()
thread.join(timeout=5)
print("7. HTTP: 401 ведёт на вход с пояснением, сбой сети сохраняет сессию — ок")

logging.disable(logging.CRITICAL)
print("все проверки восстановления прошли")
