"""Свои моды разлома с прямой продажей и оценка выкупа."""

from __future__ import annotations

import itertools
import math
import threading
import time

from market import MarketClient, MarketError, set_lane

MAX_RANK = 8
RANK_PLATINUM = 14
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
            value = -magnitude if positive == stat["positiveIsNegative"] else magnitude
            stats.append({"positive": positive, "value": value, "url_name": slug})
        if positive_count not in (2, 3) or negative_count > 1 or negative_count != len(stats) - positive_count:
            return {"error": "Нужны две или три положительные характеристики и не более одной отрицательной"}
        return weapon, stats, attributes

    def quote_new(self, token: str, payload: dict) -> dict:
        prepared = self._prepare_stats(payload)
        if isinstance(prepared, dict):
            return prepared
        weapon, stats, _attributes = prepared
        rank = _integer(payload.get("rank"), 0, MAX_RANK)
        if rank is None:
            return {"error": "Ранг мода — целое число от 0 до 8"}
        row = {
            "id": "",
            "weaponSlug": weapon["slug"],
            "positiveSlugs": [stat["url_name"] for stat in stats if stat["positive"]],
            "negativeSlug": next((stat["url_name"] for stat in stats if not stat["positive"]), ""),
            "maxRank": rank == MAX_RANK,
            "rollKind": sum(stat["positive"] for stat in stats) == 3 and any(not stat["positive"] for stat in stats),
        }
        try:
            book = self._book(row["weaponSlug"], [row])
        except MarketError as exc:
            return {"error": str(exc)}
        estimate, _kind = quote(row, book)
        return {"estimate": estimate}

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
        estimate, _kind = quote(row, book)
        return {"estimate": estimate}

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
    others = [offer for offer in book if offer.id != row["id"]]
    bonus = RANK_PLATINUM if row["maxRank"] else 0
    if row["rollKind"]:
        wanted = frozenset(row["positiveSlugs"])
        negative = row["negativeSlug"]
        rolls = [offer for offer in others if offer.roll]
        groups = (
            (0.50, [offer for offer in rolls if _same(offer, wanted, negative)]),
            (0.30, [offer for offer in rolls if not _same(offer, wanted, negative) and _shared(offer, wanted, negative) >= 2]),
            (0.10, [offer for offer in rolls if _shared(offer, wanted, negative) == 1]),
            (0.10, [offer for offer in rolls if _shared(offer, wanted, negative) == 0]),
        )
        parts = []
        tightest = None
        for weight, offers in groups:
            prices = _sample(offers)
            if not prices:
                continue
            level = _percentile(prices, 0.5)
            parts.append((weight, level))
            if tightest is None:
                tightest = level
        if parts:
            total = sum(weight for weight, _ in parts)
            blended = sum(weight * level for weight, level in parts) / total
            if tightest is not None and blended < tightest:
                blended = tightest
            return _round(blended) + bonus, "roll"
    fodder = _sample([offer for offer in others if not offer.roll])
    if not fodder:
        return None, ""
    return _round(_percentile(fodder, 0.25)) + bonus, "fodder"


def _queries(rows: list[dict]) -> list[tuple[list[str], str]]:
    queries = [([], "")]
    seen = {((), "")}
    for row in rows:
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


def _shared(offer: Offer, positives: frozenset[str], negative: str) -> int:
    left = set(positives)
    right = set(offer.positives)
    if negative:
        left.add("−" + negative)
    if offer.negative:
        right.add("−" + offer.negative)
    return len(left & right)


def _sample(offers: list[Offer]) -> list[int]:
    prices = []
    for offer in offers:
        prices.append(offer.price)
        if offer.online:
            prices.append(offer.price)
    prices = [price for price in prices if price != 1]
    if len(prices) < 3:
        return []
    prices.sort()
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
