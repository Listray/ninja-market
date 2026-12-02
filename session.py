"""Локальные сессии. Пароль не хранится: при «запомнить меня» остаётся только токен."""

from __future__ import annotations

import secrets
import threading

from store import Store


class Sessions:
    def __init__(self, store: Store) -> None:
        self._store = store
        self._lock = threading.Lock()
        self._memory: dict[str, dict] = {}
        self._expired: set[str] = set()
        for row in store.remembered_sessions():
            self._memory[row["id"]] = {
                "kind": "user",
                "name": row["name"],
                "token": row["token"],
                "remember": True,
            }

    def get(self, session_id: str | None) -> dict | None:
        if not session_id:
            return None
        with self._lock:
            session = self._memory.get(session_id)
            return dict(session) if session else None

    def guest(self) -> str:
        return self._put({"kind": "guest", "name": "Гость", "token": None, "remember": False})

    def user(self, token: str, name: str, remember: bool) -> str:
        session_id = self._put(
            {"kind": "user", "name": name, "token": token, "remember": remember}
        )
        if remember:
            self._store.save_remembered(session_id, token, name)
        return session_id

    def drop(self, session_id: str | None) -> None:
        if not session_id:
            return
        with self._lock:
            self._memory.pop(session_id, None)
        self._store.delete_remembered(session_id)

    def drop_token(self, token: str) -> None:
        if not token:
            return
        with self._lock:
            session_ids = [
                session_id
                for session_id, session in self._memory.items()
                if session.get("token") == token
            ]
        for session_id in session_ids:
            with self._lock:
                self._memory.pop(session_id, None)
                self._expired.add(session_id)
            self._store.delete_remembered(session_id)

    def is_expired(self, session_id: str | None) -> bool:
        if not session_id:
            return False
        with self._lock:
            return session_id in self._expired

    def any_token(self) -> str | None:
        with self._lock:
            for session in self._memory.values():
                if session.get("kind") == "user" and session.get("token"):
                    return session["token"]
        remembered = self._store.remembered_sessions()
        return remembered[0]["token"] if remembered else None

    def public(self, session: dict | None) -> dict:
        if session is None:
            return {"kind": "none", "name": ""}
        return {"kind": session["kind"], "name": session["name"]}

    def _put(self, session: dict) -> str:
        session_id = secrets.token_urlsafe(24)
        with self._lock:
            self._memory[session_id] = session
        return session_id
