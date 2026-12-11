"""Свои моды разлома с прямой продажей и оценка выкупа."""

from __future__ import annotations

import itertools
import math
import threading
import time

from market import MarketClient, MarketError, set_lane

MAX_RANK = 8
RANK_PLATINUM = 16
VALUABLE_STAT = math.log(1.25)
ACCEPTABLE_STAT = math.log(1.05)
MIN_STAT_SUPPORT = 3
ONLINE = {"online", "ingame"}
BOOK_SECONDS = 90
REFRESH_SECONDS = 150
POLARITIES = {"madurai", "naramon", "vazarin", "zenurik", "unairu", "penjaga", "umbra"}


class RivenBook:
    def __init__(self, client: MarketClient) -> None:
        self._client = client
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._token: str | None = None
        self._weapons: dict[str, str] = {}
        self._images: dict[str, str] = {}
        self._stats: dict[str, str] = {}
        self._weapon_data: dict[str, dict] = {}
        self._attribute_data: dict[str, dict] = {}
        self._books: dict[tuple, tuple[float, list[Offer]]] = {}
        self._searches: dict[tuple, tuple[float, list]] = {}
        self._mine: dict[str, dict] = {}
        self._rows: list[dict] | None = None
        self._loaded_at = 0.0
        self._error = ""
        self._warm_done = 0
        self._warm_total = 3
        threading.Thread(target=self._loop, name="rivens", daemon=True).start()

    def set_token(self, token: str) -> None:
        with self._lock:
            if token == self._token:
                return
            self._token = token
            self._rows = None
            self._mine = {}
            self._error = ""
            self._loaded_at = 0.0
            self._warm_done = 0
        self._wake.set()

    def progress(self) -> dict:
        with self._lock:
            loaded = self._rows is not None
            done_count = min(self._warm_done, self._warm_total)
            if loaded:
                stage = "done"
            elif self._warm_done < 2:
                stage = "dictionaries"
            else:
                stage = "auctions"
            return {
                "done": loaded or bool(self._error),
                "loaded": loaded,
                "stage": stage,
                "total": self._warm_total,
                "doneCount": done_count,
                "auctionsTotal": max(0, self._warm_total - 2),
                "auctionsDone": max(0, done_count - 2),
                "error": "" if loaded else self._error,
            }

    def snapshot(self, token: str) -> dict:
        self.set_token(token)
        with self._lock:
            if self._rows is None:
                return {"rows": [], "error": self._error, "warming": True}
            return {"rows": [_public(row) for row in self._rows], "error": "", "warming": False}

    def options(self) -> dict:
        try:
            self._ensure_names()
        except MarketError as exc:
            return {"error": str(exc)}
        with self._lock:
            weapons = sorted(self._weapon_data.values(), key=lambda row: row["name"].casefold())
            attributes = sorted(self._attribute_data.values(), key=lambda row: row["name"].casefold())
            return {
                "weapons": [dict(row) for row in weapons],
                "attributes": [dict(row) for row in attributes],
                "polarities": sorted(POLARITIES),
            }

    def create(self, token: str, payload: dict, replace_id: str = "") -> dict:
        if replace_id:
            replaced = self._known(token, replace_id)
            if isinstance(replaced, str):
                return {"error": replaced}
        prepared = self._prepare_stats(payload)
        if isinstance(prepared, dict):
            return prepared
        weapon, stats, attributes = prepared
        name = payload.get("name")
        names = _riven_names([stat["url_name"] for stat in stats if stat["positive"]], attributes)
        if name not in names:
            return {"error": "Выберите название из предложенных вариантов"}
        mastery = _integer(payload.get("mastery"), 8, 16)
        rank = _integer(payload.get("rank"), 0, MAX_RANK)
        rolls = _integer(payload.get("rerolls"), 0, 1000000)
        price = _integer(payload.get("price"), 1, 1000000)
        polarity = payload.get("polarity")
        if mastery is None:
            return {"error": "Уровень мастерства — целое число от 8 до 16"}
        if rank is None:
            return {"error": "Ранг мода — целое число от 0 до 8"}
        if rolls is None:
            return {"error": "Рероллы — целое неотрицательное число"}
        if price is None:
            return {"error": "Цена — целое число от 1"}
        if not isinstance(polarity, str) or polarity not in POLARITIES:
            return {"error": "Выберите полярность"}
        body = {
            "note": "",
            "starting_price": price,
            "buyout_price": price,
            "minimal_reputation": 0,
            "minimal_increment": 1,
            "private": False,
            "item": {
                "attributes": stats,
                "name": name,
                "mastery_level": mastery,
                "re_rolls": rolls,
                "weapon_url_name": weapon["slug"],
                "polarity": polarity,
                "mod_rank": rank,
                "type": "riven",
            },
        }
        try:
            self._client.create_auction(token, body)
        except MarketError as exc:
            return {"error": str(exc)}
        warning = ""
        if replace_id:
            try:
                self._client.close_auction(token, replace_id)
            except MarketError as exc:
                warning = f"Новый ордер создан, но старый закрыть не удалось: {exc}"
        self._load(token)
        result = {"ok": True}
        if warning:
            result["warning"] = warning
        return result

    def _prepare_stats(self, payload: dict) -> tuple | dict:
        try:
            self._ensure_names()
        except MarketError as exc:
            return {"error": str(exc)}
        weapon_slug = payload.get("weapon")
        with self._lock:
            weapon = self._weapon_data.get(weapon_slug) if isinstance(weapon_slug, str) else None
            attributes = dict(self._attribute_data)
        if weapon is None:
            return {"error": "Выберите оружие из списка"}

        raw_stats = payload.get("attributes")
        if not isinstance(raw_stats, list) or not 2 <= len(raw_stats) <= 4:
            return {"error": "Нужны две или три положительные характеристики и не более одной отрицательной"}
        stats = []
        seen = set()
        positive_count = 0
        negative_count = 0
        for raw in raw_stats:
            if not isinstance(raw, dict) or not isinstance(raw.get("positive"), bool):
                return {"error": "Характеристики заполнены неверно"}
            slug = raw.get("slug")
            stat = attributes.get(slug) if isinstance(slug, str) else None
            if stat is None or slug in seen:
                return {"error": "Характеристики должны быть из списка и не повторяться"}
            seen.add(slug)
            positive = raw["positive"]
            if positive:
                positive_count += 1
                if stat["negativeOnly"]:
                    return {"error": f"«{stat['name']}» бывает только отрицательной характеристикой"}
            else:
                negative_count += 1
                if stat["positiveOnly"]:
                    return {"error": f"«{stat['name']}» бывает только положительной характеристикой"}
            if stat["exclusiveTo"] and weapon["rivenType"] not in stat["exclusiveTo"]:
                return {"error": f"«{stat['name']}» несовместима с этим оружием"}
            value = raw.get("value")
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value == 0:
                return {"error": f"Укажите ненулевое значение для «{stat['name']}»"}
            magnitude = abs(value)
            if stat["unit"] == "multiply":
                value = magnitude
            else:
                value = -magnitude if positive == stat["positiveIsNegative"] else magnitude
            stats.append({"positive": positive, "value": value, "url_name": slug})
        if positive_count not in (2, 3) or negative_count > 1 or negative_count != len(stats) - positive_count:
            return {"error": "Нужны две или три положительные характеристики и не более одной отрицательной"}
        return weapon, stats, attributes

    def quote_new(self, token: str, payload: dict) -> dict:
        prepared = self._prepare_stats(payload)
        if isinstance(prepared, dict):
            return prepared
        weapon, stats, attributes = prepared
        rank = _integer(payload.get("rank"), 0, MAX_RANK)
        if rank is None:
            return {"error": "Ранг мода — целое число от 0 до 8"}
        row = {
            "id": "",
            "weaponSlug": weapon["slug"],
            "positives": [attributes[stat["url_name"]]["name"] for stat in stats if stat["positive"]],
            "positiveSlugs": [stat["url_name"] for stat in stats if stat["positive"]],
            "negative": next((attributes[stat["url_name"]]["name"] for stat in stats if not stat["positive"]), ""),
            "negativeSlug": next((stat["url_name"] for stat in stats if not stat["positive"]), ""),
            "maxRank": rank == MAX_RANK,
            "rollKind": sum(stat["positive"] for stat in stats) == 3 and any(not stat["positive"] for stat in stats),
        }
        try:
            book = self._book(row["weaponSlug"], [row])
        except MarketError as exc:
            return {"error": str(exc)}
        return quote_info(row, book)

    def quote_one(self, token: str, auction_id: str) -> dict:
        row = self._remembered(auction_id)
        if row is None:
            self.set_token(token)
            self._wake.set()
            return {"error": "Данные ещё загружаются, попробуйте через пару секунд"}
        try:
            book = self._book(row["weaponSlug"], [row])
        except MarketError as exc:
            return {"error": str(exc)}
        return quote_info(row, book)

    def update_price(self, token: str, auction_id: str, price: object) -> dict:
        if isinstance(price, bool) or not isinstance(price, int) or price < 1:
            return {"error": "Цена — целое число от 1"}
        row = self._known(token, auction_id)
        if isinstance(row, str):
            return {"error": row}
        try:
            self._client.update_auction(token, auction_id, {
                "buyout_price": price,
                "starting_price": price,
                "note": row["note"],
                "minimal_reputation": row["minimalReputation"],
                "private": row["private"],
                "visible": row["visible"],
            })
        except MarketError as exc:
            self._stale()
            return {"error": str(exc)}
        with self._lock:
            current = self._mine.get(auction_id)
            if current:
                current["price"] = price
        return {"ok": True, "price": price}

    def remove(self, token: str, auction_id: str) -> dict:
        row = self._known(token, auction_id)
        if isinstance(row, str):
            return {"error": row}
        try:
            self._client.close_auction(token, auction_id)
        except MarketError as exc:
            self._stale()
            return {"error": str(exc)}
        with self._lock:
            self._mine.pop(auction_id, None)
            if self._rows is not None:
                self._rows = [row for row in self._rows if row["id"] != auction_id]
        return {"ok": True}

    def _known(self, token: str, auction_id: str) -> dict | str:
        row = self._remembered(auction_id)
        if row is None:
            self.set_token(token)
            self._wake.set()
            return "Данные ещё загружаются, попробуйте через пару секунд"
        return row

    def _stale(self) -> None:
        """Мутация уперлась в маркет — кэш невалиден, тянем свежий в фоне."""
        with self._lock:
            self._loaded_at = 0.0
        self._wake.set()

    def _loop(self) -> None:
        set_lane("rivens")
        while True:
            with self._lock:
                token = self._token
                fresh = token is not None and self._rows is not None and time.monotonic() - self._loaded_at < REFRESH_SECONDS
            if token and not fresh:
                self._load(token)
                continue
            self._wake.wait(timeout=1.0)
            self._wake.clear()

    def _load(self, token: str) -> None:
        with self._lock:
            self._warm_done = 2 if (self._weapons and self._stats) else 0
            self._warm_total = 3
        try:
            self._ensure_names()
            with self._lock:
                self._warm_done = 2
            auctions = self._client.my_auctions(token)
            with self._lock:
                self._warm_total = len(auctions) + 2
            rows = []
            done = 2
            for auction in auctions:
                done += 1
                with self._lock:
                    self._warm_done = done
                if auction.get("closed") is True:
                    continue
                item = auction.get("item") if isinstance(auction.get("item"), dict) else {}
                if item.get("type") != "riven" or auction.get("is_direct_sell") is not True:
                    continue
                if not isinstance(auction.get("buyout_price"), int):
                    continue
                rows.append(self._row(auction, item))
            rows.sort(key=lambda row: (row["weapon"], row["roll"]))
            with self._lock:
                self._mine = {row["id"]: row for row in rows}
                self._rows = rows
                self._loaded_at = time.monotonic()
                self._error = ""
                self._warm_done = self._warm_total
        except MarketError as exc:
            with self._lock:
                self._error = str(exc)

    def _book(self, weapon: str, rows: list[dict]) -> list[Offer]:
        now = time.monotonic()
        signature = tuple(sorted(
            (tuple(sorted(row["positiveSlugs"])), row["negativeSlug"])
            for row in rows
        ))
        key = (weapon, signature)
        with self._lock:
            cached = self._books.get(key)
            if cached and now - cached[0] < BOOK_SECONDS:
                return cached[1]
        found: dict[str, Offer] = {}
        for positives, negative in _queries(rows):
            for auction in self._search(weapon, positives, negative):
                offer = _offer(auction)
                if offer:
                    found[offer.id] = offer
        offers = list(found.values())
        with self._lock:
            self._books[key] = (time.monotonic(), offers)
        return offers

    def _search(self, weapon: str, positives: list[str], negative: str) -> list:
        key = (weapon, tuple(positives), negative)
        now = time.monotonic()
        with self._lock:
            cached = self._searches.get(key)
            if cached and now - cached[0] < BOOK_SECONDS:
                return cached[1]
        auctions = self._client.riven_auctions(weapon, positives or None, negative)
        with self._lock:
            self._searches[key] = (time.monotonic(), auctions)
        return auctions

    def _row(self, auction: dict, item: dict) -> dict:
        positives = []
        positive_slugs = []
        attributes = []
        negative = ""
        negative_slug = ""
        for stat in item.get("attributes") or []:
            if not isinstance(stat, dict):
                continue
            slug = str(stat.get("url_name") or "")
            if not slug:
                continue
            name = self._stats.get(slug, slug)
            value = stat.get("value")
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
                attributes.append({"slug": slug, "value": value, "positive": stat.get("positive") is not False})
            if stat.get("positive") is False:
                negative = name
                negative_slug = slug
            else:
                positives.append(name)
                positive_slugs.append(slug)
        rank = item.get("mod_rank")
        rank = rank if isinstance(rank, int) else 0
        rank = min(MAX_RANK, max(0, rank))
        weapon_slug = str(item.get("weapon_url_name") or "")
        note = auction.get("note_raw")
        if not isinstance(note, str):
            note = auction.get("note") if isinstance(auction.get("note"), str) else ""
        reputation = auction.get("minimal_reputation")
        reputation = reputation if isinstance(reputation, int) and reputation >= 0 else 0
        mastery = item.get("mastery_level")
        mastery = mastery if isinstance(mastery, int) and 8 <= mastery <= 16 else 8
        rerolls = item.get("re_rolls")
        rerolls = rerolls if isinstance(rerolls, int) and rerolls >= 0 else 0
        return {
            "id": str(auction.get("id") or ""),
            "weapon": self._weapons.get(weapon_slug, weapon_slug),
            "image": self._images.get(weapon_slug, ""),
            "weaponSlug": weapon_slug,
            "roll": str(item.get("name") or ""),
            "positives": positives,
            "positiveSlugs": positive_slugs,
            "negative": negative,
            "negativeSlug": negative_slug,
            "attributes": attributes,
            "mastery": mastery,
            "rank": rank,
            "rerolls": rerolls,
            "maxRank": rank == MAX_RANK,
            "polarity": str(item.get("polarity") or "").lower(),
            "price": auction.get("buyout_price"),
            "note": note,
            "minimalReputation": reputation,
            "private": auction.get("private") is True,
            "visible": auction.get("visible") is not False,
            "rollKind": len(positive_slugs) == 3 and bool(negative_slug),
        }

    def _remembered(self, auction_id: str) -> dict | None:
        with self._lock:
            row = self._mine.get(auction_id)
            return dict(row) if row else None

    def _ensure_names(self) -> None:
        with self._lock:
            if self._weapons and self._stats:
                return
        weapons = self._client.riven_weapons()
        attributes = self._client.riven_attributes()
        with self._lock:
            for weapon in weapons:
                slug = str(weapon.get("slug") or "")
                if slug:
                    name = _ru_name(weapon) or slug
                    self._weapons[slug] = name
                    self._images[slug] = _picture(weapon)
                    self._weapon_data[slug] = {
                        "slug": slug,
                        "name": name,
                        "rivenType": str(weapon.get("rivenType") or ""),
                    }
            for stat in attributes:
                slug = str(stat.get("slug") or "")
                if slug:
                    self._stats[slug] = _ru_name(stat) or slug
                    exclusive = stat.get("exclusiveTo")
                    self._attribute_data[slug] = {
                        "slug": slug,
                        "name": self._stats[slug],
                        "prefix": str(stat.get("prefix") or ""),
                        "suffix": str(stat.get("suffix") or ""),
                        "unit": str(stat.get("unit") or ""),
                        "exclusiveTo": exclusive if isinstance(exclusive, list) else [],
                        "positiveOnly": stat.get("positiveOnly") is True,
                        "negativeOnly": stat.get("negativeOnly") is True,
                        "positiveIsNegative": stat.get("positiveIsNegative") is True,
                    }


