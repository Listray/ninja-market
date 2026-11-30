const state = {
  board: null,
  sortKey: "ratio",
  sortDir: "desc",
  buckets: new Set(["15", "25", "45", "65", "100"]),
  deals: false,
  dealDucats: 0,
  dealRatio: 0,
  statusText: "",
  waiting: new Map(),
};

const rowsEl = document.querySelector("#rows");
const emptyEl = document.querySelector("#empty");
const statusEl = document.querySelector("#status");
const errorEl = document.querySelector("#error");
const numberFormat = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
const countFormat = new Intl.NumberFormat("ru-RU");
const iconButtons = new Map();
const PART_BUCKETS = new Set(["15", "25", "45", "65", "100"]);
const TRADE_QUANTITY = 6;

paintSkeletonRows(rowsEl, 10, 5);

document.querySelectorAll("[data-bucket]").forEach((button) => {
  button.addEventListener("click", () => {
    const bucket = button.dataset.bucket;
    if (state.buckets.has(bucket)) state.buckets.delete(bucket);
    else state.buckets.add(bucket);
    setPressed(button, state.buckets.has(bucket));
    render();
  });
});
document.querySelector("#only-deals").addEventListener("change", (event) => {
  state.deals = event.target.checked;
  if (state.deals) loadThresholds().then(render);
  else render();
});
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

function setPressed(button, on) {
  button.setAttribute("aria-pressed", on ? "true" : "false");
  button.classList.toggle("is-on", on);
}

async function loadThresholds() {
  try {
    const response = await fetch("/api/controls");
    if (!response.ok) return;
    const data = await response.json();
    state.dealDucats = Number(data.orders?.notifyDucats) || 0;
    state.dealRatio = Number(data.orders?.notifyRatio) || 0;
  } catch (error) {
    return;
  }
}

async function load() {
  if (!state.board) statusEl.textContent = "Загрузка…";
  try {
    const response = await fetch("/api/board");
    state.board = await response.json();
  } catch (error) {
    errorEl.hidden = false;
    errorEl.textContent = "Нет связи с локальным сервером.";
    return;
  }
  loadThresholds();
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
    if (state.sortKey === "ratio" && changed) render();
    else patchLive();
  } catch (error) {
    return;
  }
}

function paintStatus() {
  let text = state.statusText;
  const scan = state.board?.scan;
  if (scan?.running) text += ` · поиск ордеров ${countFormat.format(scan.done)}/${countFormat.format(scan.total)}`;
  statusEl.textContent = text;
}

function render() {
  const board = state.board;
  if (!board) return;
  const visible = (board.rows || []).filter(matches).sort(compare);
  state.statusText = `Показано ${countFormat.format(visible.length)} из ${countFormat.format((board.rows || []).length)}`;
  paintStatus();
  iconButtons.clear();
  rowsEl.replaceChildren();
  emptyEl.hidden = visible.length !== 0;
  for (const row of visible) rowsEl.appendChild(renderRow(row));
  patchLive();
}

function matches(row) {
  if (!state.buckets.has(row.bucket)) return false;
  if (!row.day) return false;
  if (state.deals && !isDeal(row)) return false;
  return true;
}

function isDeal(row) {
  if (state.dealDucats <= 0 && state.dealRatio <= 0) return false;
  if (!row.ducats || !row.live || !row.live.price) return false;
  if (state.dealDucats > 0 && row.ducats * TRADE_QUANTITY < state.dealDucats) return false;
  if (state.dealRatio > 0 && row.ducats / row.live.price < state.dealRatio) return false;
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
  if (state.sortKey === "ratio") return buyRatio(row);
  const stats = row.day || {};
  if (state.sortKey === "volume") return stats.volume;
  return stats.price;
}

function buyRatio(row) {
  if (!row.ducats) return null;
  const live = row.live && row.live.price;
  if (live) return row.ducats / live;
  return null;
}

function renderRow(row) {
  const stats = row.day || {};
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
  if (row.live && row.live.seller) {
    wrap.appendChild(whisperButton({
      seller: row.live.seller,
      name: row.name,
      nameEn: row.nameEn,
      quantity: row.live.quantity || 1,
      price: row.live.price,
    }));
  }
  if (row.isSet) wrap.appendChild(badge("комплект"));
  if (row.vaulted) wrap.appendChild(badge("хранилище"));
  name.appendChild(wrap);
  tr.append(
    name,
    textCell(buyRatio(row) == null ? "—" : numberFormat.format(buyRatio(row))),
    textCell(stats.volume == null ? "—" : countFormat.format(stats.volume)),
    textCell(stats.price == null ? "—" : numberFormat.format(stats.price)),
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
  }
  for (const [slug, button] of iconButtons) {
    const busy = state.waiting.has(slug) || scan?.current === slug;
    button.classList.toggle("is-busy", busy);
  }
  paintStatus();
  const message = state.board?.error || scan?.error || "";
  errorEl.hidden = !message;
  errorEl.textContent = message;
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

load();
setInterval(load, 60000);
setInterval(pollLive, 2000);
