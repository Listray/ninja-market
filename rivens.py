"""Свои моды разлома с прямой продажей и оценка выкупа."""

from __future__ import annotations

import threading
import time

from market import MarketClient, MarketError

MAX_RANK = 8
RANK_PLATINUM = 14
ONLINE = {"online", "ingame"}
BOOK_SECONDS = 90


class RivenBook:
    def __init__(self, client: MarketClient) -> None:
        self._client = client
        self._lock = threading.Lock()
        self._weapons: dict[str, str] = {}
        self._images: dict[str, str] = {}
        self._stats: dict[str, str] = {}
        self._books: dict[tuple, tuple[float, list[Offer]]] = {}
        self._searches: dict[tuple, tuple[float, list]] = {}
        self._mine: dict[str, dict] = {}

    def snapshot(self, token: str) -> dict:
        try:
            self._ensure_names()
            auctions = self._client.my_auctions(token)
        except MarketError as exc:
            return {"rows": [], "error": str(exc)}
        rows = []
        for auction in auctions:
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
        return {"rows": [_public(row) for row in rows], "error": ""}

    def quote_one(self, token: str, auction_id: str) -> dict:
        row = self._remembered(auction_id)
        if row is None:
            board = self.snapshot(token)
            if board.get("error") and not board.get("rows"):
                return {"error": board["error"]}
            row = self._remembered(auction_id)
        if row is None:
            return {"error": "Такого мода на аукционе нет"}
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
            return {"error": str(exc)}
        with self._lock:
            self._mine.pop(auction_id, None)
        return {"ok": True}

    def _known(self, token: str, auction_id: str) -> dict | str:
        row = self._remembered(auction_id)
        if row is None:
            board = self.snapshot(token)
            if board.get("error") and not board.get("rows"):
                return str(board["error"])
            row = self._remembered(auction_id)
        if row is None:
            return "Такого мода на аукционе нет"
        return row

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
        negative = ""
        negative_slug = ""
        for stat in item.get("attributes") or []:
            if not isinstance(stat, dict):
                continue
            slug = str(stat.get("url_name") or "")
            if not slug:
                continue
            name = self._stats.get(slug, slug)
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
            "rank": rank,
            "maxRank": rank == MAX_RANK,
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
            for weapon in self._client.riven_weapons():
                slug = str(weapon.get("slug") or "")
                if slug:
                    self._weapons[slug] = _ru_name(weapon) or slug
                    self._images[slug] = _picture(weapon)
            for stat in self._client.riven_attributes():
                slug = str(stat.get("slug") or "")
                if slug:
                    self._stats[slug] = _ru_name(stat) or slug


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
        "price": row["price"],
        "visible": row["visible"],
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
