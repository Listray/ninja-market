"""Запросы к api.warframe.market. Новые инструменты пользуются этим клиентом."""

from __future__ import annotations

import base64
import json
import logging
import os
import socket
import ssl
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque

V2 = "https://api.warframe.market/v2"
V1 = "https://api.warframe.market/v1"

RATE_PER_SEC = 3.0
BURST = 2
MAX_IN_FLIGHT = 4
# Веса фоновых полос: интерактив всегда строго первым, фон делит бюджет пропорционально.
LANE_WEIGHTS = {
    "orders": 4,
    "flip": 2,
    "trade": 2,
    "rivens": 1,
    "vosfor": 1,
    "board": 1,
}

HEADERS = {
    "Accept": "application/json",
    "Platform": "pc",
    "Crossplay": "true",
    "Language": "ru",
    "User-Agent": "ninja-market/0.1",
}


class MarketError(Exception):
    pass


class MarketAuthError(MarketError):
    pass


_auth_error_handler = None


def set_auth_error_handler(handler) -> None:
    global _auth_error_handler
    _auth_error_handler = handler


def _http_error(exc: urllib.error.HTTPError, method: str, url: str, body: dict | None) -> str:
    raw = exc.read().decode("utf-8", errors="replace").strip()
    detail = raw
    try:
        payload = json.loads(raw)
        if isinstance(payload, dict):
            for key in ("error", "errors", "message", "detail"):
                if key in payload:
                    detail = json.dumps(payload[key], ensure_ascii=False)
                    break
    except json.JSONDecodeError:
        pass
    request = json.dumps(body, ensure_ascii=False) if body is not None else ""
    _log.error(
        "%s %s -> HTTP %s; request=%s; response=%s",
        method,
        url,
        exc.code,
        request[:4000],
        (detail or "<empty>")[:4000],
    )
    suffix = f": {detail[:500]}" if detail else ""
    return f"Маркет ответил {exc.code}{suffix}"


_lane_state = threading.local()
_log = logging.getLogger(__name__)


def set_lane(name: str) -> None:
    """Закрепить полосу за текущим потоком (для фоновых циклов модулей)."""
    _lane_state.name = name


def current_lane() -> str:
    return getattr(_lane_state, "name", None) or "interactive"


