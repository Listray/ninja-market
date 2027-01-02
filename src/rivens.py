"""Свои моды разлома с прямой продажей и оценка выкупа."""

from __future__ import annotations

import copy
import itertools
import math
import random
import sqlite3
import threading
import time
from datetime import datetime, timezone

from market import CONTRACT_SEARCH_BUDGET, MarketClient, MarketError, MarketRateLimitError, set_lane
from riven_splicing import SPLICED_STATS

MAX_RANK = 8
RANK_PLATINUM = 16
VALUABLE_STAT = math.log(1.25)
ACCEPTABLE_STAT = math.log(1.05)
MIN_STAT_SUPPORT = 3
CONTRACT_HALF_LIFE_DAYS = 7.0
COEFFICIENT_SUPPORT_SCALE = 25.0
EXACT_QUALITY_BYPASS_COUNT = 2
GARBAGE_SUPPORT = 12.0
ROLL_PREMIUM = math.log(1.5)
ONLINE = {"online", "ingame"}
BOOK_SECONDS = 90
REFRESH_SECONDS = 150
ROLL_HELPER_CACHE_SECONDS = 120
ROLL_HELPER_RETRY_SECONDS = (5.0, 15.0, 30.0)
REROLL_QUOTE_CACHE_SECONDS = 60 * 60 * 24
REROLL_QUOTE_MIN_OFFERS = 12
ARCHIVE_RATE_LIMIT_SECONDS = 900
CREATE_DRAFT_ID = "manual-create"
POLARITIES = {"madurai", "naramon", "vazarin", "zenurik", "unairu", "penjaga", "umbra"}


class AcceptAllHistory:
    def select(self, records: list[dict], **_context) -> list[dict]:
        return records


class _TaskCancelled(Exception):
    pass


def _task_id(value: object) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return -1


