"""Проверки расчёта лотов и прибыли перекупа без сети."""
import _bootstrap
from flip import find_pairs


def offer(order_id, kind, price, quantity, per_trade=None, user_id=None):
    row = {
        "id": order_id,
        "type": kind,
        "platinum": price,
        "quantity": quantity,
        "subtype": "intact",
        "visible": True,
        "user": {
            "id": user_id or f"user-{order_id}",
            "ingameName": order_id,
            "status": "ingame",
        },
    }
    if per_trade is not None:
        row["perTrade"] = per_trade
    return row


def pairs(orders):
    return find_pairs(orders, "axi_b10_relic", "Реликвия Акси B10", "Axi B10 Relic")


actual = [
    offer("BennyBlasty", "sell", 6, 32, 1),
    offer("Oaky212", "buy", 26, 1194, 6),
]
assert pairs(actual) == [], "лоты 1 и 6 нельзя выполнить одним трейдом с каждой стороны"
print("1. случай со скриншота: ложный профит +20 исключён — ок")

same_lot = [
    offer("seller", "sell", 30, 36, 6),
    offer("buyer", "buy", 86, 1200, 6),
]
found = pairs(same_lot)
assert len(found) == 1, found
pair = found[0]
assert pair["quantity"] == 6
assert pair["cost"] == 30
assert pair["buyerPrice"] == 86
assert pair["profit"] == 56, pair
assert pair["fills"][0]["price"] == 30
print("2. одинаковый лот: 6 шт, 30 п и 86 п за трейд, профит 56 п — ок")

assert pairs([offer("seller", "sell", 30, 36, 6), offer("buyer", "buy", 86, 1200, 2)]) == []
assert pairs([offer("seller", "sell", 30, 36, 6), offer("buyer", "buy", 20, 1200, 6)]) == []
print("3. разные лоты и убыточная пара отбрасываются — ок")

single = pairs([offer("seller", "sell", 5, 10), offer("buyer", "buy", 10, 20)])
assert len(single) == 1 and single[0]["quantity"] == 1 and single[0]["profit"] == 5, single
print("4. предметы без perTrade остаются лотами по одной штуке — ок")

self_account = [
    offer("seller-self", "sell", 20, 36, 6, user_id="same"),
    offer("seller-next", "sell", 30, 36, 6),
    offer("buyer", "buy", 86, 1200, 6, user_id="same"),
]
found = pairs(self_account)
assert len(found) == 1 and found[0]["fills"][0]["name"] == "seller-next", found
print("5. собственный ордер пропускается, доступен следующий продавец — ок")

print("все проверки перекупа прошли")
