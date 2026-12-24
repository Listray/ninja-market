"""Проверки гибридной оценки модов разлома без сети."""
import _bootstrap
import math
import threading
import time
from unittest.mock import patch

from inbox import Inbox
from market import MarketRateLimitError
from riven_splicing import SPLICED_RECIPES, SPLICED_STATS
from rivens import (
    Offer,
    RivenBook,
    RANK_PLATINUM,
    _fit_premiums,
    _offer,
    _queries,
    _riven_names,
    _roll_helper_prices,
    _roll_helper_tasks,
    quote,
    quote_info,
)


def offer(offer_id, price, positives=("a", "b"), negative=""):
    return Offer(offer_id, price, False, frozenset(positives), negative)


def row(positives=("x", "y", "z"), negative="n", max_rank=False, roll_kind=True):
    return {
        "id": "mine",
        "positiveSlugs": list(positives),
        "positives": list(positives),
        "negativeSlug": negative,
        "negative": negative,
        "maxRank": max_rank,
        "rollKind": roll_kind,
    }


def fodder():
    return [offer(f"fodder-{price}", price) for price in (10, 11, 12, 13, 14)]


def model(coefficients, negatives=None, support=10):
    return {
        "coefficients": coefficients,
        "negativeCoefficients": negatives or {},
        "support": {key: support for key in coefficients},
        "count": 30,
        "spread": 0.3,
    }


base_book = fodder() + [offer(f"expensive-{index}", 1000, ("a", "b", "c"), "d") for index in range(4)]
plain_row = row(positives=("x", "y"), negative="", roll_kind=False)
assert quote(plain_row, base_book) == (11, "fodder")
assert quote(row(positives=("x", "y"), negative="", max_rank=True, roll_kind=False), base_book) == (11 + RANK_PLATINUM, "fodder")
print("1. база переролла и эндо ранга 8 — ок")

weak = quote_info(row(), fodder())
assert weak["estimate"] == 11 and weak["kind"] == "fodder", weak
unrelated = quote_info(row(), base_book)
assert unrelated["estimate"] == 11 and unrelated["kind"] == "fodder", unrelated
print("2. слабый 3+1 и чужие дорогие роллы не поднимают базу — ок")

training = list(fodder())
for index in range(40):
    training.append(offer(f"cheap-{index}", 12 + index % 3, ("cheap1", "cheap2", "cheap3"), "n"))
    training.append(offer(f"crit-{index}", 120 + index % 3, ("critical_chance", "multishot", "cheap3"), "n"))
valuable = quote_info(row(("critical_chance", "multishot", "cheap3"), "other_negative"), training)
assert valuable["kind"] == "roll" and valuable["estimate"] > 50, valuable
assert any("critical_chance" in line for line in valuable["explanation"]), valuable["explanation"]
print("3. два дорогих стата сохраняют премию без точного аналога — ок")

exact_book = fodder() + [offer("exact", 1000, ("x", "y", "z"), "n")]
with patch("rivens._fit_premiums", return_value=None), patch("rivens._quality_error", return_value=""), patch("rivens._unknown_stats", return_value=[]), patch("rivens.ROLL_PREMIUM", 0):
    single = quote_info(row(), exact_book)
    expected = round(11 * (1000 / 11) ** (1 / 9))
    assert single["estimate"] == expected, (single, expected)
    many_book = fodder() + [offer(f"exact-{index}", 1000, ("x", "y", "z"), "n") for index in range(8)]
    many = quote_info(row(), many_book)
    expected = round(math.sqrt(11 * 1000))
    assert many["estimate"] == expected and many["confidence"] == "high", (many, expected)
print("4. вес точных аналогов n / (n + 8) — ок")

normal_book = fodder() + [offer(f"normal-{index}", price, ("x", "y", "z"), "n") for index, price in enumerate((100, 105, 110))]
joke_book = normal_book + [offer("joke", 10000, ("x", "y", "z"), "n")]
with patch("rivens._fit_premiums", return_value=None), patch("rivens._quality_error", return_value=""), patch("rivens._unknown_stats", return_value=[]), patch("rivens.ROLL_PREMIUM", 0):
    normal = quote_info(row(), normal_book)
    joke = quote_info(row(), joke_book)
assert joke["estimate"] <= normal["estimate"] * 1.25, (normal, joke)
print("5. одиночная неадекватная цена не определяет оценку — ок")