class RivenBook:
    def __init__(self, client: MarketClient, inbox=None, archive=None, history_policy=None, store=None) -> None:
        self._client = client
        self._inbox = inbox
        self._archive = archive
        self._store = store
        self._history_policy = history_policy or AcceptAllHistory()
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
        self._tasks: dict[int, dict] = {}
        self._task_queue: list[int] = []
        self._task_id = 0
        self._task_cond = threading.Condition()
        self._roll_helper_cache: dict[str, tuple[float, dict]] = {}
        self._roll_helper_refreshes: dict[tuple, tuple[float, dict | None]] = {}
        self._warm_done = 0
        self._warm_total = 3
        self._archive_started = False
        self._archive_enabled = store.meta_get("rivens_archive_enabled") != "0" if store is not None else True
        self._archive_wake = threading.Event()
        self._maintenance_lock = threading.Lock()
        threading.Thread(target=self._loop, name="rivens", daemon=True).start()
        threading.Thread(target=self._task_loop, name="riven-tasks", daemon=True).start()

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

    def close(self) -> None:
        if self._archive is not None:
            self._archive.close()

    def archive_enabled(self) -> bool:
        with self._lock:
            return self._archive_enabled

    def set_archive_enabled(self, enabled: bool) -> None:
        with self._lock:
            self._archive_enabled = enabled
        if self._store is not None:
            self._store.meta_set("rivens_archive_enabled", "1" if enabled else "0")
        if enabled:
            self.start_archive()
        self._archive_wake.set()

    def archive_size(self) -> int:
        return self._archive.size_bytes() if self._archive is not None else 0

    def storage_limit_mb(self) -> int:
        if self._store is None:
            return 1024
        try:
            return max(400, int(self._store.meta_get("storage_limit_mb", "1024")))
        except (TypeError, ValueError):
            return 1024

    def enforce_storage_limit_async(self) -> None:
        threading.Thread(target=self.enforce_storage_limit, name="riven-storage", daemon=True).start()

    def enforce_storage_limit(self) -> None:
        if self._archive is None or not self._maintenance_lock.acquire(blocking=False):
            return
        try:
            limit = self.storage_limit_mb() * 1024 * 1024
            current = self._archive.size_bytes()
            if current > limit:
                result = self._archive.trim_to(int(limit * 0.8))
                print(
                    f"Хранилище: удалено старых контрактов {result['removed']}, "
                    f"размер {result['before']} → {result['after']} байт",
                    flush=True,
                )
        except (OSError, sqlite3.Error) as exc:
            print(f"Хранилище: не удалось ограничить размер: {exc}", flush=True)
        finally:
            self._maintenance_lock.release()

    def start_archive(self) -> None:
        with self._lock:
            if self._archive is None or self._archive_started or not self._archive_enabled:
                return
            self._archive_started = True
        threading.Thread(target=self._archive_loop, name="riven-archive", daemon=True).start()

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

    def create_draft(self) -> dict:
        if self._archive is None:
            return {"draft": None}
        return {"draft": self._archive.draft(CREATE_DRAFT_ID)}

    def save_create_draft(self, payload: dict) -> dict:
        draft = payload.get("draft")
        if not isinstance(draft, dict):
            return {"error": "Черновик заполнен неверно"}
        if self._archive is None:
            return {"error": "Локальный архив недоступен"}
        updated_at = self._archive.save_draft(CREATE_DRAFT_ID, draft)
        return {"ok": True, "updatedAt": updated_at}

    def clear_create_draft(self) -> dict:
        if self._archive is None:
            return {"error": "Локальный архив недоступен"}
        self._archive.delete_draft(CREATE_DRAFT_ID)
        return {"ok": True}

    def reroll_quote(self, payload: dict) -> dict:
        try:
            self._ensure_names()
        except MarketError as exc:
            return {"error": str(exc)}
        weapon_slug = payload.get("weapon")
        with self._lock:
            weapon = self._weapon_data.get(weapon_slug) if isinstance(weapon_slug, str) else None
        if weapon is None:
            return {"error": "Выберите оружие из списка"}

        cached = self._archive.latest_search(weapon_slug, [], "") if self._archive is not None else None
        if cached:
            stats = cached.get("priceStats", {}).get("fodder", {})
            count = stats.get("count")
            price = stats.get("p25")
            try:
                requested_at = datetime.fromisoformat(cached["requestedAt"])
                if requested_at.tzinfo is None:
                    requested_at = requested_at.replace(tzinfo=timezone.utc)
                age = (datetime.now(timezone.utc) - requested_at).total_seconds()
            except (KeyError, TypeError, ValueError):
                age = REROLL_QUOTE_CACHE_SECONDS + 1
            if (
                0 <= age <= REROLL_QUOTE_CACHE_SECONDS
                and isinstance(count, int) and not isinstance(count, bool) and count >= REROLL_QUOTE_MIN_OFFERS
                and isinstance(price, (int, float)) and not isinstance(price, bool) and math.isfinite(price) and price >= 1
            ):
                estimate = _round(price)
                return {
                    "estimate": estimate,
                    "kind": "fodder",
                    "confidence": "high",
                    "count": count,
                    "source": "archive",
                    "requestedAt": cached["requestedAt"],
                    "explanation": [f"База переролла: {estimate} п.", f"Предложений модов под реролл: {count}."],
                }

        row = {
            "id": "",
            "weaponSlug": weapon_slug,
            "positiveSlugs": [],
            "positives": [],
            "negativeSlug": "",
            "negative": "",
            "maxRank": False,
            "rollKind": False,
        }
        try:
            book = self._book(weapon_slug, [row])
        except MarketError as exc:
            return {"error": str(exc)}
        result = quote_info(row, book)
        fodder = [offer for offer in book if offer.id and not offer.roll]
        result.update({
            "count": len(_sample(fodder)),
            "source": "market",
            "requestedAt": datetime.now(timezone.utc).isoformat(),
        })
        return result

    def buy_quote(self, weapon_slug: str, excluded_ids: set[str] | None = None) -> dict:
        try:
            self._ensure_names()
        except MarketError as exc:
            return {"error": str(exc)}
        with self._lock:
            weapon = self._weapon_data.get(weapon_slug) if isinstance(weapon_slug, str) else None
            own_ids = set(self._mine)
        if weapon is None:
            return {"error": "Выберите оружие из списка"}
        try:
            auctions = self._search(weapon_slug, [], "")
        except MarketError as exc:
            return {"error": str(exc)}
        offer = cheapest_contract(auctions, own_ids, excluded_ids)
        roll_cost = self.reroll_quote({"weapon": weapon_slug})
        if roll_cost.get("error"):
            return {"error": roll_cost["error"]}
        result = {
            "item": {"id": weapon_slug, "slug": weapon_slug, "name": weapon["name"], "nameEn": weapon["name"]},
            "offer": None,
            "rollCost": roll_cost,
        }
        if offer:
            owner = offer.get("owner") if isinstance(offer.get("owner"), dict) else {}
            item = offer.get("item") if isinstance(offer.get("item"), dict) else {}
            roll = str(item.get("name") or weapon["name"])
            rank = item.get("mod_rank") if isinstance(item.get("mod_rank"), int) and not isinstance(item.get("mod_rank"), bool) else None
            result["offer"] = {
                "id": str(offer.get("id") or ""),
                "seller": owner.get("ingameName") or owner.get("ingame_name"),
                "status": owner.get("status") or "online",
                "price": offer.get("buyout_price"),
                "quantity": 1,
                "rank": rank,
                "name": roll,
                "nameEn": roll,
                "variant": f"{roll} · ранг {rank}" if rank is not None else roll,
            }
        return result

    def roll_helper_start(self, payload: dict) -> dict:
        try:
            self._ensure_names()
        except MarketError as exc:
            return {"error": str(exc)}
        weapon_slug = payload.get("weapon")
        with self._lock:
            weapon = self._weapon_data.get(weapon_slug) if isinstance(weapon_slug, str) else None
            if weapon is None:
                return {"error": "Выберите оружие из списка"}
            tasks = _roll_helper_tasks(weapon, self._attribute_data)
            cached = self._roll_helper_cache.get(weapon_slug)
            weapon_name = self._weapons.get(weapon_slug, weapon_slug)
        with self._task_cond:
            for task in self._tasks.values():
                if task["kind"] == "roll-helper" and task["weapon"] == weapon_slug and self._task_running_locked(task):
                    return self._task_snapshot_locked(task)
        origin = {"type": "roll-helper", "weapon": weapon_slug, "weaponName": weapon_name}
        if cached and time.monotonic() - cached[0] < ROLL_HELPER_CACHE_SECONDS:
            return self._enqueue_task("roll-helper", origin, {"weapon": weapon_slug, "tasks": tasks}, len(tasks) + 1, result=copy.deepcopy(cached[1]))
        return self._enqueue_task("roll-helper", origin, {"weapon": weapon_slug, "tasks": tasks}, len(tasks) + 1)

    def roll_helper_status(self, job_id: object) -> dict:
        return self.task_status(job_id)

    def roll_helper_cancel(self, job_id: object) -> dict:
        with self._task_cond:
            task = self._tasks.get(_task_id(job_id))
            if task:
                task["cancel"].set()
                task["status"] = "cancelled"
                self._task_cond.notify_all()
        return {"ok": True}

    def roll_helper_refresh(self, payload: dict) -> dict:
        try:
            self._ensure_names()
        except MarketError as exc:
            return {"error": str(exc)}
        weapon = payload.get("weapon")
        kind = payload.get("kind")
        slug = payload.get("slug")
        with self._lock:
            weapon_data = self._weapon_data.get(weapon) if isinstance(weapon, str) else None
            specs = _roll_helper_tasks(weapon_data, self._attribute_data) if weapon_data else []
            spec = next((row for row in specs if row[0] == kind and row[1] == slug), None)
            cached = self._roll_helper_cache.get(weapon)
        if spec is None:
            return {"error": "Характеристика несовместима с этим оружием"}
        _kind, _slug, name = spec
        try:
            auctions = self._fetch_search(weapon, [slug] if kind == "positive" else [], slug if kind == "negative" else "")
        except MarketError as exc:
            return {"error": str(exc)}
        auctions = self._with_archive(weapon, auctions)
        stat = _roll_helper_stat(auctions, slug, kind, name, self._stats)
        now = time.monotonic()
        with self._task_cond:
            result = copy.deepcopy(cached[1]) if cached else None
            if result is None:
                candidates = [task for task in self._tasks.values() if task["kind"] == "roll-helper" and task["weapon"] == weapon and task["result"]]
                if candidates:
                    result = copy.deepcopy(candidates[-1]["result"])
            result = _roll_helper_with_stat(result, kind, slug, stat)
            for task in self._tasks.values():
                if task["kind"] == "roll-helper" and task["weapon"] == weapon and task["result"]:
                    task["result"] = _roll_helper_with_stat(task["result"], kind, slug, stat)
        with self._lock:
            self._roll_helper_cache[weapon] = (now, copy.deepcopy(result))
            self._roll_helper_refreshes[(weapon, kind, slug)] = (now, copy.deepcopy(stat))
            self._searches[(weapon, tuple([slug]) if kind == "positive" else (), slug if kind == "negative" else "")] = (now, auctions)
        return {"ok": True, "weapon": weapon, "kind": kind, "slug": slug, "stat": stat, **result}

    def tasks(self) -> list[dict]:
        with self._task_cond:
            ordered = sorted(self._tasks.values(), key=lambda task: (not self._task_running_locked(task), -task["id"]))
            return [self._task_snapshot_locked(task) for task in ordered[:20]]

    def task_status(self, job_id: object) -> dict:
        with self._task_cond:
            task = self._tasks.get(_task_id(job_id))
            if not task:
                return {"error": "Задача не найдена"}
            return self._task_snapshot_locked(task)

    def _enqueue_task(self, kind: str, origin: dict, payload: dict, total: int, result: dict | None = None) -> dict:
        with self._task_cond:
            self._task_id += 1
            task = {
                "id": self._task_id,
                "kind": kind,
                "origin": copy.deepcopy(origin),
                "payload": payload,
                "weapon": payload.get("weapon", ""),
                "status": "done" if result is not None else "queued",
                "done": total if result is not None else 0,
                "total": total,
                "error": "",
                "notice": "",
                "result": copy.deepcopy(result),
                "started": time.monotonic(),
                "cancel": threading.Event(),
            }
            self._tasks[task["id"]] = task
            if result is None:
                self._task_queue.append(task["id"])
                self._task_queue.sort(key=lambda task_id: (self._tasks[task_id]["kind"] == "roll-helper", task_id))
                self._task_cond.notify_all()
            return self._task_snapshot_locked(task)

    def _task_running_locked(self, task: dict) -> bool:
        return task["status"] in ("queued", "running")

    def _task_snapshot_locked(self, task: dict) -> dict:
        snapshot = {
            "id": task["id"],
            "kind": task["kind"],
            "weapon": task["weapon"],
            "status": task["status"],
            "running": self._task_running_locked(task),
            "doneCount": task["done"],
            "total": task["total"],
            "error": task["error"],
            "notice": task["notice"],
            "origin": copy.deepcopy(task["origin"]),
            "result": copy.deepcopy(task["result"]),
        }
        if task["kind"] == "roll-helper" and task["result"]:
            snapshot.update(copy.deepcopy(task["result"]))
        return snapshot

    def _task_loop(self) -> None:
        set_lane("interactive")
        while True:
            with self._task_cond:
                while not self._task_queue:
                    self._task_cond.wait()
                task_id = self._task_queue.pop(0)
                task = self._tasks[task_id]
                if task["status"] == "cancelled":
                    continue
                task["status"] = "running"
            try:
                if task["kind"] == "roll-helper":
                    result = self._roll_helper_analyze(task)
                else:
                    result = self._valuation_analyze(task)
            except _TaskCancelled:
                continue
            except MarketError as exc:
                result = None
                with self._task_cond:
                    task["error"] = str(exc)
                    task["notice"] = ""
            if task["kind"] == "roll-helper" and result is not None:
                result = self._merge_roll_helper_refreshes(task, result)
            with self._task_cond:
                if task["status"] == "cancelled":
                    continue
                task["result"] = result
                task["status"] = "error" if task["error"] else "done"
                task["done"] = task["total"] if result is not None else task["done"]
                snapshot = self._task_snapshot_locked(task)
            if task["kind"] == "roll-helper" and result is not None:
                with self._lock:
                    self._roll_helper_cache[task["weapon"]] = (time.monotonic(), copy.deepcopy(result))
            self._notify_task(snapshot)

    def _notify_task(self, task: dict) -> None:
        if not self._inbox:
            return
        failed = bool(task["error"])
        if task["kind"] == "roll-helper":
            title = "Сбор цен статов не завершён" if failed else "Цены статов собраны"
            body = task["origin"].get("weaponName") or task["weapon"]
        else:
            title = "Оценка разлома не завершена" if failed else "Оценка разлома готова"
            result = task.get("result") or {}
            estimate = result.get("estimate")
            body = task["origin"].get("label") or "Оценка разлома"
            if isinstance(estimate, int):
                body = f"{body}: {estimate} п."
        if failed:
            body = f"{body}. {task['error']}"
        self._inbox.push(title, body, href=f"/rivens?task={task['id']}", key=f"riven-task-{task['id']}")

    def _check_task(self, task: dict) -> None:
        if task["cancel"].is_set() or task["status"] == "cancelled":
            raise _TaskCancelled()

    def _task_search(self, task: dict, weapon: str, positives: list[str], negative: str, label: str) -> list:
        retry = 0
        while True:
            self._check_task(task)
            try:
                return self._search(weapon, positives, negative)
            except MarketRateLimitError:
                if retry >= len(ROLL_HELPER_RETRY_SECONDS):
                    raise
                delay = ROLL_HELPER_RETRY_SECONDS[retry]
                retry += 1
                with self._task_cond:
                    task["notice"] = f"Лимит маркета: повтор «{label}» через {delay:g} с."
                if task["cancel"].wait(delay):
                    raise _TaskCancelled()
                with self._task_cond:
                    task["notice"] = ""

    def _merge_roll_helper_refreshes(self, task: dict, result: dict) -> dict:
        with self._lock:
            refreshed = [
                (kind, slug, stat)
                for (weapon, kind, slug), (created, stat) in self._roll_helper_refreshes.items()
                if weapon == task["weapon"] and created >= task["started"]
            ]
        for kind, slug, stat in refreshed:
            result = _roll_helper_with_stat(result, kind, slug, stat)
        return result

    def _roll_helper_analyze(self, task: dict) -> dict:
        weapon = task["payload"]["weapon"]
        specs = task["payload"]["tasks"]
        results = {(kind, slug): None for kind, slug, _name in specs}
        resolved = set()
        known = {
            str(auction.get("id") or ""): auction
            for auction in self._archived_auctions(weapon)
        }
        fresh = self._task_search(task, weapon, [], "", "все моды оружия")
        complete = len(fresh) < 100
        known.update({str(auction.get("id") or ""): auction for auction in fresh})
        auctions = list(known.values())
        while True:
            for kind, slug, name in specs:
                if results[(kind, slug)] is not None:
                    continue
                stat = _roll_helper_stat(auctions, slug, kind, name, self._stats)
                if stat:
                    results[(kind, slug)] = stat
                    resolved.add((kind, slug))
            if complete:
                resolved = set(results)
            with self._task_cond:
                task["done"] = min(task["total"], task["done"] + 1)
                task["result"] = _roll_helper_result(results)
            pending = [spec for spec in specs if (spec[0], spec[1]) not in resolved]
            if not pending:
                with self._task_cond:
                    task["done"] = task["total"]
                    return _roll_helper_result(results)
            kind, slug, name = pending[0]
            fresh = self._task_search(task, weapon, [slug] if kind == "positive" else [], slug if kind == "negative" else "", name)
            known.update({str(auction.get("id") or ""): auction for auction in fresh})
            auctions = list(known.values())
            resolved.add((kind, slug))
            complete = False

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
        spliced = [stat for stat in stats if stat["url_name"] in SPLICED_STATS]
        if any(not stat["positive"] for stat in spliced):
            return {"error": "Комбинированная характеристика может быть только положительной"}
        if len(spliced) > 1:
            return {"error": "На моде разлома может быть только одна комбинированная характеристика"}
        return weapon, stats, attributes

    def _new_quote_row(self, payload: dict) -> dict:
        prepared = self._prepare_stats(payload)
        if isinstance(prepared, dict):
            return prepared
        weapon, stats, attributes = prepared
        rank = _integer(payload.get("rank"), 0, MAX_RANK)
        if rank is None:
            return {"error": "Ранг мода — целое число от 0 до 8"}
        return {
            "id": "",
            "weaponSlug": weapon["slug"],
            "positives": [attributes[stat["url_name"]]["name"] for stat in stats if stat["positive"]],
            "positiveSlugs": [stat["url_name"] for stat in stats if stat["positive"]],
            "negative": next((attributes[stat["url_name"]]["name"] for stat in stats if not stat["positive"]), ""),
            "negativeSlug": next((stat["url_name"] for stat in stats if not stat["positive"]), ""),
            "maxRank": rank == MAX_RANK,
            "rollKind": sum(stat["positive"] for stat in stats) == 3 and any(not stat["positive"] for stat in stats),
        }

    def quote_new(self, token: str, payload: dict) -> dict:
        row = self._new_quote_row(payload)
        if "error" in row:
            return row
        try:
            book = self._book(row["weaponSlug"], [row])
        except MarketError as exc:
            return {"error": str(exc)}
        return quote_info(row, book)

    def valuation_start(self, token: str, payload: dict) -> dict:
        auction_id = str(payload.get("id") or "")
        source = str(payload.get("source") or "")
        if auction_id:
            row = self._remembered(auction_id)
            if row is None:
                self.set_token(token)
                self._wake.set()
                return {"error": "Данные ещё загружаются, попробуйте через пару секунд"}
            origin = {"type": "price", "auctionId": auction_id, "row": _public(row)}
            label = f"{row['weapon']} {row['roll']}".strip()
        else:
            draft = payload.get("draft") if isinstance(payload.get("draft"), dict) else payload
            row = self._new_quote_row(draft)
            if "error" in row:
                return row
            origin = {
                "type": source if source in {"advanced-edit", "reroll-quote"} else "create",
                "draft": copy.deepcopy(draft),
            }
            label = f"{self._weapons.get(row['weaponSlug'], row['weaponSlug'])} {draft.get('name') or ''}".strip()
        origin["label"] = label
        if not row["rollKind"]:
            try:
                book = self._book(row["weaponSlug"], [row])
            except MarketError as exc:
                return {"error": str(exc)}
            return {"fast": True, "result": quote_info(row, book)}
        return self._enqueue_task("valuation", origin, {"row": row}, len(_queries([row])))

    def _valuation_analyze(self, task: dict) -> dict:
        row = task["payload"]["row"]
        book = self._book(row["weaponSlug"], [row], task=task)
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

    def _archive_loop(self) -> None:
        set_lane("riven_archive")
        while True:
            if not self.archive_enabled():
                self._archive_wake.wait()
                self._archive_wake.clear()
                continue
            try:
                self._ensure_names()
                with self._lock:
                    weapons = dict(self._weapon_data)
                    attributes = dict(self._attribute_data)
                query = _next_archive_query(weapons, attributes, self._archive)
                if query is None:
                    self._archive_wait(60)
                    continue
                if not CONTRACT_SEARCH_BUDGET.allow_background():
                    self._archive_wait(1)
                    continue
                weapon, positives, negative = query
                if self._archive.has_search(weapon, positives, negative):
                    continue
                auctions = self._fetch_search(weapon, positives, negative)
                self.enforce_storage_limit()
                print(
                    f"Архив разломов: {weapon}, плюсы={positives}, минус={negative!r}, "
                    f"контрактов={len(auctions)}",
                    flush=True,
                )
                self._archive_wait(random.uniform(1.0, 3.0))
            except MarketRateLimitError:
                self._archive_wait(ARCHIVE_RATE_LIMIT_SECONDS)
            except MarketError as exc:
                print(f"Архив разломов: {exc}", flush=True)
                self._archive_wait(30)
            except Exception as exc:
                print(f"Архив разломов: ошибка фонового обхода: {exc}", flush=True)
                self._archive_wait(30)

    def _archive_wait(self, seconds: float) -> None:
        self._archive_wake.wait(seconds)
        self._archive_wake.clear()

    def _load(self, token: str) -> None:
        with self._lock:
            self._warm_done = 2 if (self._weapons and self._stats) else 0
            self._warm_total = 3
        try:
            self._ensure_names()
            with self._lock:
                self._warm_done = 2
            auctions = self._client.my_auctions(token)
            if self._archive is not None:
                self._archive.record_contracts(auctions)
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

    def _book(self, weapon: str, rows: list[dict], task: dict | None = None) -> list[Offer]:
        now = time.monotonic()
        signature = tuple(sorted(
            (tuple(sorted(row["positiveSlugs"])), row["negativeSlug"])
            for row in rows
        ))
        key = (weapon, signature)
        with self._lock:
            cached = self._books.get(key)
            if cached and now - cached[0] < BOOK_SECONDS:
                offers = cached[1]
        if cached and now - cached[0] < BOOK_SECONDS:
            if task:
                with self._task_cond:
                    task["done"] = task["total"]
            return offers
        found: dict[str, Offer] = {}
        for auction in self._archived_auctions(weapon):
            offer = _offer(auction)
            if offer:
                found[offer.id] = offer

        def fetch(positives: list[str], negative: str, label: str) -> list:
            auctions = self._task_search(task, weapon, positives, negative, label) if task else self._search(weapon, positives, negative)
            for auction in auctions:
                offer = _offer(auction)
                if offer:
                    found[offer.id] = offer
            if task:
                with self._task_cond:
                    task["done"] = min(task["total"], task["done"] + 1)
            return auctions

        if len(rows) != 1 or not rows[0]["rollKind"]:
            fetch([], "", "база переролла")
        else:
            row = rows[0]
            broad = fetch([], "", "база переролла")
            exact_covered = len(broad) < 100
            if not exact_covered:
                names = dict(zip(row["positiveSlugs"], row["positives"]))
                for slug in row["positiveSlugs"]:
                    auctions = fetch([slug], "", names.get(slug, slug))
                    exact_covered = exact_covered or len(auctions) < 100
                if row["negativeSlug"]:
                    auctions = fetch([], row["negativeSlug"], row["negative"])
                    exact_covered = exact_covered or len(auctions) < 100
                if not exact_covered:
                    fetch(sorted(row["positiveSlugs"]), row["negativeSlug"], "точный набор")
        offers = list(found.values())
        with self._lock:
            self._books[key] = (time.monotonic(), offers)
        if task:
            with self._task_cond:
                task["done"] = task["total"]
        return offers

    def _search(self, weapon: str, positives: list[str], negative: str) -> list:
        key = (weapon, tuple(positives), negative)
        now = time.monotonic()
        with self._lock:
            cached = self._searches.get(key)
            if cached and now - cached[0] < BOOK_SECONDS:
                return cached[1]
        auctions = self._fetch_search(weapon, positives, negative)
        with self._lock:
            self._searches[key] = (time.monotonic(), auctions)
        return auctions

    def _fetch_search(self, weapon: str, positives: list[str], negative: str) -> list:
        auctions = self._client.riven_auctions(weapon, positives or None, negative)
        if self._archive is not None:
            self._archive.record_search(
                weapon,
                positives,
                negative,
                auctions,
                price_stats=_search_price_stats(auctions),
            )
        return auctions

    def _archived_auctions(self, weapon: str) -> list[dict]:
        if self._archive is None:
            return []
        records = self._archive.contracts(weapon)
        selected = self._history_policy.select(records, weapon=weapon, now=time.time())
        return [record["body"] for record in selected]

    def _with_archive(self, weapon: str, auctions: list[dict]) -> list[dict]:
        known = {
            str(auction.get("id") or ""): auction
            for auction in self._archived_auctions(weapon)
        }
        known.update({str(auction.get("id") or ""): auction for auction in auctions})
        return list(known.values())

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


