const state = {
  board: null,
  sortKey: "profit",
  sortDir: "desc",
  minProfit: 8,
  enabled: null,
  ready: false,
};

const rowsEl = document.querySelector("#rows");
const emptyEl = document.querySelector("#empty");
const statusEl = document.querySelector("#status");
const errorEl = document.querySelector("#error");
const enabledEl = document.querySelector("#enabled");
const minEl = document.querySelector("#min-profit");
const notifyEl = document.querySelector("#notify");
const notifyWrap = document.querySelector("#notify-wrap");
const notifyMinEl = document.querySelector("#notify-min");
const countFormat = new Intl.NumberFormat("ru-RU");
let saveGen = 0;
let lastToggle = 0;

document.querySelectorAll("th button").forEach((button) => {
  button.addEventListener("click", () => {
    const key = button.dataset.sort;
    if (state.sortKey === key) state.sortDir = state.sortDir === "desc" ? "asc" : "desc";
    else {
      state.sortKey = key;
      state.sortDir = "desc";
    }
    document.querySelectorAll("th button").forEach((item) => item.classList.remove("is-sorted"));
    button.classList.add("is-sorted");
    render();
  });
});
enabledEl.addEventListener("click", () => {
  const now = Date.now();
  if (now - lastToggle < 500) return;
  lastToggle = now;
  state.enabled = !currentEnabled();
  render();
  saveSettings();
});
notifyEl.addEventListener("change", () => {
  notifyWrap.hidden = !notifyEl.checked;
  if (notifyEl.checked) clampNotify();
  saveSettings();
});
minEl.addEventListener("change", () => {
  state.minProfit = Math.max(0, Number(minEl.value) || 0);
  clampNotify();
  render();
  watch();
});
notifyMinEl.addEventListener("change", () => {
  clampNotify();
  saveSettings();
});

function currentEnabled() {
  return state.enabled === null ? Boolean(state.board?.enabled) : state.enabled;
}

function clampNotify() {
  if (Number(notifyMinEl.value) < state.minProfit) notifyMinEl.value = String(state.minProfit);
}

async function saveSettings() {
  clampNotify();
  const enabled = currentEnabled();
  const gen = ++saveGen;
  const response = await fetch("/api/flip/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      enabled,
      notify: notifyEl.checked,
      notifyMin: Number(notifyMinEl.value) || 0,
    }),
  });
  const payload = await response.json();
  if (gen !== saveGen) return;
  state.board = payload;
  state.enabled = payload.enabled;
  render();
}

async function watch() {
  const response = await fetch("/api/flip/watch", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ minProfit: state.minProfit }),
  });
  const payload = await response.json();
  state.board = payload;
  if (state.enabled === null) state.enabled = payload.enabled;
  if (!state.ready) applySettings();
  render();
}

function applySettings() {
  const board = state.board;
  if (!board || state.ready) return;
  notifyEl.checked = board.notify;
  notifyMinEl.value = String(Math.max(board.notifyMin, state.minProfit));
  notifyWrap.hidden = !board.notify;
  state.ready = true;
}

function render() {
  const board = state.board;
  if (!board) return;
  errorEl.hidden = !board.error;
  errorEl.textContent = board.error || "";
  const queued = new Set(board.queued || []);
  const visible = (board.pairs || [])
    .filter((pair) => pair.profit >= state.minProfit)
    .sort(compare);
  const progress = board.catalog ? ` · каталог ${countFormat.format(board.seen)}/${countFormat.format(board.catalog)}` : "";
  const enabled = currentEnabled();
  enabledEl.textContent = enabled ? "Поиск включён" : "Поиск выключен";
  enabledEl.classList.toggle("is-on", enabled);
  enabledEl.setAttribute("aria-pressed", enabled ? "true" : "false");
  statusEl.textContent = `${enabled ? "Поиск идёт" : "Поиск выключен"}${progress} · пар ${countFormat.format(visible.length)}`;
  rowsEl.replaceChildren();
  emptyEl.hidden = visible.length !== 0;
  for (const pair of visible) rowsEl.appendChild(renderRow(pair, queued, board.checking));
}

function compare(left, right) {
  const direction = state.sortDir === "asc" ? 1 : -1;
  if (state.sortKey === "found") return direction * left.foundAt.localeCompare(right.foundAt);
  const profit = left.profit - right.profit;
  if (profit) return direction * profit;
  return right.foundAt.localeCompare(left.foundAt);
}

function renderRow(pair, queued, checking) {
  const tr = document.createElement("tr");
  const name = document.createElement("td");
  const wrap = document.createElement("div");
  wrap.className = "name";
  if (checking === pair.slug) wrap.appendChild(mark("spin", "Проверяется"));
  else if (queued.has(pair.slug)) wrap.appendChild(mark("clock", "Ждёт проверки"));
  if (pair.multi) wrap.appendChild(mark("warn", "Нужно несколько трейдов, чтобы скупить дешёвое перед продажей"));
  const link = document.createElement("a");
  link.href = `https://warframe.market/items/${pair.slug}`;
  link.target = "_blank";
  link.rel = "noopener";
  link.textContent = pair.name;
  wrap.appendChild(link);
  if (pair.variant) {
    const rank = document.createElement("span");
    rank.className = "rank";
    rank.textContent = pair.variant;
    rank.title = "Покупка и продажа только этого ранга, звёзд и состояния";
    wrap.appendChild(rank);
  }
  name.appendChild(wrap);
  tr.append(
    name,
    textCell(`+${countFormat.format(pair.profit)}`),
    textCell(new Date(pair.foundAt).toLocaleString("ru-RU")),
  );
  return tr;
}

function mark(kind, title) {
  const span = document.createElement("span");
  span.className = `mark mark-${kind}`;
  span.title = title;
  span.textContent = kind === "warn" ? "!" : kind === "clock" ? "◷" : "";
  return span;
}

function textCell(text, title) {
  const td = document.createElement("td");
  td.textContent = text;
  if (title) td.title = title;
  return td;
}

async function tick() {
  if (document.visibilityState === "hidden") {
    const response = await fetch("/api/flip");
    state.board = await response.json();
    if (state.enabled === null) state.enabled = state.board.enabled;
    if (!state.ready) applySettings();
    render();
    return;
  }
  await watch();
}

tick();
setInterval(tick, 2000);
