const state = {
  board: null,
  frame: "day",
  sortKey: "ratio",
  sortDir: "desc",
  parts: true,
  sets: false,
  buckets: new Set(["15", "25", "45", "65", "100"]),
  query: "",
  minVolume: 0,
  waiting: new Map(),
};

const rowsEl = document.querySelector("#rows");
const emptyEl = document.querySelector("#empty");
const statusEl = document.querySelector("#status");
const errorEl = document.querySelector("#error");
const scanLabel = document.querySelector("#scan-label");
const numberFormat = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
const countFormat = new Intl.NumberFormat("ru-RU");
const liveCells = new Map();
const iconButtons = new Map();
const PART_BUCKETS = new Set(["15", "25", "45", "65", "100"]);

document.querySelector("#frame-day").addEventListener("click", () => setFrame("day"));
document.querySelector("#frame-hour").addEventListener("click", () => setFrame("hour"));
document.querySelector("#show-parts").addEventListener("click", (event) => {
  state.parts = !state.parts;
  setPressed(event.currentTarget, state.parts);
  render();
});
document.querySelector("#show-sets").addEventListener("click", (event) => {
  state.sets = !state.sets;
  setPressed(event.currentTarget, state.sets);
  render();
});
document.querySelectorAll("[data-bucket]").forEach((button) => {
  button.addEventListener("click", () => {
    const bucket = button.dataset.bucket;
    if (state.buckets.has(bucket)) state.buckets.delete(bucket);
    else state.buckets.add(bucket);
    setPressed(button, state.buckets.has(bucket));
    render();
  });
});
document.querySelector("#search").addEventListener("input", (event) => {
  state.query = event.target.value.trim().toLowerCase();
  render();
});
document.querySelector("#min-volume").addEventListener("input", (event) => {
  state.minVolume = Number(event.target.value) || 0;
  render();
});
document.querySelector("#refresh").addEventListener("click", () => load(true));
document.querySelector("#scan").addEventListener("click", () => requestOrders());
document.querySelectorAll("th button").forEach((button) => {
  button.addEventListener("click", () => {
    const key = button.dataset.sort;
    if (state.sortKey === key) state.sortDir = state.sortDir === "desc" ? "asc" : "desc";
    else {
      state.sortKey = key;
      state.sortDir = key === "name" ? "asc" : "desc";
    }
    document.querySelectorAll("th button").forEach((item) => item.classList.remove("is-sorted"));
    button.classList.add("is-sorted");
    render();
  });
});

function setFrame(frame) {
  state.frame = frame;
  setPressed(document.querySelector("#frame-day"), frame === "day");
  setPressed(document.querySelector("#frame-hour"), frame === "hour");
  document.querySelector("#frame-day").classList.toggle("is-on", frame === "day");
  document.querySelector("#frame-hour").classList.toggle("is-on", frame === "hour");
  render();
}

function setPressed(button, on) {
  button.setAttribute("aria-pressed", on ? "true" : "false");
  button.classList.toggle("is-on", on);
}

async function load(force) {
  const refresh = document.querySelector("#refresh");
  refresh.disabled = true;
  if (force || !state.board) statusEl.textContent = force ? "Обновляю…" : "Загрузка…";
  try {
    const response = await fetch(force ? "/api/refresh" : "/api/board", { method: force ? "POST" : "GET" });
    state.board = await response.json();
  } catch (error) {
    errorEl.hidden = false;
    errorEl.textContent = "Нет связи с локальным сервером.";
    refresh.disabled = false;
    return;
  }
  refresh.disabled = false;
  render();
}

async function requestOrders(slug) {
  if (slug) state.waiting.set(slug, state.board?.rows?.find((row) => row.slug === slug)?.live?.fetchedAt || "");
  patchLive();
  try {
    await fetch("/api/orders", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(slug ? { slug } : {}),
    });
  } catch (error) {
    errorEl.hidden = false;
    errorEl.textContent = "Не удалось запустить поиск ордеров.";
  }
  pollLive();
}

async function pollLive() {
  if (!state.board) return;
  try {
    const response = await fetch("/api/live");
    const payload = await response.json();
    state.board.scan = payload.scan;
    const quotes = payload.quotes || {};
    let changed = false;
    for (const row of state.board.rows) {
      const next = quotes[row.slug];
      if (!next) continue;
      if (!row.live || row.live.fetchedAt !== next.fetchedAt || row.live.price !== next.price) changed = true;
      row.live = next;
    }
    if (state.sortKey === "live" && changed) render();
    else patchLive();
  } catch (error) {
    return;
  }
}

function render() {
  const board = state.board;
  if (!board) return;
  const frameStamp = board.frames?.[state.frame];
  const when = frameStamp ? new Date(frameStamp).toLocaleString("ru-RU") : "нет данных";
  const visible = (board.rows || []).filter(matches).sort(compare);
  statusEl.textContent = `Показано ${countFormat.format(visible.length)} из ${countFormat.format((board.rows || []).length)} · срез ${when}`;
  liveCells.clear();
  iconButtons.clear();
  rowsEl.replaceChildren();
  emptyEl.hidden = visible.length !== 0;
  for (const row of visible) rowsEl.appendChild(renderRow(row));
  patchLive();
}