def _next_archive_query(weapons: dict[str, dict], attributes: dict[str, dict], archive) -> tuple | None:
    counts = archive.weapon_counts()
    ordered = sorted(
        weapons.values(),
        key=lambda row: (counts.get(row["slug"], 0), row["name"].casefold()),
    )
    searched_by_weapon = {}
    support_by_weapon = {}
    for stat_count in range(5):
        for weapon in ordered:
            slug = weapon["slug"]
            if slug not in searched_by_weapon:
                searched_by_weapon[slug] = archive.search_keys(slug)
                support_by_weapon[slug] = _archive_support(
                    [record["body"] for record in archive.contracts(slug)]
                )
            searched = searched_by_weapon[slug]
            support = support_by_weapon[slug]
            candidates = []
            for positives, negative in _archive_candidates(weapon, attributes, stat_count):
                key = (positives, negative)
                if key not in searched:
                    candidates.append(key)
            if candidates:
                positives, negative = min(candidates, key=lambda key: (support.get(key, 0), key))
                return slug, list(positives), negative
    return None


def _archive_candidates(weapon: dict, attributes: dict[str, dict], stat_count: int):
    specs = _roll_helper_tasks(weapon, attributes)
    positives = sorted(slug for kind, slug, _name in specs if kind == "positive")
    negatives = sorted(slug for kind, slug, _name in specs if kind == "negative")
    for positive_count in range(4):
        negative_count = stat_count - positive_count
        if negative_count not in (0, 1):
            continue
        for combination in itertools.combinations(positives, positive_count):
            if not negative_count:
                yield combination, ""
            else:
                for negative in negatives:
                    if negative not in combination:
                        yield combination, negative


