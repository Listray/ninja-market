"""Учёт трафика по модулям без сети."""
import _bootstrap
import io
import json
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ["NINJA_MARKET_DATA"] = tempfile.mkdtemp()

import traffic
from market import MarketClient, set_lane


class RawResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


raw = json.dumps({"data": []}).encode()
client = MarketClient(timeout=0.01, attempts=1)
with (
    patch("urllib.request.urlopen", return_value=RawResponse(raw)),
    patch.object(traffic, "record_http") as record,
):
    set_lane("flip")
    assert client.items() == []
    record.assert_called_once_with("flip", 0, len(raw))
print("1. Тело ответа MarketClient измеряется по фактическим байтам — ок")

traffic.record_http("orders", 100, 1000)
traffic.record_http("board", 0, 2000)
traffic.record_http("vosfor", 0, 4000)
traffic.record_http("flip", 0, 5000)
traffic.record_http("trade", 0, 6000)
traffic.record_http("rivens", 0, 7000)
traffic.record_http("riven_archive", 0, 8000)
traffic.record_webview("Моды разлома", 3000, True, True)
traffic.record_webview("Моды разлома", 0, False, False)

with patch.object(traffic._log, "info") as log:
    traffic.log_traffic()
messages = "\n".join(str(call) for call in log.call_args_list)
assert "Дуканатор" in messages and "'Дуканатор', 2" in messages, messages
assert "Восфоронатор" in messages and "Перекуп" in messages and "Портфель" in messages
assert "Моды разлома" in messages and "Архив модов разлома" in messages
assert "из них изображения 0.00 МБ" in messages
assert "без Content-Length: 1" in messages
print("2. Шесть модулей, изображения и неизвестные размеры попадают в итог — ок")

import desktop

window = SimpleNamespace(get_current_url=lambda: "http://127.0.0.1:8734/trade")
response = SimpleNamespace(
    url="https://warframe.market/static/assets/item.png",
    headers={"Content-Length": "12000", "Content-Type": "image/png"},
)
desktop._record_browser_response(window, response)
with patch.object(traffic._log, "info") as log:
    traffic.log_traffic()
messages = "\n".join(str(call) for call in log.call_args_list)
assert "Портфель" in messages and "изображения 0.01 МБ" in messages
print("3. Внешняя картинка относится к модулю текущей страницы — ок")
