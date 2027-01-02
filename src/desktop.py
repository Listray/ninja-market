from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import threading
import urllib.parse

if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

if os.name == "nt":
    import ctypes

    try:
        set_context = ctypes.windll.user32.SetProcessDpiAwarenessContext
        set_context.argtypes = [ctypes.c_void_p]
        set_context.restype = ctypes.c_bool
        set_context(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        try:
            ctypes.windll.shcore.SetProcessDpiAware(2)
        except (AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()

import app
import traffic
import webview
from market import MarketError
from paths import data_root, resource_root


_JWT = re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")


def _find_token(value) -> str:
    if isinstance(value, str):
        match = _JWT.search(value)
        return match.group(0) if match else ""
    if isinstance(value, dict):
        for nested in value.values():
            token = _find_token(nested)
            if token:
                return token
    elif isinstance(value, (list, tuple)):
        for nested in value:
            token = _find_token(nested)
            if token:
                return token
    return ""


def _header_token(headers: dict) -> str:
    for name, value in (headers or {}).items():
        if name.lower() in ("authorization", "set-cookie"):
            token = _find_token(value)
            if token:
                return token
    return ""


def _cookie_token(cookies: list) -> str:
    for jar in cookies or []:
        values = jar.values() if hasattr(jar, "values") else []
        for morsel in values:
            token = _find_token(getattr(morsel, "value", morsel))
            if token:
                return token
    return ""


class DesktopApi:
    PROVIDERS = {"steam", "discord", "xbox"}
    PROVIDER_HOSTS = {
        "steam": {"steamcommunity.com", "steampowered.com"},
        "discord": {"discord.com", "discordapp.com"},
        "xbox": {"live.com", "microsoft.com", "microsoftonline.com", "xbox.com"},
    }

    def __init__(self) -> None:
        self.main_window = None
        self._oauth_lock = threading.Lock()
        self.storage_restart = False

    def choose_data_directory(self) -> dict:
        if self.main_window is None:
            return {"error": "Окно приложения ещё не готово"}
        try:
            dialog = webview.FileDialog.FOLDER if hasattr(webview, "FileDialog") else webview.FOLDER_DIALOG
            selected = self.main_window.create_file_dialog(dialog)
            return {"path": str(selected[0]) if selected else ""}
        except Exception as exc:
            return {"error": f"Не удалось открыть выбор папки: {exc}"}

    def finish_storage_migration(self) -> dict:
        if not app.storage.status().get("ready"):
            return {"error": "Дождитесь завершения копирования"}
        if self.main_window is None:
            return {"error": "Окно приложения недоступно"}
        if not self.storage_restart:
            self.storage_restart = True
            timer = threading.Timer(0.2, self.main_window.destroy)
            timer.daemon = True
            timer.start()
        return {"ok": True}

    def start_oauth(self, provider: str, remember: bool = False) -> dict:
        if provider not in self.PROVIDERS:
            return {"error": "Неизвестный способ входа"}
        if self.main_window is None:
            return {"error": "Вход через внешние сервисы доступен только в desktop-версии"}
        if not self._oauth_lock.acquire(blocking=False):
            return {"error": "Вход через внешний сервис уже выполняется"}

        done = threading.Event()
        completion_lock = threading.Lock()
        completing = False
        provider_seen = False

        def finish(payload: dict, navigate: bool = True, only_if_idle: bool = False) -> None:
            with completion_lock:
                if done.is_set() or (only_if_idle and completing):
                    return
                done.set()
            self.main_window.events.response_received -= response_received
            self.main_window.events.loaded -= loaded
            self._oauth_lock.release()
            if not navigate:
                return
            session_id = payload.get("session")
            if session_id:
                target = (
                    f"http://{app.HOST}:{app.PORT}/desktop/oauth?session="
                    + urllib.parse.quote(session_id)
                )
            else:
                message = payload.get("error") or "Не удалось войти"
                target = f"http://{app.HOST}:{app.PORT}/login?oauth=" + urllib.parse.quote(message)

            def navigate_main() -> None:
                try:
                    self.main_window.load_url(target)
                except Exception:
                    logging.getLogger("desktop").exception("Не удалось вернуться из OAuth")

            navigation = threading.Timer(0.05, navigate_main)
            navigation.daemon = True
            navigation.start()

        def complete(token: str) -> None:
            nonlocal completing
            with completion_lock:
                if done.is_set() or completing:
                    return
                completing = True
            try:
                session_id = app.complete_oauth_login(token, bool(remember))
            except MarketError as exc:
                finish({"error": f"Не удалось завершить вход: {exc}"})
                return
            except Exception:
                logging.getLogger("desktop").exception("Не удалось завершить OAuth-вход")
                finish({"error": "Не удалось завершить вход"})
                return
            finish({"session": session_id})

        def response_received(response) -> None:
            nonlocal provider_seen
            try:
                url = urllib.parse.urlsplit(response.url)
                hostname = url.hostname or ""
                if any(
                    hostname == host or hostname.endswith("." + host)
                    for host in self.PROVIDER_HOSTS[provider]
                ):
                    provider_seen = True
                    logging.getLogger("desktop").info(
                        "OAuth %s: ответ провайдера, HTTP %s", provider, response.status_code
                    )
                    return
                if hostname != "warframe.market":
                    return
                is_accept = url.path.rstrip("/") == f"/auth/{provider}/accept"
                token = _header_token(response.headers) if is_accept or provider_seen else ""
                if url.path in ("", "/") or url.path.startswith("/auth/"):
                    logging.getLogger("desktop").info(
                        "OAuth %s: %s, HTTP %s, JWT: %s",
                        provider,
                        url.path,
                        response.status_code,
                        bool(token),
                    )
                if token:
                    complete(token)
                elif is_accept and response.status_code >= 400:
                    finish(
                        {"error": f"Маркет не завершил вход (HTTP {response.status_code})"},
                        only_if_idle=True,
                    )
            except Exception:
                logging.getLogger("desktop").exception("Ошибка обработки OAuth-ответа")
                finish({"error": "Не удалось обработать ответ маркета"})

        def read_market_window(window) -> None:
            for _ in range(20):
                if done.is_set():
                    return
                try:
                    token = _cookie_token(window.get_cookies())
                    if not token:
                        storage = window.evaluate_js(
                            "Object.fromEntries(Array.from("
                            "{length: localStorage.length}, (_, i) => "
                            "[localStorage.key(i), localStorage.getItem(localStorage.key(i))]))"
                        )
                        token = _find_token(storage)
                    if token:
                        complete(token)
                        return
                except Exception:
                    logging.getLogger("desktop").debug("OAuth-токен пока недоступен", exc_info=True)
                threading.Event().wait(0.25)
            logging.getLogger("desktop").warning("OAuth %s: маркет не вернул JWT", provider)
            finish(
                {"error": "Маркет не вернул токен входа. Попробуйте ещё раз или войдите другим способом"},
                only_if_idle=True,
            )

        def loaded(window) -> None:
            try:
                url = urllib.parse.urlsplit(window.get_current_url() or "")
                if url.hostname in ("127.0.0.1", "localhost") and url.path == "/login":
                    finish({}, navigate=False)
                    return
                hostname = url.hostname or ""
                if any(
                    hostname == host or hostname.endswith("." + host)
                    for host in self.PROVIDER_HOSTS[provider]
                ):
                    try:
                        state = window.evaluate_js(
                            "({title: document.title, text: (document.body?.innerText || '').length,"
                            " html: document.documentElement.outerHTML.length})"
                        )
                        logging.getLogger("desktop").info(
                            "OAuth %s: провайдер загружен, title=%r, text=%s, html=%s",
                            provider,
                            state.get("title"),
                            state.get("text"),
                            state.get("html"),
                        )
                    except Exception:
                        logging.getLogger("desktop").exception("Не удалось прочитать DOM провайдера")
                    return
                if hostname != "warframe.market":
                    return
                if url.path.rstrip("/") == f"/auth/{provider}/accept" or url.path in ("", "/"):
                    logging.getLogger("desktop").info("OAuth %s: загружена %s", provider, url.path)
                    threading.Thread(target=read_market_window, args=(window,), daemon=True).start()
            except Exception:
                logging.getLogger("desktop").exception("Ошибка обработки страницы OAuth")
                finish({"error": "Не удалось обработать страницу маркета"})

        try:
            self.main_window.events.response_received += response_received
            self.main_window.events.loaded += loaded
        except Exception:
            logging.getLogger("desktop").exception("Не удалось начать OAuth")
            self._oauth_lock.release()
            return {"error": "Не удалось начать вход"}

        device_id = urllib.parse.quote(app.store.device_id())
        return {"url": f"https://warframe.market/auth/{provider}?device_id={device_id}"}


class WindowState:
    KEY = "desktop-window-state"

    def __init__(self, store, screens) -> None:
        self._store = store
        self._lock = threading.Lock()
        self._timer = None
        self._window = None
        self._maximized = False
        self._state = {}
        self._kwargs = self._restore_kwargs(screens)

    def _restore_kwargs(self, screens: list) -> dict:
        try:
            saved = json.loads(self._store.meta_get(self.KEY, "{}"))
            width = int(saved["width"])
            height = int(saved["height"])
            x = int(saved["x"])
            y = int(saved["y"])
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            return {}
        if width < 900 or height < 650:
            return {}
        result = {"width": width, "height": height, "maximized": bool(saved.get("maximized"))}
        visible = False
        for screen in screens:
            overlap_x = min(x + width, screen.x + screen.width) - max(x, screen.x)
            overlap_y = min(y + height, screen.y + screen.height) - max(y, screen.y)
            if overlap_x >= 80 and overlap_y >= 60:
                visible = True
                break
        if visible:
            result.update({"x": x, "y": y})
        return result

    def create_kwargs(self) -> dict:
        return dict(self._kwargs)

    def attach(self, window) -> None:
        self._window = window
        self._maximized = bool(self._kwargs.get("maximized"))
        self._state = {
            "x": int(self._kwargs.get("x", 0)),
            "y": int(self._kwargs.get("y", 0)),
            "width": int(self._kwargs.get("width", 1280)),
            "height": int(self._kwargs.get("height", 850)),
            "maximized": self._maximized,
        }
        window.events.moved += self._moved
        window.events.resized += self._resized
        window.events.maximized += self._maximize
        window.events.restored += self._restore
        window.events.closed += self.flush

    def _moved(self, x: int, y: int) -> None:
        if self._maximized:
            return
        self._state.update({"x": x, "y": y})
        self._schedule()

    def _resized(self, width: int, height: int) -> None:
        if self._maximized:
            return
        self._state.update({"width": width, "height": height})
        self._schedule()

    def _maximize(self) -> None:
        self._maximized = True
        self._state["maximized"] = True
        self._schedule()

    def _restore(self) -> None:
        self._maximized = False
        self._state["maximized"] = False
        self._schedule()

    def _schedule(self) -> None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(0.5, self.flush)
            self._timer.daemon = True
            self._timer.start()

    def flush(self) -> None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            self._store.meta_set(self.KEY, json.dumps(self._state))


def _record_browser_response(window, response) -> None:
    try:
        url = urllib.parse.urlsplit(response.url)
        if url.scheme not in ("http", "https") or url.hostname in ("127.0.0.1", "localhost"):
            return
        current = urllib.parse.urlsplit(window.get_current_url() or "")
        if current.hostname in ("127.0.0.1", "localhost"):
            page = current.path.strip("/") or "home"
            bucket = traffic.bucket_name(page)
        else:
            bucket = "Внешние страницы"
        headers = {str(name).lower(): value for name, value in (response.headers or {}).items()}
        raw_length = headers.get("content-length")
        try:
            length = max(0, int(raw_length))
            known_length = True
        except (TypeError, ValueError):
            length = 0
            known_length = False
        content_type = str(headers.get("content-type") or "").lower()
        image = content_type.startswith("image/") or url.path.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".svg", ".gif", ".ico"))
        traffic.record_webview(bucket, length, known_length, image)
    except Exception:
        logging.getLogger("desktop").debug("Не удалось учесть ответ WebView", exc_info=True)


