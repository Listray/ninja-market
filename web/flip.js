const state = {
  board: null,
  deal: null, // {pair, alive:{buy,sell}, checked:bool}
};

const gridEl = document.querySelector("#grid");
const emptyEl = document.querySelector("#empty");
const statusEl = document.querySelector("#status");
const errorEl = document.querySelector("#error");
const hiddenBarEl = document.querySelector("#hidden-bar");
const hiddenCountEl = document.querySelector("#hidden-count");
const hiddenResetEl = document.querySelector("#hidden-reset");
const dealEl = document.querySelector("#deal");
const dealNameEl = document.querySelector("#deal-name");
const dealVariantEl = document.querySelector("#deal-variant");
const dealProfitEl = document.querySelector("#deal-profit");
const dealChangeEl = document.querySelector("#deal-change");
const dealBuySideEl = document.querySelector("#deal-buy-side");
const dealBuyTextEl = document.querySelector("#deal-buy-text");
const dealBuyCopyEl = document.querySelector("#deal-buy-copy");
const dealSellSideEl = document.querySelector("#deal-sell-side");
const dealSellTextEl = document.querySelector("#deal-sell-text");
const dealSellCopyEl = document.querySelector("#deal-sell-copy");
const dealNoteEl = document.querySelector("#deal-note");
const dealErrorEl = document.querySelector("#deal-error");
const dealCheckEl = document.querySelector("#deal-check");
const dealHideEl = document.querySelector("#deal-hide");
const dealCloseEl = document.querySelector("#deal-close");
const countFormat = new Intl.NumberFormat("ru-RU");
let dealMotion = null;

paintSkeletonCards();

hiddenResetEl.addEventListener("click", async () => {
  try {
    await fetch("/api/flip/hide", {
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

dealCloseEl.addEventListener("click", closeDeal);
dealEl.addEventListener("click", (event) => {
  if (event.target === dealEl) closeDeal();
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !dealEl.hidden) closeDeal();
});
dealCheckEl.addEventListener("click", checkDeal);
dealHideEl.addEventListener("click", hideDeal);
dealBuyCopyEl.addEventListener("click", () => {
  if (state.deal) copyDealMessage(dealBuyCopyEl, buyMessage(state.deal.pair));
});
dealSellCopyEl.addEventListener("click", () => {
  if (state.deal) copyDealMessage(dealSellCopyEl, sellMessage(state.deal.pair));
});

const copyTimers = new WeakMap();
async function copyDealMessage(button, text) {
  window.clearTimeout(copyTimers.get(button));
  if (await window.copyText(text)) {
    button.textContent = "Скопировано";
    button.classList.add("is-copied");
    copyTimers.set(button, window.setTimeout(() => {
      button.textContent = button === dealBuyCopyEl
        ? "Скопировать сообщение продавцу"
        : "Скопировать сообщение покупателю";
      button.classList.remove("is-copied");
    }, 1400));
  } else {
    dealErrorEl.hidden = false;
    dealErrorEl.textContent = "Не удалось скопировать сообщение";
  }
}

function currentEnabled() {
  return Boolean(state.board?.enabled);
}

async function watch() {
  const response = await fetch("/api/flip/watch", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ minProfit: 0 }),
  });
  const payload = await response.json();
  state.board = payload;
  render();
}

function paintSkeletonCards() {
  gridEl.replaceChildren();
  for (let i = 0; i < 6; i += 1) {
    const card = document.createElement("div");
    card.className = "vos-card skel-card";
    card.setAttribute("aria-hidden", "true");
    for (const width of [62, 40, 55, 38]) {
      const bar = document.createElement("span");
      bar.className = "skel";
      bar.style.width = `${width}%`;
      card.appendChild(bar);
    }
    gridEl.appendChild(card);
  }
}

function visiblePairs() {
  return [...(state.board?.pairs || [])]
    .sort((left, right) => right.profit - left.profit || right.foundAt.localeCompare(left.foundAt));
}

function render() {
  const board = state.board;
  if (!board) return;
  clearSkeletons(gridEl);
  errorEl.hidden = !board.error;
  errorEl.textContent = board.error || "";
  const visible = visiblePairs();
  const progress = board.catalog ? ` · каталог ${countFormat.format(board.seen)}/${countFormat.format(board.catalog)}` : "";
  const enabled = currentEnabled();
  statusEl.textContent = `${enabled ? "Поиск идёт" : "Поиск выключен"}${progress} · пар ${countFormat.format(visible.length)}`;
  gridEl.replaceChildren();
  emptyEl.hidden = visible.length !== 0;
  for (const pair of visible) gridEl.appendChild(renderCard(pair, board.checking));
  hiddenBarEl.hidden = !board.hidden;
  hiddenCountEl.textContent = countFormat.format(board.hidden || 0);
}

function renderCard(pair, checking) {
  const card = document.createElement("article");
  card.className = "vos-card flip-card";
  card.tabIndex = 0;
  card.setAttribute("role", "button");
  card.setAttribute("aria-label", `Сделка: ${pair.name}, профит ${pair.profit}`);

  const head = document.createElement("div");
  head.className = "vos-card-head";
  const link = document.createElement("a");
  link.href = `https://warframe.market/items/${pair.slug}`;
  link.target = "_blank";
  link.rel = "noopener";
  link.textContent = pair.name;
  const badge = document.createElement("span");
  badge.className = "vos-badge";
  if (checking === pair.slug) badge.textContent = "проверяется";
  else if (pair.variant) badge.textContent = pair.variant;
  head.append(link, badge);

  const profit = document.createElement("p");
  profit.className = "vos-ratio";
  const profitValue = document.createElement("strong");
  profitValue.textContent = `+${countFormat.format(pair.profit)}`;
  profit.append(profitValue, " платины");

  const fill = pair.fills && pair.fills[0] ? pair.fills[0] : { name: "", price: 0 };
  const sides = document.createElement("div");
  sides.className = "flip-mini";
  const buy = document.createElement("span");
  buy.textContent = `купить у ${fill.name} · ${countFormat.format(pair.quantity)} шт × ${countFormat.format(fill.price)} п`;
  const sell = document.createElement("span");
  sell.textContent = `продать ${pair.buyer} · ${countFormat.format(pair.quantity)} шт × ${countFormat.format(pair.buyerPrice)} п`;
  sides.append(buy, sell);

  const open = () => openDeal(pair);
  card.addEventListener("click", (event) => {
    if (event.target.closest("a, button")) return;
    open();
  });
  card.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      open();
    }
  });

  card.append(head, profit, sides);
  return card;
}

