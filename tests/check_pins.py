"""Закреплённые ордера, повторное выставление и синхронизация связанных пар без сети."""
import _bootstrap
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

root = Path(tempfile.mkdtemp())
os.environ["NINJA_MARKET_DATA"] = str(root)

from inbox import Inbox
from market import MarketError
from orders import OrderScanner
from session import Sessions
from store import Store
from trading import MAX_ORDER_PRICE, TradeBook, advise


class FakeMarket:
    def __init__(self, orders):
        self.mine = [dict(order) for order in orders]
        self.created = []
        self.updated = []
        self.deleted = []
        self.bulk_visibility = []
        self.next_id = 1
        self.fail_create_at = 0

    def me(self, token):
        return {"id": "user", "status": "offline"}

    def current_status(self, token):
        return "offline"

    def my_orders(self, token):
        return [dict(order) for order in self.mine]

    def items(self):
        return []

    def close_order(self, token, order_id, quantity):
        order = next(order for order in self.mine if order["id"] == order_id)
        if order["quantity"] <= quantity:
            self.mine.remove(order)
        else:
            order["quantity"] -= quantity

    def delete_order(self, token, order_id):
        self.deleted.append(order_id)
        self.mine = [order for order in self.mine if order["id"] != order_id]

    def update_order(self, token, order_id, body):
        self.updated.append((order_id, dict(body)))
        order = next(order for order in self.mine if order["id"] == order_id)
        order.update(body)

    def set_orders_visible(self, token, visible):
        self.bulk_visibility.append(visible)
        for order in self.mine:
            order["visible"] = visible

    def create_order(self, token, body):
        if self.fail_create_at and len(self.created) + 1 == self.fail_create_at:
            raise MarketError("Ошибка создания")
        self.created.append(dict(body))
        order_id = f"new-{self.next_id}"
        self.next_id += 1
        self.mine.append({**body, "id": order_id})
        return {"data": {"id": order_id}}


def order(order_id, rank=0, quantity=1, price=10):
    return {
        "id": order_id,
        "itemId": "mod",
        "type": "sell",
        "rank": rank,
        "quantity": quantity,
        "platinum": price,
        "visible": True,
    }


def make_book(orders, name):
    store = Store(root / f"{name}.db")
    client = FakeMarket(orders)
    scanner = OrderScanner(client, store)
    book = TradeBook(client, store, Inbox(), scanner, Sessions(store))
    book._token = "token"
    book._mine = [dict(order) for order in orders]
    book._names = {
        "mod": {
            "slug": "pistol_gambit",
            "name": "Усилитель пистолета",
            "nameEn": "Pistol Gambit",
            "mod": True,
            "maxRank": 5,
        }
    }
    return book, client, store


solo = order("solo")
solo["perTrade"] = 1
book, client, store = make_book([solo], "solo")
book.set_pinned("solo", True)
result = book.sell("solo")
row = result["rows"][0]
assert not client.mine and row["completed"] and row["pinned"] and row["quantity"] == 0, row
result = book.repeat_order("solo", 12, 2, "manual")
row = result["rows"][0]
assert not row["completed"] and row["pinned"] and row["price"] == 12 and row["quantity"] == 2, row
assert client.created[-1]["platinum"] == 12 and client.created[-1]["quantity"] == 2
assert "perTrade" not in client.created[-1], client.created[-1]
assert "solo" not in store.trade_pins()
print("1. Одиночный закреп сохраняется после продажи и возвращается новым ID — ок")

book, client, store = make_book([order("auto")], "auto")
store.save_trade_strategy("auto", "fast")
book.set_pinned("auto", True)
book.sell("auto")
result = book.repeat_order("auto", None, 1, "fast")
assert client.created[-1]["platinum"] == 10 and client.created[-1]["visible"] is False
assert store.trade_strategies()["new-1"] == "fast"
assert store.hold_reason("new-1") == "price"
assert "new-1" not in store.unknown_price_orders()
print("2. Повтор с автостратегией использует скрытие и очередь расчёта — ок")

book, client, store = make_book([order("low"), order("high", rank=5, price=20)], "linked")
store.save_trade_link("low", "high")
book.set_pinned("low", True)
result = book.sell("low")
completed = {row["id"]: row for row in result["rows"] if row["completed"]}
assert set(completed) == {"low", "high"}, completed
assert completed["low"]["linkId"] == "high" and completed["high"]["linkId"] == "low"
result = book.repeat_order("high", 20, 1, "manual")
assert len(client.created) == 2, result
assert client.created[0]["rank"] == 0 and client.created[1]["rank"] == 5
assert store.trade_links() == [("new-1", "new-2")], store.trade_links()
assert not result["rows"][0]["completed"] and not result["rows"][1]["completed"]
assert {row["id"] for row in result["rows"]} == {"new-1", "new-2"}
print("3. Связка завершается и возвращается целиком, включая порядок рангов — ок")

