"""Проверки настройки и переноса хранилища только во временных папках."""
import _bootstrap
import os
import sqlite3
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

import paths
from storage import StorageMigration


with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    executable = root / "Ninja Market.exe"
    configured = root / "chosen"
    with (
        patch.object(paths.sys, "frozen", True, create=True),
        patch.object(paths.sys, "executable", str(executable)),
        patch.dict(os.environ, {"LOCALAPPDATA": str(root / "appdata")}, clear=False),
    ):
        os.environ.pop("NINJA_MARKET_DATA", None)
        paths.write_data_root(configured)
        assert paths.storage_pointer_path() == root / paths.STORAGE_POINTER
        assert paths.data_root() == configured
        assert not (root / "appdata" / "Ninja Market" / paths.STORAGE_POINTER).exists()
        with patch.dict(os.environ, {"NINJA_MARKET_DATA": str(root / "override")}):
            assert paths.data_root() == root / "override"
print("1. Указатель хранится рядом с exe, env по-прежнему имеет приоритет — ок")


def database_value(path):
    connection = sqlite3.connect(path)
    try:
        return connection.execute("SELECT value FROM settings WHERE key = 'test'").fetchone()[0]
    finally:
        connection.close()


with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    source = root / "source"
    destination = root / "destination"
    source.mkdir()
    (source / "catalog.json").write_text("before", encoding="utf-8")
    (source / "webview").mkdir()
    connection = sqlite3.connect(source / "market.db")
    connection.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
    connection.execute("INSERT INTO settings VALUES ('test', 'before')")
    connection.commit()
    connection.close()

    manager = StorageMigration()
    with patch("storage.data_root", return_value=source), patch("storage.write_data_root") as write_root:
        result = manager.start(str(destination))
        assert result.get("state") == "copying", result
        deadline = time.monotonic() + 5
        while manager.status()["state"] == "copying" and time.monotonic() < deadline:
            time.sleep(0.01)
        assert manager.status()["ready"], manager.status()
        assert (destination / "catalog.json").read_text(encoding="utf-8") == "before"
        assert database_value(destination / "market.db") == "before"
        assert not (destination / "webview").exists()

        (source / "catalog.json").write_text("after", encoding="utf-8")
        (source / "webview" / "cookies.txt").write_text("cookie", encoding="utf-8")
        connection = sqlite3.connect(source / "market.db")
        connection.execute("UPDATE settings SET value = 'after' WHERE key = 'test'")
        connection.commit()
        connection.close()

        final = manager.finalize()
        assert final == {"ok": True}, final
        assert database_value(destination / "market.db") == "after"
        assert (destination / "catalog.json").read_text(encoding="utf-8") == "after"
        assert (destination / "webview" / "cookies.txt").read_text(encoding="utf-8") == "cookie"
        write_root.assert_called_once_with(destination)
        assert not source.exists()
        assert manager.status()["state"] == "done"
print("2. Фоновая копия, финальная синхронизация и удаление источника — ок")

with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    source = root / "source"
    source.mkdir()
    (source / "keep.txt").write_text("source", encoding="utf-8")
    occupied = root / "occupied"
    occupied.mkdir()
    (occupied / "keep.txt").write_text("keep", encoding="utf-8")
    manager = StorageMigration()
    with patch("storage.data_root", return_value=source):
        assert "уже есть" in manager.start(str(occupied))["error"]
        assert "вложена" in manager.start(str(source / "nested"))["error"]
        assert manager.finalize()["error"]
    assert (occupied / "keep.txt").read_text(encoding="utf-8") == "keep"
print("3. Совпадение имён и вложенная папка отклоняются без перезаписи — ок")

with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    source = root / "source"
    destination = root / "dist"
    source.mkdir()
    destination.mkdir()
    (source / "market.json").write_text("data", encoding="utf-8")
    (source / "desktop.log").write_text("source log", encoding="utf-8")
    (source / "items_catalog.tmp").write_text("temporary", encoding="utf-8")
    (destination / "Ninja Market.exe").write_text("exe", encoding="utf-8")
    (destination / "desktop.log").write_text("existing log", encoding="utf-8")
    manager = StorageMigration()
    with patch("storage.data_root", return_value=source):
        result = manager.start(str(destination))
        assert result.get("state") == "copying", result
        deadline = time.monotonic() + 5
        while manager.status()["state"] == "copying" and time.monotonic() < deadline:
            time.sleep(0.01)
        assert manager.status()["ready"], manager.status()
    assert (destination / "Ninja Market.exe").read_text(encoding="utf-8") == "exe"
    assert (destination / "market.json").read_text(encoding="utf-8") == "data"
    assert (destination / "desktop.log").read_text(encoding="utf-8") == "existing log"
    assert not (destination / "items_catalog.tmp").exists()
print("4. Непустая папка допускается; exe и старый лог сохраняются, логи и tmp не переносятся — ок")

print("все проверки хранилища прошли")
