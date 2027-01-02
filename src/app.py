"""Локальная страница с таблицей дукатов. Запуск: python src/app.py"""

from __future__ import annotations

import json
import logging
import sys
import threading
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ducats import board, refresh
from baron import BaronBook
from flip import FlipScanner
from inbox import Inbox
from market import MarketAuthError, MarketClient, MarketError, MarketWsSession, set_auth_error_handler, set_lane, SCHEDULER
from orders import OrderScanner
from session import Sessions
from storage import StorageMigration
from store import Store
from riven_archive import RivenArchive
from rivens import RivenBook
from trading import STRATEGIES, TradeBook
from vosfor import VosforBook
from version import app_version
import traffic

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

# Консоль Windows по умолчанию в cp1251: стрелки и юникод в логах её роняют.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

HOST = "127.0.0.1"
PORT = 8734


class QuietServer(ThreadingHTTPServer):
    """Браузер волен оборвать соединение в любой момент — это не ошибка приложения."""

    def handle_error(self, request, client_address) -> None:
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)):
            return
        super().handle_error(request, client_address)
PAGES = {
    "/login": "src/web/login.html",
    "/home": "src/web/home.html",
    "/ducats": "src/web/index.html",
    "/flip": "src/web/flip.html",
    "/trade": "src/web/trade.html",
    "/rivens": "src/web/rivens.html",
    "/vosfor": "src/web/vosfor.html",
}
FILES = {
    "/app.js": ("src/web/app.js", "text/javascript; charset=utf-8"),
    "/shell.js": ("src/web/shell.js", "text/javascript; charset=utf-8"),
    "/flip.js": ("src/web/flip.js", "text/javascript; charset=utf-8"),
    "/trade.js": ("src/web/trade.js", "text/javascript; charset=utf-8"),
    "/buy.js": ("src/web/buy.js", "text/javascript; charset=utf-8"),
    "/baron.js": ("src/web/baron.js", "text/javascript; charset=utf-8"),
    "/rivens.js": ("src/web/rivens.js", "text/javascript; charset=utf-8"),
    "/vosfor.js": ("src/web/vosfor.js", "text/javascript; charset=utf-8"),
    "/style.css": ("src/web/style.css", "text/css; charset=utf-8"),
    "/marks/ducats.png": ("assets/marks/ducats.png", "image/png"),
    "/marks/flip.png": ("assets/marks/flip.png", "image/png"),
    "/marks/vosfor.png": ("assets/marks/vosfor.png", "image/png"),
    "/marks/riven.svg": ("assets/marks/riven.svg", "image/svg+xml"),
    "/marks/platinum.png": ("assets/marks/platinum.png", "image/png"),
    "/marks/tradable.png": ("assets/marks/tradable.png", "image/png"),
    "/polarity/madurai.svg": ("assets/polarity/madurai.svg", "image/svg+xml"),
    "/polarity/naramon.svg": ("assets/polarity/naramon.svg", "image/svg+xml"),
    "/polarity/vazarin.svg": ("assets/polarity/vazarin.svg", "image/svg+xml"),
    "/polarity/zenurik.svg": ("assets/polarity/zenurik.svg", "image/svg+xml"),
    "/polarity/unairu.svg": ("assets/polarity/unairu.svg", "image/svg+xml"),
    "/polarity/penjaga.svg": ("assets/polarity/penjaga.svg", "image/svg+xml"),
    "/polarity/umbra.svg": ("assets/polarity/umbra.svg", "image/svg+xml"),
}

