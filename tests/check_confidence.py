"""Проверки возрастных весов и поддержки коэффициентов без сети."""
import _bootstrap
import math
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from rivens import (
    Offer,
    _contract_weight,
    _effective_support,
    _fit_premiums,
    _offer_percentile,
    _support_confidence,
    quote_info,
)


def offer(offer_id, price, positives=("a", "b", "c"), negative="n", weight=1.0):
    return Offer(offer_id, price, False, frozenset(positives), negative, weight)


def target():
    return {
        "id": "mine",
        "positiveSlugs": ["x", "y", "z"],
        "positives": ["x", "y", "z"],
        "negativeSlug": "n",
        "negative": "n",
        "maxRank": False,
        "rollKind": True,
    }


def fodder():
    return [offer(f"fodder-{price}", price, ("a", "b"), "") for price in (10, 11, 12, 13, 14)]


now = datetime(2026, 12, 17, tzinfo=timezone.utc)
created = (now - timedelta(days=7)).isoformat()
assert _contract_weight({"created": created}, now) == 0.5
assert _contract_weight({}, now) == 1.0
print("1. Возраст контракта: семидневный полураспад и безопасный fallback — ок")

assert 0.20 < _support_confidence(12) < 0.21
assert _support_confidence(40) > 0.92
assert _support_confidence(50) > 0.98
assert 1.019 < _effective_support([1.0, 0.01]) < 1.020
print("2. Нелинейное доверие и эффективный размер выборки — ок")

base = [
    offer(f"base-{index}", 100 + index % 17, ("a", "b", "c"), "n")
    for index in range(30)
]
base_model = _fit_premiums(base, 50)
with_new = base + [
    offer("new-1", 10000, ("new", "a", "b"), "n"),
    offer("new-2", 12000, ("new", "b", "c"), "n"),
]
new_model = _fit_premiums(with_new, 50)
assert new_model["quarantined"] == ["new"]
assert new_model["count"] == base_model["count"] == 30
assert new_model["coefficients"] == base_model["coefficients"]
assert "+new" not in new_model["coefficients"]
print("3. Два лота нового стата изолированы и не меняют другие коэффициенты — ок")

rare_model = _fit_premiums(
    base + [offer(f"rare-{index}", 500 + index, ("rare", "a", "b"), "n") for index in range(4)],
    50,
)
for key, coefficient in rare_model["coefficients"].items():
    expected = rare_model["rawCoefficients"][key] * rare_model["coefficientConfidence"][key]
    assert math.isclose(coefficient, expected)
assert rare_model["support"]["+rare"] == 4
assert rare_model["effectiveSupport"]["+rare"] == 4
assert rare_model["coefficientConfidence"]["+rare"] < rare_model["coefficientConfidence"]["+a"]
print("4. Все коэффициенты сжимаются по эффективной поддержке — ок")

exact = [offer("exact-1", 1000, ("x", "y", "z")), offer("exact-2", 1000, ("x", "y", "z"))]
with patch("rivens._fit_premiums", return_value=None):
    valued = quote_info(target(), fodder() + exact)
    single = quote_info(target(), fodder() + exact[:1])
assert valued["kind"] == "roll" and valued["estimate"] > 11, valued
assert any("Проверка суммарной премии пропущена" in line for line in valued["explanation"])
assert single["kind"] == "fodder" and single["estimate"] == 11, single
print("5. Два точных аналога обходят фильтр качества, один — нет — ок")

fresh = offer("fresh", 100, ("x", "y", "z"), weight=1.0)
old = offer("old", 1000, ("x", "y", "z"), weight=0.01)
median = _offer_percentile([fresh, old], 0.5)
assert 100 <= median < 112, median
print("6. Взвешенная медиана не даёт старому дорогому лоту равного влияния — ок")

def supported_model(coefficients, effective=30):
    support = {key: effective for key in coefficients}
    return {
        "coefficients": dict(coefficients),
        "rawCoefficients": dict(coefficients),
        "coefficientConfidence": {key: 1.0 for key in coefficients},
        "negativeCoefficients": {},
        "support": dict(support),
        "effectiveSupport": dict(support),
        "count": 30,
        "effectiveCount": 30,
        "spread": 0.3,
    }


unknown_model = supported_model({"+x": 0.4, "+y": 0.4, "+z": 0.4})
unknown_model["effectiveSupport"]["+z"] = 5
with patch("rivens._fit_premiums", return_value=unknown_model):
    uncertain = quote_info(target(), fodder())
assert uncertain["kind"] == "fodder" and uncertain["uncertain"] is True, uncertain
assert "не доказывает, что характеристики мусорные" in uncertain["explanation"][1]
print("7. Неизвестный плюс даёт консервативный красный fallback, а не вердикт мусора — ок")

garbage_model = supported_model({"+x": 0.4, "+y": 0.4, "+z": 0.01})
with patch("rivens._fit_premiums", return_value=garbage_model):
    garbage = quote_info(target(), fodder() + exact)
assert garbage["kind"] == "fodder" and garbage["uncertain"] is False, garbage
assert "мусорный плюс" in garbage["explanation"][1]
print("8. Подтверждённый мусорный плюс не спасается даже двумя аналогами — ок")

with patch("rivens._fit_premiums", return_value=supported_model({"+x": 0.1, "+y": 0.1, "+z": 0.1})):
    weak_sum = quote_info(target(), fodder())
with patch("rivens._fit_premiums", return_value=supported_model({"+x": 0.2, "+y": 0.2, "+z": 0.2})):
    strong_sum = quote_info(target(), fodder())
assert weak_sum["kind"] == "fodder" and "Суммарная" in weak_sum["explanation"][1], weak_sum
assert strong_sum["kind"] == "roll" and strong_sum["estimate"] > 11, strong_sum
print("9. Решение принимает суммарная премия, а не сила каждого плюса по отдельности — ок")

bad_negative_row = {**target(), "negativeSlug": "critical_chance", "negative": "critical_chance"}
bad_negative_model = supported_model({"+x": 0.4, "+y": 0.4, "+z": 0.4, "+critical_chance": 1.0})
with patch("rivens._fit_premiums", return_value=bad_negative_model):
    bad_negative = quote_info(bad_negative_row, fodder())
assert bad_negative["kind"] == "fodder" and "Минус по дорогому" in bad_negative["explanation"][1], bad_negative
print("10. Плохой минус остаётся самостоятельным запретом — ок")

print("все проверки доверия к оценке прошли")
