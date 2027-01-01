"""Проверки покупки модов разлома без сети."""
import _bootstrap
import tempfile
from pathlib import Path

from riven_archive import RivenArchive
from rivens import RivenBook, cheapest_contract


def auction(auction_id, price, status="ingame", name="Test Roll"):
    return {
        "id": auction_id,
        "buyout_price": price,
        "closed": False,
        "visible": True,
        "owner": {"id": f"owner-{auction_id}", "ingameName": f"Seller {auction_id}", "status": status},
        "item": {
            "type": "riven",
            "weapon_url_name": "test",
            "name": name,
            "mod_rank": 0,
            "attributes": [],
        },
    }


rows = [
    auction("offline", 1, status="offline"),
    auction("cheap", 20),
    auction("next", 22),
    auction("no-price", None),
]
rows.append(auction("closed", 2))
rows[-1]["closed"] = True
assert cheapest_contract(rows)["id"] == "cheap"
assert cheapest_contract(rows, excluded_ids={"cheap"})["id"] == "next"
assert cheapest_contract(rows, own_ids={"cheap", "next"}) is None
rows.append(auction("invisible", 2))
rows[-1]["visible"] = False
assert cheapest_contract(rows)["id"] == "cheap"
print("1. Только онлайн-контракты с выкупом; собственные и пропущенные исключены — ок")


class FakeMarket:
    def __init__(self, count):
        self.count = count
        self.calls = []

    def riven_auctions(self, weapon, positives=None, negative=""):
        self.calls.append((weapon, positives, negative))
        return [auction(f"offer-{index}", 20 + index, name=f"Roll {index}") for index in range(self.count)]


def make_book(client, archive):
    book = RivenBook(client, archive=archive)
    book._weapons = {"test": "Test Weapon"}
    book._stats = {"a": "A"}
    book._weapon_data = {"test": {"slug": "test", "name": "Test Weapon", "rivenType": "pistol"}}
    return book


with tempfile.TemporaryDirectory() as directory, RivenArchive(Path(directory) / "archive.db") as archive:
    client = FakeMarket(12)
    book = make_book(client, archive)
    result = book.buy_quote("test")
    assert result["item"]["slug"] == "test"
    assert result["offer"]["id"] == "offer-0" and result["offer"]["price"] == 20
    assert result["offer"]["name"] == "Roll 0" and result["offer"]["variant"] == "Roll 0 · ранг 0"
    assert result["rollCost"]["estimate"] == 23 and result["rollCost"]["source"] == "archive", result
    assert client.calls == [("test", None, "")], client.calls
    skipped = book.buy_quote("test", {"offer-0"})
    assert skipped["offer"]["id"] == "offer-1" and skipped["offer"]["price"] == 21, skipped
    assert skipped["rollCost"]["estimate"] == 23
    assert client.calls == [("test", None, "")], client.calls
    assert book.buy_quote("missing") == {"error": "Выберите оружие из списка"}
print("2. Цена под ролл берётся из БД, покупка и пропуск делят один поиск — ок")

with tempfile.TemporaryDirectory() as directory, RivenArchive(Path(directory) / "archive.db") as archive:
    client = FakeMarket(4)
    book = make_book(client, archive)
    result = book.buy_quote("test")
    assert result["rollCost"]["estimate"] == 21 and result["rollCost"]["source"] == "market", result
    assert result["rollCost"]["confidence"] == "medium"
    assert client.calls == [("test", None, "")], client.calls
print("3. Маленькая выборка использует алгоритм на том же ответе без второго запроса — ок")

print("все проверки покупки разломов прошли")