def _integer(value: object, minimum: int, maximum: int) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        return None
    return value


def _riven_names(slugs: list[str], attributes: dict[str, dict]) -> list[str]:
    names = []
    for core, last in itertools.permutations(slugs, 2):
        core_name = attributes[core]["prefix"]
        suffix = attributes[last]["suffix"]
        if not core_name or not suffix:
            continue
        prefixes = [slug for slug in slugs if slug not in (core, last)]
        if prefixes:
            for prefix in prefixes:
                name = attributes[prefix]["prefix"]
                if name:
                    names.append(f"{name.capitalize()}-{core_name.capitalize()}{suffix.lower()}")
        else:
            names.append(f"{core_name.capitalize()}{suffix.lower()}")
    return names


class Offer:
    def __init__(self, offer_id: str, price: int, online: bool, positives: frozenset[str], negative: str) -> None:
        self.id = offer_id
        self.price = price
        self.online = online
        self.positives = positives
        self.negative = negative

    @property
    def roll(self) -> bool:
        return len(self.positives) == 3 and bool(self.negative)


def quote(row: dict, book: list[Offer]) -> tuple[int | None, str]:
    result = quote_info(row, book)
    return result["estimate"], result["kind"]


def quote_info(row: dict, book: list[Offer]) -> dict:
    others = [offer for offer in book if offer.id != row["id"]]
    bonus = RANK_PLATINUM if row["maxRank"] else 0
    fodder = [offer for offer in others if not offer.roll]
    fodder_prices = _sample(fodder)
    if not fodder_prices:
        return {
            "estimate": None,
            "kind": "",
            "low": None,
            "high": None,
            "confidence": "low",
            "explanation": ["Недостаточно предложений модов под реролл для определения базы оружия."],
        }

    floor = _percentile(fodder_prices, 0.25)
    base = _round(floor)
    if not row["rollKind"]:
        return _fodder_result(fodder_prices, bonus)

    wanted = frozenset(row["positiveSlugs"])
    negative = row["negativeSlug"]
    rolls = [offer for offer in others if offer.roll]
    model = _fit_premiums(rolls, floor)
    quality_error = _quality_error(model, wanted, negative)
    if quality_error:
        return _fodder_result(fodder_prices, bonus, quality_error)

    exact_prices = _prices([offer for offer in rolls if _same(offer, wanted, negative)])
    premium, contributions, coverage = _model_prediction(model, wanted, negative)
    model_price = max(floor, floor * math.exp(max(-20.0, min(20.0, premium))))

    exact_weight = len(exact_prices) / (len(exact_prices) + 8) if exact_prices else 0.0
    blended = model_price
    if exact_prices:
        exact_price = _percentile(exact_prices, 0.35)
        blended = math.exp((1 - exact_weight) * math.log(model_price) + exact_weight * math.log(exact_price))
    blended = max(floor, blended)

    model_spread = model["spread"] if model else 0.8
    exact_spread = 0.8
    if len(exact_prices) >= 2:
        logarithms = [math.log(price) for price in exact_prices]
        exact_spread = max(0.08, _percentile(logarithms, 0.75) - _percentile(logarithms, 0.25))
    spread = (1 - exact_weight) * model_spread + exact_weight * exact_spread

    if len(exact_prices) >= 8 and exact_spread < 0.6:
        confidence = "high"
    elif model and model["count"] >= 30 and coverage >= 0.75 and model["spread"] < 0.45:
        confidence = "high"
    elif (len(exact_prices) >= 3 and exact_spread < 0.9) or (model and model["count"] >= 12 and coverage >= 0.5):
        confidence = "medium"
    else:
        confidence = "low"
    if confidence == "low":
        spread = max(spread, 0.5)
    spread = max(0.12, min(1.5, spread))

    estimate = _round(blended) + bonus
    low = _round(max(floor, blended * math.exp(-spread))) + bonus
    high = max(estimate, _round(blended * math.exp(spread)) + bonus)
    explanation = [f"База переролла: {base} п."]
    explanation.extend(_contribution_text(row, contributions))
    if exact_prices:
        explanation.append(f"Точных аналогов: {len(exact_prices)}, их вес: {_round(exact_weight * 100)}%.")
    elif not contributions:
        explanation.append("Вклад характеристик не подтверждён данными — использована база переролла.")
    if not any(key == "-" + negative for key, _ in contributions):
        explanation.append("Влияние минуса не подтверждено сопоставимыми предложениями — оставлено нейтральным.")
    if bonus:
        explanation.append(f"Ранг 8: +{bonus} п. за эндо.")
    return {
        "estimate": estimate,
        "kind": "roll" if _round(blended) > base else "fodder",
        "low": low,
        "high": high,
        "confidence": confidence,
        "explanation": explanation,
    }


