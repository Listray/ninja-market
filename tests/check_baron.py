"""Расчёты Баронатора, профильные настройки и фоновое выставление без сети."""
import _bootstrap
import os
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

root = Path(tempfile.mkdtemp())
os.environ["NINJA_MARKET_DATA"] = str(root)

from baron import BaronBook, default_settings, evaluate
from inbox import Inbox
from store import Store


def frame(price, ratio):
    return {"price": price, "ratio": ratio, "ducats": 15}


rows = [
    {"id": "a", "ducats": 15, "day": frame(10, 8), "hour": None},
    {"id": "b", "ducats": 15, "day": frame(20, 4), "hour": None},
    {"id": "c", "ducats": 25, "day": None, "hour": frame(31, 6)},
    {"id": "set", "ducats": 100, "isSet": True, "day": frame(1000, 100), "hour": None},
    {"id": "other", "ducats": None, "day": frame(1000, 100), "hour": None},
]
defaults = default_settings(rows)
assert defaults["ratio"] == 6
assert defaults["minPrice"] == 15
assert defaults["minPrices"]["15"] == 15
assert defaults["minPrices"]["25"] == 47
assert defaults["minPrices"]["100"] == 1
print("1. Медианный коэффициент, минимальные цены, часовой fallback и округление — ок")

settings = {
    "separate": False,
    "ratio": 6,
    "minPrice": 15,
    "minPrices": {key: 25 for key in ("15", "25", "45", "65", "100")},
}
item = {"id": "b", "ducats": 15}
assert evaluate(item, rows[1], settings)["sell"] is True
assert evaluate(item, rows[0], settings)["sell"] is False
assert "дукаты" in evaluate(item, rows[1], {**settings, "ratio": 4})["reason"]
assert evaluate(item, rows[1], {**settings, "separate": True})["sell"] is False
assert evaluate(item, rows[1], {**settings, "separate": True, "minPrices": {**settings["minPrices"], "15": 20}})["sell"] is True
print("2. Обычный и раздельный фильтры принимают независимые решения — ок")


def raw_item(item_id, ducats=15, tags=None, name=None):
    return {
        "id": item_id,
        "slug": f"{item_id}_prime",
        "tags": tags or ["component", "prime"],
        "ducats": ducats,
        "i18n": {"ru": {"name": name or item_id}, "en": {"name": name or item_id}},
    }


catalog_rows = [
    raw_item("sell", name="Продаём"),
    raw_item("failed", name="Ошибка"),
    raw_item("unchecked", name="Не выбран"),
    raw_item("ducats", name="В дукаты"),
    raw_item("ordinary", tags=["component"]),
    raw_item("set", tags=["prime", "set"]),
    raw_item("unknown", ducats=None),
]
store = Store(root / "baron.db")
settings["groupId"] = store.create_trade_group("Первая группа", "")
publish_group_id = store.create_trade_group("Группа Баронатора", "")
store.save_refresh(
    [(row["id"], row["slug"], row["i18n"]["ru"]["name"], row["i18n"]["en"]["name"], row["ducats"], 0, 0) for row in catalog_rows],
    [],
    [
        {"item": "sell", "wa_price": 20, "ducats_per_platinum_wa": 3, "ducats": 15},
        {"item": "failed", "wa_price": 20, "ducats_per_platinum_wa": 3, "ducats": 15},
        {"item": "unchecked", "wa_price": 20, "ducats_per_platinum_wa": 3, "ducats": 15},
        {"item": "ducats", "wa_price": 20, "ducats_per_platinum_wa": 9, "ducats": 15},
    ],
    None,
    "2026-12-26T00:00:00Z",
    "2026-12-26T00:00:00Z",
)


class FakeTrade:
    def __init__(self):
        self.calls = []

    def create_order(self, payload):
        self.calls.append(payload)
        if payload["itemId"] == "failed":
            return {"error": "Такой ордер уже есть"}
        return {"createdId": f"order-{payload['itemId']}"}


