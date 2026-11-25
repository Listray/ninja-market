"""Локальная страница с таблицей дукатов. Запуск: python app.py"""

from __future__ import annotations

import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from ducats import board, refresh
from flip import FlipScanner
from inbox import Inbox
from market import MarketClient, MarketError
from orders import OrderScanner
from session import Sessions
from store import Store
from rivens import RivenBook
from trading import STRATEGIES, TradeBook
from vosfor import VosforBook

HOST = "127.0.0.1"
PORT = 8734
PAGES = {
    "/login": "web/login.html",
    "/home": "web/home.html",
    "/ducats": "web/index.html",
    "/flip": "web/flip.html",
    "/trade": "web/trade.html",
    "/rivens": "web/rivens.html",
    "/vosfor": "web/vosfor.html",
}
FILES = {
    "/app.js": ("web/app.js", "text/javascript; charset=utf-8"),
    "/shell.js": ("web/shell.js", "text/javascript; charset=utf-8"),
    "/flip.js": ("web/flip.js", "text/javascript; charset=utf-8"),
    "/trade.js": ("web/trade.js", "text/javascript; charset=utf-8"),
    "/rivens.js": ("web/rivens.js", "text/javascript; charset=utf-8"),
    "/vosfor.js": ("web/vosfor.js", "text/javascript; charset=utf-8"),
    "/style.css": ("web/style.css", "text/css; charset=utf-8"),
    "/marks/ducats.png": ("web/marks/ducats.png", "image/png"),
    "/marks/flip.png": ("web/marks/flip.png", "image/png"),
    "/marks/vosfor.png": ("web/marks/vosfor.png", "image/png"),
    "/marks/riven.svg": ("web/marks/riven.svg", "image/svg+xml"),
    "/marks/platinum.png": ("web/marks/platinum.png", "image/png"),
    "/polarity/madurai.svg": ("web/polarity/madurai.svg", "image/svg+xml"),
    "/polarity/naramon.svg": ("web/polarity/naramon.svg", "image/svg+xml"),
    "/polarity/vazarin.svg": ("web/polarity/vazarin.svg", "image/svg+xml"),
    "/polarity/zenurik.svg": ("web/polarity/zenurik.svg", "image/svg+xml"),
    "/polarity/unairu.svg": ("web/polarity/unairu.svg", "image/svg+xml"),
    "/polarity/penjaga.svg": ("web/polarity/penjaga.svg", "image/svg+xml"),
    "/polarity/umbra.svg": ("web/polarity/umbra.svg", "image/svg+xml"),
}

store = Store()
client = MarketClient()
scanner = OrderScanner(client, store)
sessions = Sessions(store)
inbox = Inbox()
flip = FlipScanner(client, store, inbox, scanner)
trade = TradeBook(client, store, inbox, scanner, sessions)
rivens = RivenBook(client)
vosfor = VosforBook(client, store)
refresh_lock = threading.Lock()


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
        refresh(client, store)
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
    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/":
            self._redirect("/home" if self._session() else "/login")
            return
        if path == "/api/me":
            session = self._session()
            if session is None:
                self._send_json({"error": "Нужен вход"}, status=401)
                return
            self._send_json(self._profile(session))
            return
        if path == "/api/notifications":
            self._send_json({"items": inbox.list()})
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
            trade.set_token(sessions.any_token())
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
            inbox.read(str(payload.get("id") or ""))
            self._send_json({"items": inbox.list()})
            return
        if path == "/api/refresh":
            self._send_json(refresh_board())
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
        session_id = sessions.user(token, name, remember)
        trade.set_token(token)
        self._send_json(
            sessions.public(sessions.get(session_id)),
            session_id=session_id,
            remember=remember,
        )

    def _profile(self, session: dict) -> dict:
        public = sessions.public(session)
        if public["kind"] != "user" or not session.get("token"):
            return public
        try:
            me = client.me(session["token"])
        except MarketError as exc:
            public["error"] = str(exc)
            return public
        avatar = me.get("avatar") or ""
        if isinstance(avatar, str) and avatar and not avatar.startswith("http"):
            avatar = "https://warframe.market/static/assets/" + avatar.lstrip("/")
        else:
            avatar = avatar if isinstance(avatar, str) else ""
        public["name"] = me.get("ingameName") or public["name"]
        public["status"] = self._presence(me)
        public["avatar"] = avatar
        return public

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
        try:
            client.set_status(session["token"], status)
        except MarketError as exc:
            self._send_json({"error": str(exc)}, status=502)
            return
        profile = self._profile(session)
        profile["status"] = status
        self._send_json(profile)

    def _session(self) -> dict | None:
        return sessions.get(self._cookie("nm_session"))

    def _user(self) -> dict | None:
        session = self._session()
        if not session or session.get("kind") != "user" or not session.get("token"):
            return None
        trade.set_token(session["token"])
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

    def _redirect(self, location: str) -> None:
        self.send_response(302)
        self.send_header("Location", location)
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
        self.wfile.write(body)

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
        self.wfile.write(body)


def store_root():
    from pathlib import Path

    return Path(__file__).resolve().parent


def _repeat_orders() -> None:
    while True:
        threading.Event().wait(600)
        scanner.enqueue(store.part_slugs())


def _keep_fresh() -> None:
    while True:
        threading.Event().wait(120)
        refresh_board()


def main() -> None:
    url = f"http://{HOST}:{PORT}"
    print(f"Сервер: {url}", flush=True)
    print("Обновляю таблицу дукатов…", flush=True)
    payload = refresh_board()
    if payload.get("error"):
        print(f"Данные не обновились: {payload['error']}", flush=True)
    else:
        print(f"Готово, строк: {len(payload.get('rows', []))}", flush=True)
    print("Закройте это окно или нажмите Ctrl+C, чтобы остановить.", flush=True)
    threading.Thread(target=_keep_fresh, daemon=True).start()
    scanner.enqueue(store.part_slugs())
    threading.Thread(target=_repeat_orders, daemon=True).start()
    try:
        server = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError as exc:
        print(f"Порт {PORT} занят, сервер не запущен: {exc}", flush=True)
        return
    opener = threading.Timer(0.4, lambda: webbrowser.open(url))
    opener.daemon = True
    opener.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nОстановлено.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