def _fodder_result(prices: list[int], bonus: int, reason: str = "") -> dict:
    floor = _percentile(prices, 0.25)
    base = _round(floor)
    confidence = "high" if len(prices) >= 12 else "medium" if len(prices) >= 4 else "low"
    low = _round(_percentile(prices, 0.10)) + bonus
    high = max(base, _round(_percentile(prices, 0.50))) + bonus
    explanation = [f"База переролла: {base} п.", reason or f"Предложений модов под реролл: {len(prices)}."]
    if bonus:
        explanation.append(f"Ранг 8: +{bonus} п. за эндо.")
    return {
        "estimate": base + bonus,
        "kind": "fodder",
        "low": low,
        "high": high,
        "confidence": confidence,
        "explanation": explanation,
    }


def _quality_error(model: dict | None, positives: frozenset[str], negative: str) -> str:
    if not model:
        return "Недостаточно данных для подтверждения ценного набора; минус не компенсирует неизвестные плюсы."
    coefficients = model["coefficients"]
    support = model["support"]
    peak = max(
        (
            value
            for key, value in coefficients.items()
            if key.startswith("+") and support.get(key, 0) >= MIN_STAT_SUPPORT
        ),
        default=0.0,
    )
    strong_floor = max(VALUABLE_STAT, peak * 0.55)
    acceptable_floor = max(ACCEPTABLE_STAT, peak / 3)
    strong = 0
    acceptable = 0
    for slug in positives:
        key = "+" + slug
        if support.get(key, 0) < MIN_STAT_SUPPORT:
            continue
        value = coefficients.get(key, 0.0)
        if value >= acceptable_floor:
            acceptable += 1
        if value >= strong_floor:
            strong += 1
    if strong < 2 or acceptable < 3:
        return (
            f"Сильных плюсов: {strong} из 3, приемлемых: {acceptable} из 3. "
            "Нужны два сильных и третий приемлемый; минус не компенсирует слабый набор."
        )
    negative_key = "+" + negative
    if support.get(negative_key, 0) >= MIN_STAT_SUPPORT and coefficients.get(negative_key, 0.0) >= strong_floor:
        return "Минус по дорогому для этого оружия стату портит ценный ролл."
    return ""