/* ---------- Попап сделки ---------- */

function buyMessage(pair) {
  const fill = pair.fills && pair.fills[0] ? pair.fills[0] : { name: "", price: 0 };
  return window.whisperText({
    seller: fill.name,
    name: pair.name,
    nameEn: pair.nameEn,
    quantity: pair.quantity,
    price: fill.price,
    side: "buy",
  });
}

function sellMessage(pair) {
  return window.whisperText({
    seller: pair.buyer,
    name: pair.name,
    nameEn: pair.nameEn,
    quantity: pair.quantity,
    price: pair.buyerPrice,
    side: "sell",
  });
}

function openDeal(pair) {
  state.deal = { pair, alive: { buy: true, sell: true }, checked: false };
  dealEl.hidden = false;
  animateDeal(true);
  holdScanner(true);
  paintDeal();
}

function closeDeal() {
  if (dealEl.hidden || dealEl.classList.contains("is-closing")) return;
  animateDeal(false);
}

function animateDeal(open) {
  if (dealMotion) {
    for (const animation of dealMotion) animation.cancel();
    dealMotion = null;
  }
  dealEl.classList.remove("is-closing");
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (reducedMotion || typeof dealEl.animate !== "function") {
    dealEl.hidden = !open;
    if (!open) {
      state.deal = null;
      holdScanner(false);
    }
    return;
  }
  const dialog = dealEl.querySelector(".flip-deal");
  const duration = open ? 180 : 140;
  const animations = [
    dealEl.animate(
      open ? [{ opacity: 0 }, { opacity: 1 }] : [{ opacity: 1 }, { opacity: 0 }],
      { duration, easing: "ease-out", fill: open ? "none" : "forwards" },
    ),
    dialog.animate(
      open
        ? [{ opacity: 0, transform: "translateY(12px) scale(0.97)" }, { opacity: 1, transform: "translateY(0) scale(1)" }]
        : [{ opacity: 1, transform: "translateY(0) scale(1)" }, { opacity: 0, transform: "translateY(12px) scale(0.97)" }],
      { duration, easing: open ? "cubic-bezier(0.16, 1, 0.3, 1)" : "ease-in", fill: open ? "none" : "forwards" },
    ),
  ];
  dealMotion = animations;
  if (!open) dealEl.classList.add("is-closing");
  animations[0].onfinish = () => {
    if (dealMotion !== animations) return;
    dealMotion = null;
    for (const animation of animations) animation.cancel();
    dealEl.classList.remove("is-closing");
    if (!open) {
      dealEl.hidden = true;
      state.deal = null;
      holdScanner(false);
    }
  };
}

async function holdScanner(on) {
  try {
    await fetch("/api/flip/hold", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ on }),
    });
  } catch (error) {
    // Удержание — подстраховка, снапшот сам покажет актуальное состояние.
  }
}