def _archive_support(auctions: list[dict]) -> dict[tuple, int]:
    support: dict[tuple, int] = {}
    for auction in auctions:
        offer = _offer(auction)
        if not offer:
            continue
        positives = sorted(offer.positives)
        for size in range(len(positives) + 1):
            for combination in itertools.combinations(positives, size):
                key = (combination, "")
                support[key] = support.get(key, 0) + 1
                if offer.negative:
                    key = (combination, offer.negative)
                    support[key] = support.get(key, 0) + 1
    return support


def _roll_helper_tasks(weapon: dict, attributes: dict[str, dict]) -> list[tuple]:
    tasks = []
    for stat in sorted(attributes.values(), key=lambda row: row["name"].casefold()):
        if stat["exclusiveTo"] and weapon["rivenType"] not in stat["exclusiveTo"]:
            continue
        if not stat["negativeOnly"]:
            tasks.append(("positive", stat["slug"], stat["name"]))
        if not stat["positiveOnly"]:
            tasks.append(("negative", stat["slug"], stat["name"]))
    return tasks


def _roll_helper_entries(auctions: list[dict], slug: str, kind: str) -> list[tuple[Offer, dict]]:
    entries = []
    seen = set()
    for auction in auctions:
        offer = _offer(auction)
        if not offer or not offer.roll or offer.price == 1 or offer.id in seen:
            continue
        if kind == "positive" and slug not in offer.positives:
            continue
        if kind == "negative" and offer.negative != slug:
            continue
        seen.add(offer.id)
        entries.append((offer, auction))
    return entries


