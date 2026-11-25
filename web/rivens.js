const statusEl = document.querySelector("#status");
const errorEl = document.querySelector("#error");
const gateEl = document.querySelector("#gate");
const boardEl = document.querySelector("#board");
const emptyEl = document.querySelector("#empty");
const quoteEl = document.querySelector("#quote");
const quoteModEl = document.querySelector("#quote-mod");
const priceEl = document.querySelector("#quote-price");
const goEl = document.querySelector("#quote-go");
const spinEl = document.querySelector("#quote-spin");
const resultEl = document.querySelector("#quote-result");
const quoteErrorEl = document.querySelector("#quote-error");
const saveEl = document.querySelector("#quote-save");
const cancelEl = document.querySelector("#quote-cancel");
const deleteEl = document.querySelector("#quote-delete");
const countFormat = new Intl.NumberFormat("ru-RU");
const RANKS = 8;

let openRow = null;
let openPrice = null;
let openCard = null;
let ticket = 0;
let actionTicket = 0;
let quoting = false;

async function start() {
  const me = await fetch("/api/me");
  if (me.status === 401) {
    location.href = "/login";
    return;
  }
  const profile = await me.json();
  if (profile.kind !== "user") {
    statusEl.textContent = "Нужен вход";
    gateEl.hidden = false;
    return;
  }
  const response = await fetch("/api/rivens");
  if (response.status === 401) {
    statusEl.textContent = "Нужен вход";
    gateEl.hidden = false;
    return;
  }
  const board = await response.json();
  if (board.error) {
    errorEl.hidden = false;
    errorEl.textContent = board.error;
  }
  const rows = board.rows || [];
  statusEl.textContent = rows.length ? `${countFormat.format(rows.length)} на аукционе` : "";
  emptyEl.hidden = rows.length > 0;
  for (const row of rows) boardEl.appendChild(renderCard(row));
}

function renderCard(row) {
  const card = document.createElement("button");
  card.type = "button";
  card.className = "mod-card riven-card rarity-legendary";
  const built = renderMod(row);
  card.appendChild(built.frame);
  card.addEventListener("click", () => openQuote(row, built.price, card));
  return card;
}

function renderMod(row) {
  const frame = document.createElement("span");
  frame.className = "mod-frame";

  const banner = document.createElement("span");
  banner.className = "mod-banner";
  const price = document.createElement("span");
  price.className = "mod-drain";
  price.textContent = priceText(row.price);
  const platinum = document.createElement("img");
  platinum.className = "mod-platinum";
  platinum.src = "/marks/platinum.png";
  platinum.alt = "";
  banner.append(price, platinum);

  const art = document.createElement("span");
  art.className = "mod-art";
  const symbol = document.createElement("img");
  symbol.alt = "";
  if (row.image) {
    symbol.src = row.image;
    symbol.className = "is-weapon";
  } else {
    symbol.src = "/marks/riven.svg";
    symbol.className = "is-symbol";
  }
  art.appendChild(symbol);

  const title = document.createElement("h2");
  title.className = "mod-name";
  title.textContent = [row.weapon, row.roll].filter(Boolean).join(" ");

  const effect = document.createElement("p");
  effect.className = "mod-effect";
  effect.append(...statsNodes(row));

  const ranks = document.createElement("span");
  ranks.className = "mod-ranks";
  const rank = Number.isInteger(row.rank) ? row.rank : 0;
  ranks.setAttribute("aria-label", `Ранг ${rank} из ${RANKS}`);
  for (let pip = 0; pip < RANKS; pip += 1) {
    const mark = document.createElement("i");
    if (pip < rank) mark.className = "is-on";
    ranks.appendChild(mark);
  }

  frame.append(banner, art, title, effect, ranks);
  return { frame, price, title };
}

function statsNodes(row) {
  const nodes = [];
  for (const stat of row.positives || []) {
    const line = document.createElement("span");
    line.className = "riven-stat";
    line.textContent = stat;
    nodes.push(line);
  }
  if (row.negative) {
    const line = document.createElement("span");
    line.className = "riven-stat riven-neg";
    line.textContent = row.negative;
    nodes.push(line);
  }
  if (!row.visible) {
    const line = document.createElement("span");
    line.className = "riven-stat";
    line.textContent = "скрыт";
    nodes.push(line);
  }
  return nodes;
}

function priceText(price) {
  return Number.isInteger(price) ? countFormat.format(price) : "—";
}