store = Store()
storage = StorageMigration()
profile_lock = threading.Lock()
profile_cache: dict[str, tuple[float, dict]] = {}
profile_transitions: set[str] = set()
PROFILE_TTL = 30.0
market_ws = MarketWsSession()
# Хендлеры и ривены: короткий таймаут, мало попыток — юзер не должен ждать минуты.
client = MarketClient(timeout=12.0, attempts=3, ws_session=market_ws)
# Фоновые циклы модулей: терпеливее, но без бесконечного залипания.
trade_client = MarketClient(timeout=25.0, attempts=4, ws_session=market_ws)
flip_client = MarketClient(timeout=25.0, attempts=4)
vosfor_client = MarketClient(timeout=25.0, attempts=4)
# Тяжёлый фон: сканер сотен позиций и обновление доски держат полный запас ретраев.
scan_client = MarketClient(timeout=45.0, attempts=6)
inbox = Inbox()
scanner = OrderScanner(scan_client, store, inbox)
sessions = Sessions(store)
flip = FlipScanner(flip_client, store, inbox, scanner)
trade = TradeBook(trade_client, store, inbox, scanner, sessions)
baron = BaronBook(trade_client, store, inbox, trade)
rivens = RivenBook(client, inbox, archive=RivenArchive(), store=store)
vosfor = VosforBook(vosfor_client, store)
refresh_lock = threading.Lock()
oauth_controller = None
desktop_controller = None


def _expire_market_token(token: str) -> None:
    sessions.drop_token(token)
    with profile_lock:
        profile_cache.pop(token, None)
        profile_transitions.discard(token)
    remaining = sessions.any_token()
    client.ensure_status_session(remaining or "")
    trade.set_token(remaining)
    rivens.set_token(remaining or "")


set_auth_error_handler(_expire_market_token)


def _request_lane(path: str) -> str:
    if path in ("/api/trade/buy", "/api/rivens/buy"):
        return "interactive"
    for prefix, lane in (
        ("/api/trade", "trade"),
        ("/api/baron", "trade"),
        ("/api/rivens", "rivens"),
        ("/api/flip", "flip"),
        ("/api/vosfor", "vosfor"),
        ("/api/orders", "orders"),
        ("/api/board", "orders"),
        ("/api/live", "orders"),
    ):
        if path.startswith(prefix):
            return lane
    return "interactive"


def _storage_view() -> dict:
    return {
        **storage.status(),
        "desktop": desktop_controller is not None,
        "limitMb": rivens.storage_limit_mb(),
        "currentBytes": rivens.archive_size(),
    }


def view() -> dict:
    payload = board(store)
    quotes = store.live_quotes()
    for row in payload["rows"]:
        row["live"] = quotes.get(row["slug"])
    payload["scan"] = scanner.status()
    return payload


def refresh_board() -> dict:
    if not refresh_lock.acquire(blocking=False):
        payload = view()
        payload["refreshing"] = True
        return payload
    try:
        refresh(scan_client, store)
        payload = view()
        payload["refreshing"] = False
        return payload
    except MarketError as exc:
        store.save_error(str(exc))
        payload = view()
        payload["error"] = str(exc)
        payload["refreshing"] = False
        return payload
    finally:
        refresh_lock.release()


