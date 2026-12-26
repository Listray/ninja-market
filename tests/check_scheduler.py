"""Симуляция HostScheduler без сети: приоритет интерактива, веса фона, потолок in-flight."""
import _bootstrap
import io
import threading
import time
import urllib.error
from unittest.mock import patch

from market import ContractSearchBudget, HostScheduler, IntervalScheduler, MarketClient, MarketRateLimitError

results = []
lock = threading.Lock()


def worker(sch, lane, n, delay=0.0):
    for _ in range(n):
        sch.acquire(lane)
        try:
            with lock:
                results.append((time.monotonic(), lane))
            time.sleep(delay)  # имитация «полёта» запроса
        finally:
            sch.release()


# 1. Строгий приоритет: фон уже летит и стоит в очереди, интерактив обгоняет всех
sch = HostScheduler(rate_per_sec=100.0, burst=50, max_in_flight=4, weights={"orders": 4})
results = []
lock = threading.Lock()
ths = [threading.Thread(target=worker, args=(sch, "orders", 4, 0.3)) for _ in range(3)]
for t in ths:
    t.start()
deadline = time.monotonic() + 5
while time.monotonic() < deadline:
    if sch.stats()["inFlight"] == 3:
        break
    time.sleep(0.01)
th_ui = [threading.Thread(target=worker, args=(sch, "interactive", 1, 0.3)) for _ in range(3)]
for t in th_ui:
    t.start()
for t in ths:
    t.join()
for t in th_ui:
    t.join()
order = [lane for _, lane in results]
idx = order.index("interactive")
assert order[idx:idx + 3] == ["interactive"] * 3, order
print("1. приоритет интерактива: ок", order)

# 2. Взвешенность при постоянной конкуренции: 6 потоков на полосу,
# спрос (~3000/с на полосу) сильно выше бюджета (200/с) -> обе в постоянной очереди
results = []
sch = HostScheduler(rate_per_sec=200.0, burst=50, max_in_flight=8, weights={"orders": 3, "vosfor": 1})
stop = time.monotonic() + 0.7

def timed_worker(lane):
    while time.monotonic() < stop:
        sch.acquire(lane)
        try:
            with lock:
                results.append((time.monotonic(), lane))
            time.sleep(0.002)
        finally:
            sch.release()

ths = [threading.Thread(target=timed_worker, args=(lane,)) for lane in ("orders",) * 6 + ("vosfor",) * 6]
for t in ths: t.start()
for t in ths: t.join()
count = {"orders": 0, "vosfor": 0}
for _, lane in results:
    count[lane] += 1
ratio = count["orders"] / max(1, count["vosfor"])
assert 2.2 < ratio < 3.8, (count, ratio)
print(f"2. веса 3:1 -> факт {count['orders']}:{count['vosfor']} = {ratio:.2f}: ок")

# 3. Потолок in-flight: max 2, запросы по 50 мс -> параллельно не более 2
sch = HostScheduler(rate_per_sec=1000.0, burst=50, max_in_flight=2, weights={"orders": 1})
in_flight = 0
peak = 0
lock = threading.Lock()

def tracked():
    global in_flight, peak
    for _ in range(20):
        sch.acquire("orders")
        try:
            with lock:
                in_flight += 1
                peak = max(peak, in_flight)
            time.sleep(0.05)
        finally:
            with lock:
                in_flight -= 1
            sch.release()

ths = [threading.Thread(target=tracked) for _ in range(6)]
for t in ths: t.start()
for t in ths: t.join()
assert peak <= 2, peak
print(f"3. потолок in-flight: пик {peak} <= 2: ок")

# 4. Штраф за 429: бюджет падает, интервалы выдачи растут
def measure(penalizes, samples=3):
    waits = []
    for _ in range(samples):
        sch = HostScheduler(rate_per_sec=10.0, burst=1, max_in_flight=4, weights={"orders": 1})
        sch.acquire("orders")
        sch.release()
        for _ in range(penalizes):
            sch.penalize()
        t0 = time.monotonic()
        sch.acquire("orders")
        sch.release()
        waits.append(time.monotonic() - t0)
    return sum(waits) / len(waits)

base = measure(0)
one = measure(1)
two = measure(2)
assert 0.7 * 0.1 < base < 0.35, base
assert one > base * 1.2, (base, one)
assert two > one * 1.15, (one, two)
print(f"4. штраф 429: база {base:.3f} c, после 1x {one:.3f} c, после 2x {two:.3f} c: ок")

interval = IntervalScheduler(per_minute=6000)
started = time.monotonic()
for _ in range(3):
    interval.acquire()
assert time.monotonic() - started >= 0.018
print("5. отдельный поминутный интервал contract search: ок")

client = MarketClient(attempts=2)
failures = [
    urllib.error.HTTPError("https://api.warframe.market/v1/auctions/search?type=riven", 429, "limited", {}, io.BytesIO(b"{}"))
    for _ in range(2)
]
with (
    patch("market.CONTRACT_SEARCH_SCHEDULER.acquire") as contract_acquire,
    patch("market.CONTRACT_SEARCH_BUDGET.note_attempt") as note_attempt,
    patch("market.SCHEDULER.acquire"),
    patch("market.SCHEDULER.release"),
    patch("market.time.sleep"),
    patch("urllib.request.urlopen", side_effect=failures),
):
    try:
        client.riven_auctions("test")
        raise AssertionError("Ожидался MarketRateLimitError")
    except MarketRateLimitError:
        pass
assert contract_acquire.call_count == 2, contract_acquire.call_count
assert note_attempt.call_count == 2, note_attempt.call_count
print("6. каждая попытка и retry расходуют квоту contract search: ок")

budget = ContractSearchBudget(20)
with patch("market.time.monotonic", return_value=100.0):
    assert budget.allow_background()
    budget.note_attempt()
with patch("market.time.monotonic", return_value=115.0):
    assert budget.allow_background()
    for _ in range(4):
        budget.note_attempt()
    assert not budget.allow_background()
with patch("market.time.monotonic", return_value=130.0):
    assert budget.allow_background()
    budget.note_attempt()
with patch("market.time.monotonic", return_value=190.0):
    assert budget.allow_background()
print("7. фон использует отставание от поминутного графика и запускается после простоя: ок")

sch = HostScheduler(rate_per_sec=100.0, burst=5, weights={"trade": 1, "rivens": 1})
sch.focus({"trade", "rivens"}, seconds=30)
warmup_until = sch._focus_until
sch.focus({"trade"}, seconds=5)
assert sch._focus == {"trade", "rivens"}, sch._focus
assert sch._focus_until == warmup_until
sch.clear_focus()
sch.focus({"trade"}, seconds=5)
assert sch._focus == {"trade"}
sch.clear_focus()
print("8. одновременные приоритеты объединяются без сокращения прогрева: ок")

print("все проверки планировщика прошли")
