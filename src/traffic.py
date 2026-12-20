from __future__ import annotations

import logging
import threading
import time

_log = logging.getLogger("traffic")
_lock = threading.Lock()
_rows: dict[str, dict] = {}
_started = time.monotonic()
_logger_started = False
_BUCKETS = {
    "orders": "Дуканатор",
    "board": "Дуканатор",
    "ducats": "Дуканатор",
    "home": "Главная",
    "vosfor": "Восфоронатор",
    "flip": "Перекуп",
    "trade": "Портфель",
    "rivens": "Моды разлома",
    "riven_archive": "Архив модов разлома",
}


def bucket_name(lane: str) -> str:
    return _BUCKETS.get(lane, "Прочее")


def _row(bucket: str) -> dict:
    return _rows.setdefault(
        bucket,
        {"requests": 0, "sent": 0, "received": 0, "images": 0, "unknownLength": 0},
    )


def record_http(lane: str, sent: int, received: int) -> None:
    with _lock:
        row = _row(bucket_name(lane))
        row["requests"] += 1
        row["sent"] += sent
        row["received"] += received


def record_webview(bucket: str, received: int, known_length: bool, image: bool) -> None:
    with _lock:
        row = _row(bucket)
        row["requests"] += 1
        row["received"] += received
        if image:
            row["images"] += received
        if not known_length:
            row["unknownLength"] += 1


def log_traffic() -> None:
    with _lock:
        if not _rows:
            return
        rows = [(name, dict(row)) for name, row in _rows.items()]
        minutes = max(1, int((time.monotonic() - _started) / 60))
    _log.info("Накопленный трафик за %s мин:", minutes)
    for name, row in sorted(rows):
        images = f", из них изображения {row['images'] / 1_000_000:.2f} МБ" if row["images"] else ""
        unknown = f", без Content-Length: {row['unknownLength']}" if row["unknownLength"] else ""
        _log.info(
            "%s: операций %s, отправлено %.2f МБ, получено %.2f МБ%s%s",
            name,
            row["requests"],
            row["sent"] / 1_000_000,
            row["received"] / 1_000_000,
            images,
            unknown,
        )


def start_logger() -> None:
    global _logger_started
    with _lock:
        if _logger_started:
            return
        _logger_started = True

    def loop() -> None:
        while True:
            threading.Event().wait(60)
            log_traffic()

    threading.Thread(target=loop, name="traffic-log", daemon=True).start()
