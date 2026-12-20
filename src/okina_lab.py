"""Автономный снимок публичных лотов Окины для экспериментов с оценкой."""

from __future__ import annotations

import argparse
import itertools
import json
import math
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

from market import MarketClient, MarketError
from paths import data_root
from rivens import MAX_RANK, Offer, _fit_premiums, _offer, _percentile, _sample, quote_info

DB_PATH = data_root() / "okina_lab.db"
WEAPON = "okina"


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS metadata (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS auctions (
            id TEXT PRIMARY KEY,
            buyout_price INTEGER,
            starting_price INTEGER,
            mod_rank INTEGER,
            rerolls INTEGER,
            mastery_level INTEGER,
            polarity TEXT,
            mod_name TEXT,
            owner_status TEXT,
            closed INTEGER NOT NULL,
            visible INTEGER NOT NULL,
            raw TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS attributes (
            auction_id TEXT NOT NULL,
            position INTEGER NOT NULL,
            slug TEXT NOT NULL,
            value REAL,
            positive INTEGER NOT NULL,
            PRIMARY KEY (auction_id, position),
            FOREIGN KEY (auction_id) REFERENCES auctions(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS attributes_slug ON attributes(slug, positive);
        CREATE TABLE IF NOT EXISTS query_cache (
            signature TEXT PRIMARY KEY,
            body TEXT NOT NULL,
            fetched_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS incomplete_queries (
            signature TEXT PRIMARY KEY,
            reason TEXT NOT NULL,
            fetched_at TEXT NOT NULL
        );
        """
    )
    return connection


def download_auctions(path: Path) -> tuple[list[dict], int]:
    client = MarketClient(timeout=30, attempts=3)
    slugs = [str(row["slug"]) for row in client.riven_attributes() if row.get("slug")]
    connection = connect(path)
    found: dict[str, dict] = {}
    last_request = 0.0
    queries = 0

    def request(positives: tuple[str, ...]) -> list[dict] | None:
        nonlocal last_request, queries
        signature = ",".join(positives)
        cached = connection.execute("SELECT body FROM query_cache WHERE signature = ?", (signature,)).fetchone()
        if cached:
            auctions = json.loads(cached["body"])
        else:
            auctions = None
            pause = 2.5 - (time.monotonic() - last_request)
            if pause > 0:
                time.sleep(pause)
            last_request = time.monotonic()
            try:
                auctions = client.riven_auctions(WEAPON, list(positives))
            except MarketError as exc:
                if "400" in str(exc) and "app.form.invalid" in str(exc):
                    auctions = []
                elif "429" in str(exc):
                    print(f"Раздел отложен после HTTP 429: {signature}", flush=True)
                else:
                    raise
            queries += 1
            connection.execute(
                "INSERT OR REPLACE INTO query_cache (signature, body, fetched_at) VALUES (?, ?, ?)",
                (signature, json.dumps(auctions, ensure_ascii=False), datetime.now(timezone.utc).isoformat()),
            )
            connection.commit()
        if auctions is None or len(auctions) == 100:
            reason = "HTTP 429" if auctions is None else "Получено 100 лотов: возможен предел выдачи"
            connection.execute(
                "INSERT OR REPLACE INTO incomplete_queries (signature, reason, fetched_at) VALUES (?, ?, ?)",
                (signature, reason, datetime.now(timezone.utc).isoformat()),
            )
            connection.commit()
        else:
            connection.execute("DELETE FROM incomplete_queries WHERE signature = ?", (signature,))
            connection.commit()
        if auctions is None:
            return None
        for auction in auctions:
            auction_id = str(auction.get("id") or "")
            if auction_id:
                found[auction_id] = auction
        return auctions

    capped = set()
    capped_slugs = set()
    for slug in slugs:
        auctions = request((slug,))
        if auctions is None or len(auctions) == 100:
            capped.add(frozenset((slug,)))
            capped_slugs.add(slug)

    previous = capped
    for size in (2, 3):
        candidates = set()
        for group in previous:
            for slug in capped_slugs - set(group):
                candidate = group | {slug}
                if len(candidate) == size and all(
                    frozenset(part) in previous for part in itertools.combinations(candidate, size - 1)
                ):
                    candidates.add(candidate)
        current = set()
        for group in sorted(candidates, key=lambda value: tuple(sorted(value))):
            auctions = request(tuple(sorted(group)))
            if auctions is None or len(auctions) == 100:
                if size == 3:
                    print(f"Раздел оставлен для повторной выгрузки: {sorted(group)}", flush=True)
                    continue
                current.add(group)
        previous = current
        if not previous:
            break
    connection.close()
    return list(found.values()), queries


def save_auction(connection: sqlite3.Connection, auction: dict) -> None:
    auction_id = str(auction.get("id") or "")
    if not auction_id:
        return
    item = auction.get("item") if isinstance(auction.get("item"), dict) else {}
    owner = auction.get("owner") if isinstance(auction.get("owner"), dict) else {}
    connection.execute(
        """
        INSERT OR REPLACE INTO auctions (
            id, buyout_price, starting_price, mod_rank, rerolls, mastery_level,
            polarity, mod_name, owner_status, closed, visible, raw
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            auction_id,
            auction.get("buyout_price"),
            auction.get("starting_price"),
            item.get("mod_rank"),
            item.get("re_rolls"),
            item.get("mastery_level"),
            item.get("polarity"),
            item.get("name"),
            owner.get("status"),
            auction.get("closed") is True,
            auction.get("visible") is not False,
            json.dumps(auction, ensure_ascii=False, separators=(",", ":")),
        ),
    )
    connection.execute("DELETE FROM attributes WHERE auction_id = ?", (auction_id,))
    for position, attribute in enumerate(item.get("attributes") or []):
        if not isinstance(attribute, dict) or not attribute.get("url_name"):
            continue
        connection.execute(
            "INSERT INTO attributes (auction_id, position, slug, value, positive) VALUES (?, ?, ?, ?, ?)",
            (auction_id, position, str(attribute["url_name"]), attribute.get("value"), attribute.get("positive") is not False),
        )


def fetch(path: Path) -> None:
    auctions, queries = download_auctions(path)
    fetched_at = datetime.now(timezone.utc).isoformat()
    with connect(path) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("DELETE FROM attributes")
        connection.execute("DELETE FROM auctions")
        for auction in auctions:
            save_auction(connection, auction)
        connection.execute("DELETE FROM query_cache")
        connection.executemany(
            "INSERT OR REPLACE INTO metadata (key, value) VALUES (?, ?)",
            (("weapon", WEAPON), ("fetched_at", fetched_at), ("auction_count", str(len(auctions))), ("query_count", str(queries))),
        )
    print(f"Сохранено лотов: {len(auctions)}; запросов к маркету: {queries}")
    print(f"Снимок: {fetched_at}")
    print(f"База: {path}")
    show_incomplete(path)


def show_incomplete(path: Path) -> None:
    with connect(path) as connection:
        rows = connection.execute("SELECT signature, reason FROM incomplete_queries ORDER BY signature").fetchall()
    if not rows:
        print("Неполных разделов не зарегистрировано")
        return
    print(f"Разделы для повторной выгрузки ({len(rows)}):")
    for row in rows:
        print(f"  {row['signature']}: {row['reason']}")


def retry_incomplete(path: Path) -> None:
    connection = connect(path)
    connection.execute("PRAGMA foreign_keys=ON")
    rows = connection.execute("SELECT signature FROM incomplete_queries ORDER BY signature").fetchall()
    if not rows:
        print("Неполных разделов нет")
        connection.close()
        return
    client = MarketClient(timeout=30, attempts=3)
    last_request = 0.0
    for row in rows:
        signature = row["signature"]
        pause = 2.5 - (time.monotonic() - last_request)
        if pause > 0:
            time.sleep(pause)
        last_request = time.monotonic()
        try:
            auctions = client.riven_auctions(WEAPON, signature.split(","))
        except MarketError as exc:
            if "429" not in str(exc):
                connection.close()
                raise
            reason = "HTTP 429 при повторной выгрузке"
            auctions = []
        else:
            reason = "Получено 100 лотов: возможен предел выдачи" if len(auctions) == 100 else ""
        fetched_at = datetime.now(timezone.utc).isoformat()
        if reason:
            connection.execute(
                "INSERT OR REPLACE INTO incomplete_queries (signature, reason, fetched_at) VALUES (?, ?, ?)",
                (signature, reason, fetched_at),
            )
        else:
            connection.execute("DELETE FROM incomplete_queries WHERE signature = ?", (signature,))
        for auction in auctions:
            save_auction(connection, auction)
        connection.execute("DELETE FROM query_cache WHERE signature = ?", (signature,))
        count = connection.execute("SELECT COUNT(*) FROM auctions").fetchone()[0]
        connection.executemany(
            "INSERT OR REPLACE INTO metadata (key, value) VALUES (?, ?)",
            (("fetched_at", fetched_at), ("auction_count", str(count))),
        )
        connection.commit()
        print(f"{signature}: {len(auctions)} лотов; {reason or 'раздел восстановлен'}", flush=True)
    connection.close()
    show_incomplete(path)


def load_auctions(path: Path) -> list[dict]:
    if not path.exists():
        raise SystemExit(f"Базы {path} нет. Сначала выполните: python okina_lab.py fetch")
    with connect(path) as connection:
        rows = connection.execute("SELECT raw FROM auctions ORDER BY buyout_price, id").fetchall()
    return [json.loads(row["raw"]) for row in rows]


def load_offers(path: Path) -> list[Offer]:
    offers = []
    for auction in load_auctions(path):
        offer = _offer(auction)
        if offer:
            offers.append(offer)
    return offers


def fitted_model(offers: list[Offer]) -> tuple[float, dict]:
    fodder_prices = _sample([offer for offer in offers if not offer.roll])
    if not fodder_prices:
        raise SystemExit("В снимке недостаточно лотов для определения базы переролла")
    floor = _percentile(fodder_prices, 0.25)
    model = _fit_premiums([offer for offer in offers if offer.roll], floor)
    if not model:
        raise SystemExit("В снимке недостаточно лотов 3+1 для обучения модели")
    return floor, model


def coefficients(path: Path) -> None:
    offers = load_offers(path)
    floor, model = fitted_model(offers)
    print(f"Лотов в снимке: {len(offers)}; 3+1: {model['count']}; база переролла: {floor:g} п.")
    print(f"{'Коэффициент':38} {'log':>9} {'Премия':>10} {'Лотов':>7}")
    rows = sorted(model["coefficients"].items(), key=lambda item: item[1], reverse=True)
    for key, value in rows:
        if not key.startswith("+"):
            continue
        print(f"{key[1:]:38} {value:9.4f} {math.expm1(value) * 100:9.1f}% {model['support'].get(key, 0):7}")
    print("\nПарные коэффициенты:")
    for key, value in rows:
        if key.startswith("="):
            print(f"{key[1:]:38} {value:9.4f} {math.expm1(value) * 100:9.1f}% {model['support'].get(key, 0):7}")
    print("\nКоэффициенты минусов:")
    for key, value in sorted(model["negativeCoefficients"].items(), key=lambda item: item[1], reverse=True):
        print(f"{key:38} {value:9.4f} {math.expm1(value) * 100:9.1f}%")


def quote(path: Path, args: argparse.Namespace) -> None:
    offers = load_offers(path)
    row = {
        "id": "",
        "positiveSlugs": args.positives,
        "positives": args.positives,
        "negativeSlug": args.negative,
        "negative": args.negative,
        "maxRank": args.rank == MAX_RANK,
        "rollKind": len(args.positives) == 3 and bool(args.negative),
    }
    result = quote_info(row, offers)
    exact = [offer for offer in offers if offer.positives == frozenset(args.positives) and offer.negative == args.negative]
    result["exactPricesWithoutEndo"] = sorted(offer.price for offer in exact)
    result["snapshotOffers"] = len(offers)
    print(json.dumps(result, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DB_PATH)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("fetch", help="Скачать и атомарно заменить снимок лотов")
    commands.add_parser("retry", help="Повторить только разделы, отмеченные неполными")
    commands.add_parser("incomplete", help="Показать неполные разделы без сети")
    commands.add_parser("coefficients", help="Показать коэффициенты без сети")
    quote_parser = commands.add_parser("quote", help="Оценить набор по сохранённому снимку без сети")
    quote_parser.add_argument("positives", nargs="+")
    quote_parser.add_argument("--negative", default="")
    quote_parser.add_argument("--rank", type=int, choices=range(MAX_RANK + 1), default=0)
    args = parser.parse_args()
    if args.command == "fetch":
        fetch(args.db)
    elif args.command == "retry":
        retry_incomplete(args.db)
    elif args.command == "incomplete":
        show_incomplete(args.db)
    elif args.command == "coefficients":
        coefficients(args.db)
    else:
        if not 2 <= len(args.positives) <= 3 or len(set(args.positives)) != len(args.positives):
            parser.error("Укажите два или три разных положительных стата")
        quote(args.db, args)


if __name__ == "__main__":
    main()