def _error(message: str) -> None:
    logging.getLogger("desktop").error(message)
    if os.name == "nt":
        import ctypes

        ctypes.windll.user32.MessageBoxW(0, message, "Ninja Market", 0x10)


def _relaunch() -> None:
    frozen = getattr(sys, "frozen", False)
    command = [sys.executable] if frozen else [sys.executable, os.path.abspath(sys.argv[0])]
    subprocess.Popen(command)
    if os.name == "nt" and frozen:
        current = os.getpid()
        try:
            query = f"(Get-CimInstance Win32_Process -Filter 'ProcessId = {current}').ParentProcessId"
            parent = int(subprocess.check_output(
                ["powershell", "-NoProfile", "-Command", query],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=5,
            ).strip())
            if parent > 0 and parent != current:
                subprocess.run(
                    ["taskkill", "/PID", str(parent), "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                )
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        subprocess.run(
            ["taskkill", "/PID", str(current), "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def main() -> None:
    log = logging.getLogger()
    handler = logging.FileHandler(data_root() / "desktop.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    log.addHandler(handler)
    logging.getLogger("desktop").info("Режим OAuth: одно окно, без JS API")

    if "--server-only" in sys.argv:
        app.main(open_browser=False)
        return

    server = app.start_server(open_browser=False)
    if server is None:
        _error(f"Не удалось запустить локальный сервер. Возможно, порт {app.PORT} уже занят.")
        return
    threading.Thread(target=server.serve_forever, name="desktop-server", daemon=True).start()
    api = DesktopApi()
    window_state = WindowState(app.store, webview.screens)
    options = {"width": 1280, "height": 850, "min_size": (900, 650)}
    options.update(window_state.create_kwargs())
    window = webview.create_window(
        "Ninja Market",
        f"http://{app.HOST}:{app.PORT}/desktop/resume",
        **options,
    )
    window.events.shown += window_state.attach
    api.main_window = window
    app.oauth_controller = api
    app.desktop_controller = api
    window.events.response_received += lambda response: _record_browser_response(window, response)
    try:
        webview.start(
            icon=str(resource_root() / "assets" / "ninja-market.ico"),
            private_mode=False,
            storage_path=str(data_root() / "webview"),
        )
    except Exception:
        logging.getLogger("desktop").exception("Не удалось открыть окно")
        _error("Не удалось открыть окно. Подробности записаны в desktop.log.")
    finally:
        app.oauth_controller = None
        app.desktop_controller = None
        app.shutdown()
        server.shutdown()
        server.server_close()
        if api.storage_restart:
            result = app.storage.finalize()
            if result.get("error"):
                _error(result["error"])
            else:
                if result.get("warning"):
                    logging.getLogger("desktop").warning(result["warning"])
                _relaunch()
                os._exit(0)


if __name__ == "__main__":
    main()