def _roll_helper_stat(auctions: list[dict], slug: str, kind: str, name: str, names: dict[str, str]) -> dict | None:
    entries = _roll_helper_entries(auctions, slug, kind)
    if not entries:
        return None
    offers = [offer for offer, _auction in entries]
    prices = sorted(offer.price for offer in offers)
    ordinary = _percentile(prices, 0.5)
    weighted = _offer_percentile(offers, 0.5)
    markers = []
    notes = {}

    sellers = {}
    for offer, auction in entries:
        owner = auction.get("owner") if isinstance(auction.get("owner"), dict) else {}
        seller = str(owner.get("id") or owner.get("ingameName") or offer.id)
        sellers[seller] = sellers.get(seller, 0) + 1
    dominant = max(sellers.values())
    if len(sellers) < 4 or dominant * 2 >= len(entries):
        markers.append("M")
        notes["M"] = f"Monopoly: {len(entries)} объявл. от {len(sellers)} продавцов; максимум {dominant} от одного."

    if weighted <= ordinary * 0.75:
        markers.append("O")
        notes["O"] = (
            f"Old: обычная медиана {_round(ordinary)} п., с учётом возраста {_round(weighted)} п. "
            f"(−{_round((1 - weighted / ordinary) * 100)}%)."
        )

    dependency = None
    if kind == "positive":
        partners = set().union(*(offer.positives for offer in offers)) - {slug}
        for partner in sorted(partners):
            with_partner = [offer for offer in offers if partner in offer.positives]
            without_partner = [offer for offer in offers if partner not in offer.positives]
            if len(with_partner) < 4 or len(without_partner) < 4:
                continue
            with_effective = _effective_support([offer.weight for offer in with_partner])
            without_effective = _effective_support([offer.weight for offer in without_partner])
            if with_effective < 4 or without_effective < 4:
                continue
            with_price = _offer_percentile(with_partner, 0.5)
            without_price = _offer_percentile(without_partner, 0.5)
            ratio = with_price / without_price if without_price > 0 else 0.0
            if ratio >= 1.5 and (dependency is None or ratio > dependency[0]):
                dependency = (ratio, partner, with_price, without_price)
    if dependency:
        _ratio, partner, with_price, without_price = dependency
        markers.append("D")
        notes["D"] = (
            f"Dependency: с «{names.get(partner, partner)}» — {_round(with_price)} п., "
            f"без него — {_round(without_price)} п."
        )

    effective = _effective_support([offer.weight for offer in offers])
    if effective < 12:
        markers.append("S")
        notes["S"] = f"Small pool: эффективный размер выборки {effective:.1f} при {len(offers)} объявл."

    return {
        "slug": slug,
        "name": name,
        "median": _round(ordinary),
        "count": len(prices),
        "effective": round(effective, 2),
        "markers": markers,
        "notes": notes,
    }


