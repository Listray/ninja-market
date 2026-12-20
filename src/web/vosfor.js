const PAGE = 12;
const PACK_RANK = 5;
const PACK_QUANTITY = 6;

const state = { board: null, packs: false, shown: PAGE, mode: "all" };

const gridEl = document.querySelector("#grid");
const emptyEl = document.querySelector("#empty");
const statusEl = document.querySelector("#status");
const errorEl = document.querySelector("#error");
const scanbarEl = document.querySelector("#scanbar");
const scanbarFillEl = document.querySelector("#scanbar-fill");
const moreRowEl = document.querySelector("#more-row");
const moreEl = document.querySelector("#more");
const hiddenBarEl = document.querySelector("#hidden-bar");
const hiddenCountEl = document.querySelector("#hidden-count");
const hiddenResetEl = document.querySelector("#hidden-reset");
const countFormat = new Intl.NumberFormat("ru-RU");
const ratioFormat = new Intl.NumberFormat("ru-RU", { minimumFractionDigits: 3, maximumFractionDigits: 3 });

paintSkeletonCards();

moreEl.addEventListener("click", () => {
  state.shown += PAGE;
  render();
});

hiddenResetEl.addEventListener("click", async () => {
  try {
    await fetch("/api/vosfor/hide", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reset: true }),
    });
  } catch (error) {
    // Сервер недоступен: снапшот сам покажет актуальное состояние.
  }
  if (state.board) state.board.hidden = 0;
  render();
});

function syncMode(mode) {
  if (!mode || state.mode === mode) return;
  state.mode = mode;
  state.packs = mode === "packs";
  state.shown = PAGE;
}

function paintSkeletonCards() {
  gridEl.replaceChildren();
  for (let i = 0; i < 6; i += 1) {
    const card = document.createElement("div");
    card.className = "vos-card skel-card";
    card.setAttribute("aria-hidden", "true");
    for (const width of [68, 42, 55, 38]) {
      const bar = document.createElement("span");
      bar.className = "skel";
      bar.style.width = `${width}%`;
      card.appendChild(bar);
    }
    gridEl.appendChild(card);
  }
}

function filteredRows() {
  const rows = (state.board && state.board.rows) || [];
  if (!state.packs) return rows;
  return rows.filter((row) => row.rank === PACK_RANK && row.quantity >= PACK_QUANTITY);
}

function render() {
  const board = state.board;
  if (!board) return;
  clearSkeletons(gridEl);
  if (state.mode === "off") {
    gridEl.replaceChildren();
    emptyEl.hidden = false;
    emptyEl.textContent = "Восфоронатор выключен. Включить можно в панели управления справа внизу.";
    moreRowEl.hidden = true;
    hiddenBarEl.hidden = true;
    scanbarEl.hidden = true;
    statusEl.textContent = "Выключен";
    errorEl.hidden = true;
    return;
  }
  const list = filteredRows();
  gridEl.replaceChildren();
  emptyEl.hidden = list.length !== 0;
  emptyEl.textContent = board.running && list.length === 0 ? "Смотрю продажи…" : "Подходящих продаж нет.";
  for (const row of list.slice(0, state.shown)) gridEl.appendChild(renderCard(row));
  moreRowEl.hidden = list.length <= state.shown;
  hiddenBarEl.hidden = !board.hidden;
  hiddenCountEl.textContent = countFormat.format(board.hidden || 0);
  if (board.running) {
    statusEl.textContent = board.total
      ? `Смотрю мистики ${countFormat.format(board.done)}/${countFormat.format(board.total)}`
      : "Собираю список мистиков…";
  } else if (board.total) {
    statusEl.textContent = `Лучшие из ${countFormat.format(board.total)} мистиков`;
  } else {
    statusEl.textContent = "Список мистиков пуст";
  }
  const percent = board.total ? Math.min(100, Math.round((board.done / board.total) * 100)) : 0;
  scanbarEl.hidden = !board.running;
  scanbarFillEl.style.width = `${percent}%`;
  const message = board.error || "";
  errorEl.hidden = !message;
  errorEl.textContent = message;
}

function renderCard(row) {
  const card = document.createElement("article");
  card.className = "vos-card";

  const head = document.createElement("div");
  head.className = "vos-card-head";
  const link = document.createElement("a");
  link.href = `https://warframe.market/items/${row.slug}`;
  link.target = "_blank";
  link.rel = "noopener";
  link.textContent = row.name;
  // В режиме паков берём кратно шесть: у продавца с 13 мистиками купим 12.
  const tradeQty = state.packs ? Math.floor(row.quantity / PACK_QUANTITY) * PACK_QUANTITY : row.quantity;
  const badge = document.createElement("span");
  badge.className = "vos-badge";
  badge.textContent = tradeQty !== row.quantity
    ? `ранг ${row.rank} · ×${countFormat.format(tradeQty)} из ${countFormat.format(row.quantity)}`
    : `ранг ${row.rank} · ×${countFormat.format(row.quantity)}`;
  head.append(link, badge);

  const ratio = document.createElement("p");
  ratio.className = "vos-ratio";
  const ratioValue = document.createElement("strong");
  ratioValue.textContent = ratioFormat.format(row.perPlat);
  ratio.append(ratioValue, " мистиков ранга 0/пл.");

  const price = document.createElement("p");
  price.className = "vos-price";
  const total = row.price * tradeQty;
  price.textContent = total > row.price
    ? `${countFormat.format(tradeQty)} шт × ${countFormat.format(row.price)} пл = ${countFormat.format(total)} пл`
    : `${countFormat.format(row.price)} пл`;

  const foot = document.createElement("div");
  foot.className = "vos-foot";
  const who = document.createElement("span");
  who.className = "vos-who";
  who.textContent = `${row.seller} · обновлено ${ageLabel(row.age || 0)}`;
  foot.appendChild(who);
  if (row.seller) {
    foot.appendChild(whisperButton({
      seller: row.seller,
      name: row.name,
      nameEn: row.nameEn,
      rank: Number.isInteger(row.rank) ? row.rank : null,
      quantity: tradeQty || 1,
      price: row.price,
    }));
  }
  const hide = document.createElement("button");
  hide.type = "button";
  hide.className = "icon-button vos-hide";
  hide.title = "Скрыть ордер на час";
  hide.setAttribute("aria-label", `Скрыть ордер у ${row.seller || "продавца"}`);
  hide.innerHTML = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 4l8 8M12 4 4 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>';
  hide.addEventListener("click", () => hideOrder(row.id));
  foot.appendChild(hide);

  card.append(head, ratio, price, foot);
  return card;
}

function ageLabel(seconds) {
  if (seconds < 90) return "только что";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} мин назад`;
  return `${Math.round(minutes / 60)} ч назад`;
}

async function hideOrder(orderId) {
  if (!orderId) return;
  try {
    await fetch("/api/vosfor/hide", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: orderId }),
    });
  } catch (error) {
    // Сервер недоступен: снапшот сам покажет актуальное состояние.
  }
  if (state.board) {
    state.board.rows = (state.board.rows || []).filter((row) => row.id !== orderId);
    state.board.hidden = (state.board.hidden || 0) + 1;
  }
  render();
}

async function tick() {
  try {
    const response = await fetch("/api/vosfor");
    if (!response.ok) return;
    state.board = await response.json();
    syncMode(state.board.mode);
    render();
  } catch (error) {
    errorEl.hidden = false;
    errorEl.textContent = "Нет связи с локальным сервером.";
  }
}

tick();
setInterval(tick, 2000);
