"""Проверки котировки покупки без сети."""
import _bootstrap
import threading
from unittest.mock import patch

from trading import TradeBook, cheapest_offer, weekly_median


def point(price, rank=None, subtype=None):
    return {"median": price, "volume": 1, "mod_rank": rank, "subtype": subtype}


def offer(order_id, price, status="ingame", kind="sell", user_id=None):
    return {
        "id": order_id,
        "type": kind,
        "platinum": price,
        "quantity": 2,
        "visible": True,
        "user": {
            "id": user_id or f"user-{order_id}",
            "ingameName": f"seller-{order_id}",
            "status": status,
        },
    }


rows = [point(1000)] + [point(price) for price in (10, 20, 30, 40, 50, 60, 70)]
assert weekly_median({"statistics_closed": {"90days": rows}}) == 40
assert weekly_median({"statistics_closed": {"90days": rows[1:5]}}) == 25
assert weekly_median({"statistics_closed": {"90days": []}}) is None
print("1. Недельная медиана использует семь последних дней и поддерживает половинки — ок")

orders = [
    offer("offline", 1, status="offline"),
    offer("purchase", 2, kind="buy"),
    offer("own-id", 3),
    offer("own-user", 4, user_id="me"),
    offer("cheap", 12, status="online"),
    offer("next", 15),
]
orders[2]["visible"] = False
assert cheapest_offer(orders, "me")["id"] == "cheap"
assert cheapest_offer(orders, "me", {"cheap"})["id"] == "next"
assert cheapest_offer(orders, "me", excluded_ids={"cheap"})["id"] == "next"
assert cheapest_offer(orders, "me", excluded_ids={"cheap", "next"}) is None
assert cheapest_offer([offer("hidden", 1)], "me", {"hidden"}) is None
print("2. Офлайн, покупки, собственные и пропущенные ордера исключены — ок")


class FakeMarket:
    def __init__(self):
        self.order_slug = ""
        self.statistics_slug = ""

    def orders(self, slug):
        self.order_slug = slug
        cheap = offer("rank-five", 8)
        cheap["rank"] = 5
        other = offer("rank-zero", 7)
        other["rank"] = 0
        other["user"]["status"] = "offline"
        following = offer("rank-five-next", 9)
        following["rank"] = 5
        return [other, following, cheap]

    def statistics(self, slug):
        self.statistics_slug = slug
        return {
            "statistics_closed": {
                "90days": [
                    point(100, rank=0),
                    point(8, rank=5),
                    point(10, rank=5),
                    point(12, rank=5),
                ]
            }
        }


client = FakeMarket()
book = TradeBook.__new__(TradeBook)
book._client = client
book._user_id = "me"
book._mine = []
book._lock = threading.Lock()
item = {
    "id": "mod",
    "slug": "pistol_gambit",
    "tags": ["mod"],
    "maxRank": 5,
    "i18n": {
        "ru": {"name": "Усилитель пистолета"},
        "en": {"name": "Pistol Gambit"},
    },
}
with patch("trading.catalog.items", return_value=[item]):
    quote = book.buy_quote("mod")
    following = book.buy_quote("mod", {"rank-five"})
    exhausted = book.buy_quote("mod", {"rank-five", "rank-five-next"})
    missing = book.buy_quote("missing")
assert client.order_slug == client.statistics_slug == "pistol_gambit"
assert quote["item"]["nameEn"] == "Pistol Gambit"
assert quote["offer"]["seller"] == "seller-rank-five"
assert quote["offer"]["price"] == 8 and quote["offer"]["rank"] == 5
assert quote["offer"]["variant"] == "ранг 5"
assert quote["weekMedian"] == 10, quote
assert following["offer"]["id"] == "rank-five-next" and following["offer"]["price"] == 9
assert following["weekMedian"] == 10
assert exhausted["offer"] is None and exhausted["weekMedian"] is None
assert missing == {"error": "Предмет не найден"}
print("3. Котировка содержит продавца, цену и медиану того же ранга — ок")
print("4. Пропуск возвращает следующий ордер, а исчерпание списка не воскрешает старые — ок")

print("все проверки покупки прошли")