book, client, store = make_book([order("edit-low", quantity=3), order("edit-high", rank=5, quantity=3, price=20)], "edit")
store.save_trade_link("edit-low", "edit-high")
result = book.edit_order("edit-low", 11, 5, 0, "manual", False)
assert not result.get("error"), result.get("error")
updated = dict(client.updated)
assert updated["edit-low"]["quantity"] == 5 and updated["edit-high"]["quantity"] == 5
assert updated["edit-low"]["platinum"] == 11 and updated["edit-high"]["platinum"] == 20
assert updated["edit-high"]["rank"] == 5
print("4. Редактирование синхронизирует только количество близнеца — ок")

book, client, store = make_book([order("duplicate"), order("active", price=15)], "duplicate")
book.set_pinned("duplicate", True)
book.sell("duplicate")
created_count = len(client.created)
result = book.repeat_order("duplicate", 10, 1, "manual")
assert result.get("error") and len(client.created) == created_count, result.get("error")
print("5. Активный дубликат блокирует повторное выставление — ок")

book, client, store = make_book([order("rollback-low"), order("rollback-high", rank=5)], "rollback")
store.save_trade_link("rollback-low", "rollback-high")
book.set_pinned("rollback-low", True)
book.sell("rollback-low")
client.fail_create_at = 2
result = book.repeat_order("rollback-low", 10, 1, "manual")
assert result.get("error")
assert client.deleted[-1] == "new-1" and "new-2" not in client.deleted, client.deleted
assert not client.mine
assert {key for key, body in store.trade_pins().items() if body["completed"]} == {"rollback-low", "rollback-high"}
print("6. Ошибка второй половины откатывает первую и сохраняет закрепы — ок")

book, client, store = make_book([order("unpin-low"), order("unpin-high", rank=5)], "unpin")
store.save_trade_link("unpin-low", "unpin-high")
book.set_pinned("unpin-low", True)
book.sell("unpin-low")
book.set_pinned("unpin-low", False)
assert store.trade_pins() == {}, store.trade_pins()
print("7. Снятие pin удаляет обе завершённые части связки — ок")

book, client, store = make_book([], "max-price")
item = {
    "id": "mod",
    "slug": "pistol_gambit",
    "tags": ["mod"],
    "maxRank": 5,
    "i18n": {"ru": {"name": "Усилитель пистолета"}},
}
with patch("trading.catalog.items", return_value=[item]):
    result = book.create_order({"itemId": "mod", "quantity": 1, "rank": 0, "strategy": "fast"})
assert result.get("createdId") == "new-1", result
assert client.created[-1]["platinum"] == MAX_ORDER_PRICE
assert client.created[-1]["visible"] is False
assert result["rows"][0]["price"] is None and result["rows"][0]["pricePending"] is True
book._show("token", dict(client.mine[0]), 25)
result = book.snapshot()
assert result["rows"][0]["price"] == 25 and result["rows"][0]["pricePending"] is False
assert "new-1" not in store.unknown_price_orders()
print("8. Новый автоматический ордер хранит pricePending и снимает его после цены — ок")

known = advise(10, [10, 20, 30], None, None, 20, 1, "fast")
unknown = advise(10, [10, 20, 30], None, None, 20, 1, "fast", price_pending=True)
assert known["hold"] is True and known["target"] is None
assert unknown["hold"] is False and unknown["target"] == 30
print("9. Маркер, а не значение заглушки, запрещает ложное «в топ-3» — ок")

book, client, store = make_book([], "create-linked")
item = {
    "id": "mod",
    "slug": "pistol_gambit",
    "tags": ["mod"],
    "maxRank": 5,
    "i18n": {"ru": {"name": "Усилитель пистолета"}},
}
with patch("trading.catalog.items", return_value=[item]):
    result = book.create_order({
        "itemId": "mod",
        "quantity": 2,
        "rank": 0,
        "strategy": "fast",
        "pinned": True,
        "linked": True,
    })
assert not result.get("error"), result.get("error")
assert result.get("createdId") == "new-1", result
assert [body["rank"] for body in client.created] == [0, 5], client.created
assert set(store.trade_pins()) == {"new-1", "new-2"}, store.trade_pins()
assert store.trade_links() == [("new-1", "new-2")], store.trade_links()
assert store.unknown_price_orders() == {"new-1", "new-2"}, store.unknown_price_orders()
assert all(row["pricePending"] for row in result["rows"]), result["rows"]
print("10. Создание с pin и link создаёт пару и наследует закреп и ожидание цены — ок")

book, client, store = make_book([], "create-link-error")
client.fail_create_at = 2
with patch("trading.catalog.items", return_value=[item]):
    result = book.create_order({
        "itemId": "mod",
        "quantity": 1,
        "rank": 0,
        "strategy": "manual",
        "price": 10,
        "linked": True,
    })
