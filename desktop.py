from __future__ import annotations

import logging
import os
import sys
import threading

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
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except (AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()

import app
import webview
from paths import data_root, resource_root


def _error(message: str) -> None:
    logging.getLogger("desktop").error(message)
    if os.name == "nt":
        import ctypes

        ctypes.windll.user32.MessageBoxW(0, message, "Ninja Market", 0x10)


def main() -> None:
    log = logging.getLogger()
    handler = logging.FileHandler(data_root() / "desktop.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    log.addHandler(handler)

    if "--server-only" in sys.argv:
        app.main(open_browser=False)
        return

    server = app.start_server(open_browser=False)
    if server is None:
        _error(f"Не удалось запустить локальный сервер. Возможно, порт {app.PORT} уже занят.")
        return
    threading.Thread(target=server.serve_forever, name="desktop-server", daemon=True).start()
    webview.create_window(
        "Ninja Market",
        f"http://{app.HOST}:{app.PORT}/desktop/resume",
        width=1280,
        height=850,
        min_size=(900, 650),
    )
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
        app.shutdown()
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
