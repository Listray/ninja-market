"""Оценка прайм-частей для продажи или переплавки в дукаты."""

from __future__ import annotations

import copy
import hashlib
import json
import math
import statistics
import threading

import catalog
from ducats import BUCKETS, board as ducat_board
from inbox import Inbox
from market import MarketClient, MarketError, set_lane
from store import Store

AUTO_STRATEGIES = {"lightning", "fast", "balanced"}


def _metric(row: dict | None, name: str) -> float | None:
    if not row:
        return None
    for frame in ("day", "hour"):
        value = (row.get(frame) or {}).get(name)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0:
            return float(value)
    return None


def _default_price(values: list[float]) -> int:
    return max(1, math.ceil(min(values) * 1.5)) if values else 1


def default_settings(rows: list[dict]) -> dict:
    parts = [row for row in rows if not row.get("isSet") and row.get("ducats") in BUCKETS]
    prices = [value for row in parts if (value := _metric(row, "price")) is not None]
    ratios = [value for row in parts if (value := _metric(row, "ratio")) is not None]
    return {
        "separate": False,
        "ratio": round(statistics.median(ratios), 2) if ratios else 0,
        "minPrice": _default_price(prices),
        "groupId": "",
        "minPrices": {
            str(bucket): _default_price([
                value for row in parts
                if row.get("ducats") == bucket and (value := _metric(row, "price")) is not None
            ])
            for bucket in BUCKETS
        },
    }


def _ratio(value: object) -> float:
    if isinstance(value, bool):
        raise ValueError("Фильтр дук/пл должен быть неотрицательным числом")
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ValueError("Фильтр дук/пл должен быть неотрицательным числом") from None
    if not math.isfinite(result) or result < 0:
        raise ValueError("Фильтр дук/пл должен быть неотрицательным числом")
    return round(result, 2)


def _price(value: object) -> int:
    if isinstance(value, bool):
        raise ValueError("Минимальные цены должны быть целыми числами от 1")
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ValueError("Минимальные цены должны быть целыми числами от 1") from None
    if not math.isfinite(result) or not result.is_integer() or result < 1:
        raise ValueError("Минимальные цены должны быть целыми числами от 1")
    return int(result)


def normalize_settings(payload: dict) -> dict:
    raw_prices = payload.get("minPrices")
    if not isinstance(raw_prices, dict):
        raise ValueError("Укажите минимальные цены для всех значений дукатов")
    group_id = payload.get("groupId", "")
    if not isinstance(group_id, str):
        raise ValueError("Выберите существующую группу")
    return {
        "separate": bool(payload.get("separate")),
        "ratio": _ratio(payload.get("ratio")),
        "minPrice": _price(payload.get("minPrice")),
        "minPrices": {str(bucket): _price(raw_prices.get(str(bucket))) for bucket in BUCKETS},
        "groupId": group_id,
    }


def evaluate(item: dict, row: dict | None, settings: dict) -> dict:
    price = _metric(row, "price")
    ratio = _metric(row, "ratio")
    ducats = item["ducats"]
    threshold = settings["minPrices"][str(ducats)] if settings["separate"] else settings["minPrice"]
    result = {
        "price": price,
        "ratio": ratio,
        "threshold": threshold,
        "sell": False,
        "reason": "",
    }
    if price is None:
        result["reason"] = "Нет цены в таблице дуканатора"
    elif price < threshold:
        result["reason"] = "Ниже минимальной цены — на дукаты"
    elif not settings["separate"] and ratio is None:
        result["reason"] = "Нет значения дук/пл"
    elif not settings["separate"] and ratio >= settings["ratio"]:
        result["reason"] = "Выгоднее сдать на дукаты"
    else:
        result["sell"] = True
        result["reason"] = "Подходит для продажи"
    return result


def _public_item(item: dict) -> dict:
    i18n = item.get("i18n") if isinstance(item.get("i18n"), dict) else {}
    russian = i18n.get("ru") if isinstance(i18n.get("ru"), dict) else {}
    english = i18n.get("en") if isinstance(i18n.get("en"), dict) else {}
    name_en = english.get("name") if isinstance(english.get("name"), str) else item["slug"]
    return {
        "id": item["id"],
        "slug": item["slug"],
        "name": russian.get("name") if isinstance(russian.get("name"), str) else name_en,
        "nameEn": name_en,
        "ducats": item["ducats"],
    }


