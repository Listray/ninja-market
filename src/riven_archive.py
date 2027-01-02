"""Постоянный архив поисков и контрактов модов разлома."""

from __future__ import annotations

import json
import math
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

from paths import data_root

DB_PATH = data_root() / "market.db"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _revision(auction: dict) -> str:
    return _json({
        "item": auction.get("item"),
        "buyout_price": auction.get("buyout_price"),
        "starting_price": auction.get("starting_price"),
        "closed": auction.get("closed"),
        "visible": auction.get("visible"),
    })


def _roll_key(positives: list[str], negative: str) -> str:
    if len(positives) != 3 or not negative:
        return "fodder"
    return "+".join(positives) + "/-" + negative


class RivenArchive:
    def __init__(self, path: Path = DB_PATH) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._path = path
        self._lock = threading.Lock()
        self._con = sqlite3.connect(path, check_same_thread=False)
        self._con.row_factory = sqlite3.Row
        self._con.executescript(
            """
            PRAGMA journal_mode=WAL;
            PRAGMA busy_timeout=5000;
            CREATE TABLE IF NOT EXISTS riven_searches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                weapon TEXT NOT NULL,
                positives TEXT NOT NULL,
                negative TEXT NOT NULL,
                stat_count INTEGER NOT NULL,
                requested_at TEXT NOT NULL,
                result_count INTEGER NOT NULL,
                complete INTEGER NOT NULL,
                new_count INTEGER NOT NULL,
                price_stats TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS riven_searches_key
                ON riven_searches (weapon, positives, negative);
            CREATE INDEX IF NOT EXISTS riven_searches_requested
                ON riven_searches (requested_at);
            CREATE TABLE IF NOT EXISTS riven_contracts (
                id TEXT PRIMARY KEY,
                weapon TEXT NOT NULL,
                positives TEXT NOT NULL,
                negative TEXT NOT NULL,
                roll_key TEXT NOT NULL,
                price INTEGER,
                rank INTEGER NOT NULL DEFAULT 0,
                body TEXT NOT NULL,
                revision TEXT NOT NULL,
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS riven_contracts_weapon
                ON riven_contracts (weapon);
            CREATE INDEX IF NOT EXISTS riven_contracts_roll
                ON riven_contracts (weapon, roll_key);
            CREATE TABLE IF NOT EXISTS riven_drafts (
                id TEXT PRIMARY KEY,
                payload TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )

    def __enter__(self):
        return self

    def __exit__(self, _exc_type, _exc, _traceback) -> None:
        self.close()

    def size_bytes(self) -> int:
        with self._lock:
            return self._size_bytes_unlocked()

    def _size_bytes_unlocked(self) -> int:
        page_size = self._con.execute("PRAGMA page_size").fetchone()[0]
        page_count = self._con.execute("PRAGMA page_count").fetchone()[0]
        wal = Path(str(self._path) + "-wal")
        return page_size * page_count + (wal.stat().st_size if wal.exists() else 0)

    def trim_to(self, target_bytes: int) -> dict:
        target = max(1, int(target_bytes))
        with self._lock:
            before = self._size_bytes_unlocked()
            removed = 0
            for _ in range(4):
                current = self._size_bytes_unlocked()
                count = self._con.execute("SELECT COUNT(*) FROM riven_contracts").fetchone()[0]
                if current <= target or count == 0:
                    break
                fraction = (current - target) / current
                amount = min(count, max(1, math.ceil(count * fraction * 1.15)))
                result = self._con.execute(
                    """
                    DELETE FROM riven_contracts WHERE id IN (
                        SELECT id FROM riven_contracts
                        ORDER BY last_seen_at ASC, updated_at ASC, id ASC LIMIT ?
                    )
                    """,
                    (amount,),
                )
                removed += max(0, result.rowcount)
                self._con.commit()
                self._con.execute("VACUUM")
                self._con.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
            return {"before": before, "after": self._size_bytes_unlocked(), "removed": removed}

    def close(self) -> None:
        with self._lock:
            self._con.close()

    def record_search(
        self,
        weapon: str,
        positives: list[str] | tuple[str, ...],
        negative: str,
        auctions: list[dict],
        price_stats: dict | None = None,
        fetched_at: str | None = None,
    ) -> int:
        positive_key = tuple(sorted(positives))
        stamp = fetched_at or _now()
        with self._lock, self._con:
            new_count = self._store_contracts_locked(auctions, stamp)
            self._con.execute(
                """
                INSERT INTO riven_searches (
                    weapon, positives, negative, stat_count, requested_at,
                    result_count, complete, new_count, price_stats
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    weapon,
                    _json(positive_key),
                    negative,
                    len(positive_key) + bool(negative),
                    stamp,
                    len(auctions),
                    len(auctions) < 100,
                    new_count,
                    _json(price_stats or {}),
                ),
            )
        return new_count

    def record_contracts(self, auctions: list[dict], fetched_at: str | None = None) -> int:
        with self._lock, self._con:
            return self._store_contracts_locked(auctions, fetched_at or _now())

    def draft(self, draft_id: str) -> dict | None:
        with self._lock:
            row = self._con.execute(
                "SELECT payload, updated_at FROM riven_drafts WHERE id = ?",
                (draft_id,),
            ).fetchone()
        if row is None:
            return None
        return {"payload": json.loads(row["payload"]), "updatedAt": row["updated_at"]}

    def save_draft(self, draft_id: str, payload: dict) -> str:
        stamp = _now()
        with self._lock, self._con:
            self._con.execute(
                """
                INSERT INTO riven_drafts (id, payload, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET payload = excluded.payload, updated_at = excluded.updated_at
                """,
                (draft_id, _json(payload), stamp),
            )
        return stamp

    def delete_draft(self, draft_id: str) -> None:
        with self._lock, self._con:
            self._con.execute("DELETE FROM riven_drafts WHERE id = ?", (draft_id,))

    def contracts(self, weapon: str) -> list[dict]:
        with self._lock:
            rows = self._con.execute(
                """
                SELECT body, first_seen_at, last_seen_at, updated_at
                FROM riven_contracts WHERE weapon = ?
                """,
                (weapon,),
            ).fetchall()
        return [
            {
                "body": json.loads(row["body"]),
                "firstSeenAt": row["first_seen_at"],
                "lastSeenAt": row["last_seen_at"],
                "updatedAt": row["updated_at"],
            }
            for row in rows
        ]

    def weapon_counts(self) -> dict[str, int]:
        with self._lock:
            rows = self._con.execute(
                "SELECT weapon, COUNT(*) AS amount FROM riven_contracts GROUP BY weapon"
            ).fetchall()
        return {row["weapon"]: row["amount"] for row in rows}

    def search_keys(self, weapon: str) -> set[tuple[tuple[str, ...], str]]:
        with self._lock:
            rows = self._con.execute(
                "SELECT positives, negative FROM riven_searches WHERE weapon = ?",
                (weapon,),
            ).fetchall()
        return {(tuple(json.loads(row["positives"])), row["negative"]) for row in rows}

    def has_search(self, weapon: str, positives: list[str] | tuple[str, ...], negative: str) -> bool:
        with self._lock:
            return self._con.execute(
                """
                SELECT 1 FROM riven_searches
                WHERE weapon = ? AND positives = ? AND negative = ? LIMIT 1
                """,
                (weapon, _json(tuple(sorted(positives))), negative),
            ).fetchone() is not None

    def latest_search(self, weapon: str, positives: list[str] | tuple[str, ...], negative: str) -> dict | None:
        with self._lock:
            row = self._con.execute(
                """
                SELECT requested_at, result_count, complete, price_stats FROM riven_searches
                WHERE weapon = ? AND positives = ? AND negative = ?
                ORDER BY requested_at DESC, id DESC LIMIT 1
                """,
                (weapon, _json(tuple(sorted(positives))), negative),
            ).fetchone()
        if row is None:
            return None
        return {
            "requestedAt": row["requested_at"],
            "resultCount": row["result_count"],
            "complete": bool(row["complete"]),
            "priceStats": json.loads(row["price_stats"]),
        }

    def _store_contracts_locked(self, auctions: list[dict], stamp: str) -> int:
        prepared = {}
        for auction in auctions:
            if not isinstance(auction, dict):
                continue
            auction_id = str(auction.get("id") or "")
            item = auction.get("item") if isinstance(auction.get("item"), dict) else {}
            weapon = str(item.get("weapon_url_name") or "")
            if not auction_id or not weapon or item.get("type") != "riven":
                continue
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
            positives = sorted(positives)
            rank = item.get("mod_rank")
            price = auction.get("buyout_price")
            prepared[auction_id] = {
                "id": auction_id,
                "weapon": weapon,
                "positives": _json(positives),
                "negative": negative,
                "roll_key": _roll_key(positives, negative),
                "price": price if isinstance(price, int) and not isinstance(price, bool) else None,
                "rank": rank if isinstance(rank, int) and not isinstance(rank, bool) else 0,
                "body": _json(auction),
                "revision": _revision(auction),
            }
        if not prepared:
            return 0
        marks = ",".join("?" for _ in prepared)
        previous = {
            row["id"]: row
            for row in self._con.execute(
                f"SELECT id, revision, first_seen_at, updated_at FROM riven_contracts WHERE id IN ({marks})",
                tuple(prepared),
            )
        }
        for contract_id, row in prepared.items():
            old = previous.get(contract_id)
            changed = old is None or old["revision"] != row["revision"]
            self._con.execute(
                """
                INSERT INTO riven_contracts (
                    id, weapon, positives, negative, roll_key, price, rank, body, revision,
                    first_seen_at, last_seen_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    weapon = excluded.weapon,
                    positives = excluded.positives,
                    negative = excluded.negative,
                    roll_key = excluded.roll_key,
                    price = excluded.price,
                    rank = excluded.rank,
                    body = excluded.body,
                    revision = excluded.revision,
                    last_seen_at = excluded.last_seen_at,
                    updated_at = excluded.updated_at
                """,
                (
                    contract_id,
                    row["weapon"],
                    row["positives"],
                    row["negative"],
                    row["roll_key"],
                    row["price"],
                    row["rank"],
                    row["body"],
                    row["revision"],
                    old["first_seen_at"] if old else stamp,
                    stamp,
                    stamp if changed else old["updated_at"],
                ),
            )
        return len(set(prepared) - set(previous))
