"""Перенос пользовательских данных с финальной синхронизацией перед перезапуском."""

from __future__ import annotations

import shutil
import sqlite3
import threading
from pathlib import Path

from paths import STORAGE_POINTER, data_root, write_data_root

DATABASE_SUFFIXES = {".db", ".sqlite", ".sqlite3"}
SKIPPED_SUFFIXES = {".log", ".tmp"}


def _skipped_file(path: Path) -> bool:
    return (
        path.name == STORAGE_POINTER
        or path.name.endswith(("-wal", "-shm"))
        or path.suffix.lower() in SKIPPED_SUFFIXES
    )


class StorageMigration:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state = "idle"
        self._source: Path | None = None
        self._destination: Path | None = None
        self._error = ""
        self._done = 0
        self._total = 0

    def status(self) -> dict:
        with self._lock:
            return {
                "currentPath": str(data_root()),
                "destination": str(self._destination or ""),
                "state": self._state,
                "error": self._error,
                "done": self._done,
                "total": self._total,
                "ready": self._state == "ready",
            }

    def start(self, raw_path: object) -> dict:
        with self._lock:
            if self._state in ("copying", "finalizing"):
                return {"error": "Перенос уже выполняется"}
            previous = self._destination
            try:
                source = data_root()
                destination = self._validate(raw_path, source, previous)
                self._source = source
                self._destination = destination
                self._state = "copying"
                self._error = ""
                self._done = 0
                self._total = 0
            except (OSError, ValueError) as exc:
                self._state = "error"
                self._error = str(exc)
                return {"error": self._error}
        threading.Thread(target=self._copy, name="storage-migration", daemon=True).start()
        return self.status()

    def _validate(self, raw_path: object, source: Path, previous: Path | None) -> Path:
        if not isinstance(raw_path, str) or not raw_path.strip():
            raise ValueError("Выберите папку")
        destination = Path(raw_path).expanduser().resolve()
        if destination == source or destination in source.parents or source in destination.parents:
            raise ValueError("Новая папка не должна совпадать с текущей или быть вложена в неё")
        if destination.exists() and not destination.is_dir():
            raise ValueError("Выбранный путь указывает на файл")
        destination.mkdir(parents=True, exist_ok=True)
        if destination != previous:
            for path in source.rglob("*"):
                if not path.is_file() or _skipped_file(path):
                    continue
                relative = path.relative_to(source)
                if (destination / relative).exists():
                    raise ValueError(f"В новой папке уже есть файл «{relative}». Перезапись запрещена")
        probe = destination / ".ninja-market-write-test"
        try:
            probe.write_text("ok", encoding="utf-8")
        finally:
            probe.unlink(missing_ok=True)
        return destination

    def _copy(self) -> None:
        with self._lock:
            source = self._source
            destination = self._destination
        try:
            self._copy_files(source, destination, include_webview=False, track=True)
            with self._lock:
                self._state = "ready"
        except (OSError, sqlite3.Error) as exc:
            with self._lock:
                self._state = "error"
                self._error = f"Не удалось перенести данные: {exc}"

    def finalize(self) -> dict:
        with self._lock:
            if self._state != "ready" or self._source is None or self._destination is None:
                return {"error": "Перенос ещё не готов к завершению"}
            self._state = "finalizing"
            source = self._source
            destination = self._destination
        try:
            self._copy_files(source, destination, include_webview=True, track=False)
            write_data_root(destination)
            warning = ""
            try:
                shutil.rmtree(source)
            except OSError as exc:
                warning = f"Данные перенесены, но старая папка не удалилась: {exc}"
            with self._lock:
                self._state = "done"
            return {"ok": True, "warning": warning} if warning else {"ok": True}
        except (OSError, sqlite3.Error) as exc:
            with self._lock:
                self._state = "error"
                self._error = f"Не удалось завершить перенос: {exc}"
            return {"error": self._error}

    def _copy_files(self, source: Path, destination: Path, include_webview: bool, track: bool) -> None:
        files = [
            path for path in source.rglob("*")
            if path.is_file()
            and not _skipped_file(path)
            and (include_webview or path.relative_to(source).parts[0] != "webview")
        ]
        if track:
            with self._lock:
                self._total = len(files)
        for path in files:
            target = destination / path.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            if path.suffix.lower() in DATABASE_SUFFIXES:
                self._backup_database(path, target)
            else:
                shutil.copy2(path, target)
            if track:
                with self._lock:
                    self._done += 1

    @staticmethod
    def _backup_database(source: Path, destination: Path) -> None:
        destination.unlink(missing_ok=True)
        source_connection = sqlite3.connect(str(source), timeout=30)
        destination_connection = sqlite3.connect(str(destination), timeout=30)
        try:
            source_connection.backup(destination_connection)
        finally:
            destination_connection.close()
            source_connection.close()