function matches(row) {
  if (row.isSet && !state.sets) return false;
  if (!row.isSet && !state.parts) return false;
  if (!state.buckets.has(row.bucket)) return false;
  const stats = row[state.frame];
  if (!stats) return false;
  if (state.minVolume && (stats.volume || 0) < state.minVolume) return false;
  if (state.query && !row.name.toLowerCase().includes(state.query)) return false;
  return true;
}

function compare(left, right) {
  const direction = state.sortDir === "asc" ? 1 : -1;
  const a = valueOf(left);
  const b = valueOf(right);
  if (a == null && b == null) return left.name.localeCompare(right.name, "ru");
  if (a == null) return 1;
  if (b == null) return -1;
  if (typeof a === "string") return a.localeCompare(b, "ru") * direction;
  return (a - b) * direction;
}

function valueOf(row) {
  if (state.sortKey === "name") return row.name;
  if (state.sortKey === "ducats") return row.ducats;
  if (state.sortKey === "live") return row.live ? row.live.price : null;
  const stats = row[state.frame] || {};
  if (state.sortKey === "ratio") return stats.ratio;
  if (state.sortKey === "volume") return stats.volume;
  return stats.price;
}

function renderRow(row) {
  const stats = row[state.frame] || {};
  const tr = document.createElement("tr");
  const name = document.createElement("td");
  const wrap = document.createElement("div");
  wrap.className = "name";
  if (canSearch(row)) wrap.appendChild(searchButton(row));
  const link = document.createElement("a");
  link.href = row.slug ? `https://warframe.market/items/${row.slug}` : "https://warframe.market/tools/ducats";
  link.target = "_blank";
  link.rel = "noopener";
  link.textContent = row.name;
  wrap.appendChild(link);
  if (row.isSet) wrap.appendChild(badge("комплект"));
  if (row.vaulted) wrap.appendChild(badge("хранилище"));
  name.appendChild(wrap);
  const live = document.createElement("td");
  liveCells.set(row.slug, live);
  tr.append(
    name,
    textCell(stats.ratio == null ? "—" : numberFormat.format(stats.ratio)),
    textCell(stats.volume == null ? "—" : countFormat.format(stats.volume)),
    textCell(stats.price == null ? "—" : numberFormat.format(stats.price)),
    live,
    textCell(row.ducats == null ? "—" : countFormat.format(row.ducats)),
  );
  return tr;
}

function canSearch(row) {
  return !row.isSet && PART_BUCKETS.has(row.bucket) && row.slug;
}

function searchButton(row) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "icon-button";
  button.title = "Самый дешёвый онлайн-ордер от 6 штук";
  button.setAttribute("aria-label", `Найти ордер: ${row.name}`);
  button.appendChild(document.querySelector("#magnifier").content.cloneNode(true));
  button.addEventListener("click", () => requestOrders(row.slug));
  iconButtons.set(row.slug, button);
  return button;
}

function patchLive() {
  const scan = state.board?.scan;
  for (const row of state.board?.rows || []) {
    const seen = state.waiting.get(row.slug);
    if (seen !== undefined && row.live && row.live.fetchedAt !== seen) state.waiting.delete(row.slug);
    const cell = liveCells.get(row.slug);
    if (!cell) continue;
    paintLive(cell, row);
  }
  for (const [slug, button] of iconButtons) {
    const busy = state.waiting.has(slug) || scan?.current === slug;
    button.classList.toggle("is-busy", busy);
  }
  if (scan?.running) scanLabel.textContent = `Поиск ордеров ${countFormat.format(scan.done)}/${countFormat.format(scan.total)}`;
  else scanLabel.textContent = "Поиск ордеров";
  const message = state.board?.error || scan?.error || "";
  errorEl.hidden = !message;
  errorEl.textContent = message;
}

function paintLive(cell, row) {
  const wa = (row[state.frame] || {}).price;
  cell.textContent = formatLive(row.live);
  cell.title = liveTitle(row.live);
  cell.className = ppilClass(row.live, wa);
}

function ppilClass(live, wa) {
  if (!live || live.price == null || wa == null || wa <= 0) return "";
  if (live.price >= wa * 1.5) return "ppil-red";
  if (live.price < wa + 1) return "ppil-green";
  return "ppil-yellow";
}

function formatLive(live) {
  if (!live) return "";
  if (live.price == null) return "—";
  return numberFormat.format(live.price);
}

function liveTitle(live) {
  if (!live || live.price == null) return "";
  const seller = live.seller ? ` · ${live.seller}` : "";
  return `${countFormat.format(live.quantity)} шт.${seller}`;
}

function badge(text) {
  const span = document.createElement("span");
  span.className = "badge";
  span.textContent = text;
  return span;
}

function textCell(text) {
  const td = document.createElement("td");
  td.textContent = text;
  return td;
}

load(false);
setInterval(() => load(false), 60000);
setInterval(pollLive, 2000);