auction = {
    "id": "ranked",
    "buyout_price": 116,
    "item": {
        "type": "riven",
        "mod_rank": 8,
        "attributes": [{"url_name": "a", "positive": True}, {"url_name": "b", "positive": True}],
    },
}
normalized = _offer(auction)
assert normalized and normalized.price == 100
auction["item"]["mod_rank"] = 7
normalized = _offer(auction)
assert normalized and normalized.price == 116
print("6. ранг нормализуется до обучения и не смешивается с ценой ролла — ок")

queries = _queries([row()])
assert (["x", "y", "z"], "n") in queries, queries
print("7. точный набор статов запрашивается отдельно от широкой выдачи — ок")

euphona_model = model(
    {"+reload_speed": 0.0349, "+critical_chance": 1.3357, "+zoom": 0.0043},
    {"impact_damage": 1.0054},
)
with patch("rivens._fit_premiums", return_value=euphona_model):
    screenshot = quote_info(row(("reload_speed", "critical_chance", "zoom"), "impact_damage"), fodder())
assert screenshot["estimate"] == 11 and screenshot["kind"] == "fodder", screenshot
assert screenshot["low"] == 10 and screenshot["uncertain"] is True and "недостаточно данных" in screenshot["explanation"][1], screenshot
print("8. один дорогой плюс и два мусорных не спасаются минусом — ок")

tonkor_model = model(
    {
        "+critical_damage": 1.208,
        "+critical_chance": 1.010,
        "+base_damage_/_melee_damage": 0.866,
        "+ammo_efficiency": 0.792,
        "+multishot": 0.701,
        "+electric_damage": 0.572,
        "+status_chance": 0.364,
    },
    {"recoil": 0.2258},
)
with patch("rivens._fit_premiums", return_value=tonkor_model):
    tonkor_bad = quote_info(row(("base_damage_/_melee_damage", "electric_damage", "status_chance"), "recoil"), fodder())
    tonkor_mixed = quote_info(row(("base_damage_/_melee_damage", "multishot", "status_chance"), "recoil"), fodder())
supported_tonkor_model = {**tonkor_model, "support": {key: 30 for key in tonkor_model["support"]}}
with patch("rivens._fit_premiums", return_value=supported_tonkor_model):
    tonkor_good = quote_info(row(("base_damage_/_melee_damage", "multishot", "electric_damage"), "recoil"), fodder())
assert tonkor_bad["kind"] == tonkor_mixed["kind"] == "fodder", (tonkor_bad, tonkor_mixed)
assert tonkor_bad["estimate"] == tonkor_mixed["estimate"] == 11, (tonkor_bad, tonkor_mixed)
assert tonkor_good["kind"] == "roll" and tonkor_good["estimate"] > 11, tonkor_good
print("9. пороги Tonkor зависят от силы его лучших статов — ок")

positive_coefficients = {"+x": 1.0, "+y": 0.8, "+z": 0.4, "+critical_chance": 0.0, "+other": 0.1}
negative_model = model(positive_coefficients, {"critical_chance": 0.8, "other": 0.0}, support=30)
with patch("rivens._fit_premiums", return_value=negative_model):
    special = quote_info(row(("x", "y", "z"), "critical_chance"), fodder())
    ordinary = quote_info(row(("x", "y", "z"), "other"), fodder())
assert special["kind"] == ordinary["kind"] == "roll", (special, ordinary)
assert special["estimate"] > ordinary["estimate"] > 11, (special, ordinary)
assert any("Негатив" in line and "critical_chance" in line for line in special["explanation"]), special["explanation"]
print("10. особый минус добавляет цену, но другой подходящий минус тоже допускает дорогой ролл — ок")

bad_negative_model = model({**positive_coefficients, "+critical_chance": 1.0}, {"critical_chance": 0.8}, support=30)
with patch("rivens._fit_premiums", return_value=bad_negative_model):
    bad_negative = quote_info(row(("x", "y", "z"), "critical_chance"), fodder())
assert bad_negative["kind"] == "fodder" and bad_negative["estimate"] == 11, bad_negative
print("11. минус по дорогому для оружия стату портит ролл — ок")

matched = []
for index in range(4):
    matched.append(offer(f"good-negative-{index}", 400, ("x", "y", "z"), "good"))
    matched.append(offer(f"bad-negative-{index}", 100, ("x", "y", "z"), "bad"))
