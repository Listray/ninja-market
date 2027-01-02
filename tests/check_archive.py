"""Проверки постоянного архива и фонового покрытия разломов без сети."""
import _bootstrap
import sqlite3
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from riven_archive import RivenArchive
from rivens import RivenBook, _next_archive_query, _search_price_stats
from store import Store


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
    latest = archive.latest_search("test", [], "")
    assert latest["requestedAt"] == "2026-01-02T00:00:00+00:00" and latest["resultCount"] == 2, latest
    assert archive.latest_search("test", ["a"], "") is None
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

class RerollQuoteClient:
    def __init__(self):
        self.calls = []

    def riven_auctions(self, weapon, positives=None, negative=""):
        self.calls.append((weapon, positives, negative))
        return [auction(f"offer-{index}", 20 + index) for index in range(12)]


def reroll_book(client, archive):
    book = RivenBook(client, archive=archive)
    book._weapons = {"test": "Test"}
    book._stats = {"a": "A"}
    book._weapon_data = {"test": {"slug": "test", "name": "Test", "rivenType": "pistol"}}
    return book


with tempfile.TemporaryDirectory() as directory, RivenArchive(Path(directory) / "archive.db") as archive:
    original = [auction(f"offer-{index}", 10 + index) for index in range(12)]
    archive.record_search("test", [], "", original, _search_price_stats(original), datetime.now(timezone.utc).isoformat())
    client = RerollQuoteClient()
    book = reroll_book(client, archive)
    result = book.reroll_quote({"weapon": "test"})
    assert result["estimate"] == 13 and result["count"] == 12 and result["source"] == "archive", result
    assert client.calls == [], client.calls
    assert book.reroll_quote({"weapon": "missing"})["error"] == "Выберите оружие из списка"
    print("5. Ролл кост: свежие 12 предложений из архива не требуют запроса — ок")


for label, requested_at, initial_count in (
    ("устаревшие", "2020-01-01T00:00:00+00:00", 12),
    ("недостаточные", datetime.now(timezone.utc).isoformat(), 3),
):
    with tempfile.TemporaryDirectory() as directory, RivenArchive(Path(directory) / "archive.db") as archive:
        original = [auction(f"offer-{index}", 10 + index) for index in range(initial_count)]
        archive.record_search("test", [], "", original, _search_price_stats(original), requested_at)
        client = RerollQuoteClient()
        book = reroll_book(client, archive)
        result = book.reroll_quote({"weapon": "test"})
        assert result["estimate"] == 23 and result["count"] == 12 and result["source"] == "market", (label, result)
        assert client.calls == [("test", None, "")], (label, client.calls)
        client.calls.clear()
        cached = book.reroll_quote({"weapon": "test"})
        assert cached["source"] == "archive" and cached["estimate"] == 23, (label, cached)
        assert client.calls == [], (label, client.calls)
print("6. Ролл кост: старая и маленькая выборки обновляются, затем используется архив — ок")

with tempfile.TemporaryDirectory() as directory, RivenArchive(Path(directory) / "archive.db") as archive:
    book = reroll_book(RerollQuoteClient(), archive)
    draft = {"mode": "manual", "weapon": "", "weaponName": "Част", "attributes": [{"slug": "", "name": "Уро", "value": "", "positive": True}], "price": ""}
    assert book.create_draft() == {"draft": None}
    saved = book.save_create_draft({"draft": draft})
    assert saved["ok"] and saved["updatedAt"], saved
    restored = book.create_draft()["draft"]
    assert restored["payload"] == draft and restored["updatedAt"] == saved["updatedAt"], restored
    assert "неверно" in book.save_create_draft({"draft": []})["error"]
    assert book.clear_create_draft() == {"ok": True}
    assert book.create_draft() == {"draft": None}
    print("7. Черновик: частичная форма сохраняется, восстанавливается и удаляется — ок")

with tempfile.TemporaryDirectory() as directory, RivenArchive(Path(directory) / "trim.db") as archive:
    old = []
    new = []
    for index in range(300):
        old.append({**auction(f"old-{index}"), "note_raw": "x" * 2000})
        new.append({**auction(f"new-{index}"), "note_raw": "x" * 2000})
    archive.record_contracts(old, "2026-01-01T00:00:00+00:00")
    archive.record_contracts(new, "2027-01-01T00:00:00+00:00")
    before = archive.size_bytes()
    target = int(before * 0.6)
    result = archive.trim_to(target)
    assert result["removed"] > 0 and result["after"] < result["before"], result
    assert result["after"] <= target, result
    remaining = {record["body"]["id"] for record in archive.contracts("test")}
    assert all(f"new-{index}" in remaining for index in range(300)), (result, len(remaining), sorted(remaining)[:5])
    assert any(f"old-{index}" not in remaining for index in range(300))
    print("8. Лимит: старые контракты удаляются первыми, VACUUM уменьшает файл — ок")


class ToggleArchive:
    def weapon_counts(self):
        return {"test": 0}
    def search_keys(self, weapon):
        return set()
    def contracts(self, weapon):
        return []
    def size_bytes(self):
        return 0
    def has_search(self, weapon, positives, negative):
        return False
    def record_search(self, *args, **kwargs):
        return 0
    def close(self):
        pass


with tempfile.TemporaryDirectory() as directory:
    store = Store(Path(directory) / "settings.db")
    client = EmptyClient()
    archive = ToggleArchive()
    book = RivenBook(client, archive=archive, store=store)
    book._weapons = {"test": "Test"}
    book._stats = {"a": "A"}
    book._weapon_data = {"test": {"slug": "test", "name": "Test", "rivenType": "pistol"}}
    book._attribute_data = {}
    assert book.archive_enabled()
    book.start_archive()
    deadline = time.monotonic() + 3
    while not client.calls and time.monotonic() < deadline:
        time.sleep(0.01)
    assert client.calls
    book.set_archive_enabled(False)
    time.sleep(0.1)
    stopped = len(client.calls)
    time.sleep(0.2)
    assert len(client.calls) == stopped, client.calls
    assert store.meta_get("rivens_archive_enabled") == "0"
    book.set_archive_enabled(True)
    deadline = time.monotonic() + 3
    while len(client.calls) == stopped and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(client.calls) > stopped
    assert store.meta_get("rivens_archive_enabled") == "1"
    book.set_archive_enabled(False)
    book.close()
    store.close()
    print("9. Фоновый архив: настройка сохраняется, выключение и возобновление работают — ок")

print("все проверки архива разломов прошли")