class BaronBook:
    def __init__(self, client: MarketClient, store: Store, inbox: Inbox, trade) -> None:
        self._client = client
        self._store = store
        self._inbox = inbox
        self._trade = trade
        self._lock = threading.Lock()
        self._jobs: dict[tuple[str, str], dict] = {}
        self._tasks: dict[str, dict] = {}
        self._task_id = 0

    @staticmethod
    def _profile(profile_name: str) -> str:
        return hashlib.sha256(profile_name.encode("utf-8")).hexdigest()[:24]

    def _rows(self) -> list[dict]:
        return ducat_board(self._store)["rows"]

    def _group_id(self, value: object) -> str:
        groups = {group["id"] for group in self._store.trade_groups()}
        if not isinstance(value, str) or value not in groups | {""}:
            raise ValueError("Выберите существующую группу")
        return value

    def settings(self, profile_name: str) -> dict:
        fallback = default_settings(self._rows())
        raw = self._store.meta_get(f"baron_settings_{self._profile(profile_name)}")
        if not raw:
            return fallback
        try:
            settings = normalize_settings(json.loads(raw))
        except (ValueError, TypeError, json.JSONDecodeError):
            return fallback
        groups = {group["id"] for group in self._store.trade_groups()}
        if settings["groupId"] not in groups | {""}:
            settings["groupId"] = ""
        return settings

    def save_settings(self, profile_name: str, payload: dict) -> dict:
        try:
            settings = normalize_settings(payload)
            self._group_id(settings["groupId"])
        except ValueError as exc:
            return {"error": str(exc)}
        profile = self._profile(profile_name)
        current = self.settings(profile_name)
        filters_changed = any(current[key] != settings[key] for key in ("separate", "ratio", "minPrice", "minPrices"))
        self._store.meta_set(f"baron_settings_{profile}", json.dumps(settings, ensure_ascii=False))
        if filters_changed:
            with self._lock:
                self._jobs = {key: job for key, job in self._jobs.items() if key[0] != profile}
        return settings

    def _prime_items(self) -> list[dict]:
        items = []
        for raw in catalog.items(self._client):
            tags = set(raw.get("tags") or [])
            if "prime" not in tags or "set" in tags or raw.get("ducats") not in BUCKETS:
                continue
            if not isinstance(raw.get("id"), str) or not isinstance(raw.get("slug"), str):
                continue
            items.append(_public_item(raw))
        items.sort(key=lambda item: (item["nameEn"].casefold(), item["name"].casefold()))
        return items

    def items(self) -> dict:
        try:
            return {"items": self._prime_items()}
        except MarketError as exc:
            return {"error": str(exc)}

    def analyze(self, profile_name: str, item_id: str) -> dict:
        try:
            item = next((row for row in self._prime_items() if row["id"] == item_id), None)
        except MarketError as exc:
            return {"error": str(exc)}
        if item is None:
            return {"error": "Выберите прайм-часть с известной стоимостью в дукатах"}
        profile = self._profile(profile_name)
        key = (profile, item_id)
        with self._lock:
            existing = self._jobs.get(key)
            if existing:
                return {"job": copy.deepcopy(existing)}
        settings = self.settings(profile_name)
        self._analyze(key, item, settings)
        with self._lock:
            return {"job": copy.deepcopy(self._jobs[key])}

    def _analyze(self, key: tuple[str, str], item: dict, settings: dict) -> None:
        try:
            row = next((row for row in self._rows() if row["id"] == item["id"]), None)
            result = evaluate(item, row, settings)
            job = {"status": "done", "item": item, **result}
        except Exception as exc:
            job = {
                "status": "done",
                "item": item,
                "sell": False,
                "reason": f"Не удалось оценить: {exc}",
                "price": None,
                "ratio": None,
            }
        with self._lock:
            self._jobs[key] = job

    def analysis(self, profile_name: str) -> dict:
        profile = self._profile(profile_name)
        with self._lock:
            jobs = [copy.deepcopy(job) for (owner, _), job in self._jobs.items() if owner == profile]
        return {"jobs": jobs}

    def publish(self, profile_name: str, payload: dict) -> dict:
        strategy = payload.get("strategy")
        if strategy not in AUTO_STRATEGIES:
            return {"error": "Выберите автоматическую стратегию"}
        entries = payload.get("items")
        if not isinstance(entries, list):
            return {"error": "Список предметов пришёл в неожиданном виде"}
        profile = self._profile(profile_name)
        try:
            group_id = self._group_id(payload.get("groupId", self.settings(profile_name)["groupId"]))
        except ValueError as exc:
            return {"error": str(exc)}
        with self._lock:
            current = self._tasks.get(profile)
            if current and current["status"] in ("queued", "running"):
                return {"error": "Предыдущее выставление ещё выполняется"}
            jobs = {item_id: copy.deepcopy(job) for (owner, item_id), job in self._jobs.items() if owner == profile}
        selected = []
        leftovers = []
        seen = set()
        for raw in entries:
            if not isinstance(raw, dict):
                return {"error": "Строка предмета пришла в неожиданном виде"}
            item_id = raw.get("itemId")
            if not isinstance(item_id, str) or item_id in seen:
                return {"error": "Список содержит неизвестный или повторный предмет"}
            seen.add(item_id)
            job = jobs.get(item_id)
            if not job or job.get("status") != "done":
                return {"error": "Дождитесь завершения оценки всех предметов"}
            item = job["item"]
            if not raw.get("selected") or not job.get("sell"):
                leftovers.append({
                    "item": item,
                    "kind": "skipped" if raw.get("selected") is False and job.get("sell") else "ducats",
                    "reason": "Снят выбор" if raw.get("selected") is False and job.get("sell") else job.get("reason") or "Не выбран",
                })
                continue
            try:
                quantity = _price(raw.get("quantity"))
            except ValueError:
                return {"error": "Количество должно быть целым числом от 1"}
            selected.append({"item": item, "quantity": quantity})
        settings = self.settings(profile_name)
        settings["groupId"] = group_id
        self._store.meta_set(f"baron_settings_{profile}", json.dumps(settings, ensure_ascii=False))
        with self._lock:
            self._task_id += 1
            task = {
                "id": f"baron-{self._task_id}",
                "kind": "baron",
                "status": "queued",
                "done": 0,
                "total": len(selected),
                "created": 0,
                "createdItems": [],
                "selected": selected,
                "leftovers": leftovers,
                "strategy": strategy,
                "groupId": group_id,
                "error": "",
            }
            self._tasks[profile] = task
            snapshot = self._task_snapshot_locked(task)
        if selected:
            threading.Thread(target=self._publish, args=(profile, task["id"]), name=task["id"], daemon=True).start()
        else:
            with self._lock:
                task["status"] = "done"
                snapshot = self._task_snapshot_locked(task)
            self._notify(snapshot)
        return {"task": snapshot}

    def _publish(self, profile: str, task_id: str) -> None:
        set_lane("trade")
        with self._lock:
            task = self._tasks[profile]
            task["status"] = "running"
            selected = copy.deepcopy(task["selected"])
        for entry in selected:
            item = entry["item"]
            error = ""
            try:
                result = self._trade.create_order({
                    "itemId": item["id"],
                    "quantity": entry["quantity"],
                    "strategy": task["strategy"],
                    "groupId": task["groupId"],
                    "pinned": False,
                    "linked": False,
                })
                if result.get("createdId") and not result.get("error"):
                    with self._lock:
                        task["created"] += 1
                        task["createdItems"].append({
                            "item": item,
                            "quantity": entry["quantity"],
                            "orderId": result["createdId"],
                        })
                else:
                    error = result.get("error") or "Маркет не подтвердил создание ордера"
            except Exception as exc:
                error = str(exc)
            if error:
                with self._lock:
                    task["leftovers"].append({"item": item, "kind": "error", "reason": error})
            with self._lock:
                task["done"] += 1
        with self._lock:
            task["status"] = "done"
            snapshot = self._task_snapshot_locked(task)
        self._notify(snapshot)

    def _notify(self, task: dict) -> None:
        self._inbox.push(
            "Дукатный киоск: итог готов",
            "Доступны результаты работы с Дукатным киоском для просмотра",
            href="/trade?baron=result",
            key=f"baron-result-{task['id']}",
        )

    @staticmethod
    def _task_snapshot_locked(task: dict) -> dict:
        result = {
            "created": task["created"],
            "total": task["total"],
            "status": task["status"],
            "leftovers": copy.deepcopy(task["leftovers"]),
            "createdItems": copy.deepcopy(task["createdItems"]),
        }
        return {
            "id": task["id"],
            "kind": task["kind"],
            "origin": {"label": "Выставление ордеров"},
            "status": task["status"],
            "running": task["status"] in ("queued", "running"),
            "doneCount": task["done"],
            "total": task["total"],
            "error": task["error"],
            "result": result,
        }

    def result(self, profile_name: str) -> dict:
        profile = self._profile(profile_name)
        with self._lock:
            task = self._tasks.get(profile)
            return {"task": self._task_snapshot_locked(task) if task else None}

    def tasks(self, profile_name: str) -> list[dict]:
        result = self.result(profile_name)
        return [result["task"]] if result["task"] else []