matched_model = _fit_premiums(matched, 10)
assert matched_model["negativeCoefficients"]["good"] > 0 > matched_model["negativeCoefficients"]["bad"], matched_model
print("12. качество минуса изучается по одинаковым плюсам отдельно от ценности плюсов — ок")

book = RivenBook.__new__(RivenBook)
book._lock = threading.Lock()
book._weapons = {"test": "Test"}
book._stats = {"stat": "Stat"}
book._weapon_data = {"test": {"slug": "test", "rivenType": "pistol"}}
def attribute(unit):
    return {
        "name": "Stat", "prefix": "Pre", "suffix": "Suffix", "unit": unit,
        "exclusiveTo": [], "positiveOnly": False, "negativeOnly": False, "positiveIsNegative": False,
    }
book._attribute_data = {
    "damage_vs_grineer": attribute("multiply"),
    "damage_vs_infested": attribute("multiply"),
    "critical_chance": attribute("percent"),
    "impact_damage": attribute("percent"),
}
multiply_payload = {
    "weapon": "test",
    "attributes": [
        {"slug": "damage_vs_grineer", "value": 1.1, "positive": True},
        {"slug": "critical_chance", "value": 12, "positive": True},
        {"slug": "damage_vs_infested", "value": 0.94, "positive": False},
    ],
}
prepared = book._prepare_stats(multiply_payload)
assert [stat["value"] for stat in prepared[1]] == [1.1, 12, 0.94], prepared
multiply_payload["attributes"][2] = {"slug": "impact_damage", "value": 12, "positive": False}
prepared = book._prepare_stats(multiply_payload)
assert prepared[1][2]["value"] == -12, prepared
print("13. множители не получают минус, отрицательные проценты сохраняют знак — ок")


def helper_auction(auction_id, price, positives=("a", "b", "c"), negative="n", rank=0, closed=False):
    return {
        "id": auction_id,
        "closed": closed,
        "buyout_price": price,
        "item": {
            "type": "riven",
            "mod_rank": rank,
            "attributes": [
                *({"url_name": slug, "positive": True} for slug in positives),
                {"url_name": negative, "positive": False},
            ],
        },
    }


helper_auctions = [
    helper_auction("low", 90),
    helper_auction("ranked", 126, rank=8),
    helper_auction("high", 130),
    helper_auction("ranked", 1000, rank=7),
    helper_auction("two-stats", 500, positives=("a", "b"), negative=""),
    helper_auction("wrong-positive", 500, positives=("x", "b", "c")),
    helper_auction("wrong-negative", 500, positives=("x", "b", "c"), negative="other"),
    helper_auction("one-platinum", 1),
    helper_auction("closed", 500, closed=True),
]
assert _roll_helper_prices(helper_auctions, "a", "positive") == [90, 110, 130]
negative_auctions = [helper_auctions[0], helper_auctions[1], helper_auctions[2], helper_auctions[-2], helper_auctions[-1]]
assert _roll_helper_prices(negative_auctions, "n", "negative") == [90, 110, 130]
print("14. Roll helper: только 3+1, нормализация ранга и медиана без дублей — ок")


def roll_attribute(slug, **flags):
    data = attribute("percent")
    data.update({"slug": slug, "name": slug}, **flags)
    return data


helper_attributes = {
    "a": roll_attribute("a"),
    "b": roll_attribute("b", positiveOnly=True),
    "c": roll_attribute("c", negativeOnly=True),
    "d": roll_attribute("d", exclusiveTo=["melee"]),
}
helper_weapon = {"slug": "test", "rivenType": "pistol"}
assert _roll_helper_tasks(helper_weapon, helper_attributes) == [
    ("positive", "a", "a"),
    ("negative", "a", "a"),
    ("positive", "b", "b"),
    ("negative", "c", "c"),
]
print("15. Roll helper: знак и совместимость статов с оружием — ок")


class RollHelperClient:
    def __init__(self):
        self.calls = []

    def riven_auctions(self, weapon, positives=None, negative=""):
        self.calls.append((weapon, positives, negative))
        if not positives and not negative:
            return [
                helper_auction("broad-a", 100, positives=("a", "x", "y")),
                helper_auction("broad-b", 200, positives=("b", "x", "y")),
                helper_auction("broad-na", 80, positives=("x", "y", "z"), negative="a"),
                helper_auction("broad-nc", 90, positives=("x", "y", "z"), negative="c"),
            ]
        slug = positives[0] if positives else negative
        prices = {("positive", "a"): 100, ("positive", "b"): 200, ("negative", "a"): 80, ("negative", "c"): 90}
        kind = "positive" if positives else "negative"
        return [helper_auction(
            f"{kind}-{slug}",
            prices[(kind, slug)] + RANK_PLATINUM,
            positives=(slug, *[item for item in ("a", "b", "c") if item != slug]),
            negative=slug if kind == "negative" else "n",
            rank=8,
        )]