function paintDeal() {
  const deal = state.deal;
  if (!deal) return;
  const pair = deal.pair;
  dealNameEl.textContent = pair.name;
  dealVariantEl.textContent = pair.variant || "";
  dealVariantEl.hidden = !pair.variant;
  dealProfitEl.textContent = `Профит: +${countFormat.format(pair.profit)} платины`;
  const fill = pair.fills && pair.fills[0] ? pair.fills[0] : { name: "?", price: 0 };
  dealBuyTextEl.textContent =
    `${fill.name}: ${countFormat.format(pair.quantity)} шт × ${countFormat.format(fill.price)} п = ` +
    `${countFormat.format(pair.cost)} п`;
  dealSellTextEl.textContent =
    `${pair.buyer}: ${countFormat.format(pair.quantity)} шт × ${countFormat.format(pair.buyerPrice)} п = ` +
    `${countFormat.format(pair.quantity * pair.buyerPrice)} п`;
  dealBuySideEl.classList.toggle("is-dead", !deal.alive.buy);
  dealSellSideEl.classList.toggle("is-dead", !deal.alive.sell);
  dealBuyCopyEl.disabled = !deal.alive.buy;
  dealSellCopyEl.disabled = !deal.alive.sell;
  dealErrorEl.hidden = true;
  dealErrorEl.textContent = "";
  dealNoteEl.hidden = !deal.checked;
  dealNoteEl.textContent = deal.checked ? "Проверено только что" : "";
  dealCheckEl.disabled = !deal.alive.buy && !deal.alive.sell;
}

async function checkDeal() {
  const deal = state.deal;
  if (!deal) return;
  dealCheckEl.disabled = true;
  dealErrorEl.hidden = true;
  const fill = deal.pair.fills && deal.pair.fills[0] ? deal.pair.fills[0] : {};
  try {
    const response = await fetch("/api/flip/check", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        slug: deal.pair.slug,
        id: deal.pair.id,
        profit: deal.pair.profit,
        sellId: fill.id || "",
      }),
    });
    const payload = await response.json();
    if (!payload.ok) {
      dealErrorEl.hidden = false;
      dealErrorEl.textContent = payload.error || "Не удалось проверить";
      return;
    }
    // Свежая лучшая пара. Если это та же пара — серым делаем то, что умерло
    // по свежим ордерам. Если пара другая — показываем её целиком активной,
    // смену сделки и профита подсвечивает баннер ниже.
    const fresh = payload.pair;
    const samePair = Boolean(fresh && fresh.id === deal.pair.id);
    state.deal = {
      pair: fresh || deal.pair,
      alive: !fresh
        ? { buy: false, sell: false }
        : samePair
          ? { buy: payload.alive.buy, sell: payload.alive.sell }
          : { buy: true, sell: true },
      checked: true,
    };
    paintDeal();
    dealChangeEl.hidden = false;
    if (!fresh) {
      dealChangeEl.textContent = `Сделка не найдена: профит +${countFormat.format(payload.oldProfit)} п. больше недоступен`;
      dealProfitEl.textContent = "Профит: —";
    } else if (payload.changed) {
      dealChangeEl.textContent =
        `Профит изменился: было +${countFormat.format(payload.oldProfit)} п., ` +
        `стало +${countFormat.format(fresh.profit)} п.`;
    } else {
      dealChangeEl.textContent = "Профит без изменений";
    }
    // Подменяем пару в списке свежими данными из проверки.
    if (state.board) {
      const rest = (state.board.pairs || []).filter((row) => row.id !== deal.pair.id);
      if (fresh) rest.unshift(fresh);
      state.board.pairs = rest;
    }
    render();
  } catch (error) {
    dealErrorEl.hidden = false;
    dealErrorEl.textContent = "Нет связи с локальным сервером.";
  } finally {
    dealCheckEl.disabled = !(state.deal && (state.deal.alive.buy || state.deal.alive.sell));
  }
}

async function hideDeal() {
  const deal = state.deal;
  if (!deal) return;
  const pairId = deal.pair.id;
  try {
    await fetch("/api/flip/hide", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: pairId }),
    });
  } catch (error) {
    // Сервер недоступен: снапшот сам покажет актуальное состояние.
  }
  if (state.board) {
    state.board.pairs = (state.board.pairs || []).filter((pair) => pair.id !== pairId);
    state.board.hidden = (state.board.hidden || 0) + 1;
  }
  closeDeal();
  render();
}

async function tick() {
  if (document.visibilityState === "hidden") {
    const response = await fetch("/api/flip");
    state.board = await response.json();
    render();
    return;
  }
  await watch();
}

tick();
setInterval(tick, 2000);