class HostScheduler:
    """Один бюджет запросов на хост маркета.

    Полоса ``interactive`` обслуживается строго в первую очередь. Между
    фоновыми полосами бюджет делится пропорционально весам: у каждой полосы
    есть время следующей выдачи, после выдачи оно сдвигается на
    ``total_weight / weight`` слотов. Потолок ``max_in_flight`` ограничивает
    число одновременно открытых соединений, а не частоту стартов.
    Ответ 429 ужимает общий бюджет на 30% на 60 секунд (экспоненциально,
    с постепенным восстановлением).
    """

    def __init__(
        self,
        rate_per_sec: float = RATE_PER_SEC,
        burst: int = BURST,
        max_in_flight: int = MAX_IN_FLIGHT,
        weights: dict[str, int] | None = None,
    ) -> None:
        self._cond = threading.Condition()
        self._rate = rate_per_sec
        self._burst = max(1, burst)
        self._max_in_flight = max(1, max_in_flight)
        self._weights: dict[str, int] = {"interactive": 0}
        self._weights.update({name: max(1, int(weight)) for name, weight in (weights or {}).items()})
        self._lanes: dict[str, deque] = {name: deque() for name in self._weights}
        # Счётчики выданных запросов: фоновая полоса с меньшим
        # credit/weight получает следующий слот (взвешенная справедливость).
        self._credits: dict[str, float] = {name: 0.0 for name in self._weights}
        self._last_at: dict[str, float] = {name: 0.0 for name in self._weights}
        self._tokens = float(self._burst)
        self._filled = time.monotonic()
        self._in_flight = 0
        self._factor = 1.0
        self._penalty_until = 0.0
        self._focus: set[str] | None = None
        self._focus_until = 0.0

    def focus(self, lanes: set[str], seconds: float = 120.0) -> None:
        """На время прогрева отдаёт бюджет только этим полосам (и интерактиву)."""
        with self._cond:
            self._focus = set(lanes)
            self._focus_until = time.monotonic() + seconds

    def clear_focus(self) -> None:
        """Снять фокус досрочно: прогрев окончен, делим бюджет по весам."""
        with self._cond:
            self._focus = None
            self._focus_until = 0.0
            self._cond.notify_all()

    def _focus_active(self) -> bool:
        return self._focus is not None and time.monotonic() < self._focus_until

    def acquire(self, lane_name: str) -> None:
        ticket = object()
        with self._cond:
            if lane_name not in self._lanes:
                self._weights[lane_name] = 1
                self._lanes[lane_name] = deque()
                self._credits[lane_name] = 0.0
                self._last_at[lane_name] = 0.0
            lane_q = self._lanes[lane_name]
            lane_q.append(ticket)
            try:
                while True:
                    if lane_q[0] is not ticket:
                        self._cond.wait(timeout=1.0)
                        continue
                    if lane_name != "interactive" and self._lanes["interactive"]:
                        self._cond.wait(timeout=1.0)
                        continue
                    if lane_name != "interactive" and self._focus_active() and (self._focus is None or lane_name not in self._focus):
                        self._cond.wait(timeout=1.0)
                        continue
                    if self._in_flight >= self._max_in_flight:
                        self._cond.wait(timeout=1.0)
                        continue
                    self._refill()
                    if self._tokens < 1.0:
                        self._cond.wait(timeout=self._token_wait())
                        continue
                    if lane_name != "interactive":
                        ready = [
                            name
                            for name, q in self._lanes.items()
                            if name != "interactive"
                            and q
                            and (not self._focus_active() or (self._focus is not None and name in self._focus))
                        ]
                        pick = min(ready, key=lambda name: (self._credits[name] / self._weights[name], self._last_at[name], name))
                        if pick != lane_name:
                            self._cond.wait(timeout=1.0)
                            continue
                        self._credits[pick] += 1.0
                        self._last_at[pick] = time.monotonic()
                    self._tokens -= 1.0
                    lane_q.popleft()
                    self._in_flight += 1
                    self._cond.notify_all()
                    return
            except BaseException:
                try:
                    lane_q.remove(ticket)
                except ValueError:
                    pass
                self._cond.notify_all()
                raise

    def release(self) -> None:
        with self._cond:
            self._in_flight -= 1
            self._cond.notify_all()

    def penalize(self) -> None:
        """Маркет ответил 429 — временно ужимаем общий бюджет."""
        with self._cond:
            self._factor = max(0.3, self._factor * 0.7)
            self._penalty_until = time.monotonic() + 60.0

    def stats(self) -> dict:
        with self._cond:
            return {
                "lane": {name: len(q) for name, q in self._lanes.items()},
                "inFlight": self._in_flight,
                "factor": round(self._factor, 2),
            }

    def _refill(self) -> None:
        now = time.monotonic()
        if self._factor < 1.0 and now >= self._penalty_until:
            self._factor = min(1.0, self._factor + 0.15)
            self._penalty_until = now + 60.0
        elapsed = now - self._filled
        self._tokens = min(float(self._burst), self._tokens + elapsed * self._rate * self._factor)
        self._filled = now

    def _token_wait(self) -> float:
        rate = max(0.05, self._rate * self._factor)
        return min(1.0, max(0.01, (1.0 - self._tokens) / rate))