class Handler(BaseHTTPRequestHandler):
    # HTTP/1.1: keep-alive вместо нового TCP на каждый файл.
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:
        set_lane(_request_lane(self.path.split("?", 1)[0]))
        try:
            self._do_GET()
        except MarketAuthError:
            self._send_json({"error": "Сессия маркета истекла, войдите снова", "expired": True}, status=401, clear=True)

    def _do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/desktop/resume":
            remembered = store.remembered_sessions()
            session = sessions.get(remembered[0]["id"]) if remembered else None
            if session and session.get("kind") == "user" and session.get("token"):
                try:
                    me = client.me(session["token"])
                except MarketAuthError:
                    self._redirect("/login?expired=1", clear=True)
                    return
                except MarketError:
                    self._redirect("/home", session_id=remembered[0]["id"])
                    return
                with profile_lock:
                    profile_cache[session["token"]] = (time.monotonic(), dict(me))
                self._redirect("/home", session_id=remembered[0]["id"])
            else:
                self._redirect("/login")
            return
        if path == "/":
            self._redirect("/home" if self._session() else "/login")
            return
        if path == "/oauth/start":
            if oauth_controller is None:
                self._redirect("/login?oauth=" + urllib.parse.quote("Внешний вход доступен только в desktop-версии"))
                return
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            provider = query.get("provider", [""])[0]
            remember = query.get("remember") == ["1"]
            result = oauth_controller.start_oauth(provider, remember)
            if result.get("error"):
                self._redirect("/login?oauth=" + urllib.parse.quote(result["error"]))
            else:
                self._redirect(result["url"])
            return
        if path == "/desktop/oauth":
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            session_id = query.get("session", [""])[0]
            session = sessions.get(session_id)
            if not session or session.get("kind") != "user":
                self._redirect("/login?oauth=" + urllib.parse.quote("Сессия входа не найдена"))
                return
            self._redirect("/home", session_id=session_id, remember=bool(session.get("remember")))
            return
        if path == "/api/version":
            self._send_json({"version": app_version()})
            return
        if path == "/api/me":
            session = self._session()
            if session is None:
                expired = sessions.is_expired(self._cookie("nm_session"))
                self._send_json(
                    {"error": "Сессия маркета истекла, войдите снова" if expired else "Нужен вход", "expired": expired},
                    status=401,
                    clear=expired,
                )
                return
            self._send_json(self._profile(session))
            return
        if path == "/api/notifications":
            if sessions.is_expired(self._cookie("nm_session")):
                self._send_json({"error": "Сессия маркета истекла, войдите снова", "expired": True}, status=401, clear=True)
                return
            self._send_json({"items": inbox.list()})
            return
        if path == "/api/tasks":
            user = self._user()
            if not user:
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json({"items": baron.tasks(user["name"]) + rivens.tasks()})
            return
        if path == "/api/board":
            self._send_json(view())
            return
        if path == "/api/live":
            self._send_json({"scan": scanner.status(), "quotes": store.live_quotes()})
            return
        if path == "/api/flip":
            self._send_json(flip.snapshot())
            return
        if path == "/api/trade":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(trade.snapshot())
            return
        if path == "/api/trade/items":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(trade.item_options())
            return
        if path == "/api/trade/buy":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            self._send_json(trade.buy_quote(query.get("itemId", [""])[0], set(query.get("exclude", []))))
            return
        if path in ("/api/baron/settings", "/api/baron/items", "/api/baron/analysis", "/api/baron/result"):
            user = self._user()
            if not user:
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            if path == "/api/baron/settings":
                payload = baron.settings(user["name"])
            elif path == "/api/baron/items":
                payload = baron.items()
            elif path == "/api/baron/analysis":
                payload = baron.analysis(user["name"])
            else:
                payload = baron.result(user["name"])
            self._send_json(payload)
            return
        if path == "/api/settings/storage":
            if self._session() is None:
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(_storage_view())
            return
        if path == "/api/controls":
            self._send_json(self._controls())
            return
        if path == "/api/vosfor":
            self._send_json(vosfor.snapshot())
            return
        if path == "/api/rivens":
            user = self._user()
            if not user:
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(rivens.snapshot(user["token"]))
            return
        if path == "/api/rivens/buy":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            self._send_json(rivens.buy_quote(query.get("weapon", [""])[0], set(query.get("exclude", []))))
            return
        if path == "/api/rivens/create/draft":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(rivens.create_draft())
            return
        if path == "/api/rivens/options":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(rivens.options())
            return
        if path == "/home" and self._session() is None:
            self._redirect("/login")
            return
        page = PAGES.get(path)
        if page:
            self._send_file(page, "text/html; charset=utf-8")
            return
        static = FILES.get(path)
        if static is None:
            self.send_error(404)
            return
        self._send_file(static[0], static[1])

    def do_POST(self) -> None:
        set_lane(_request_lane(self.path.split("?", 1)[0]))
        try:
            self._do_POST()
        except MarketAuthError:
            self._send_json({"error": "Сессия маркета истекла, войдите снова", "expired": True}, status=401, clear=True)

    def _do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        payload = self._read_json()
        if path == "/api/login":
            self._login(payload)
            return
        if path == "/api/profile/status":
            self._set_status(payload)
            return
        if path == "/api/guest":
            session_id = sessions.guest()
            self._send_json(sessions.public(sessions.get(session_id)), session_id=session_id)
            return
        if path == "/api/settings/storage":
            if self._session() is None:
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            action = str(payload.get("action") or "")
            if action == "browse":
                result = desktop_controller.choose_data_directory() if desktop_controller else {"error": "Системный выбор папки доступен в desktop-версии"}
            elif action == "start":
                result = {"error": "Перенос доступен в desktop-версии"} if desktop_controller is None else storage.start(payload.get("path"))
            elif action == "limit":
                raw_limit = payload.get("limitMb")
                try:
                    limit = int(raw_limit)
                except (TypeError, ValueError):
                    limit = 0
                if isinstance(raw_limit, bool) or limit < 400:
                    result = {"error": "Минимальный размер базы — 400 МБ"}
                else:
                    store.meta_set("storage_limit_mb", str(limit))
                    rivens.enforce_storage_limit_async()
                    result = _storage_view()
            elif action == "restart":
                result = desktop_controller.finish_storage_migration() if desktop_controller else {"error": "Перезапуск доступен в desktop-версии"}
            else:
                result = {"error": "Неизвестное действие"}
            self._send_json(result)
            return
        if path == "/api/rivens/reroll-quote":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(rivens.reroll_quote(payload))
            return
        if path == "/api/rivens/roll-helper/start":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(rivens.roll_helper_start(payload))
            return
        if path == "/api/rivens/roll-helper/refresh":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(rivens.roll_helper_refresh(payload))
            return
        if path == "/api/rivens/roll-helper/status":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(rivens.roll_helper_status(payload.get("id")))
            return
        if path == "/api/rivens/roll-helper/cancel":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(rivens.roll_helper_cancel(payload.get("id")))
            return
        if path == "/api/rivens/create/draft":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(rivens.save_create_draft(payload))
            return
        if path == "/api/rivens/create/draft/clear":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(rivens.clear_create_draft())
            return
        if path == "/api/rivens/create":
            user = self._user()
            if not user:
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(rivens.create(user["token"], payload, str(payload.get("replaceId") or "")))
            return
        if path == "/api/rivens/valuation/start":
            user = self._user()
            if not user:
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(rivens.valuation_start(user["token"], payload))
            return
        if path == "/api/rivens/task":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(rivens.task_status(payload.get("id")))
            return
        if path == "/api/rivens/quote-new":
            user = self._user()
            if not user:
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(rivens.quote_new(user["token"], payload))
            return
        if path == "/api/rivens/quote":
            user = self._user()
            if not user:
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            auction_id = str(payload.get("id") or "")
            if not auction_id:
                self._send_json({"error": "Не выбран мод"}, status=400)
                return
            self._send_json(rivens.quote_one(user["token"], auction_id))
            return
        if path == "/api/rivens/price":
            user = self._user()
            if not user:
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            auction_id = str(payload.get("id") or "")
            if not auction_id:
                self._send_json({"error": "Не выбран мод"}, status=400)
                return
            self._send_json(rivens.update_price(user["token"], auction_id, payload.get("price")))
            return
        if path == "/api/rivens/delete":
            user = self._user()
            if not user:
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            auction_id = str(payload.get("id") or "")
            if not auction_id:
                self._send_json({"error": "Не выбран мод"}, status=400)
                return
            self._send_json(rivens.remove(user["token"], auction_id))
            return
        if path == "/api/logout":
            sessions.drop(self._cookie("nm_session"))
            client.ensure_status_session(sessions.any_token() or "")
            trade.set_token(sessions.any_token())
            rivens.set_token(sessions.any_token() or "")
            self._send_json({"ok": True}, clear=True)
            return
        if path == "/api/trade/settings":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(
                trade.update_settings(
                    bool(payload.get("enabled")),
                    int(payload.get("floor") or 4),
                )
            )
            return
        if path == "/api/trade/strategy":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            strategy = str(payload.get("strategy") or "manual")
            if strategy not in STRATEGIES:
                strategy = "manual"
            self._send_json(trade.set_strategy(str(payload.get("id") or ""), strategy))
            return
        if path == "/api/trade/group":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(trade.create_group(str(payload.get("name") or ""), str(payload.get("parentId") or "")))
            return
        if path == "/api/trade/group/rename":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(trade.rename_group(str(payload.get("id") or ""), str(payload.get("name") or "")))
            return
        if path == "/api/trade/group/delete":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(trade.delete_group(str(payload.get("id") or "")))
            return
        if path == "/api/trade/group/move":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(trade.move_order(str(payload.get("orderId") or ""), str(payload.get("groupId") or "")))
            return
        if path == "/api/trade/group/strategy":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            strategy = str(payload.get("strategy") or "manual")
            if strategy not in STRATEGIES:
                strategy = "manual"
            self._send_json(trade.set_group_strategy(str(payload.get("id") or ""), strategy))
            return
        if path == "/api/trade/watch":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            trade.watch()
            self._send_json(trade.snapshot())
            return
        if path == "/api/trade/sold":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(trade.sell(str(payload.get("id") or "")))
            return
        if path == "/api/trade/link":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(trade.link_max(str(payload.get("id") or "")))
            return
        if path == "/api/trade/link-suggestion":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(
                trade.resolve_link_suggestion(
                    str(payload.get("id") or ""),
                    bool(payload.get("accept")),
                )
            )
            return
        if path in ("/api/baron/settings", "/api/baron/analyze", "/api/baron/publish"):
            user = self._user()
            if not user:
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            if path == "/api/baron/settings":
                result = baron.save_settings(user["name"], payload)
            elif path == "/api/baron/analyze":
                result = baron.analyze(user["name"], str(payload.get("itemId") or ""))
            else:
                result = baron.publish(user["name"], payload)
            self._send_json(result)
            return
        if path == "/api/trade/create":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(trade.create_order(payload))
            return
        if path == "/api/trade/edit":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(
                trade.edit_order(
                    str(payload.get("id") or ""),
                    payload.get("price"),
                    payload.get("quantity"),
                    payload.get("rank"),
                    payload.get("strategy"),
                    payload.get("pinned"),
                )
            )
            return
        if path == "/api/trade/visibility":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(
                trade.set_visibility(
                    str(payload.get("id") or ""),
                    bool(payload.get("visible")),
                )
            )
            return
        if path == "/api/trade/pin":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(trade.set_pinned(str(payload.get("id") or ""), bool(payload.get("pinned"))))
            return
        if path == "/api/trade/repeat":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(
                trade.repeat_order(
                    str(payload.get("id") or ""),
                    payload.get("price"),
                    payload.get("quantity"),
                    payload.get("strategy"),
                )
            )
            return
        if path == "/api/trade/delete":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(trade.remove_order(str(payload.get("id") or "")))
            return
        if path == "/api/trade/unlink":
            if not self._user():
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(trade.unlink(str(payload.get("id") or "")))
            return
        if path == "/api/notifications/read":
            if payload.get("all"):
                inbox.read_all()
            else:
                inbox.read(str(payload.get("id") or ""))
            self._send_json({"items": inbox.list()})
            return
        if path == "/api/vosfor/hide":
            if payload.get("reset"):
                vosfor.unhide_all()
            else:
                vosfor.hide(str(payload.get("id") or ""))
            self._send_json({"ok": True})
            return
        if path == "/api/refresh":
            self._send_json(refresh_board())
            return
        if path == "/api/controls":
            trade_part = payload.get("trade")
            if isinstance(trade_part, dict):
                if "enabled" in trade_part:
                    trade.set_enabled(bool(trade_part["enabled"]))
                if "notify" in trade_part:
                    trade.set_notify(bool(trade_part["notify"]))
                if "floor" in trade_part:
                    trade.update_settings(trade.autofollow(), int(trade_part["floor"]))
                if not trade.autofollow():
                    trade.set_notify(False)
            flip_part = payload.get("flip")
            if isinstance(flip_part, dict):
                current = flip.settings()
                enabled = bool(flip_part.get("enabled", current["enabled"]))
                notify = bool(flip_part.get("notify", current["notify"])) and enabled
                flip.update_settings(
                    enabled,
                    notify,
                    int(flip_part.get("notifyMin", current["notifyMin"])),
                )
            vosfor_part = payload.get("vosfor")
            if isinstance(vosfor_part, dict) and "mode" in vosfor_part:
                vosfor.set_mode(str(vosfor_part["mode"]))
            rivens_part = payload.get("rivens")
            if isinstance(rivens_part, dict) and "archiveEnabled" in rivens_part:
                rivens.set_archive_enabled(bool(rivens_part["archiveEnabled"]))
            orders_part = payload.get("orders")
            if isinstance(orders_part, dict):
                if "enabled" in orders_part:
                    scanner.set_enabled(bool(orders_part["enabled"]))
                if any(key in orders_part for key in ("notify", "notifyDucats", "notifyRatio")):
                    current = scanner.notify_settings()
                    scanner.set_notify(
                        bool(orders_part.get("notify", current["notify"])),
                        orders_part.get("notifyDucats"),
                        orders_part.get("notifyRatio"),
                    )
                if not scanner.status()["enabled"]:
                    current = scanner.notify_settings()
                    scanner.set_notify(False, current["notifyDucats"], current["notifyRatio"])
            self._send_json(self._controls())
            return
        if path == "/api/flip/settings":
            self._send_json(
                flip.update_settings(
                    bool(payload.get("enabled")),
                    bool(payload.get("notify")),
                    int(payload.get("notifyMin") or 0),
                )
            )
            return
        if path == "/api/flip/watch":
            flip.watch(int(payload.get("minProfit") or 0))
            self._send_json(flip.snapshot())
            return
        if path == "/api/flip/check":
            known = payload.get("profit")
            known_profit = (
                int(known)
                if isinstance(known, (int, float)) and not isinstance(known, bool)
                else None
            )
            self._send_json(
                flip.check(
                    str(payload.get("slug") or ""),
                    str(payload.get("id") or ""),
                    known_profit,
                    str(payload.get("sellId") or ""),
                )
            )
            return
        if path == "/api/flip/hide":
            if payload.get("reset"):
                flip.unhide_all()
            else:
                flip.hide(str(payload.get("id") or ""))
            self._send_json({"ok": True})
            return
        if path == "/api/flip/hold":
            flip.hold(bool(payload.get("on")))
            self._send_json({"ok": True})
            return
        if path == "/api/orders":
            slug = payload.get("slug")
            if isinstance(slug, str) and slug:
                scanner.enqueue([slug], front=True)
            else:
                scanner.enqueue(store.part_slugs())
            self._send_json(scanner.status())
            return
        self.send_error(404)

    def log_message(self, fmt: str, *args) -> None:
        return

    def _login(self, payload: dict) -> None:
        email = str(payload.get("email") or "").strip()
        password = str(payload.get("password") or "")
        remember = bool(payload.get("remember"))
        if not email or not password:
            self._send_json({"error": "Введите почту и пароль"}, status=400)
            return
        try:
            token, name = client.sign_in(email, password, store.device_id())
        except MarketError as exc:
            self._send_json({"error": str(exc)}, status=401)
            return
        session_id = _activate_user_session(token, name, remember)
        self._send_json(
            sessions.public(sessions.get(session_id)),
            session_id=session_id,
            remember=remember,
        )

    def _controls(self) -> dict:
        """Мастер-панель: жизненный цикл и уведомления модулей."""
        return {
            "trade": {"enabled": trade.autofollow(), "notify": trade.notify_enabled(), "floor": trade.price_floor()},
            "flip": flip.settings(),
            "vosfor": {"mode": vosfor.mode()},
            "rivens": {"archiveEnabled": rivens.archive_enabled()},
            "orders": {"enabled": scanner.status()["enabled"], **scanner.notify_settings()},
        }

    def _profile(self, session: dict) -> dict:
        public = sessions.public(session)
        if public["kind"] != "user" or not session.get("token"):
            return public
        token = session["token"]
        client.ensure_status_session(token)
        pending_status = trade.pending_status()
        with profile_lock:
            if pending_status:
                profile_transitions.add(token)
            refresh = not pending_status and token in profile_transitions
        try:
            me = self._me_cached(token, refresh=refresh)
        except MarketAuthError:
            raise
        except MarketError as exc:
            public["error"] = str(exc)
            return public
        if refresh:
            with profile_lock:
                profile_transitions.discard(token)
        avatar = me.get("avatar") or ""
        if isinstance(avatar, str) and avatar and not avatar.startswith("http"):
            avatar = "https://warframe.market/static/assets/" + avatar.lstrip("/")
        else:
            avatar = avatar if isinstance(avatar, str) else ""
        public["name"] = me.get("ingameName") or public["name"]
        public["pending"] = bool(pending_status)
        public["targetStatus"] = pending_status
        public["status"] = client.current_status(token) or self._presence(me)
        public["avatar"] = avatar
        return public

    def _me_cached(self, token: str, refresh: bool = False) -> dict:
        """Профиль с маркета: короткий кэш, чтобы страницы не дёргали маркет на каждый переход."""
        now = time.monotonic()
        if not refresh:
            with profile_lock:
                hit = profile_cache.get(token)
                if hit and now - hit[0] < PROFILE_TTL:
                    return dict(hit[1])
        me = client.me(token)
        with profile_lock:
            profile_cache[token] = (now, dict(me))
        return me

    def _presence(self, me: dict) -> str:
        status = me.get("status")
        if isinstance(status, str) and status:
            return status
        slug = me.get("slug")
        if not isinstance(slug, str) or not slug:
            return "offline"
        try:
            status = client.user(slug).get("status")
        except MarketError:
            return "offline"
        return status if isinstance(status, str) and status else "offline"

    def _set_status(self, payload: dict) -> None:
        session = self._user()
        if not session:
            self._send_json({"error": "Нужен вход"}, status=401)
            return
        status = str(payload.get("status") or "")
        if status not in {"online", "ingame", "invisible"}:
            self._send_json({"error": "Неизвестный статус"}, status=400)
            return
        current = trade.known_status()
        if not current:
            try:
                current = self._presence(client.me(session["token"]))
            except MarketError:
                current = "offline"
            trade.note_status(current)
        # Процедура выхода уже идёт: просто меняем её цель, повторного
        # скрытия и сброса переоценки не будет. «В сети» и «в игре» для нас
        # равнозначны, невидимость во время ожидания — тоже просто ретаргет.
        if trade.online_pending():
            with profile_lock:
                profile_transitions.add(session["token"])
            trade.start_online(session["token"], status)
            self._send_json(self._profile(session))
            return
        # Процедура скрытия и переоценки нужна только при выходе из офлайна
        # или невидимости. Между «в сети» и «в игре» просто меняем статус.
        going_online = current not in ("online", "ingame") and status in ("online", "ingame") and trade.autofollow()
        if going_online:
            trade.note_status("offline")
            # Скрытие ордеров перед выходом идёт в фоне: отвечаем сразу,
            # статус на маркете выставится после сокрытия.
            with profile_lock:
                profile_transitions.add(session["token"])
            trade.start_online(session["token"], status)
            self._send_json(self._profile(session))
            return
        trade.begin_status(status)
        try:
            client.set_status(session["token"], status)
        except MarketAuthError:
            raise
        except MarketError as exc:
            self._send_json({"error": str(exc)}, status=502)
            return
        finally:
            trade.end_status()
        if status in ("invisible", "offline"):
            trade.cancel_reprice()
        trade.set_intent(status)
        trade.note_status(status)
        with profile_lock:
            profile_cache.pop(session["token"], None)
            profile_transitions.discard(session["token"])
        self._send_json(self._profile(session))

    def _session(self) -> dict | None:
        return sessions.get(self._cookie("nm_session"))

    def _user(self) -> dict | None:
        session = self._session()
        if not session or session.get("kind") != "user" or not session.get("token"):
            return None
        trade.set_token(session["token"])
        trade.warmup()
        rivens.set_token(session["token"])
        client.ensure_status_session(session["token"])
        return session

    def _cookie(self, name: str) -> str | None:
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            key, _, value = part.strip().partition("=")
            if key == name and value:
                return value
        return None

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}
        try:
            payload = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            return {}
        return payload if isinstance(payload, dict) else {}

    def _redirect(
        self,
        location: str,
        session_id: str | None = None,
        remember: bool = True,
        clear: bool = False,
    ) -> None:
        self.send_response(302)
        self.send_header("Location", location)
        if clear:
            self.send_header("Set-Cookie", "nm_session=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0")
        elif session_id:
            cookie = f"nm_session={session_id}; Path=/; HttpOnly; SameSite=Lax"
            if remember:
                cookie += "; Max-Age=2592000"
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _send_file(self, file_name: str, content_type: str) -> None:
        try:
            body = (store_root() / file_name).read_bytes()
        except OSError:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self._write(body)

    def _write(self, body: bytes) -> None:
        """Браузер может оборвать соединение (уход со страницы) — не считаем это ошибкой."""
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError, OSError):
            return

    def _send_json(
        self,
        payload: dict,
        status: int = 200,
        session_id: str | None = None,
        remember: bool = False,
        clear: bool = False,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if clear:
            self.send_header("Set-Cookie", "nm_session=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0")
        elif session_id:
            cookie = f"nm_session={session_id}; Path=/; HttpOnly; SameSite=Lax"
            if remember:
                cookie += "; Max-Age=2592000"
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self._write(body)


def _activate_user_session(token: str, name: str, remember: bool) -> str:
    session_id = sessions.user(token, name, remember)
    client.ensure_status_session(token)
    trade.set_token(token)
    trade.warmup()
    rivens.set_token(token)
    SCHEDULER.focus({"trade", "rivens"})
    threading.Thread(target=_drop_warmup_focus, daemon=True).start()
    return session_id


def complete_oauth_login(token: str, remember: bool) -> str:
    me = client.me(token)
    name = str(me.get("ingameName") or me.get("ingame_name") or "Пользователь")
    return _activate_user_session(token, name, remember)


def store_root():
    from paths import resource_root

    return resource_root()


def _repeat_orders() -> None:
    while True:
        threading.Event().wait(600)
        scanner.enqueue(store.part_slugs())


def _keep_fresh() -> None:
    set_lane("board")
    while True:
        threading.Event().wait(120)
        refresh_board()


def _drop_warmup_focus() -> None:
    """Снять приоритет первичной загрузки после готовности обоих модулей."""
    for _ in range(600):
        threading.Event().wait(1.0)
        try:
            if trade.progress()["done"] and rivens.progress()["done"]:
                SCHEDULER.clear_focus()
                return
        except Exception:
            return
    SCHEDULER.clear_focus()


def _resume_session() -> None:
    """Запомненный вход: начать прогрев до открытия браузера."""
    for row in store.remembered_sessions():
        token = row.get("token")
        if token:
            print(f"Восстановлен вход: {row.get('name') or 'пользователь'}, прогреваю данные…", flush=True)
            client.ensure_status_session(token)
            trade.set_token(token)
            trade.warmup()
            rivens.set_token(token)
            # Прогрев получает бюджет вне очереди сразу, до первого опроса браузером.
            SCHEDULER.focus({"trade", "rivens"})
            threading.Thread(target=_drop_warmup_focus, daemon=True).start()
            return


def _initial_refresh() -> None:
    print("Обновляю таблицу дукатов в фоне…", flush=True)
    payload = refresh_board()
    if payload.get("error"):
        print(f"Данные не обновились: {payload['error']}", flush=True)
    else:
        print(f"Дуканатор готов, строк: {len(payload.get('rows', []))}", flush=True)


def shutdown() -> None:
    client.close_status_session()
    store.close()
    rivens.close()
    traffic.log_traffic()
    logging.shutdown()


def start_server(open_browser: bool = True):
    url = f"http://{HOST}:{PORT}"
    print(f"Сервер: {url}", flush=True)
    try:
        server = QuietServer((HOST, PORT), Handler)
    except OSError as exc:
        print(f"Порт {PORT} занят, сервер не запущен: {exc}", flush=True)
        return None
    if open_browser:
        opener = threading.Timer(0.4, lambda: webbrowser.open(url))
        opener.daemon = True
        opener.start()
    traffic.start_logger()
    _resume_session()
    rivens.start_archive()
    rivens.enforce_storage_limit_async()
    threading.Thread(target=_initial_refresh, daemon=True).start()
    threading.Thread(target=_keep_fresh, daemon=True).start()
    scanner.enqueue(store.part_slugs())
    threading.Thread(target=_repeat_orders, daemon=True).start()
    return server


def main(open_browser: bool = True) -> None:
    server = start_server(open_browser)
    if server is None:
        return
    if open_browser:
        print("Закройте это окно или нажмите Ctrl+C, чтобы остановить.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nОстановлено.")
    finally:
        shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
