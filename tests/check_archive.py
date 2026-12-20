"""Проверки постоянного архива и фонового покрытия разломов без сети."""
import _bootstrap
import sqlite3
import tempfile
import time
from pathlib import Path

from riven_archive import RivenArchive
from rivens import RivenBook, _next_archive_query, _search_price_stats


def auction(auction_id, price=100, positives=("a", "b"), negative="", weapon="test"):
    return {
        "id": auction_id,
        "buyout_price": price,
        "visible": True,
        "owner": {"status": "online"},
        "item": {
            "type": "riven",
            "weapon_url_name": weapon,
            "mod_rank": 0,
            "attributes": [
                *({"url_name": slug, "positive": True} for slug in positives),
                *({"url_name": negative, "positive": False} for _ in range(bool(negative))),
            ],
        },
    }


def attribute(slug, negative_only=False, positive_only=False):
    return {
        "slug": slug,
        "name": slug,
        "rivenType": "pistol",
        "exclusiveTo": [],
        "positiveOnly": positive_only,
        "negativeOnly": negative_only,
        "positiveIsNegative": False,
    }


with tempfile.TemporaryDirectory() as directory, RivenArchive(Path(directory) / "archive.db") as archive:
    original = [
        auction("fodder", 20),
        auction("roll", 300, ("a", "b", "c"), "n"),
    ]
    assert archive.record_search("test", [], "", original, _search_price_stats(original), "2026-01-01T00:00:00+00:00") == 2
    assert archive.has_search("test", [], "")
    assert not archive.has_search("test", ["a"], "")
    assert archive.weapon_counts() == {"test": 2}

    repeated = [dict(original[0]), dict(original[1])]
    repeated[0] = {**repeated[0], "owner": {"status": "ingame"}}
    assert archive.record_search("test", [], "", repeated, fetched_at="2026-01-02T00:00:00+00:00") == 0
    rows = {row["body"]["id"]: row for row in archive.contracts("test")}
    assert rows["fodder"]["firstSeenAt"] == "2026-01-01T00:00:00+00:00"
    assert rows["fodder"]["updatedAt"] == "2026-01-01T00:00:00+00:00"
    assert rows["fodder"]["lastSeenAt"] == "2026-01-02T00:00:00+00:00"

    changed = {**original[0], "buyout_price": 25}
    archive.record_contracts([changed], "2026-01-03T00:00:00+00:00")
    rows = {row["body"]["id"]: row for row in archive.contracts("test")}
    assert rows["fodder"]["body"]["buyout_price"] == 25
    assert rows["fodder"]["updatedAt"] == "2026-01-03T00:00:00+00:00"

    archive.record_search("empty", ["missing"], "", [], fetched_at="2026-01-01T00:00:00+00:00")
    assert archive.has_search("empty", ["missing"], "")
    with sqlite3.connect(Path(directory) / "archive.db") as connection:
        searches = connection.execute(
            "SELECT result_count, complete, price_stats FROM riven_searches ORDER BY id"
        ).fetchall()
    connection.close()
    assert searches[0][:2] == (2, 1)
    assert "critical" not in searches[0][2] and "fodder" in searches[0][2]
    assert searches[-1][:2] == (0, 1)
    print("1. Архив: дедупликация, даты, нулевая выдача и агрегаты цен — ок")


with tempfile.TemporaryDirectory() as directory, RivenArchive(Path(directory) / "archive.db") as archive:
    weapons = {"test": {"slug": "test", "name": "Test", "rivenType": "pistol"}}
    attributes = {slug: attribute(slug, slug == "n", slug != "n") for slug in ("a", "b", "c", "d", "n")}
    archive.record_search("test", [], "", [auction("known", positives=("a", "b", "c"), negative="n")])
    query = _next_archive_query(weapons, attributes, archive)
    assert query == ("test", ["d"], ""), query
    print("2. Фон: после широкого запроса выбирается наименее покрытый одиночный стат — ок")


with tempfile.TemporaryDirectory() as directory, RivenArchive(Path(directory) / "archive.db") as archive:
    weapons = {
        slug: {"slug": slug, "name": slug, "rivenType": "pistol"}
        for slug in ("one", "two")
    }
    attributes = {slug: attribute(slug, slug == "n", slug != "n") for slug in ("a", "b", "c", "n")}
    seen = set()
    sizes = []
    for _ in range(100):
        query = _next_archive_query(weapons, attributes, archive)
        if query is None:
            break
        weapon, positives, negative = query
        key = (weapon, tuple(positives), negative)
        assert key not in seen, key
        seen.add(key)
        sizes.append(len(positives) + bool(negative))
        archive.record_search(weapon, positives, negative, [])
    assert query is None
    assert sizes == sorted(sizes), sizes
    assert len(seen) == 32, len(seen)
    print("3. Фон: 0–4 стата, нулевые ответы не повторяются, комбинации лениво исчерпываются — ок")


class EmptyClient:
    def __init__(self):
        self.calls = []

    def riven_auctions(self, weapon, positives=None, negative=""):
        self.calls.append((weapon, positives, negative))
        return []


class RejectHistory:
    def select(self, records, **_context):
        return []


with tempfile.TemporaryDirectory() as directory, RivenArchive(Path(directory) / "archive.db") as archive:
    archived = auction("archived-roll", 300, ("x", "y", "z"), "n")
    archive.record_contracts([archived])
    row = {
        "id": "mine",
        "positiveSlugs": ["x", "y", "z"],
        "positives": ["x", "y", "z"],
        "negativeSlug": "n",
        "negative": "n",
        "rollKind": True,
    }
    client = EmptyClient()
    book = RivenBook(client, archive=archive)
    offers = book._book("test", [row])
    assert [offer.id for offer in offers] == ["archived-roll"]
    rejected = RivenBook(client, archive=archive, history_policy=RejectHistory())
    assert rejected._book("test", [row]) == []

    client.calls.clear()
    book._weapons = {"test": "Test"}
    book._stats = {slug: slug for slug in ("x", "y", "z", "n")}
    book._weapon_data = {"test": {"slug": "test", "name": "Test", "rivenType": "pistol"}}
    book._attribute_data = {slug: attribute(slug) for slug in ("x", "y", "z", "n")}
    started = book.roll_helper_start({"weapon": "test"})
    for _ in range(200):
        status = book.roll_helper_status(started["id"])
        if not status["running"]:
            break
        time.sleep(0.01)
    assert status["doneCount"] == 9 and not status["error"], status
    assert all(row["median"] == 300 for row in status["positives"] + status["negatives"])
    assert client.calls == [], client.calls
    print("4. Оценка и roll helper: архив подмешивается, политика истории заменяется — ок")

print("все проверки архива разломов прошли")