def _roll_helper_prices(auctions: list[dict], slug: str, kind: str) -> list[int]:
    return sorted(offer.price for offer, _auction in _roll_helper_entries(auctions, slug, kind))


def _search_price_stats(auctions: list[dict]) -> dict:
    groups: dict[str, list[int]] = {}
    for auction in auctions:
        offer = _offer(auction)
        if not offer or offer.price == 1:
            continue
        key = (
            "+".join(sorted(offer.positives)) + "/-" + offer.negative
            if offer.roll
            else "fodder"
        )
        groups.setdefault(key, []).append(offer.price)
    return {
        key: {
            "count": len(prices),
            "p25": _round(_percentile(sorted(prices), 0.25)),
            "median": _round(_percentile(sorted(prices), 0.5)),
        }
        for key, prices in groups.items()
    }


def _roll_helper_order(row: dict) -> tuple:
    median = row["median"]
    return (median is None, -median if median is not None else 0, row["name"].casefold())


def _roll_helper_result(results: dict[tuple, dict | None]) -> dict:
    return {
        "positives": sorted((row for (kind, _slug), row in results.items() if kind == "positive" and row), key=_roll_helper_order),
        "negatives": sorted((row for (kind, _slug), row in results.items() if kind == "negative" and row), key=_roll_helper_order),
    }


def _roll_helper_with_stat(result: dict | None, kind: str, slug: str, stat: dict | None) -> dict:
    updated = copy.deepcopy(result) if result else {"positives": [], "negatives": []}
    key = "positives" if kind == "positive" else "negatives"
    rows = [row for row in updated.get(key, []) if row["slug"] != slug]
    if stat:
        rows.append(stat)
    updated[key] = sorted(rows, key=_roll_helper_order)
    return updated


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
    def __init__(self, offer_id: str, price: int, online: bool, positives: frozenset[str], negative: str, weight: float = 1.0) -> None:
        self.id = offer_id
        self.price = price
        self.online = online
        self.positives = positives
        self.negative = negative
        self.weight = weight

    @property
    def roll(self) -> bool:
        return len(self.positives) == 3 and bool(self.negative)


def quote(row: dict, book: list[Offer]) -> tuple[int | None, str]:
    result = quote_info(row, book)
    return result["estimate"], result["kind"]