def _fit_premiums(offers: list[Offer], floor: float) -> dict | None:
    offers = [offer for offer in offers if offer.price != 1]
    if len(offers) < 4 or floor <= 0:
        return None

    pair_counts: dict[str, int] = {}
    for offer in offers:
        for key in _pair_keys(offer.positives):
            pair_counts[key] = pair_counts.get(key, 0) + 1
    pairs = {key for key, count in pair_counts.items() if count >= 4}
    keys = sorted({key for offer in offers for key in _feature_keys(offer.positives, pairs)})
    if not keys:
        return None

    indexes = {key: index for index, key in enumerate(keys)}
    columns = [[] for _ in keys]
    targets = []
    for index, offer in enumerate(offers):
        for key in _feature_keys(offer.positives, pairs):
            columns[indexes[key]].append(index)
        targets.append(math.log(max(1, offer.price) / floor))

    coefficients = [0.0] * len(keys)
    predictions = [0.0] * len(offers)
    weights = [1.0] * len(offers)
    for iteration in range(24):
        largest_change = 0.0
        for feature, column in enumerate(columns):
            old = coefficients[feature]
            numerator = 0.0
            denominator = 12.0 if keys[feature].startswith("=") else 6.0
            for index in column:
                weight = weights[index]
                numerator += weight * (targets[index] - predictions[index] + old)
                denominator += weight
            value = numerator / denominator
            change = value - old
            if change:
                coefficients[feature] = value
                largest_change = max(largest_change, abs(change))
                for index in column:
                    predictions[index] += change
        residuals = [target - prediction for target, prediction in zip(targets, predictions)]
        scale = max(0.2, 1.4826 * _percentile(sorted(abs(value) for value in residuals), 0.5))
        cutoff = 1.345 * scale
        weights = [min(1.0, cutoff / abs(value)) if value else 1.0 for value in residuals]
        if iteration >= 5 and largest_change < 0.0001:
            break

    residuals = [target - prediction for target, prediction in zip(targets, predictions)]
    spread = max(0.15, 1.4826 * _percentile(sorted(abs(value) for value in residuals), 0.5))
    return {
        "coefficients": dict(zip(keys, coefficients)),
        "negativeCoefficients": _negative_premiums(offers),
        "support": {key: len(column) for key, column in zip(keys, columns)},
        "count": len(offers),
        "spread": spread,
    }