SCHEDULER = HostScheduler(weights=LANE_WEIGHTS)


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
    def __init__(self, timeout: float = 45.0, attempts: int = 6) -> None:
        self._timeout = timeout
        self._attempts = max(1, attempts)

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
        SCHEDULER.acquire(current_lane())
        try:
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
        finally:
            SCHEDULER.release()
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

    def create_auction(self, token: str, body: dict) -> None:
        self._send_json(
            "POST",
            f"{V1}/auctions/create",
            body,
            token,
            scheme="JWT",
        )

    def update_auction(self, token: str, auction_id: str, body: dict) -> None:
        self._send_json(
            "PUT",
            f"{V1}/auctions/entry/{urllib.parse.quote(auction_id)}",
            body,
            token,
            scheme="JWT",
        )

    def close_auction(self, token: str, auction_id: str) -> None:
        self._send_json(
            "PUT",
            f"{V1}/auctions/entry/{urllib.parse.quote(auction_id)}/close",
            {},
            token,
            scheme="JWT",
        )

    def my_auctions(self, token: str) -> list[dict]:
        payload = self._send_json("GET", f"{V1}/profile/auctions", None, token, scheme="JWT")
        data = payload.get("payload") if isinstance(payload.get("payload"), dict) else {}
        auctions = data.get("auctions")
        if not isinstance(auctions, list):
            raise MarketError("Аукционы пришли в неожиданном виде")
        return [row for row in auctions if isinstance(row, dict)]

    def riven_weapons(self) -> list[dict]:
        payload = self._get_json(f"{V2}/riven/weapons")
        data = payload.get("data")
        if not isinstance(data, list):
            raise MarketError("Список оружия разлома пришёл в неожиданном виде")
        return [row for row in data if isinstance(row, dict)]

    def riven_auctions(self, weapon: str, positives: list[str] | None = None, negative: str = "") -> list[dict]:
        query = {
            "type": "riven",
            "weapon_url_name": weapon,
            "sort_by": "price_asc",
        }
        if positives:
            query["positive_stats"] = ",".join(positives)
        if negative:
            query["negative_stats"] = negative
        url = f"{V1}/auctions/search?{urllib.parse.urlencode(query)}"
        payload = self._get_json(url)
        data = payload.get("payload") if isinstance(payload.get("payload"), dict) else {}
        auctions = data.get("auctions")
        if not isinstance(auctions, list):
            raise MarketError("Аукционы разлома пришли в неожиданном виде")
        return [row for row in auctions if isinstance(row, dict)]

    def riven_attributes(self) -> list[dict]:
        payload = self._get_json(f"{V2}/riven/attributes")
        data = payload.get("data")
        if not isinstance(data, list):
            raise MarketError("Статы разлома пришли в неожиданном виде")
        return [row for row in data if isinstance(row, dict)]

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

    def user(self, slug: str) -> dict:
        payload = self._get_json(f"{V2}/user/{urllib.parse.quote(slug)}")
        data = payload.get("data")
        if not isinstance(data, dict):
            raise MarketError("Профиль пришёл в неожиданном виде")
        return data

    def set_status(self, token: str, status: str) -> None:
        try:
            _set_status_ws(token, status)
        except MarketError as exc:
            current = ""
            try:
                current = str(self.me(token).get("status") or "")
            except MarketError:
                raise exc from None
            if current != status:
                raise exc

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

    def create_order(self, token: str, body: dict) -> dict:
        return self._send_json("POST", f"{V2}/order", body, token)

    def update_order(self, token: str, order_id: str, body: dict) -> None:
        self._send_json(
            "PATCH",
            f"{V2}/order/{urllib.parse.quote(order_id)}",
            body,
            token,
        )

    def set_orders_visible(self, token: str, visible: bool) -> None:
        """Пакетно скрыть/показать все ордера профиля одним запросом."""
        self._send_json(
            "PATCH",
            f"{V2}/orders/group/all",
            {"visible": visible},
            token,
        )

    def close_order(self, token: str, order_id: str, quantity: int) -> None:
        self._send_json(
            "POST",
            f"{V2}/order/{urllib.parse.quote(order_id)}/close",
            {"quantity": quantity},
            token,
        )

    def delete_order(self, token: str, order_id: str) -> None:
        self._send_json("DELETE", f"{V2}/order/{urllib.parse.quote(order_id)}", None, token)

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
        for attempt in range(self._attempts):
            SCHEDULER.acquire(current_lane())
            try:
                request = urllib.request.Request(url, data=data, headers=headers, method=method)
                try:
                    with urllib.request.urlopen(request, timeout=self._timeout) as response:
                        raw = response.read()
                        return json.loads(raw) if raw else {}
                except urllib.error.HTTPError as exc:
                    last = exc
                    if exc.code == 429 and attempt < self._attempts - 1:
                        SCHEDULER.penalize()
                        delay = 2.0 * (2 ** attempt)
                        time.sleep(delay)
                        continue
                    if exc.code in (500, 502, 503, 504) and attempt < min(3, self._attempts - 1):
                        time.sleep(1.5 * (attempt + 1))
                        continue
                    message = _http_error(exc, method, url, body)
                    if exc.code == 401:
                        if token and _auth_error_handler:
                            try:
                                _auth_error_handler(token)
                            except Exception:
                                _log.exception("Не удалось сбросить истёкшую сессию")
                        raise MarketAuthError("Сессия маркета истекла, войдите снова") from exc
                    raise MarketError(message) from exc
                except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                    last = exc
                    if attempt < min(3, self._attempts - 1):
                        time.sleep(1.5 * (attempt + 1))
                        continue
                    raise MarketError(f"Не удалось связаться с маркетом: {exc}") from exc
            finally:
                SCHEDULER.release()
        raise MarketError(str(last))