function openQuote(row, priceNode, card) {
  ticket += 1;
  actionTicket += 1;
  quoting = false;
  openRow = row;
  openPrice = priceNode;
  openCard = card;
  const preview = renderMod(row);
  preview.title.id = "quote-title";
  const shell = document.createElement("div");
  shell.className = "mod-card riven-card rarity-legendary is-open";
  shell.appendChild(preview.frame);
  quoteModEl.replaceChildren(shell);
  priceEl.value = Number.isInteger(row.price) ? String(row.price) : "";
  resultEl.textContent = "";
  resultEl.classList.remove("error");
  showQuoteError("");
  spinEl.hidden = true;
  setBusy(false);
  quoteEl.hidden = false;
  priceEl.focus();
  priceEl.select();
}

function closeQuote() {
  ticket += 1;
  actionTicket += 1;
  quoting = false;
  quoteEl.hidden = true;
  openRow = null;
  openPrice = null;
  openCard = null;
  spinEl.hidden = true;
  setBusy(false);
}

function showQuoteError(text) {
  quoteErrorEl.hidden = !text;
  quoteErrorEl.textContent = text;
}

function setBusy(busy) {
  saveEl.disabled = busy;
  deleteEl.disabled = busy;
  goEl.disabled = busy || quoting;
}

function draftPrice() {
  const digits = priceEl.value.replace(/\D/g, "");
  if (priceEl.value !== digits) priceEl.value = digits;
  const price = Number(digits);
  return Number.isInteger(price) && price >= 1 ? price : null;
}

priceEl.addEventListener("input", () => {
  draftPrice();
});

goEl.addEventListener("click", async () => {
  if (!openRow || goEl.disabled) return;
  const mine = ++ticket;
  const id = openRow.id;
  quoting = true;
  goEl.disabled = true;
  spinEl.hidden = false;
  resultEl.textContent = "";
  resultEl.classList.remove("error");
  try {
    const response = await fetch("/api/rivens/quote", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id }),
    });
    const payload = await response.json();
    if (mine !== ticket) return;
    if (!response.ok || payload.error) {
      resultEl.classList.add("error");
      resultEl.textContent = payload.error || "Маркет не ответил";
      return;
    }
    resultEl.textContent = payload.estimate == null ? "Оценки нет" : countFormat.format(payload.estimate);
  } catch (error) {
    if (mine !== ticket) return;
    resultEl.classList.add("error");
    resultEl.textContent = "Маркет не ответил";
  } finally {
    if (mine === ticket) {
      quoting = false;
      spinEl.hidden = true;
      goEl.disabled = saveEl.disabled;
    }
  }
});

saveEl.addEventListener("click", async () => {
  if (!openRow || saveEl.disabled) return;
  const price = draftPrice();
  if (price == null) {
    showQuoteError("Цена — целое число от 1.");
    return;
  }
  const mine = ++actionTicket;
  const id = openRow.id;
  const priceNode = openPrice;
  const row = openRow;
  setBusy(true);
  showQuoteError("");
  try {
    const response = await fetch("/api/rivens/price", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id, price }),
    });
    const payload = await response.json();
    if (mine !== actionTicket) return;
    if (!response.ok || payload.error) {
      showQuoteError(payload.error || "Маркет не ответил");
      setBusy(false);
      return;
    }
    row.price = price;
    priceNode.textContent = priceText(price);
    closeQuote();
  } catch (error) {
    if (mine !== actionTicket) return;
    showQuoteError("Маркет не ответил");
    setBusy(false);
  }
});

deleteEl.addEventListener("click", async () => {
  if (!openRow || deleteEl.disabled) return;
  const mine = ++actionTicket;
  const id = openRow.id;
  const card = openCard;
  setBusy(true);
  showQuoteError("");
  try {
    const response = await fetch("/api/rivens/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id }),
    });
    const payload = await response.json();
    if (mine !== actionTicket) return;
    if (!response.ok || payload.error) {
      showQuoteError(payload.error || "Маркет не ответил");
      setBusy(false);
      return;
    }
    card.remove();
    const left = boardEl.children.length;
    statusEl.textContent = left ? `${countFormat.format(left)} на аукционе` : "";
    emptyEl.hidden = left > 0;
    closeQuote();
  } catch (error) {
    if (mine !== actionTicket) return;
    showQuoteError("Маркет не ответил");
    setBusy(false);
  }
});

cancelEl.addEventListener("click", () => closeQuote());

quoteEl.addEventListener("click", (event) => {
  if (event.target === quoteEl) closeQuote();
});

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !quoteEl.hidden) closeQuote();
});

start();