def _negative_premiums(offers: list[Offer]) -> dict[str, float]:
    groups: dict[frozenset[str], list[Offer]] = {}
    for offer in offers:
        groups.setdefault(offer.positives, []).append(offer)
    samples: dict[str, list[float]] = {}
    for group in groups.values():
        if len({offer.negative for offer in group}) < 2:
            continue
        logarithms = sorted(math.log(offer.price) for offer in group)
        center = _percentile(logarithms, 0.5)
        for offer in group:
            samples.setdefault(offer.negative, []).append(math.log(offer.price) - center)
    premiums = {}
    for negative, values in samples.items():
        center = _percentile(sorted(values), 0.5)
        weight = len(values) / (len(values) + 4)
        premiums[negative] = center * weight
    return premiums


def _model_prediction(model: dict | None, positives: frozenset[str], negative: str) -> tuple[float, list[tuple[str, float]], float]:
    if not model:
        return 0.0, [], 0.0
    coefficients = model["coefficients"]
    main = _main_keys(positives)
    keys = main + _pair_keys(positives)
    contributions = [(key, coefficients[key]) for key in keys if key in coefficients]
    if negative in model["negativeCoefficients"]:
        contributions.append(("-" + negative, model["negativeCoefficients"][negative]))
    known = sum(key in coefficients for key in main)
    return sum(value for _, value in contributions), contributions, known / len(main)