class _Ws:
    def __init__(self, sock: ssl.SSLSocket, pending: bytes) -> None:
        self.sock = sock
        self.buf = bytearray(pending)

    def sendall(self, data: bytes) -> None:
        self.sock.sendall(data)

    def close(self) -> None:
        self.sock.close()

    def exact(self, size: int) -> bytes | None:
        if size == 0:
            return b""
        while len(self.buf) < size:
            try:
                piece = self.sock.recv(max(4096, size - len(self.buf)))
            except TimeoutError:
                return None
            if not piece:
                return None
            self.buf += piece
        data = bytes(self.buf[:size])
        del self.buf[:size]
        return data


def _set_status_ws(token: str, status: str) -> None:
    """Статус на маркете меняется командой сокета, не правкой профиля."""
    sock = _ws_connect()
    try:
        _ws_send(sock, {"route": "@wfm|cmd/auth/signIn", "payload": {"token": token}, "id": _ws_id()})
        auth = _ws_until(sock, "auth/signIn")
        if auth.get("parameter") != "ok":
            raise MarketError("Маркет не принял вход для смены статуса")
        _ws_send(
            sock,
            {"route": "@wfm|cmd/status/set", "payload": {"status": status}, "id": _ws_id()},
        )
        _ws_until_status(sock, status)
    finally:
        try:
            _ws_send_frame(sock, 0x8, b"")
        except OSError:
            pass
        sock.close()


def _ws_connect() -> _Ws:
    raw = socket.create_connection(("ws.warframe.market", 443), timeout=15)
    context = ssl.create_default_context()
    sock = context.wrap_socket(raw, server_hostname="ws.warframe.market")
    sock.settimeout(15)
    key = base64.b64encode(os.urandom(16)).decode("ascii")
    request = (
        "GET /socket HTTP/1.1\r\n"
        "Host: ws.warframe.market\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\n"
        "Sec-WebSocket-Version: 13\r\n"
        "Sec-WebSocket-Protocol: wfm\r\n"
        "Origin: https://warframe.market\r\n"
        "User-Agent: ninja-market/0.1\r\n"
        "\r\n"
    )
    sock.sendall(request.encode("ascii"))
    header = b""
    while b"\r\n\r\n" not in header:
        chunk = sock.recv(4096)
        if not chunk:
            sock.close()
            raise MarketError("Маркет не открыл канал статуса")
        header += chunk
        if len(header) > 16384:
            sock.close()
            raise MarketError("Маркет не открыл канал статуса")
    head, _, pending = header.partition(b"\r\n\r\n")
    status_line = head.split(b"\r\n", 1)[0]
    if b" 101 " not in status_line:
        sock.close()
        raise MarketError("Маркет не открыл канал статуса")
    return _Ws(sock, pending)