helper_client = RollHelperClient()
helper_book = RivenBook(helper_client)
helper_book._weapons = {"test": "Test"}
helper_book._stats = {slug: slug for slug in helper_attributes}
helper_book._weapon_data = {"test": helper_weapon}
helper_book._attribute_data = helper_attributes
started = helper_book.roll_helper_start({"weapon": "test"})
assert started["total"] == 5, started
for _ in range(200):
    status = helper_book.roll_helper_status(started["id"])
    if not status["running"]:
        break
    time.sleep(0.01)
assert status["doneCount"] == 5 and not status["error"], status
assert [row["median"] for row in status["positives"]] == [200, 100], status
assert [row["median"] for row in status["negatives"]] == [90, 80], status
call_count = len(helper_client.calls)
cached = helper_book.roll_helper_start({"weapon": "test"})
assert not cached["running"] and cached["doneCount"] == 5, cached
assert len(helper_client.calls) == call_count
print("16. Roll helper: задание, сортировка списков и кэш результата — ок")


class BlockingRollHelperClient(RollHelperClient):
    def __init__(self):
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()

    def riven_auctions(self, weapon, positives=None, negative=""):
        self.entered.set()
        self.release.wait(2)
        return super().riven_auctions(weapon, positives, negative)


blocking_client = BlockingRollHelperClient()
helper_book._client = blocking_client
helper_book._weapon_data["slow"] = {"slug": "slow", "rivenType": "pistol"}
slow = helper_book.roll_helper_start({"weapon": "slow"})
assert blocking_client.entered.wait(1), "Запрос анализа не запустился"
helper_book.roll_helper_cancel(slow["id"])
blocking_client.release.set()
time.sleep(0.05)
assert len(blocking_client.calls) == 1, blocking_client.calls
assert not helper_book.roll_helper_status(slow["id"])["running"]
print("17. Roll helper: явная отмена останавливает очередь после текущего запроса — ок")


class RecoveringRollHelperClient(RollHelperClient):
    def __init__(self):
        super().__init__()
        self.limited = True
        self.attempts = 0

    def riven_auctions(self, weapon, positives=None, negative=""):
        self.attempts += 1
        if self.limited:
            self.limited = False
            raise MarketRateLimitError("Маркет ответил 429")
        return super().riven_auctions(weapon, positives, negative)


def wait_helper(book, job_id):
    for _ in range(200):
        status = book.roll_helper_status(job_id)
        if not status["running"]:
            return status
        time.sleep(0.01)
    raise AssertionError("Анализ не завершился")


with patch("rivens.ROLL_HELPER_RETRY_SECONDS", (0.01, 0.01, 0.01)):
    recovering_client = RecoveringRollHelperClient()
    helper_book._client = recovering_client
    helper_book._weapon_data["retry"] = {"slug": "retry", "rivenType": "pistol"}
    retrying = helper_book.roll_helper_start({"weapon": "retry"})
    recovered = wait_helper(helper_book, retrying["id"])
    assert recovered["doneCount"] == 5 and not recovered["error"], recovered
    assert recovering_client.attempts == 2, recovering_client.attempts
print("18. Roll helper: временный 429 повторяется и не обрывает анализ — ок")


class LimitedRollHelperClient(RollHelperClient):
    def riven_auctions(self, weapon, positives=None, negative=""):
        self.calls.append((weapon, positives, negative))
        raise MarketRateLimitError("Маркет ответил 429")


with patch("rivens.ROLL_HELPER_RETRY_SECONDS", (0.01, 0.01, 0.01)):
    limited_client = LimitedRollHelperClient()
    helper_book._client = limited_client
    helper_book._weapon_data["limited"] = {"slug": "limited", "rivenType": "pistol"}
    limited = helper_book.roll_helper_start({"weapon": "limited"})
    stopped = wait_helper(helper_book, limited["id"])
    assert stopped["doneCount"] == 0 and stopped["error"] == "Маркет ответил 429", stopped
    assert len(limited_client.calls) == 4, limited_client.calls
