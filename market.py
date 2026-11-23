"""Запросы к api.warframe.market. Новые инструменты пользуются этим клиентом."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

V2 = "https://api.warframe.market/v2"
V1 = "https://api.warframe.market/v1"

HEADERS = {
    "Accept": "application/json",
    "Platform": "pc",
    "Crossplay": "true",
    "Language": "ru",
    "User-Agent": "ninja-market/0.1",
}


class MarketError(Exception):
    pass


def _profile_name(payload: object) -> str:
    found = _find_name(payload)
    return found or ""


def _find_name(value: object) -> str:
    if isinstance(value, dict):
        for key in ("ingame_name", "ingameName"):
            name = value.get(key)
            if isinstance(name, str) and name.strip():
                return name.strip()
        for nested in value.values():
            name = _find_name(nested)
            if name:
                return name
    elif isinstance(value, list):
        for nested in value:
            name = _find_name(nested)
            if name:
                return name
    return ""


class MarketClient:
    def __init__(self, rate_per_sec: float = 3.0) -> None:
        self._interval = 1.0 / rate_per_sec
        self._next = 0.0
        self._lock = threading.Lock()

    def items(self) -> list[dict]:
        payload = self._get_json(f"{V2}/items")
        data = payload.get("data")
        if not isinstance(data, list):
            raise MarketError("Каталог предметов пришёл в неожиданном виде")
        return data

    def ducats(self) -> dict:
        payload = self._get_json(f"{V1}/tools/ducats")
        data = payload.get("payload")
        if not isinstance(data, dict):
            raise MarketError("Ответ Дуканатора пришёл в неожиданном виде")
        return data

    def sign_in(self, email: str, password: str, device_id: str) -> tuple[str, str]:
        url = f"{V1}/auth/signin"
        body = json.dumps(
            {
                "auth_type": "header",
                "email": email,
                "password": password,
                "device_id": device_id,
            }
        ).encode("utf-8")
        self._pace()
        headers = {**HEADERS, "Content-Type": "application/json", "Authorization": "JWT"}
        request = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                header = response.headers.get("Authorization") or ""
                payload = json.load(response)
        except urllib.error.HTTPError as exc:
            if exc.code in (400, 401, 403):
                raise MarketError("Неверная почта или пароль") from exc
            raise MarketError(f"Маркет ответил {exc.code} при входе") from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise MarketError(f"Не удалось войти: {exc}") from exc
        token = header.replace("JWT", "", 1).strip()
        if not token:
            raise MarketError("Маркет не вернул токен")
        return token, _profile_name(payload) or email.split("@", 1)[0]

    def orders(self, slug: str) -> list[dict]:
        quoted = urllib.parse.quote(slug)
        payload = self._get_json(f"{V2}/orders/item/{quoted}")
        data = payload.get("data")
        if not isinstance(data, list):
            raise MarketError(f"Ордера {slug} пришли в неожиданном виде")
        return data

    def my_orders(self, token: str) -> list[dict]:
        payload = self._get_json(f"{V2}/orders/my", token)
        data = payload.get("data")
        if not isinstance(data, list):
            raise MarketError("Свои ордера пришли в неожиданном виде")
        return data

    def me(self, token: str) -> dict:
        payload = self._get_json(f"{V2}/me", token)
        data = payload.get("data")
        if not isinstance(data, dict) or not data.get("id"):
            raise MarketError("Профиль пришёл в неожиданном виде")
        return data

    def set_status(self, token: str, status: str) -> None:
        try:
            self._send_json("PATCH", f"{V2}/me", {"status": status}, token)
            return
        except MarketError as exc:
            if "404" not in str(exc) and "405" not in str(exc):
                raise
        self._send_json("PUT", f"{V1}/profile", {"status": status}, token, scheme="JWT")

    def item(self, item_id: str) -> dict:
        payload = self._get_json(f"{V2}/item/{urllib.parse.quote(item_id)}")
        data = payload.get("data")
        if not isinstance(data, dict) or not data.get("slug"):
            raise MarketError("Карточка предмета пришла в неожиданном виде")
        return data

    def statistics(self, slug: str) -> dict:
        payload = self._get_json(f"{V1}/items/{urllib.parse.quote(slug)}/statistics")
        data = payload.get("payload")
        if not isinstance(data, dict):
            raise MarketError(f"Статистика {slug} пришла в неожиданном виде")
        return data

    def update_price(self, token: str, order_id: str, platinum: int) -> None:
        self._send_json(
            "PATCH",
            f"{V2}/order/{urllib.parse.quote(order_id)}",
            {"platinum": platinum},
            token,
        )

    def _pace(self) -> None:
        with self._lock:
            wait = self._next - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._next = time.monotonic() + self._interval

    def _get_json(self, url: str, token: str | None = None) -> dict:
        return self._send_json("GET", url, None, token)

    def _send_json(
        self,
        method: str,
        url: str,
        body: dict | None,
        token: str | None,
        scheme: str = "Bearer",
    ) -> dict:
        last: Exception | None = None
        data = None if body is None else json.dumps(body).encode("utf-8")
        headers = dict(HEADERS)
        if token:
            headers["Authorization"] = f"{scheme} {token}"
        if data is not None:
            headers["Content-Type"] = "application/json"
        for attempt in range(4):
            self._pace()
            request = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(request, timeout=45) as response:
                    raw = response.read()
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as exc:
                last = exc
                if exc.code in (429, 500, 502, 503, 504) and attempt < 3:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                if exc.code == 401:
                    raise MarketError("Сессия маркета истекла, войдите снова") from exc
                raise MarketError(f"Маркет ответил {exc.code}") from exc
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                last = exc
                if attempt < 3:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise MarketError(f"Не удалось связаться с маркетом: {exc}") from exc
        raise MarketError(str(last))
