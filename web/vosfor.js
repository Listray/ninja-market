const state = { board: null, packs: false };

const rowsEl = document.querySelector("#rows");
const emptyEl = document.querySelector("#empty");
const statusEl = document.querySelector("#status");
const errorEl = document.querySelector("#error");
const packsEl = document.querySelector("#packs");
const countFormat = new Intl.NumberFormat("ru-RU");
const ratioFormat = new Intl.NumberFormat("ru-RU", { minimumFractionDigits: 3, maximumFractionDigits: 3 });

packsEl.addEventListener("click", () => {
  state.packs = !state.packs;
  packsEl.classList.toggle("is-on", state.packs);
  packsEl.setAttribute("aria-pressed", state.packs ? "true" : "false");
  render();
});

function render() {
  const board = state.board;
  if (!board) return;
  const list = (state.packs ? board.packs : board.rows) || [];
  rowsEl.replaceChildren();
  emptyEl.hidden = list.length !== 0;
  emptyEl.textContent = board.running && list.length === 0 ? "Смотрю продажи…" : "Подходящих продаж нет.";
  for (const row of list) rowsEl.appendChild(renderRow(row));
  if (board.running) {
    statusEl.textContent = board.total
      ? `Смотрю мистики ${countFormat.format(board.done)}/${countFormat.format(board.total)}`
      : "Собираю список мистиков…";
  } else if (board.total) {
    statusEl.textContent = `Десять лучших из ${countFormat.format(board.total)} мистиков`;
  } else {
    statusEl.textContent = "Список мистиков пуст";
  }
  const message = board.error || "";
  errorEl.hidden = !message;
  errorEl.textContent = message;
}

function renderRow(row) {
  const tr = document.createElement("tr");
  const name = document.createElement("td");
  const wrap = document.createElement("div");
  wrap.className = "name";
  const link = document.createElement("a");
  link.href = `https://warframe.market/items/${row.slug}`;
  link.target = "_blank";
  link.rel = "noopener";
  link.textContent = row.name;
  wrap.appendChild(link);
  name.appendChild(wrap);
  if (row.seller) name.title = row.seller;
  tr.append(
    name,
    textCell(String(row.rank)),
    textCell(countFormat.format(row.quantity)),
    textCell(countFormat.format(row.price)),
    textCell(ratioFormat.format(row.perPlat)),
  );
  return tr;
}

function textCell(text) {
  const td = document.createElement("td");
  td.textContent = text;
  return td;
}

async function tick() {
  try {
    const response = await fetch("/api/vosfor");
    if (!response.ok) return;
    state.board = await response.json();
    render();
  } catch (error) {
    errorEl.hidden = false;
    errorEl.textContent = "Нет связи с локальным сервером.";
  }
}

tick();
setInterval(tick, 2000);