def quote_info(row: dict, book: list[Offer]) -> dict:
    if len(SPLICED_STATS.intersection(row["positiveSlugs"])) > 1:
        return {
            "estimate": None,
            "kind": "",
            "low": None,
            "high": None,
            "confidence": "low",
            "explanation": ["На моде разлома не может быть больше одной комбинированной характеристики."],
        }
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
    exact_offers = [offer for offer in rolls if _same(offer, wanted, negative)]
    exact_effective = _effective_support([offer.weight for offer in exact_offers])
    quality_bypassed = len(exact_offers) >= EXACT_QUALITY_BYPASS_COUNT and exact_effective > 0
    quality_error = _quality_error(model, wanted, negative)
    if quality_error:
        return _fodder_result(fodder_prices, bonus, quality_error)

    premium, contributions, coverage = _model_prediction(model, wanted, negative)
    unknown = _unknown_stats(model, wanted, negative)
    if unknown and not quality_bypassed:
        return _fodder_result(
            fodder_prices,
            bonus,
            _uncertain_explanation(row, unknown),
            uncertain=True,
        )
    if premium < ROLL_PREMIUM and not quality_bypassed:
        percent = _round(math.expm1(premium) * 100)
        return _fodder_result(
            fodder_prices,
            bonus,
            f"Суммарная подтверждённая премия: {percent}%; для ролла требуется не менее 50%.",
        )
    model_price = max(floor, floor * math.exp(max(-20.0, min(20.0, premium))))

    exact_weight = exact_effective / (exact_effective + 8) if exact_offers else 0.0
    blended = model_price
    if exact_offers:
        exact_price = _offer_percentile(exact_offers, 0.35)
        blended = math.exp((1 - exact_weight) * math.log(model_price) + exact_weight * math.log(exact_price))
    blended = max(floor, blended)

    model_spread = model["spread"] if model else 0.8
    exact_spread = 0.8
    if len(exact_offers) >= 2:
        exact_spread = max(
            0.08,
            _offer_percentile(exact_offers, 0.75, logarithmic=True)
            - _offer_percentile(exact_offers, 0.25, logarithmic=True),
        )
    spread = (1 - exact_weight) * model_spread + exact_weight * exact_spread

    model_effective = model.get("effectiveCount", model["count"]) if model else 0
    if exact_effective >= 8 and exact_spread < 0.6:
        confidence = "high"
    elif model and model_effective >= 30 and coverage >= 0.75 and model["spread"] < 0.45:
        confidence = "high"
    elif (exact_effective >= 3 and exact_spread < 0.9) or (model and model_effective >= 12 and coverage >= 0.5):
        confidence = "medium"
    else:
        confidence = "low"
    if unknown:
        confidence = "low"
    if confidence == "low":
        spread = max(spread, 0.5)
    spread = max(0.12, min(1.5, spread))

    estimate = _round(blended) + bonus
    low = _round(max(floor, blended * math.exp(-spread))) + bonus
    high = max(estimate, _round(blended * math.exp(spread)) + bonus)
    explanation = [f"База переролла: {base} п."]
    explanation.extend(_contribution_text(row, contributions))
    if quality_bypassed:
        explanation.append("Проверка суммарной премии пропущена: найдено не менее двух точных аналогов.")
    if unknown:
        explanation.append(_uncertain_explanation(row, unknown, fallback=False))
    if exact_offers:
        explanation.append(f"Точных аналогов: {len(exact_offers)}, их вес: {_round(exact_weight * 100)}%.")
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
        "uncertain": bool(unknown),
        "explanation": explanation,
    }


def _fodder_result(prices: list[int], bonus: int, reason: str = "", uncertain: bool = False) -> dict:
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
        "uncertain": uncertain,
        "explanation": explanation,
    }


def _quality_error(model: dict | None, positives: frozenset[str], negative: str) -> str:
    if not model:
        return ""
    coefficients = model.get("rawCoefficients", model["coefficients"])
    support = model.get("effectiveSupport", model["support"])
    for slug in sorted(positives):
        key = "+" + slug
        if support.get(key, 0) >= GARBAGE_SUPPORT and abs(coefficients.get(key, 0.0)) < ACCEPTABLE_STAT:
            return f"Характеристика «{slug}» подтверждённо близка к нулю — это мусорный плюс для ролла."
    peak = max(
        (
            value
            for key, value in coefficients.items()
            if key.startswith("+") and support.get(key, 0) >= GARBAGE_SUPPORT
        ),
        default=0.0,
    )
    strong_floor = max(VALUABLE_STAT, peak * 0.55)
    negative_key = "+" + negative
    if support.get(negative_key, 0) >= GARBAGE_SUPPORT and coefficients.get(negative_key, 0.0) >= strong_floor:
        return "Минус по дорогому для этого оружия стату портит ценный ролл."
    return ""


def _unknown_stats(model: dict | None, positives: frozenset[str], negative: str) -> list[str]:
    if not model:
        return sorted(positives)
    support = model.get("effectiveSupport", model["support"])
    return [slug for slug in sorted(positives) if support.get("+" + slug, 0) < GARBAGE_SUPPORT]


def _uncertain_explanation(row: dict, unknown: list[str], fallback: bool = True) -> str:
    names = dict(zip(row.get("positiveSlugs", []), row.get("positives", [])))
    if row.get("negativeSlug"):
        names[row["negativeSlug"]] = row.get("negative") or row["negativeSlug"]
    labels = ", ".join(f"«{names.get(slug, slug)}»" for slug in unknown)
    if fallback:
        return f"Назначена консервативная цена под переролл: недостаточно данных по {labels}. Это не доказывает, что характеристики мусорные."
    return f"Вклад {labels} не подтверждён данными и не учтён в премии."


def _effective_support(weights: list[float]) -> float:
    total = sum(weights)
    squares = sum(weight * weight for weight in weights)
    return total * total / squares if squares > 0 else 0.0


def _support_confidence(support: float) -> float:
    return 1.0 - math.exp(-((max(0.0, support) / COEFFICIENT_SUPPORT_SCALE) ** 2))


def _weighted_percentile(rows: list[tuple[float, float]], portion: float) -> float:
    ordered = sorted((value, weight) for value, weight in rows if weight > 0)
    if not ordered:
        raise ValueError("Нужна хотя бы одна цена с положительным весом")
    target = sum(weight for _value, weight in ordered) * portion
    cumulative = 0.0
    previous = None
    for value, weight in ordered:
        position = cumulative + weight / 2
        if previous is not None and previous[0] <= target <= position:
            previous_position, previous_value = previous
            part = (target - previous_position) / (position - previous_position)
            return previous_value + (value - previous_value) * part
        if target <= position:
            return float(value)
        previous = (position, value)
        cumulative += weight
    return float(ordered[-1][0])


