"""Уведомления модулей. Пока модули их не шлют, список пустой."""

from __future__ import annotations

import threading
import time
import uuid


class Inbox:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: list[dict] = []

    def push(self, title: str, body: str, href: str | None = None) -> dict:
        item = {
            "id": uuid.uuid4().hex,
            "title": title,
            "body": body,
            "href": href,
            "read": False,
            "createdAt": time.time(),
        }
        with self._lock:
            self._items.insert(0, item)
            del self._items[40:]
            return dict(item)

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
