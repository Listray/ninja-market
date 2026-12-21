"""Сохранение и восстановление окна без нативного GUI."""
import json
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace

import _bootstrap
from desktop import WindowState
from store import Store


class Signal:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self

    def fire(self, *args):
        for handler in list(self.handlers):
            handler(*args)


class FakeWindow:
    def __init__(self):
        self.x = 100
        self.y = 120
        self.width = 1280
        self.height = 850
        self.events = SimpleNamespace(
            moved=Signal(),
            resized=Signal(),
            maximized=Signal(),
            restored=Signal(),
            closed=Signal(),
        )


root = Path(tempfile.mkdtemp())
os.environ["NINJA_MARKET_DATA"] = str(root)
screen = SimpleNamespace(x=0, y=0, width=1920, height=1080)
store = Store(root / "window.db")
assert WindowState(store, [screen]).create_kwargs() == {}

store.meta_set(
    WindowState.KEY,
    json.dumps({"x": 300, "y": 200, "width": 1100, "height": 760, "maximized": False}),
)
state = WindowState(store, [screen])
assert state.create_kwargs() == {"width": 1100, "height": 760, "maximized": False, "x": 300, "y": 200}
window = FakeWindow()
state.attach(window)
window.events.moved.fire(400, 250)
window.events.resized.fire(1200, 800)
window.events.maximized.fire()
window.events.moved.fire(0, 0)
window.events.resized.fire(1920, 1080)
window.events.closed.fire()
saved = json.loads(store.meta_get(WindowState.KEY))
assert saved == {"x": 400, "y": 250, "width": 1200, "height": 800, "maximized": True}, saved
window.events.restored.fire()
window.events.closed.fire()
assert json.loads(store.meta_get(WindowState.KEY))["maximized"] is False
print("1. Перемещение, размер, maximize/restore и закрытие сохраняются — ок")

store.meta_set(
    WindowState.KEY,
    json.dumps({"x": 5000, "y": 5000, "width": 1100, "height": 760, "maximized": True}),
)
kwargs = WindowState(store, [screen]).create_kwargs()
assert "x" not in kwargs and "y" not in kwargs and kwargs["maximized"] is True
assert kwargs["width"] == 1100 and kwargs["height"] == 760
print("2. Отсутствующий монитор возвращает окно на доступный экран — ок")

store.meta_set(WindowState.KEY, "not-json")
assert WindowState(store, [screen]).create_kwargs() == {}
store.meta_set(WindowState.KEY, json.dumps({"width": 100, "height": 100, "x": 0, "y": 0}))
assert WindowState(store, [screen]).create_kwargs() == {}
print("3. Битые и слишком маленькие настройки безопасно игнорируются — ок")