def wait_for(predicate):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("Фоновая операция не завершилась")


inbox = Inbox()
trade = FakeTrade()
with patch("catalog.items", return_value=catalog_rows):
    book = BaronBook(None, store, inbox, trade)
    options = book.items()["items"]
    assert {row["id"] for row in options} == {"sell", "failed", "unchecked", "ducats"}
    saved = book.save_settings("token-a", settings)
    assert not saved.get("error"), saved
    assert book.settings("token-a") == settings
    assert book.settings("token-b") != settings
    assert BaronBook(None, store, inbox, trade).settings("token-a") == settings
    print("3. Фильтр каталога и постоянные настройки отдельного профиля — ок")

    responses = [book.analyze("token-a", item_id) for item_id in ("sell", "failed", "unchecked", "ducats")]
    assert all(response["job"]["status"] == "done" for response in responses)
    jobs = {job["item"]["id"]: job for job in book.analysis("token-a")["jobs"]}
    assert jobs["sell"]["sell"] and jobs["failed"]["sell"] and jobs["unchecked"]["sell"]
    assert not jobs["ducats"]["sell"]
    print("4. Синхронная оценка сразу возвращает готовый вердикт — ок")

    group_saved = book.save_settings("token-a", {**settings, "groupId": publish_group_id})
    assert not group_saved.get("error"), group_saved
    assert book.analysis("token-a")["jobs"] == [response["job"] for response in responses]
    filters_saved = book.save_settings("token-a", {**settings, "minPrice": 19, "groupId": publish_group_id})
    assert not filters_saved.get("error"), filters_saved
    assert book.analysis("token-a")["jobs"] == []
    responses = [book.analyze("token-a", item_id) for item_id in ("sell", "failed", "unchecked", "ducats")]
    assert all(response["job"]["status"] == "done" and response["job"]["threshold"] == 19 for response in responses)
    print("4.1. Смена группы сохраняет список, смена фильтра запускает переоценку — ок")

    published = book.publish("token-a", {
        "strategy": "balanced",
        "groupId": publish_group_id,
        "items": [
            {"itemId": "sell", "selected": True, "quantity": 2},
            {"itemId": "failed", "selected": True, "quantity": 1},
            {"itemId": "unchecked", "selected": False, "quantity": 1},
            {"itemId": "ducats", "selected": False, "quantity": 1},
        ],
    })
    assert not published.get("error"), published
    wait_for(lambda: book.result("token-a")["task"]["status"] == "done")

result = book.result("token-a")["task"]["result"]
assert result["created"] == 1 and result["total"] == 2
assert [(row["item"]["id"], row["quantity"], row["orderId"]) for row in result["createdItems"]] == [("sell", 2, "order-sell")]
assert len(trade.calls) == 2
assert trade.calls[0]["quantity"] == 2 and trade.calls[0]["strategy"] == "balanced"
assert all(call["groupId"] == publish_group_id for call in trade.calls)
assert book.settings("token-a")["groupId"] == publish_group_id
kinds = {row["item"]["id"]: row["kind"] for row in result["leftovers"]}
assert kinds == {"failed": "error", "unchecked": "skipped", "ducats": "ducats"}, kinds
leftovers = {row["item"]["id"]: row["reason"] for row in result["leftovers"]}
assert leftovers == {
    "failed": "Такой ордер уже есть",
    "unchecked": "Снят выбор",
    "ducats": "Выгоднее сдать на дукаты",
}, leftovers
notice = inbox.list()[0]
assert notice["href"] == "/trade?baron=result"
assert notice["body"] == "Доступны результаты работы с Дукатным киоском для просмотра"
assert "Продаём" not in notice["body"] and "Ошибка" not in notice["body"]
print("5. Прогресс, успешные и невыставленные предметы, короткое уведомление — ок")

print("все проверки Баронатора прошли")
