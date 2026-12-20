"""Уведомления модулей. Пока модули их не шлют, список пустой."""

from __future__ import annotations

import threading
import time
import uuid


class Inbox:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: list[dict] = []

    def push(
        self,
        title: str,
        body: str,
        href: str | None = None,
        key: str | None = None,
        action: dict | None = None,
    ) -> dict:
        item = {
            "id": uuid.uuid4().hex,
            "title": title,
            "body": body,
            "href": href,
            "key": key,
            "action": action,
            "read": False,
            "createdAt": time.time(),
        }
        with self._lock:
            if key:
                for existing in self._items:
                    if existing.get("key") == key:
                        existing.update({"title": title, "body": body, "href": href, "action": action})
                        return dict(existing)
            self._items.insert(0, item)
            del self._items[40:]
            return dict(item)

    def get(self, item_id: str) -> dict | None:
        with self._lock:
            for item in self._items:
                if item["id"] == item_id:
                    return dict(item)
        return None

    def discard(self, key: str) -> None:
        with self._lock:
            self._items = [item for item in self._items if item.get("key") != key]

    def list(self) -> list[dict]:
        with self._lock:
            return [dict(item) for item in self._items]

    def read(self, item_id: str) -> dict | None:
        with self._lock:
            for item in self._items:
                if item["id"] == item_id:
                    item["read"] = True
                    return dict(item)
        return None

    def read_all(self) -> None:
        with self._lock:
            for item in self._items:
                item["read"] = True
