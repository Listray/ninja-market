"""Проверки постоянной WebSocket-сессии без сети."""
import _bootstrap
import queue
import threading
import time
from unittest.mock import patch

import market
from market import MarketWsSession


class FakeSocket:
    def __init__(self):
        self.timeout = None

    def settimeout(self, value):
        self.timeout = value


class FakeWs:
    def __init__(self):
        self.sock = FakeSocket()
        self.incoming = queue.Queue()
        self.sent = []
        self.hold_status = False
        self.close_calls = 0

    def sendall(self, data):
        pass

    def close(self):
        self.close_calls += 1
        self.incoming.put(None)


def fake_send(sock, message):
    sock.sent.append(message)
    route = message["route"]
    if route == "@wfm|cmd/auth/signIn":
        sock.incoming.put({"route": "@wfm|cmd/auth/signIn:ok", "payload": {}, "id": message["id"]})
        sock.incoming.put(
            {"route": "@wfm|event/status/set", "payload": {"status": "invisible"}, "id": "initial"}
        )
    elif route == "@wfm|cmd/status/set" and not sock.hold_status:
        status = message["payload"]["status"]
        sock.incoming.put(
            {"route": "@wfm|cmd/status/set:ok", "payload": {"status": status}, "id": message["id"]}
        )
        sock.incoming.put({"route": "@wfm|event/status/set", "payload": {"status": status}, "id": "event"})


def fake_message(sock):
    try:
        return sock.incoming.get(timeout=0.05)
    except queue.Empty:
        raise TimeoutError


def wait_for(predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("таймаут ожидания WebSocket-сессии")


sockets = []


def connect():
    sock = FakeWs()
    sockets.append(sock)
    return sock


with patch("market._ws_send", fake_send), patch("market._ws_message", fake_message):
    session = MarketWsSession(connector=connect)
    try:
        session.set_status("token-1", "ingame")
        assert session.current_status("token-1") == "ingame"
        assert len(sockets) == 1
        first = sockets[0]
        assert len([row for row in first.sent if row["route"] == "@wfm|cmd/auth/signIn"]) == 1
        assert first.close_calls == 0
        print("1. первая команда подключает и авторизует сессию — ок")

        session.set_status("token-1", "invisible")
        assert session.current_status("token-1") == "invisible"
        assert len(sockets) == 1
        assert len([row for row in first.sent if row["route"] == "@wfm|cmd/auth/signIn"]) == 1
        assert len([row for row in first.sent if row["route"] == "@wfm|cmd/status/set"]) == 2
        assert first.close_calls == 0
        print("2. вторая команда использует тот же сокет и ту же авторизацию — ок")

        first.hold_status = True
        done = threading.Event()

        def change():
            session.set_status("token-1", "ingame")
            done.set()

        changer = threading.Thread(target=change)
        changer.start()
        wait_for(lambda: len([row for row in first.sent if row["route"] == "@wfm|cmd/status/set"]) == 3)
        assert not done.is_set()
        command = [row for row in first.sent if row["route"] == "@wfm|cmd/status/set"][-1]
        first.incoming.put(
            {"route": "@wfm|cmd/status/set:ok", "payload": {"status": "ingame"}, "id": command["id"]}
        )
        changer.join(timeout=2)
        assert done.is_set() and session.current_status("token-1") == "ingame"
        print("3. команда ждёт подтверждение, сокет остаётся открытым — ок")

        first.incoming.put(None)
        wait_for(lambda: len(sockets) == 2 and session.current_status("token-1") == "invisible")
        assert len(sockets) == 2
        print("4. разрыв переподключает и повторно авторизует тот же токен — ок")

        previous = sockets[-1]
        session.set_status("token-2", "online")
        wait_for(lambda: session.current_status("token-2") == "online")
        assert len(sockets) == 3 and previous.close_calls == 1
        assert session.current_status("token-1") == ""
        print("5. смена токена закрывает старую сессию — ок")
    finally:
        current = sockets[-1]
        session.close()
        assert current.close_calls == 1

print("все проверки WebSocket-сессии прошли")