assert result.get("error") == "Ошибка создания", result
assert result.get("createdId") == "new-1", result
assert len(client.created) == 1 and len(client.mine) == 1, client.created
assert not store.trade_links(), store.trade_links()
print("11. Ошибка связанного ордера сохраняет созданный основной и возвращает его ID — ок")


book, client, store = make_book([
    order("sync-low", quantity=1),
    order("sync-high", rank=5, quantity=3, price=20),
], "sync")
store.save_trade_link("sync-low", "sync-high")
book._prune_links({"sync-low", "sync-high"}, "token", client.mine)
assert client.updated[-1] == ("sync-high", {"platinum": 20, "quantity": 1, "visible": True, "rank": 5}), client.updated[-1]
assert {order["id"]: order["quantity"] for order in client.mine} == {"sync-low": 1, "sync-high": 1}
assert store.trade_links() == [("sync-low", "sync-high")]
print("12. Загрузка выравнивает количество активной связанной пары по меньшему запасу — ок")

book, client, store = make_book([
    order("completed-low"),
    order("completed-high", rank=5),
], "completed-unlink")
store.save_trade_link("completed-low", "completed-high")
book.set_pinned("completed-low", True)
book.sell("completed-low")
deleted_count = len(client.deleted)
result = book.unlink("completed-low")
assert not result.get("error"), result.get("error")
assert len(client.deleted) == deleted_count, client.deleted
assert store.trade_pins() and all(not body["linkId"] for body in store.trade_pins().values()), store.trade_pins()
print("13. Завершённые закрепы отвязываются без удаления ордеров с маркета — ок")


manual_sell = order("manual-sell")
auto_sell = order("auto-sell")
external_hidden = order("external-hidden")
external_hidden["visible"] = False
manual_hidden = order("manual-hidden")
manual_hidden["visible"] = False
process_hidden = order("process-hidden")
process_hidden["visible"] = False
buy_visible = order("buy-visible")
buy_visible["type"] = "buy"
buy_hidden = order("buy-hidden")
buy_hidden["type"] = "buy"
buy_hidden["visible"] = False
book, client, store = make_book([
    manual_sell,
    auto_sell,
    external_hidden,
    manual_hidden,
    process_hidden,
    buy_visible,
    buy_hidden,
], "online-visibility")
store.save_trade_strategy("auto-sell", "fast")
store.hold_order("manual-hidden", "manual")
store.hold_order("process-hidden", "presence")
store.hold_order("buy-hidden", "presence")
assert book.hold_for_online("token") == 2
current = {row["id"]: row for row in client.mine}
assert current["manual-sell"]["visible"] is False
assert current["auto-sell"]["visible"] is False
assert current["buy-visible"]["visible"] is True
assert current["buy-hidden"]["visible"] is False
assert not client.bulk_visibility
assert {order_id for order_id, _body in client.updated} == {"manual-sell", "auto-sell"}
assert store.hold_reason("manual-sell") == "presence"
assert store.hold_reason("auto-sell") == "price"
assert store.hold_reason("external-hidden") == ""
assert store.hold_reason("manual-hidden") == "manual"
book._release_presence("token", "manual-sell")
book._release_presence("token", "process-hidden")
book._release_presence("token", "buy-hidden")
current = {row["id"]: row for row in client.mine}
assert current["manual-sell"]["visible"] is True
assert current["process-hidden"]["visible"] is True
assert current["buy-hidden"]["visible"] is False
assert not any(order_id.startswith("buy-") for order_id, _body in client.updated)
print("14. Выход онлайн откладывает и восстанавливает только отмеченные продажи — ок")


book, client, store = make_book([order("user-hidden")], "manual-visibility")
result = book.set_visibility("user-hidden", False)
assert not result.get("error"), result.get("error")
assert result["rows"][0]["held"] == "manual" and result["rows"][0]["status"] == "скрыт"
assert Store(root / "manual-visibility.db").hold_reason("user-hidden") == "manual"
book.cancel_reprice()
assert store.hold_reason("user-hidden") == "manual"
updated_count = len(client.updated)
assert book.hold_for_online("token") == 0
assert len(client.updated) == updated_count
result = book.set_visibility("user-hidden", True)
assert not result.get("error"), result.get("error")
assert result["rows"][0]["visible"] is True and store.hold_reason("user-hidden") == ""
print("15. Ручное скрытие сохраняется и явно снимается через редактор — ок")


bulk_hidden = order("bulk-hidden")
bulk_hidden["visible"] = False
book, client, store = make_book([order("bulk-visible"), bulk_hidden], "bulk-visibility")
assert book.hold_for_online("token") == 1
assert client.bulk_visibility == [False]
assert not client.updated
assert store.hold_reason("bulk-visible") == "presence"
assert store.hold_reason("bulk-hidden") == ""
print("16. Пакетное скрытие помечает только исходно видимые продажи — ок")
