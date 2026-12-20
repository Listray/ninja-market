"""Проверки маркеров помощника по роллам без сети."""
import _bootstrap
from datetime import datetime, timedelta, timezone

from rivens import _roll_helper_stat

NOW = datetime.now(timezone.utc)
NAMES = {"a": "Целевой стат", "crit_chance": "Шанс крита", "x": "X", "b": "B", "c": "C", "n": "N"}


def auction(auction_id, price, positives, seller, age_days=0, negative="n"):
    return {
        "id": auction_id,
        "created": (NOW - timedelta(days=age_days)).isoformat(),
        "buyout_price": price,
        "owner": {"id": seller, "status": "online"},
        "item": {
            "type": "riven",
            "weapon_url_name": "test",
            "mod_rank": 0,
            "attributes": [
                *({"url_name": slug, "positive": True, "value": 1} for slug in positives),
                {"url_name": negative, "positive": False, "value": -1},
            ],
        },
    }


def stat(rows, slug="a", kind="positive"):
    return _roll_helper_stat(rows, slug, kind, NAMES[slug], NAMES)


monopoly = stat([
    auction(f"m-{index}", 100 + index, ("a", "x", "b"), f"seller-{index % 2}")
    for index in range(4)
])
assert monopoly["markers"][0] == "M" and "2 продавцов" in monopoly["notes"]["M"], monopoly
print("1. Monopoly: мало независимых продавцов — ок")

old = stat([
    *[
        auction(f"fresh-{index}", 100, ("a", "x", "b"), f"fresh-{index}")
        for index in range(3)
    ],
    *[
        auction(f"old-{index}", 400, ("a", "x", "b"), f"old-{index}", 30)
        for index in range(3)
    ],
])
assert "O" in old["markers"] and old["median"] == 250, old
assert "с учётом возраста" in old["notes"]["O"]
print("2. Old: старые дорогие контракты снижают взвешенную медиану — ок")

dispersed = stat([
    auction(f"d-{index}", (100, 100, 400, 400)[index % 4], ("a", "x", "b"), f"seller-{index}")
    for index in range(40)
])
assert dispersed["markers"] == [], dispersed
print("3. Дисперсия больше не создаёт маркеров — ок")

synergy_rows = [
    *[
        auction(f"with-{index}", 1000, ("a", "crit_chance", "x"), f"with-{index}")
        for index in range(4)
    ],
    *[
        auction(f"without-{index}", 200, ("a", "b", "c"), f"without-{index}")
        for index in range(4)
    ],
]
synergy = stat(synergy_rows)
assert "D" in synergy["markers"] and "Шанс крита" in synergy["notes"]["D"], synergy
insufficient = stat(synergy_rows[:3] + synergy_rows[4:])
assert "D" not in insufficient["markers"], insufficient
negative = stat(synergy_rows, slug="n", kind="negative")
assert "D" not in negative["markers"], negative
print("4. Dependency: цена с партнёром и без, минимальная поддержка групп — ок")

small = stat([
    auction(f"small-{index}", 100, ("a", "x", "b"), f"small-{index}")
    for index in range(2)
])
assert "S" in small["markers"] and "Small pool" in small["notes"]["S"], small
large = stat([
    auction(f"large-{index}", 100, ("a", "x", "b"), f"large-{index}")
    for index in range(40)
])
assert "S" not in large["markers"], large
print("5. Small pool: маркер зависит от эффективного размера выборки — ок")

print("все проверки маркеров помощника прошли")
