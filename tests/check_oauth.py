"""Проверки однoоконного desktop OAuth и локальной сессии без реальных аккаунтов."""
import _bootstrap
import http.client
import os
import tempfile
import threading
import urllib.parse
from http.cookies import SimpleCookie
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

root = Path(tempfile.mkdtemp())
os.environ["NINJA_MARKET_DATA"] = str(root)

import desktop


TOKEN = "eyJhbGciOiJ9.eyJ1c2VyIjoiYSJ9.c2ln"


class Signal:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self

    def __isub__(self, handler):
        self.handlers.remove(handler)
        return self

    def fire(self, *args):
        for handler in list(self.handlers):
            handler(*args)


class MainWindow:
    def __init__(self, url="", cookies=None):
        self.url = url
        self.cookies = cookies or []
        self.target = ""
        self.events = SimpleNamespace(response_received=Signal(), loaded=Signal())

    def get_current_url(self):
        return self.url

    def get_cookies(self):
        return self.cookies

    def evaluate_js(self, _script):
        return {}

    def load_url(self, target):
        self.target = target


def make_api(url="", cookies=None):
    api = desktop.DesktopApi()
    api.main_window = MainWindow(url, cookies)
    return api


def start(api, provider, remember=False):
    result = api.start_oauth(provider, remember)
    assert result.get("url", "").startswith(f"https://warframe.market/auth/{provider}"), result
    return result["url"]


def target(window):
    for _ in range(100):
        if window.target:
            return window.target
        threading.Event().wait(0.01)
    raise AssertionError("Возврат из OAuth не выполнен")


def response(url, status=200, headers=None):
    return SimpleNamespace(url=url, status_code=status, headers=headers or {})


api = make_api()
with (
    patch.object(desktop.webview, "create_window", side_effect=AssertionError("OAuth создал второе окно")),
    patch.object(desktop.app, "complete_oauth_login", return_value="local-session") as login,
):
    start(api, "steam", True)
    api.main_window.events.response_received.fire(
        response("https://warframe.market/auth/steam/accept", headers={"Authorization": f"JWT {TOKEN}"})
    )
    assert target(api.main_window).endswith("/desktop/oauth?session=local-session")
    login.assert_called_once_with(TOKEN, True)
print("1. Accept создаёт сессию и возвращает основное окно без второго WebView — ок")

api = make_api()
with patch.object(desktop.app, "complete_oauth_login", return_value="root-session") as login:
    start(api, "steam")
    api.main_window.events.response_received.fire(
        response(
            "https://warframe.market/auth/steam",
            302,
            {"Authorization": "JWT eyJzb3VyY2UiOiJub3QtdXNlciJ9.eyJub3QtdXNlciI6InRydWUifQ.c2ln"},
        )
    )
    login.assert_not_called()
    api.main_window.events.response_received.fire(response("https://steamcommunity.com/openid/login"))
    api.main_window.events.response_received.fire(
        response("https://warframe.market/", headers={"Authorization": f"JWT {TOKEN}"})
    )
    assert target(api.main_window).endswith("/desktop/oauth?session=root-session")
    login.assert_called_once_with(TOKEN, False)
print("2. Начальный JWT Steam игнорируется, пользовательский принимается после провайдера — ок")

jar = SimpleCookie()
jar["JWT"] = TOKEN
api = make_api("https://warframe.market/", [jar])
with patch.object(desktop.app, "complete_oauth_login", return_value="cookie-session") as login:
    start(api, "discord")
    api.main_window.events.loaded.fire(api.main_window)
    assert target(api.main_window).endswith("/desktop/oauth?session=cookie-session")
    login.assert_called_once_with(TOKEN, False)
print("3. JWT из cookie маркета работает в основном окне — ок")

api = make_api()
start(api, "xbox")
api.main_window.url = "http://127.0.0.1:8734/login"
api.main_window.events.loaded.fire(api.main_window)
assert not api.main_window.target
start(api, "xbox")
print("4. Возврат назад отменяет вход и освобождает блокировку без навигации — ок")

api = make_api()
start(api, "steam")
api.main_window.events.response_received.fire(response("https://warframe.market/auth/steam/accept", 403))
error_url = urllib.parse.unquote(target(api.main_window))
assert "/login?oauth=" in error_url and "HTTP 403" in error_url, error_url
print("5. HTTP-ошибка возвращает на локальный вход с сообщением — ок")

assert desktop.DesktopApi().start_oauth("patreon") == {"error": "Неизвестный способ входа"}
print("6. Неподдерживаемый провайдер отклоняется — ок")

server = desktop.app.QuietServer(("127.0.0.1", 0), desktop.app.Handler)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
try:
    temporary_id = desktop.app.sessions.user(TOKEN, "Временный", False)
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    connection.request("GET", f"/desktop/oauth?session={temporary_id}")
    response = connection.getresponse()
    response.read()
    cookie = response.getheader("Set-Cookie") or ""
    assert response.status == 302 and response.getheader("Location") == "/home"
    assert f"nm_session={temporary_id}" in cookie and "Max-Age" not in cookie, cookie
    connection.close()

    remembered_id = desktop.app.sessions.user(TOKEN, "Запомненный", True)
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    connection.request("GET", f"/desktop/oauth?session={remembered_id}")
    response = connection.getresponse()
    response.read()
    cookie = response.getheader("Set-Cookie") or ""
    assert response.status == 302 and "Max-Age=2592000" in cookie, cookie
    connection.close()
finally:
    server.shutdown()
    server.server_close()
    thread.join(2)
print("7. Локальная cookie учитывает «Запомнить меня» — ок")