def _main_keys(positives: frozenset[str]) -> list[str]:
    return ["+" + slug for slug in sorted(positives)]


def _pair_keys(positives: frozenset[str]) -> list[str]:
    return ["=" + left + "|" + right for left, right in itertools.combinations(sorted(positives), 2)]


def _feature_keys(positives: frozenset[str], pairs: set[str]) -> list[str]:
    return _main_keys(positives) + [key for key in _pair_keys(positives) if key in pairs]


def _contribution_text(row: dict, contributions: list[tuple[str, float]]) -> list[str]:
    names = dict(zip(row.get("positiveSlugs", []), row.get("positives", [])))
    if row.get("negativeSlug"):
        names[row["negativeSlug"]] = row.get("negative") or row["negativeSlug"]
    lines = []
    significant = [item for item in contributions if abs(item[1]) >= 0.03]
    selected = sorted((item for item in significant if not item[0].startswith("-")), key=lambda item: abs(item[1]), reverse=True)[:2]
    selected.extend(sorted((item for item in significant if item[0].startswith("-")), key=lambda item: abs(item[1]), reverse=True)[:1])
    for key, value in selected:
        percent = _round((math.exp(value) - 1) * 100)
        if key.startswith("="):
            left, right = key[1:].split("|", 1)
            label = f"Сочетание «{names.get(left, left)} + {names.get(right, right)}»"
        else:
            slug = key[1:]
            label = f"«{names.get(slug, slug)}»"
            if key.startswith("-"):
                label = "Негатив " + label
        lines.append(f"{label}: {percent:+d}% к базовой цене.")
    return lines