print("19. Roll helper: постоянный 429 завершается понятным финальным статусом — ок")


class SparseRollHelperClient(RollHelperClient):
    def riven_auctions(self, weapon, positives=None, negative=""):
        self.calls.append((weapon, positives, negative))
        if not positives and not negative:
            return [helper_auction(f"filler-{index}", 10, positives=("x", "y", "z"), negative="n") for index in range(100)]
        slug = positives[0] if positives else negative
        if (positives == ["a"]) or (not positives and slug == "c"):
            return []
        price = 200 if positives else 80
        return [helper_auction(
            f"direct-{slug}-{bool(positives)}",
            price,
            positives=(slug, "x", "y") if positives else ("x", "y", "z"),
            negative="n" if positives else slug,
        )]


sparse_client = SparseRollHelperClient()
helper_book._client = sparse_client
helper_book._weapon_data["sparse"] = {"slug": "sparse", "rivenType": "pistol"}
sparse = helper_book.roll_helper_start({"weapon": "sparse"})
sparse_status = wait_helper(helper_book, sparse["id"])
assert len(sparse_client.calls) == 5, sparse_client.calls
assert [row["slug"] for row in sparse_status["positives"]] == ["b"], sparse_status
assert [row["slug"] for row in sparse_status["negatives"]] == ["a"], sparse_status
print("20. Roll helper: прямые пустые ответы скрываются, каждый ответ обогащает все статы — ок")


class CoverageClient:
    def __init__(self):
        self.calls = []

    def riven_auctions(self, weapon, positives=None, negative=""):
        self.calls.append((weapon, positives, negative))
        if weapon == "small" and not positives and not negative:
            return [
                helper_auction("fodder-1", 10, positives=("x", "y"), negative=""),
                helper_auction("fodder-2", 11, positives=("x", "y"), negative=""),
                helper_auction("fodder-3", 12, positives=("x", "y"), negative=""),
                helper_auction("small-roll", 100, positives=("a", "b", "c"), negative="n"),
            ]
        if weapon == "small":
            raise AssertionError("Полная широкая выдача не требует дополнительных запросов")
        if not positives and not negative:
            return [helper_auction(f"cap-{index}", 10, positives=("x", "y"), negative="") for index in range(100)]
        return []


coverage_client = CoverageClient()
helper_book._client = coverage_client
small_book = helper_book._book("small", [row(("a", "b", "c"), "n")])
assert len(small_book) == 4 and len(coverage_client.calls) == 1, coverage_client.calls
coverage_client.calls.clear()
helper_book._book("capped", [row(("a", "b", "c"), "n")])
assert len(coverage_client.calls) == 5, coverage_client.calls
assert not any(positives == ["a", "b", "c"] for _weapon, positives, _negative in coverage_client.calls), coverage_client.calls
coverage_client.calls.clear()
helper_book._book("plain", [row(("a", "b"), "", roll_kind=False)])
assert len(coverage_client.calls) == 1, coverage_client.calls
print("21. Оценка: полные выдачи покрывают подзапросы, не-3+1 требует один запрос — ок")

helper_book._inbox = Inbox()
helper_book._mine["auction"] = {
    "id": "auction",
    "weapon": "Test",
    "image": "",
    "roll": "Test Roll",
    "positives": ["a", "b", "c"],
    "positiveSlugs": ["a", "b", "c"],
    "negative": "n",
    "negativeSlug": "n",
    "attributes": [],
    "mastery": 8,
    "rank": 0,
    "rerolls": 0,
    "maxRank": False,
    "polarity": "madurai",
    "price": 100,
    "note": "",
    "minimalReputation": 0,
    "private": False,
    "visible": True,
    "rollKind": True,
    "weaponSlug": "small",
}
valuation = helper_book.valuation_start("token", {"id": "auction", "source": "price"})
valuation_status = wait_helper(helper_book, valuation["id"])
assert valuation_status["status"] == "done", valuation_status
assert valuation_status["origin"]["type"] == "price" and valuation_status["origin"]["auctionId"] == "auction"
notes = helper_book._inbox.list()
assert notes and notes[0]["href"] == f"/rivens?task={valuation['id']}", notes
print("22. Оценка: фоновая задача, источник возврата и уведомление — ок")