def _fit_premiums(offers: list[Offer], floor: float) -> dict | None:
    offers = [offer for offer in offers if offer.price != 1]
    positive_support: dict[str, int] = {}
    for offer in offers:
        for slug in offer.positives:
            positive_support[slug] = positive_support.get(slug, 0) + 1
    quarantined = {slug for slug, count in positive_support.items() if count < MIN_STAT_SUPPORT}
    offers = [offer for offer in offers if not quarantined.intersection(offer.positives)]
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
    base_weights = [offer.weight for offer in offers]
    for index, offer in enumerate(offers):
        for key in _feature_keys(offer.positives, pairs):
            columns[indexes[key]].append(index)
        targets.append(math.log(max(1, offer.price) / floor))

    coefficients = [0.0] * len(keys)
    predictions = [0.0] * len(offers)
    weights = list(base_weights)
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
        scale = max(
            0.2,
            1.4826 * _weighted_percentile(
                [(abs(value), weight) for value, weight in zip(residuals, base_weights)],
                0.5,
            ),
        )
        cutoff = 1.345 * scale
        weights = [
            base_weight * (min(1.0, cutoff / abs(value)) if value else 1.0)
            for value, base_weight in zip(residuals, base_weights)
        ]
        if iteration >= 5 and largest_change < 0.0001:
            break

    raw_coefficients = dict(zip(keys, coefficients))
    effective_support = {
        key: _effective_support([base_weights[index] for index in column])
        for key, column in zip(keys, columns)
    }
    confidence = {key: _support_confidence(effective_support[key]) for key in keys}
    coefficients = {key: raw_coefficients[key] * confidence[key] for key in keys}
    final_predictions = [
        sum(coefficients[key] for key in _feature_keys(offer.positives, pairs))
        for offer in offers
    ]
    residuals = [target - prediction for target, prediction in zip(targets, final_predictions)]
    spread = max(
        0.15,
        1.4826 * _weighted_percentile(
            [(abs(value), weight) for value, weight in zip(residuals, base_weights)],
            0.5,
        ),
    )
    return {
        "coefficients": coefficients,
        "rawCoefficients": raw_coefficients,
        "coefficientConfidence": confidence,
        "negativeCoefficients": _negative_premiums(offers),
        "support": {key: len(column) for key, column in zip(keys, columns)},
        "effectiveSupport": effective_support,
        "count": len(offers),
        "effectiveCount": _effective_support(base_weights),
        "quarantined": sorted(quarantined),
        "spread": spread,
    }


def _negative_premiums(offers: list[Offer]) -> dict[str, float]:
    groups: dict[frozenset[str], list[Offer]] = {}
    for offer in offers:
        groups.setdefault(offer.positives, []).append(offer)
    samples: dict[str, list[tuple[float, float]]] = {}
    for group in groups.values():
        if len({offer.negative for offer in group}) < 2:
            continue
        center = _weighted_percentile(
            [(math.log(offer.price), offer.weight) for offer in group],
            0.5,
        )
        for offer in group:
            samples.setdefault(offer.negative, []).append((math.log(offer.price) - center, offer.weight))
    premiums = {}
    for negative, values in samples.items():
        center = _weighted_percentile(values, 0.5)
        support = _effective_support([weight for _value, weight in values])
        premiums[negative] = center * _support_confidence(support)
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
    confidence = model.get("coefficientConfidence", {})
    known = sum(confidence.get(key, 1.0) if key in coefficients else 0.0 for key in main)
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


def _contract_weight(auction: dict, now: datetime | None = None) -> float:
    raw = auction.get("created")
    if not isinstance(raw, str) or not raw:
        return 1.0
    try:
        created = datetime.fromisoformat(raw)
    except ValueError:
        return 1.0
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    current = now or datetime.now(timezone.utc)
    age_days = max(0.0, (current - created).total_seconds() / 86400)
    return max(1e-12, 0.5 ** (age_days / CONTRACT_HALF_LIFE_DAYS))


def cheapest_contract(
    auctions: list[dict],
    own_ids: set[str] | None = None,
    excluded_ids: set[str] | None = None,
) -> dict | None:
    ignored = (own_ids or set()) | (excluded_ids or set())
    offers = []
    for auction in auctions:
        auction_id = str(auction.get("id") or "")
        if not auction_id or auction_id in ignored:
            continue
        if auction.get("closed") is True or auction.get("visible") is False:
            continue
        owner = auction.get("owner") if isinstance(auction.get("owner"), dict) else {}
        if owner.get("status") not in ONLINE:
            continue
        seller = owner.get("ingameName") or owner.get("ingame_name")
        price = auction.get("buyout_price")
        item = auction.get("item") if isinstance(auction.get("item"), dict) else {}
        if item.get("type") != "riven" or not isinstance(seller, str) or not seller.strip():
            continue
        if isinstance(price, int) and not isinstance(price, bool) and price >= 1:
            offers.append(auction)
    return min(offers, key=lambda auction: auction["buyout_price"]) if offers else None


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
    if negative in SPLICED_STATS or len(SPLICED_STATS.intersection(positives)) > 1:
        return None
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
        _contract_weight(auction),
    )


def _same(offer: Offer, positives: frozenset[str], negative: str) -> bool:
    return offer.positives == positives and offer.negative == negative


def _prices(offers: list[Offer]) -> list[int]:
    return sorted(offer.price for offer in offers if offer.price != 1)


def _offer_percentile(offers: list[Offer], portion: float, logarithmic: bool = False) -> float:
    selected = [offer for offer in offers if offer.price != 1]
    if any(offer.weight > 0 for offer in selected):
        return _weighted_percentile(
            [
                (math.log(offer.price) if logarithmic else float(offer.price), offer.weight)
                for offer in selected
            ],
            portion,
        )
    prices = [math.log(offer.price) if logarithmic else offer.price for offer in selected]
    return _percentile(prices, portion)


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
        "rollKind": row["rollKind"],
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