def _ws_send(sock: _Ws, message: dict) -> None:
    _ws_send_frame(sock, 0x1, json.dumps(message, ensure_ascii=False).encode("utf-8"))


def _ws_send_frame(sock: _Ws, opcode: int, payload: bytes) -> None:
    mask = os.urandom(4)
    length = len(payload)
    head = bytes([0x80 | opcode])
    if length < 126:
        head += bytes([0x80 | length])
    elif length < 65536:
        head += bytes([0x80 | 126]) + struct.pack(">H", length)
    else:
        head += bytes([0x80 | 127]) + struct.pack(">Q", length)
    masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
    sock.sendall(head + mask + masked)


def _ws_until_status(sock: _Ws, status: str) -> None:
    """Команда подтверждается и ответом :ok, и событием, что статус уже встал."""
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        message = _ws_message(sock)
        if message is None:
            break
        parsed = _ws_route(str(message.get("route") or ""))
        if not parsed or parsed["path"] != "status/set":
            continue
        payload = message.get("payload")
        if parsed["msg_type"] == "event":
            got = payload.get("status") if isinstance(payload, dict) else None
            if got in (None, status):
                return
            continue
        if parsed["parameter"] == "ok":
            return
        if parsed["parameter"] == "error":
            raise MarketError(_ws_error(payload) or "Маркет не сменил статус")
    raise MarketError("Маркет не ответил на смену статуса")


def _ws_message(sock: _Ws) -> dict | None:
    while True:
        frame = _ws_read(sock)
        if frame is None:
            return None
        opcode, payload = frame
        if opcode == 0x9:
            _ws_send_frame(sock, 0xA, payload)
            continue
        if opcode == 0x8:
            return None
        if opcode != 0x1:
            continue
        try:
            message = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        return message if isinstance(message, dict) else None


def _ws_until(sock: _Ws, path: str) -> dict:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        message = _ws_message(sock)
        if message is None:
            break
        parsed = _ws_route(str(message.get("route") or ""))
        if parsed and parsed["path"] == path:
            parsed["payload"] = message.get("payload")
            return parsed
    raise MarketError("Маркет не ответил на смену статуса")


def _ws_read(sock: _Ws) -> tuple[int, bytes] | None:
    header = sock.exact(2)
    if header is None:
        return None
    opcode = header[0] & 0x0F
    masked = header[1] & 0x80
    length = header[1] & 0x7F
    if length == 126:
        extra = sock.exact(2)
        if extra is None:
            return None
        length = struct.unpack(">H", extra)[0]
    elif length == 127:
        extra = sock.exact(8)
        if extra is None:
            return None
        length = struct.unpack(">Q", extra)[0]
    mask = b""
    if masked:
        mask = sock.exact(4) or b""
        if len(mask) != 4:
            return None
    payload = sock.exact(length) if length else b""
    if payload is None:
        return None
    if mask:
        payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
    return opcode, payload


def _ws_route(route: str) -> dict | None:
    if not route.startswith("@") or "|" not in route:
        return None
    _, rest = route.split("|", 1)
    if "/" not in rest:
        return None
    msg_type, path = rest.split("/", 1)
    parameter = None
    if ":" in path:
        path, parameter = path.rsplit(":", 1)
    return {"msg_type": msg_type, "path": path, "parameter": parameter}


def _ws_error(payload: object) -> str:
    if isinstance(payload, dict):
        error = payload.get("error") or payload.get("message")
        if isinstance(error, str) and error.strip():
            return error.strip()[:180]
    return ""


def _ws_id() -> str:
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    raw = os.urandom(11)
    return "".join(alphabet[byte % len(alphabet)] for byte in raw)