class RefreshRollHelperClient(RollHelperClient):
    def riven_auctions(self, weapon, positives=None, negative=""):
        if positives == ["b"]:
            self.calls.append((weapon, positives, negative))
            return [helper_auction("fresh-b", 1000, positives=("b", "x", "y"), negative="n")]
        if not positives and negative == "a":
            self.calls.append((weapon, positives, negative))
            return []
        return super().riven_auctions(weapon, positives, negative)


refresh_client = RefreshRollHelperClient()
helper_book._client = refresh_client
helper_book._weapon_data["refresh"] = {"slug": "refresh", "rivenType": "pistol"}
batch = helper_book.roll_helper_start({"weapon": "refresh"})
batch_status = wait_helper(helper_book, batch["id"])
assert batch_status["positives"][0]["median"] == 200
refreshed = helper_book.roll_helper_refresh({"weapon": "refresh", "kind": "positive", "slug": "b"})
assert refreshed["ok"] and refreshed["positives"][0]["median"] == 1000, refreshed
old_batch = helper_book.task_status(batch["id"])
assert old_batch["positives"][0]["median"] == 1000, old_batch
removed = helper_book.roll_helper_refresh({"weapon": "refresh", "kind": "negative", "slug": "a"})
assert removed["ok"] and not any(row["slug"] == "a" for row in removed["negatives"]), removed
old_batch = helper_book.task_status(batch["id"])
assert not any(row["slug"] == "a" for row in old_batch["negatives"]), old_batch
print("23. Roll helper: прямой refresh сортирует списки и обновляет старую batch-задачу — ок")

assert len(SPLICED_STATS) == 18
assert sum(len(recipes) for recipes in SPLICED_RECIPES.values()) == 22
assert SPLICED_RECIPES["weak_point_damage"] == (
    ("base_damage_/_melee_damage", "zoom"),
    ("base_damage_/_melee_damage", "multishot"),
)
print("24. Полный справочник: 18 комбинированных статов и 22 рецепта — ок")

spliced_model = model({"+blast": 0.5, "+reload_speed": 0.25, "+zoom": 0.25}, support=30)
with patch("rivens._fit_premiums", return_value=spliced_model):
    spliced_quote = quote_info(row(("blast", "reload_speed", "zoom"), "n"), fodder())
assert spliced_quote["kind"] == "roll" and spliced_quote["estimate"] > 11, spliced_quote
weak_spliced_model = model({"+blast": 0.1, "+reload_speed": 0.1, "+zoom": 0.1})
with patch("rivens._fit_premiums", return_value=weak_spliced_model):
    weak_spliced_quote = quote_info(row(("blast", "reload_speed", "zoom"), "n"), fodder())
assert weak_spliced_quote["kind"] == "fodder", weak_spliced_quote
print("25. Сильный spliced-стат требует ещё два приемлемых, слабый не спасает ролл — ок")

invalid = quote_info(row(("blast", "viral", "x"), "n"), fodder())
assert invalid["estimate"] is None and "больше одной комбинированной" in invalid["explanation"][0]
invalid_auction = helper_auction("invalid-spliced", 100, positives=("blast", "viral", "x"), negative="n")
assert _offer(invalid_auction) is None
book._attribute_data["blast"] = {**attribute("percent"), "positiveOnly": True}
book._attribute_data["viral"] = {**attribute("percent"), "positiveOnly": True}
invalid_payload = {
    "weapon": "test",
    "attributes": [
        {"slug": "blast", "value": 10, "positive": True},
        {"slug": "viral", "value": 10, "positive": True},
        {"slug": "impact_damage", "value": 10, "positive": False},
    ],
    "name": _riven_names(["blast", "viral"], book._attribute_data)[0],
}
assert "только одна комбинированная" in book._prepare_stats(invalid_payload)["error"]
print("26. Два spliced-стата отклоняются в оценке, обучении и форме — ок")

valuation_row = {"rollKind": True, "weaponSlug": "test", "positiveSlugs": ["x", "y", "z"], "negativeSlug": "n"}
with patch.object(helper_book, "_new_quote_row", return_value=valuation_row), patch.object(helper_book, "_enqueue_task", return_value={"id": 999}) as enqueue:
    helper_book.valuation_start("token", {"source": "reroll-quote", "draft": {"name": "Test"}})
assert enqueue.call_args.args[1]["type"] == "reroll-quote", enqueue.call_args
print("27. Фоновая оценка сохраняет источник Ролл кост — ок")

print("все проверки оценки разломов прошли")
