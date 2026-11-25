"""Запросы к api.warframe.market. Новые инструменты пользуются этим клиентом."""

from __future__ import annotations

import base64
import json
import os
import socket
import ssl
import struct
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

    def close_order(self, token: str, order_id: str, quantity: int) -> None:
        self._send_json(
            "POST",
            f"{V2}/order/{urllib.parse.quote(order_id)}/close",
            {"quantity": quantity},
            token,
        )

    def delete_order(self, token: str, order_id: str) -> None:
        self._send_json("DELETE", f"{V2}/order/{urllib.parse.quote(order_id)}", None, token)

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
        for attempt in range(6):
            self._pace()
            request = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(request, timeout=45) as response:
                    raw = response.read()
                    return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as exc:
                last = exc
                if exc.code == 429 and attempt < 5:
                    delay = 2.0 * (2 ** attempt)
                    with self._lock:
                        self._next = max(self._next, time.monotonic() + delay)
                    time.sleep(delay)
                    continue
                if exc.code in (500, 502, 503, 504) and attempt < 3:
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