def _queries(rows: list[dict]) -> list[tuple[list[str], str]]:
    queries = [([], "")]
    seen = {((), "")}
    for row in rows:
        positives = sorted(row["positiveSlugs"])
        key = (tuple(positives), row["negativeSlug"])
        if key not in seen:
            seen.add(key)
            queries.append((positives, row["negativeSlug"]))
        for slug in row["positiveSlugs"]:
            key = ((slug,), "")
            if key not in seen:
                seen.add(key)
                queries.append(([slug], ""))
        if row["negativeSlug"]:
            key = ((), row["negativeSlug"])
            if key not in seen:
                seen.add(key)
                queries.append(([], row["negativeSlug"]))
    return queries


def _offer(auction: dict) -> Offer | None:
    if auction.get("closed") is True or auction.get("visible") is False:
        return None
    buyout = auction.get("buyout_price")
    if not isinstance(buyout, int) or buyout < 1:
        return None
    item = auction.get("item") if isinstance(auction.get("item"), dict) else {}
    if item.get("type") != "riven":
        return None
    positives = []
    negative = ""
    for stat in item.get("attributes") or []:
        if not isinstance(stat, dict):
            continue
        slug = str(stat.get("url_name") or "")
        if not slug:
            continue
        if stat.get("positive") is False:
            negative = slug
        else:
            positives.append(slug)
    price = buyout - RANK_PLATINUM if item.get("mod_rank") == MAX_RANK else buyout
    if price < 1:
        return None
    owner = auction.get("owner") if isinstance(auction.get("owner"), dict) else {}
    return Offer(
        str(auction.get("id") or ""),
        price,
        owner.get("status") in ONLINE,
        frozenset(positives),
        negative,
    )


