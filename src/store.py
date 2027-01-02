"""Локальный кэш каталога и срезов Дуканатора."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from pathlib import Path

from paths import data_root

DB_PATH = data_root() / "market.db"


class Store:
    def __init__(self, path: Path = DB_PATH) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._con = sqlite3.connect(path, check_same_thread=False)
        self._con.row_factory = sqlite3.Row
        self._con.executescript(
            """
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS items (
                id TEXT PRIMARY KEY,
                slug TEXT NOT NULL,
                name TEXT NOT NULL,
                ducats INTEGER,
                is_set INTEGER NOT NULL,
                vaulted INTEGER NOT NULL
            );            CREATE TABLE IF NOT EXISTS snapshots (
                frame TEXT PRIMARY KEY,
                taken_at TEXT,
                body TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS remembered (
                id TEXT PRIMARY KEY,
                token TEXT NOT NULL,
                name TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS flip_items (
                slug TEXT PRIMARY KEY,
                name TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS flip_pairs (
                id TEXT PRIMARY KEY,
                slug TEXT NOT NULL,
                name TEXT NOT NULL,
                variant TEXT NOT NULL,
                buyer TEXT NOT NULL,
                buyer_price INTEGER NOT NULL,
                buyer_qty INTEGER NOT NULL,
                quantity INTEGER NOT NULL,
                cost INTEGER NOT NULL,
                profit INTEGER NOT NULL,
                multi INTEGER NOT NULL,
                detail TEXT NOT NULL,
                found_at TEXT NOT NULL,
                checked_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS trade_strategy (
                order_id TEXT PRIMARY KEY,
                strategy TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS trade_groups (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                parent_id TEXT,
                position INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS trade_membership (
                order_id TEXT PRIMARY KEY,
                group_id TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS trade_links (
                low_id TEXT PRIMARY KEY,
                high_id TEXT NOT NULL UNIQUE
            );
            CREATE TABLE IF NOT EXISTS trade_link_rejections (
                low_id TEXT NOT NULL,
                high_id TEXT NOT NULL,
                PRIMARY KEY (low_id, high_id)
            );
            CREATE TABLE IF NOT EXISTS trade_held (
                order_id TEXT PRIMARY KEY,
                reason TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS trade_pins (
                order_id TEXT PRIMARY KEY,
                body TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS trade_price_unknown (
                order_id TEXT PRIMARY KEY
            );
            CREATE TABLE IF NOT EXISTS live_orders (
                slug TEXT PRIMARY KEY,
                price INTEGER,
                quantity INTEGER,
                seller TEXT,
                fetched_at TEXT NOT NULL,
                found INTEGER NOT NULL
            );
            """
        )
        # Миграция: английские названия для шёпота торговцам.
        try:
            self._con.execute("ALTER TABLE items ADD COLUMN name_en TEXT")
        except sqlite3.OperationalError:
            pass
        for statement in (
            "ALTER TABLE flip_items ADD COLUMN name_en TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE flip_pairs ADD COLUMN name_en TEXT NOT NULL DEFAULT ''",
        ):
            try:
                self._con.execute(statement)
            except sqlite3.OperationalError:
                pass

    def close(self) -> None:
        with self._lock:
            self._con.close()

    def save_refresh(
        self,
        items: list[tuple],
        hour: list[dict],
        day: list[dict],
        hour_at: str | None,
        day_at: str | None,
        fetched_at: str,
    ) -> None:
        with self._lock:
            self._con.execute("DELETE FROM items")
            self._con.executemany(
                "INSERT INTO items (id, slug, name, name_en, ducats, is_set, vaulted) VALUES (?, ?, ?, ?, ?, ?, ?)",
                items,
            )
            self._write_snapshot("hour", hour_at, hour)
            self._write_snapshot("day", day_at, day)
            self._con.execute(
                "INSERT INTO meta (key, value) VALUES ('fetched_at', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (fetched_at,),
            )
            self._con.execute("DELETE FROM meta WHERE key = 'last_error'")
            self._con.commit()

    def save_error(self, message: str) -> None:
        with self._lock:
            self._con.execute(
                "INSERT INTO meta (key, value) VALUES ('last_error', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (message,),
            )
            self._con.commit()

    def board_source(self) -> dict:
        with self._lock:
            items = {
                row["id"]: dict(row)
                for row in self._con.execute("SELECT * FROM items")
            }
            snapshots = {}
            for row in self._con.execute("SELECT frame, taken_at, body FROM snapshots"):
                snapshots[row["frame"]] = {
                    "taken_at": row["taken_at"],
                    "entries": json.loads(row["body"]),
                }
            meta = {
                row["key"]: row["value"]
                for row in self._con.execute("SELECT key, value FROM meta")
            }
        return {"items": items, "snapshots": snapshots, "meta": meta}

    def device_id(self) -> str:
        with self._lock:
            row = self._con.execute("SELECT value FROM meta WHERE key = 'device_id'").fetchone()
            if row:
                return row["value"]
            import uuid

            value = str(uuid.uuid4())
            self._con.execute(
                "INSERT INTO meta (key, value) VALUES ('device_id', ?)",
                (value,),
            )
            self._con.commit()
            return value

    def remembered_sessions(self) -> list[dict]:
        with self._lock:
            rows = self._con.execute("SELECT id, token, name FROM remembered")
            return [dict(row) for row in rows]

    def save_remembered(self, session_id: str, token: str, name: str) -> None:
        with self._lock:
            self._con.execute(
                "INSERT INTO remembered (id, token, name) VALUES (?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET token = excluded.token, name = excluded.name",
                (session_id, token, name),
            )
            self._con.commit()

    def delete_remembered(self, session_id: str) -> None:
        with self._lock:
            self._con.execute("DELETE FROM remembered WHERE id = ?", (session_id,))
            self._con.commit()

    def meta_get(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._con.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else default

    def meta_set(self, key: str, value: str) -> None:
        with self._lock:
            self._con.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            self._con.commit()

    def save_flip_items(self, rows: list[tuple[str, str, str]]) -> None:
        with self._lock:
            self._con.execute("DELETE FROM flip_items")
            self._con.executemany(
                "INSERT INTO flip_items (slug, name, name_en) VALUES (?, ?, ?)", rows
            )
            self._con.execute(
                "DELETE FROM flip_pairs WHERE slug NOT IN (SELECT slug FROM flip_items)"
            )
            self._con.commit()

    def flip_slugs(self) -> list[str]:
        with self._lock:
            return [row["slug"] for row in self._con.execute("SELECT slug FROM flip_items ORDER BY slug")]

    def flip_name(self, slug: str) -> str:
        with self._lock:
            row = self._con.execute("SELECT name FROM flip_items WHERE slug = ?", (slug,)).fetchone()
            return row["name"] if row else slug

    def flip_name_en(self, slug: str) -> str:
        with self._lock:
            row = self._con.execute(
                "SELECT name_en FROM flip_items WHERE slug = ?", (slug,)
            ).fetchone()
            return (row["name_en"] or row["name"]) if row else slug

    def replace_flip_pairs(self, slug: str, pairs: list[dict], checked_at: str) -> list[dict]:
        with self._lock:
            previous = {
                row["id"]: row["found_at"]
                for row in self._con.execute("SELECT id, found_at FROM flip_pairs WHERE slug = ?", (slug,))
            }
            self._con.execute("DELETE FROM flip_pairs WHERE slug = ?", (slug,))
            created = []
            for pair in pairs:
                found_at = previous.get(pair["id"], checked_at)
                if pair["id"] not in previous:
                    created.append(pair)
                self._con.execute(
                    """
                    INSERT INTO flip_pairs (
                        id, slug, name, name_en, variant, buyer, buyer_price, buyer_qty,
                        quantity, cost, profit, multi, detail, found_at, checked_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pair["id"], slug, pair["name"], pair.get("nameEn") or pair["name"],
                        pair["variant"], pair["buyer"],
                        pair["buyerPrice"], pair["buyerQty"], pair["quantity"], pair["cost"],
                        pair["profit"], 1 if pair["multi"] else 0, json.dumps(pair["fills"], ensure_ascii=False),
                        found_at, checked_at,
                    ),
                )
            self._con.commit()
            return created

    def flip_pairs(self) -> list[dict]:
        with self._lock:
            rows = self._con.execute(
                "SELECT * FROM flip_pairs ORDER BY profit DESC, found_at DESC"
            )
            return [self._pair_row(row) for row in rows]

    def stale_flip_slugs(self, min_profit: int, older_than: str) -> list[str]:
        with self._lock:
            rows = self._con.execute(
                """
                SELECT DISTINCT slug FROM flip_pairs
                WHERE profit >= ? AND checked_at < ?
                ORDER BY checked_at
                """,
                (min_profit, older_than),
            )
            return [row["slug"] for row in rows]

    def _pair_row(self, row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "slug": row["slug"],
            "name": row["name"],
            "nameEn": row["name_en"] or row["name"],
            "variant": row["variant"],
            "buyer": row["buyer"],
            "buyerPrice": row["buyer_price"],
            "buyerQty": row["buyer_qty"],
            "quantity": row["quantity"],
            "cost": row["cost"],
            "profit": row["profit"],
            "multi": bool(row["multi"]),
            "fills": json.loads(row["detail"]),
            "foundAt": row["found_at"],
            "checkedAt": row["checked_at"],
        }

    def part_slugs(self) -> list[str]:
        with self._lock:
            rows = self._con.execute(
                """
                SELECT slug FROM items
                WHERE is_set = 0 AND slug != '' AND ducats IN (15, 25, 45, 65, 100)
                ORDER BY name
                """
            )
            return [row["slug"] for row in rows]

    def ducat_info(self, slug: str) -> tuple[str, int | None] | None:
        with self._lock:
            row = self._con.execute(
                "SELECT name, ducats FROM items WHERE slug = ?", (slug,)
            ).fetchone()
            if not row:
                return None
            return (row["name"], row["ducats"])

    def save_live(self, slug: str, quote: dict | None, fetched_at: str) -> None:
        if quote is None:
            values = (slug, None, None, "", fetched_at, 0)
        else:
            values = (slug, quote["price"], quote["quantity"], quote["seller"], fetched_at, 1)
        with self._lock:
            self._con.execute(
                """
                INSERT INTO live_orders (slug, price, quantity, seller, fetched_at, found)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(slug) DO UPDATE SET
                    price = excluded.price,
                    quantity = excluded.quantity,
                    seller = excluded.seller,
                    fetched_at = excluded.fetched_at,
                    found = excluded.found
                """,
                values,
            )
            self._con.commit()

    def live_quotes(self) -> dict[str, dict]:
        with self._lock:
            rows = self._con.execute(
                "SELECT slug, price, quantity, seller, fetched_at, found FROM live_orders"
            )
            quotes = {}
            for row in rows:
                quotes[row["slug"]] = {
                    "price": row["price"] if row["found"] else None,
                    "quantity": row["quantity"],
                    "seller": row["seller"] or "",
                    "fetchedAt": row["fetched_at"],
                }
            return quotes

    def held_orders(self) -> dict[str, str]:
        with self._lock:
            rows = self._con.execute("SELECT order_id, reason FROM trade_held")
            return {row["order_id"]: row["reason"] for row in rows}

    def hold_reason(self, order_id: str) -> str:
        with self._lock:
            row = self._con.execute(
                "SELECT reason FROM trade_held WHERE order_id = ?",
                (order_id,),
            ).fetchone()
            return row["reason"] if row else ""

    def hold_order(self, order_id: str, reason: str) -> None:
        with self._lock:
            self._con.execute(
                "INSERT INTO trade_held (order_id, reason) VALUES (?, ?) "
                "ON CONFLICT(order_id) DO UPDATE SET reason = excluded.reason",
                (order_id, reason),
            )
            self._con.commit()

    def release_order(self, order_id: str) -> None:
        with self._lock:
            self._con.execute("DELETE FROM trade_held WHERE order_id = ?", (order_id,))
            self._con.commit()

    def release_unknown(self, known: set[str]) -> None:
        with self._lock:
            rows = self._con.execute("SELECT order_id FROM trade_held").fetchall()
            stale = [row["order_id"] for row in rows if row["order_id"] not in known]
            for order_id in stale:
                self._con.execute("DELETE FROM trade_held WHERE order_id = ?", (order_id,))
                self._con.execute("DELETE FROM trade_price_unknown WHERE order_id = ?", (order_id,))
            if stale:
                self._con.commit()

    def trade_strategies(self) -> dict[str, str]:
        with self._lock:
            rows = self._con.execute("SELECT order_id, strategy FROM trade_strategy")
            return {row["order_id"]: row["strategy"] for row in rows}

    def save_trade_strategy(self, order_id: str, strategy: str) -> None:
        with self._lock:
            if strategy == "manual":
                self._con.execute("DELETE FROM trade_strategy WHERE order_id = ?", (order_id,))
            else:
                self._con.execute(
                    "INSERT INTO trade_strategy (order_id, strategy) VALUES (?, ?) "
                    "ON CONFLICT(order_id) DO UPDATE SET strategy = excluded.strategy",
                    (order_id, strategy),
                )
            self._con.commit()

    def trade_pins(self) -> dict[str, dict]:
        with self._lock:
            rows = self._con.execute("SELECT order_id, body FROM trade_pins")
            pins = {}
            for row in rows:
                try:
                    body = json.loads(row["body"])
                except json.JSONDecodeError:
                    continue
                if isinstance(body, dict):
                    pins[row["order_id"]] = body
            return pins

    def save_trade_pin(self, order_id: str, body: dict) -> None:
        with self._lock:
            self._con.execute(
                "INSERT INTO trade_pins (order_id, body) VALUES (?, ?) "
                "ON CONFLICT(order_id) DO UPDATE SET body = excluded.body",
                (order_id, json.dumps(body, ensure_ascii=False)),
            )
            self._con.commit()

    def delete_trade_pin(self, order_id: str) -> None:
        with self._lock:
            self._con.execute("DELETE FROM trade_pins WHERE order_id = ?", (order_id,))
            self._con.commit()

    def unknown_price_orders(self) -> set[str]:
        with self._lock:
            rows = self._con.execute("SELECT order_id FROM trade_price_unknown")
            return {row["order_id"] for row in rows}

    def mark_price_unknown(self, order_id: str) -> None:
        with self._lock:
            self._con.execute("INSERT OR IGNORE INTO trade_price_unknown (order_id) VALUES (?)", (order_id,))
            self._con.commit()

    def resolve_price_unknown(self, order_id: str) -> None:
        with self._lock:
            self._con.execute("DELETE FROM trade_price_unknown WHERE order_id = ?", (order_id,))
            self._con.commit()

    def trade_groups(self) -> list[dict]:
        with self._lock:
            rows = self._con.execute(
                "SELECT id, name, parent_id, position FROM trade_groups ORDER BY position, name"
            )
            return [
                {
                    "id": row["id"],
                    "name": row["name"],
                    "parentId": row["parent_id"] or "",
                    "position": row["position"],
                }
                for row in rows
            ]

    def trade_membership(self) -> dict[str, str]:
        with self._lock:
            rows = self._con.execute("SELECT order_id, group_id FROM trade_membership")
            return {row["order_id"]: row["group_id"] for row in rows}

    def trade_links(self) -> list[tuple[str, str]]:
        with self._lock:
            rows = self._con.execute("SELECT low_id, high_id FROM trade_links")
            return [(row["low_id"], row["high_id"]) for row in rows]

    def save_trade_link(self, low_id: str, high_id: str) -> None:
        if not low_id or not high_id or low_id == high_id:
            return
        with self._lock:
            self._con.execute(
                "DELETE FROM trade_links WHERE low_id IN (?, ?) OR high_id IN (?, ?)",
                (low_id, high_id, low_id, high_id),
            )
            self._con.execute(
                "INSERT INTO trade_links (low_id, high_id) VALUES (?, ?)",
                (low_id, high_id),
            )
            self._con.execute(
                "DELETE FROM trade_link_rejections WHERE low_id = ? AND high_id = ?",
                (low_id, high_id),
            )
            self._con.commit()

    def trade_link_rejections(self) -> set[tuple[str, str]]:
        with self._lock:
            rows = self._con.execute("SELECT low_id, high_id FROM trade_link_rejections")
            return {(row["low_id"], row["high_id"]) for row in rows}

    def reject_trade_link(self, low_id: str, high_id: str) -> None:
        if not low_id or not high_id or low_id == high_id:
            return
        with self._lock:
            self._con.execute(
                "INSERT OR IGNORE INTO trade_link_rejections (low_id, high_id) VALUES (?, ?)",
                (low_id, high_id),
            )
            self._con.commit()

    def delete_trade_link(self, order_id: str) -> None:
        if not order_id:
            return
        with self._lock:
            self._con.execute(
                "DELETE FROM trade_links WHERE low_id = ? OR high_id = ?",
                (order_id, order_id),
            )
            self._con.commit()

    def create_trade_group(self, name: str, parent_id: str) -> str:
        title = (name or "").strip()[:80] or "Новая группа"
        parent = parent_id or None
        with self._lock:
            if parent and self._con.execute(
                "SELECT id FROM trade_groups WHERE id = ?", (parent,)
            ).fetchone() is None:
                parent = None
            position = self._con.execute(
                "SELECT COALESCE(MAX(position), 0) + 1 FROM trade_groups WHERE IFNULL(parent_id, '') = ?",
                (parent or "",),
            ).fetchone()[0]
            group_id = uuid.uuid4().hex
            self._con.execute(
                "INSERT INTO trade_groups (id, name, parent_id, position) VALUES (?, ?, ?, ?)",
                (group_id, title, parent, position),
            )
            self._con.commit()
        return group_id

    def rename_trade_group(self, group_id: str, name: str) -> None:
        title = (name or "").strip()[:80]
        if not group_id or not title:
            return
        with self._lock:
            self._con.execute("UPDATE trade_groups SET name = ? WHERE id = ?", (title, group_id))
            self._con.commit()

    def delete_trade_group(self, group_id: str) -> None:
        if not group_id:
            return
        with self._lock:
            row = self._con.execute(
                "SELECT parent_id FROM trade_groups WHERE id = ?", (group_id,)
            ).fetchone()
            if row is None:
                return
            parent = row["parent_id"]
            self._con.execute(
                "UPDATE trade_groups SET parent_id = ? WHERE parent_id = ?",
                (parent, group_id),
            )
            if parent:
                self._con.execute(
                    "UPDATE trade_membership SET group_id = ? WHERE group_id = ?",
                    (parent, group_id),
                )
            else:
                self._con.execute("DELETE FROM trade_membership WHERE group_id = ?", (group_id,))
            self._con.execute("DELETE FROM trade_groups WHERE id = ?", (group_id,))
            self._con.commit()

    def move_trade_order(self, order_id: str, group_id: str) -> None:
        if not order_id:
            return
        with self._lock:
            if group_id and self._con.execute(
                "SELECT id FROM trade_groups WHERE id = ?", (group_id,)
            ).fetchone() is None:
                return
            if group_id:
                self._con.execute(
                    "INSERT INTO trade_membership (order_id, group_id) VALUES (?, ?) "
                    "ON CONFLICT(order_id) DO UPDATE SET group_id = excluded.group_id",
                    (order_id, group_id),
                )
            else:
                self._con.execute("DELETE FROM trade_membership WHERE order_id = ?", (order_id,))
            self._con.commit()

    def order_ids_in_group(self, group_id: str) -> list[str]:
        with self._lock:
            rows = list(self._con.execute("SELECT id, parent_id FROM trade_groups"))
            children: dict[str, list[str]] = {}
            known = set()
            for row in rows:
                known.add(row["id"])
                children.setdefault(row["parent_id"] or "", []).append(row["id"])
            if group_id not in known:
                return []
            wanted = []
            stack = [group_id]
            seen = set()
            while stack:
                current = stack.pop()
                if current in seen:
                    continue
                seen.add(current)
                wanted.append(current)
                stack.extend(children.get(current, []))
            marks = ",".join("?" * len(wanted))
            found = self._con.execute(
                f"SELECT order_id FROM trade_membership WHERE group_id IN ({marks})",
                wanted,
            )
            return [row["order_id"] for row in found]

    def _write_snapshot(self, frame: str, taken_at: str | None, entries: list[dict]) -> None:
        self._con.execute(
            "INSERT INTO snapshots (frame, taken_at, body) VALUES (?, ?, ?) "
            "ON CONFLICT(frame) DO UPDATE SET taken_at = excluded.taken_at, body = excluded.body",
            (frame, taken_at, json.dumps(entries, ensure_ascii=False)),
        )