def _same(offer: Offer, positives: frozenset[str], negative: str) -> bool:
    return offer.positives == positives and offer.negative == negative


def _prices(offers: list[Offer]) -> list[int]:
    return sorted(offer.price for offer in offers if offer.price != 1)


def _sample(offers: list[Offer]) -> list[int]:
    prices = _prices(offers)
    if len(prices) < 3:
        return []
    middle = _percentile(prices, 0.5)
    kept = [price for price in prices if price <= middle * 3]
    return kept if len(kept) >= 3 else []


def _percentile(prices: list[int], portion: float) -> float:
    if len(prices) == 1:
        return float(prices[0])
    index = (len(prices) - 1) * portion
    low = int(index)
    high = min(low + 1, len(prices) - 1)
    blend = index - low
    return prices[low] * (1 - blend) + prices[high] * blend


def _round(value: float) -> int:
    return int(value + 0.5)


def _public(row: dict) -> dict:
    return {
        "id": row["id"],
        "weapon": row["weapon"],
        "image": row["image"],
        "roll": row["roll"],
        "positives": row["positives"],
        "negative": row["negative"],
        "rank": row["rank"],
        "polarity": row["polarity"],
        "price": row["price"],
        "visible": row["visible"],
        "draft": {
            "weapon": row["weaponSlug"],
            "attributes": [dict(stat) for stat in row["attributes"]],
            "name": row["roll"],
            "mastery": row["mastery"],
            "rank": row["rank"],
            "rerolls": row["rerolls"],
            "polarity": row["polarity"],
            "price": row["price"],
        },
    }


def _picture(weapon: dict) -> str:
    i18n = weapon.get("i18n") if isinstance(weapon.get("i18n"), dict) else {}
    russian = i18n.get("ru") if isinstance(i18n.get("ru"), dict) else {}
    english = i18n.get("en") if isinstance(i18n.get("en"), dict) else {}
    path = russian.get("icon") or english.get("icon") or russian.get("thumb") or english.get("thumb") or ""
    if not isinstance(path, str) or not path.strip():
        return ""
    return "https://warframe.market/static/assets/" + path.lstrip("/")


def _ru_name(row: dict) -> str:
    i18n = row.get("i18n") if isinstance(row.get("i18n"), dict) else {}
    ru = i18n.get("ru") if isinstance(i18n.get("ru"), dict) else {}
    name = ru.get("name")
    return name.strip() if isinstance(name, str) else ""
