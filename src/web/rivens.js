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
const quoteDetailEl = document.querySelector("#quote-detail");
const quoteErrorEl = document.querySelector("#quote-error");
const saveEl = document.querySelector("#quote-save");
const cancelEl = document.querySelector("#quote-cancel");
const editEl = document.querySelector("#quote-edit");
const deleteEl = document.querySelector("#quote-delete");
const newEl = document.querySelector("#new-riven");
const buyOpenButtonEl = document.querySelector("#buy-open");
const rollHelperOpenEl = document.querySelector("#roll-helper-open");
const rollHelperEl = document.querySelector("#roll-helper");
const rollHelperCloseEl = document.querySelector("#roll-helper-close");
const rollHelperWeaponEl = document.querySelector("#roll-helper-weapon");
const rollHelperWeaponsEl = document.querySelector("#roll-helper-weapons");
const rollHelperAnalyzeEl = document.querySelector("#roll-helper-analyze");
const rollHelperProgressEl = document.querySelector("#roll-helper-progress");
const rollHelperErrorEl = document.querySelector("#roll-helper-error");
const rollHelperResultsEl = document.querySelector("#roll-helper-results");
const rollHelperPositivesEl = document.querySelector("#roll-helper-positives");
const rollHelperNegativesEl = document.querySelector("#roll-helper-negatives");
const rerollQuoteOpenEl = document.querySelector("#reroll-quote-open");
const rerollQuoteEl = document.querySelector("#reroll-quote");
const rerollQuoteFormEl = document.querySelector("#reroll-quote-form");
const rerollQuoteCloseEl = document.querySelector("#reroll-quote-close");
const rerollQuoteWeaponEl = document.querySelector("#reroll-quote-weapon");
const rerollQuoteWeaponsEl = document.querySelector("#reroll-quote-weapons");
const rerollQuoteResultEl = document.querySelector("#reroll-quote-result");
const rerollQuoteDetailEl = document.querySelector("#reroll-quote-detail");
const rerollQuoteErrorEl = document.querySelector("#reroll-quote-error");
const rerollQuoteCreateEl = document.querySelector("#reroll-quote-create");
const createEl = document.querySelector("#create");
const createFormEl = document.querySelector("#create-form");
const createTitleEl = document.querySelector("#create-title");
const createCancelEl = document.querySelector("#create-cancel");
const createDraftBannerEl = document.querySelector("#create-draft-banner");
const createDraftClearEl = document.querySelector("#create-draft-clear");
const createWeaponEl = document.querySelector("#create-weapon");
const createWeaponsEl = document.querySelector("#create-weapons");
const createNameEl = document.querySelector("#create-name");
const createPolarityEl = document.querySelector("#create-polarity");
const createPolarityButtonEl = document.querySelector("#create-polarity-button");
const createPolarityListEl = document.querySelector("#create-polarity-list");
const createErrorEl = document.querySelector("#create-error");
const createSubmitEl = document.querySelector("#create-submit");
const createQuoteEl = document.querySelector("#create-quote");
const createPriceEl = document.querySelector("#create-price");
const createQuoteDetailEl = document.querySelector("#create-quote-detail");
const valuationConfirmEl = document.querySelector("#valuation-confirm");
const valuationConfirmCancelEl = document.querySelector("#valuation-confirm-cancel");
const valuationConfirmGoEl = document.querySelector("#valuation-confirm-go");
const valuationConfirmErrorEl = document.querySelector("#valuation-confirm-error");
const valuationResultEl = document.querySelector("#valuation-result");
const valuationResultTextEl = document.querySelector("#valuation-result-text");
const valuationResultCloseEl = document.querySelector("#valuation-result-close");
const valuationResultOpenEl = document.querySelector("#valuation-result-open");
const countFormat = new Intl.NumberFormat("ru-RU");
const RANKS = 8;
const POLARITIES = new Set(["madurai", "naramon", "vazarin", "zenurik", "unairu", "penjaga", "umbra"]);
const POLARITY_NAMES = {
  madurai: "Мадурай",
  naramon: "Нарамон",
  vazarin: "Вазарин",
  zenurik: "Зенурик",
  unairu: "Унайру",
  penjaga: "Пенджага",
  umbra: "Умбра",
};
const CONFIDENCE_NAMES = { low: "низкая", medium: "средняя", high: "высокая" };

paintSkeletonCards(boardEl, 6);

function paintSkeletonCards(root, count) {
  root.replaceChildren();
  for (let i = 0; i < count; i += 1) {
    const card = document.createElement("div");
    card.className = "mod-card riven-card rarity-legendary skel-card";
    card.setAttribute("aria-hidden", "true");
    const frame = document.createElement("span");
    frame.className = "mod-frame";
    for (const cls of ["skel skel-art", "skel", "skel", "skel"]) {
      const bar = document.createElement("span");
      bar.className = cls;
      if (!cls.includes("skel-art")) bar.style.width = `${55 + ((i * 23) % 35)}%`;
      frame.appendChild(bar);
    }
    card.appendChild(frame);
    root.appendChild(card);
  }
}

let openRow = null;
let openPrice = null;
let openCard = null;
let ticket = 0;
let actionTicket = 0;
let quoting = false;
let openEstimate = null;
let quoteMotion = null;
let createMotion = null;
let createOptions = null;
let optionsPromise = null;
let creating = false;
let editingRow = null;
let createReturnTo = "";
let createMode = "manual";
let createDraftTimer = null;
let createDraftTicket = 0;
let createDraftSaveQueue = Promise.resolve();
let loadPromise = null;
let loadTimer = null;
let rollHelperWired = false;
let rollHelperTicket = 0;
let rollHelperJobId = null;
let rollHelperRunning = false;
let rollHelperPollTimer = null;
let rollHelperMotion = null;
let rerollQuoteWired = false;
let rerollQuoteTicket = 0;
let rerollQuoteEstimate = null;
let valuationRequest = null;
let valuationResultTask = null;
const rivenCards = new Map();

newEl.disabled = true;

function start() {
  if (loadPromise) return loadPromise;
  clearTimeout(loadTimer);
  loadPromise = loadRivens();
  return loadPromise.finally(() => {
    loadPromise = null;
  });
}

async function loadRivens() {
  statusEl.textContent = "Загрузка…";
  try {
    const [me, response] = await Promise.all([
      fetch("/api/me"),
      fetch("/api/rivens"),
    ]);
    if (me.status === 401 || response.status === 401) {
      location.href = "/login";
      return;
    }
    const profile = await me.json();
    if (profile.kind !== "user") {
      statusEl.textContent = "Нужен вход";
      gateEl.hidden = false;
      return;
    }
    newEl.disabled = false;
    buyOpenButtonEl.disabled = false;
    rollHelperOpenEl.disabled = false;
    rerollQuoteOpenEl.disabled = false;
    const board = await response.json();
    errorEl.hidden = true;
    if (board.error) {
      statusEl.textContent = "Ошибка загрузки";
      errorEl.hidden = false;
      errorEl.textContent = board.error;
      emptyEl.hidden = true;
      return;
    }
    if (board.warming) {
      statusEl.textContent = "Загрузка…";
      emptyEl.hidden = true;
      loadTimer = setTimeout(start, 1500);
      return;
    }
    const rows = board.rows || [];
    statusEl.textContent = rows.length ? `${countFormat.format(rows.length)} на аукционе` : "";
    emptyEl.hidden = rows.length > 0;
    boardEl.replaceChildren();
    rivenCards.clear();
    for (const row of rows) boardEl.appendChild(renderCard(row));
  } catch (error) {
    statusEl.textContent = "Ошибка загрузки";
    errorEl.hidden = false;
    errorEl.textContent = "Не удалось загрузить моды разлома";
    emptyEl.hidden = true;
  }
}

function renderCard(row) {
  const card = document.createElement("button");
  card.type = "button";
  card.className = "mod-card riven-card rarity-legendary";
  const built = renderMod(row);
  card.appendChild(built.frame);
  card.addEventListener("click", () => openQuote(row, built.price, card));
  rivenCards.set(row.id, { row, priceNode: built.price, card });
  return card;
}

function renderMod(row) {
  const frame = document.createElement("span");
  frame.className = "mod-frame";

  const banner = document.createElement("span");
  banner.className = "mod-banner riven-banner";
  const priceBanner = document.createElement("span");
  priceBanner.className = "mod-banner riven-price-banner";
  const price = document.createElement("span");
  price.className = "mod-drain riven-price-value";
  price.textContent = priceText(row.price);
  priceBanner.appendChild(price);
  if (Number.isInteger(row.price)) {
    const platinum = document.createElement("img");
    platinum.className = "mod-platinum";
    platinum.src = "/marks/platinum.png";
    platinum.alt = "Платина";
    priceBanner.appendChild(platinum);
  }
  if (POLARITIES.has(row.polarity)) {
    const polarity = document.createElement("span");
    polarity.className = "mod-polarity";
    polarity.style.setProperty("--mark-url", `url("/polarity/${row.polarity}.svg")`);
    polarity.title = row.polarity;
    polarity.setAttribute("aria-label", `Полярность: ${row.polarity}`);
    banner.appendChild(polarity);
  }

  const art = document.createElement("span");
  art.className = "mod-art";
  const symbol = document.createElement("img");
  symbol.alt = "";
  symbol.loading = "lazy";
  symbol.decoding = "async";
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

  frame.append(banner, priceBanner, art, title, effect, ranks);
  return { frame, title, price };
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
  fitPriceInput();
  openEstimate = null;
  paintEstimate(null);
  paintQuoteDetails(quoteDetailEl, null);
  goEl.textContent = row.rollKind ? "Начать оценку" : "Оценить";
  goEl.title = "Получить оценку по похожим модам";
  showQuoteError("");
  spinEl.hidden = true;
  setBusy(false);
  quoteEl.hidden = false;
  animateQuote(true);
  priceEl.focus();
  priceEl.select();
}

function closeQuote() {
  if (quoteEl.hidden || quoteEl.classList.contains("is-closing")) return;
  ticket += 1;
  actionTicket += 1;
  quoting = false;
  spinEl.hidden = true;
  setBusy(false);
  animateQuote(false);
}

function clearQuote() {
  openRow = null;
  openPrice = null;
  openCard = null;
  openEstimate = null;
  paintQuoteDetails(quoteDetailEl, null);
}

function animateQuote(open) {
  if (quoteMotion) {
    for (const animation of quoteMotion) animation.cancel();
    quoteMotion = null;
  }
  quoteEl.classList.remove("is-closing");
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (reducedMotion || typeof quoteEl.animate !== "function") {
    quoteEl.hidden = !open;
    if (!open) clearQuote();
    return;
  }

  const dialog = quoteEl.querySelector(".riven-dialog");
  const duration = open ? 180 : 140;
  const animations = [
    quoteEl.animate(
      open ? [{ opacity: 0 }, { opacity: 1 }] : [{ opacity: 1 }, { opacity: 0 }],
      { duration, easing: "ease-out", fill: open ? "none" : "forwards" },
    ),
    dialog.animate(
      open
        ? [
            { opacity: 0, transform: "translateY(12px) scale(0.97)" },
            { opacity: 1, transform: "translateY(0) scale(1)" },
          ]
        : [
            { opacity: 1, transform: "translateY(0) scale(1)" },
            { opacity: 0, transform: "translateY(12px) scale(0.97)" },
          ],
      { duration, easing: open ? "cubic-bezier(0.16, 1, 0.3, 1)" : "ease-in", fill: open ? "none" : "forwards" },
    ),
  ];
  quoteMotion = animations;
  if (!open) quoteEl.classList.add("is-closing");
  animations[0].onfinish = () => {
    if (quoteMotion !== animations) return;
    quoteMotion = null;
    for (const animation of animations) animation.cancel();
    quoteEl.classList.remove("is-closing");
    if (!open) {
      quoteEl.hidden = true;
      clearQuote();
    }
  };
}

function paintEstimate(estimate) {
  resultEl.replaceChildren();
  if (!Number.isInteger(estimate) || estimate < 1) {
    resultEl.textContent = "не оценено";
    return;
  }
  resultEl.appendChild(document.createTextNode(countFormat.format(estimate)));
  const platinum = document.createElement("img");
  platinum.className = "mod-platinum";
  platinum.src = "/marks/platinum.png";
  platinum.alt = "Платина";
  resultEl.appendChild(platinum);
}

function paintQuoteDetails(target, payload) {
  const uncertain = Boolean(payload?.uncertain);
  target.classList.toggle("is-uncertain", uncertain);
  target.parentElement?.classList.toggle("has-uncertain", uncertain);
  if (!payload || !Number.isInteger(payload.estimate)) {
    target.hidden = true;
    target.textContent = "";
    return;
  }
  const parts = [];
  if (Number.isInteger(payload.low) && Number.isInteger(payload.high)) {
    parts.push(`Диапазон: ${countFormat.format(payload.low)}–${countFormat.format(payload.high)} п.`);
  }
  if (CONFIDENCE_NAMES[payload.confidence]) {
    parts.push(`Уверенность: ${CONFIDENCE_NAMES[payload.confidence]}.`);
  }
  if (Array.isArray(payload.explanation)) parts.push(...payload.explanation);
  target.textContent = parts.join(" ");
  target.hidden = !parts.length;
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

function fitPriceInput() {
  priceEl.style.width = `${Math.max(1, priceEl.value.length)}ch`;
}

function draftPrice() {
  const digits = priceEl.value.replace(/\D/g, "");
  if (priceEl.value !== digits) priceEl.value = digits;
  const price = Number(digits);
  return Number.isInteger(price) && price >= 1 ? price : null;
}

priceEl.addEventListener("input", () => {
  draftPrice();
  fitPriceInput();
});

goEl.addEventListener("click", async () => {
  if (!openRow || goEl.disabled) return;
  if (openEstimate != null) {
    priceEl.value = String(openEstimate);
    fitPriceInput();
    saveEl.click();
    return;
  }
  if (openRow.rollKind) {
    askValuation({ id: openRow.id, source: "price" });
    return;
  }
  const mine = ++ticket;
  const id = openRow.id;
  quoting = true;
  goEl.disabled = true;
  spinEl.hidden = false;
  paintEstimate(null);
  paintQuoteDetails(quoteDetailEl, null);
  showQuoteError("");
  try {
    const response = await fetch("/api/rivens/quote", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id }),
    });
    const payload = await response.json();
    if (mine !== ticket) return;
    if (!response.ok || payload.error) {
      showQuoteError(payload.error || "Маркет не ответил");
      return;
    }
    openEstimate = Number.isInteger(payload.estimate) && payload.estimate >= 1 ? payload.estimate : null;
    paintEstimate(openEstimate);
    paintQuoteDetails(quoteDetailEl, payload);
    goEl.textContent = openEstimate == null ? "Оценить" : "Принять оценку";
    goEl.title = openEstimate == null
      ? "Получить оценку по похожим модам"
      : "Установить цену равной оценке и обновить ордер";
  } catch (error) {
    if (mine !== ticket) return;
    showQuoteError("Маркет не ответил");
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
    rivenCards.delete(id);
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
  if (event.key !== "Escape") return;
  if (!valuationConfirmEl.hidden) closeValuationConfirm();
  else if (!valuationResultEl.hidden) valuationResultCloseEl.click();
  else if (!rerollQuoteEl.hidden) closeRerollQuote();
  else if (!rollHelperEl.hidden) closeRollHelper();
  else if (!createEl.hidden) closeCreate();
  else if (!quoteEl.hidden) closeQuote();
});

function showCreateError(text) {
  createErrorEl.hidden = !text;
  createErrorEl.textContent = text;
}

async function loadCreateOptions() {
  if (createOptions) return createOptions;
  if (!optionsPromise) {
    optionsPromise = fetch("/api/rivens/options").then(async (response) => {
      const payload = await response.json();
      if (response.status === 401) {
        location.href = "/login";
        throw new Error("Нужен вход");
      }
      if (!response.ok || payload.error) throw new Error(payload.error || "Не удалось загрузить справочники");
      createOptions = payload;
      return payload;
    }).catch((error) => {
      optionsPromise = null;
      throw error;
    });
  }
  return optionsPromise;
}

async function openRollHelper() {
  if (!rollHelperEl.hidden) return;
  if (!quoteEl.hidden) closeQuote();
  stopRollHelper();
  collapseRollHelper();
  rollHelperWeaponEl.value = "";
  rollHelperWeaponEl.dataset.slug = "";
  rollHelperAnalyzeEl.disabled = true;
  rollHelperAnalyzeEl.textContent = "Загрузка справочников…";
  rollHelperProgressEl.textContent = "";
  rollHelperResultsEl.hidden = true;
  showRollHelperError("");
  rollHelperEl.hidden = false;
  rollHelperWeaponEl.focus();
  try {
    await loadCreateOptions();
    if (rollHelperEl.hidden) return;
    if (!rollHelperWired) {
      wireAutocomplete(rollHelperWeaponEl, rollHelperWeaponsEl,
        () => createOptions.weapons.map((weapon) => ({ value: weapon.slug, label: weapon.name })),
        rollHelperWeaponChanged);
      rollHelperWired = true;
    }
    rollHelperAnalyzeEl.textContent = "Анализ";
  } catch (error) {
    if (rollHelperEl.hidden) return;
    rollHelperAnalyzeEl.textContent = "Анализ";
    showRollHelperError(error.message || "Не удалось загрузить справочники");
  }
}

function closeRollHelper() {
  if (rollHelperEl.hidden) return;
  stopRollHelper();
  rollHelperMotion?.cancel();
  rollHelperMotion = null;
  rollHelperWeaponEl.autocompleteHide?.();
  rollHelperEl.hidden = true;
  rollHelperOpenEl.focus();
}

function showRerollQuoteError(text) {
  rerollQuoteErrorEl.hidden = !text;
  rerollQuoteErrorEl.textContent = text;
}

function rerollQuoteWeaponChanged() {
  rerollQuoteTicket += 1;
  rerollQuoteFormEl.setAttribute("aria-busy", "false");
  rerollQuoteResultEl.value = "";
  rerollQuoteEstimate = null;
  rerollQuoteCreateEl.hidden = true;
  rerollQuoteDetailEl.hidden = true;
  rerollQuoteDetailEl.textContent = "";
  showRerollQuoteError("");
  if (rerollQuoteWeaponEl.dataset.slug) startRerollQuote();
}

async function openRerollQuote() {
  if (!rerollQuoteEl.hidden) return;
  if (!quoteEl.hidden) closeQuote();
  rerollQuoteWeaponEl.value = "";
  rerollQuoteWeaponEl.dataset.slug = "";
  rerollQuoteWeaponChanged();
  rerollQuoteDetailEl.textContent = "Загрузка справочников…";
  rerollQuoteDetailEl.hidden = false;
  rerollQuoteEl.hidden = false;
  rerollQuoteWeaponEl.focus();
  try {
    await loadCreateOptions();
    if (rerollQuoteEl.hidden) return;
    if (!rerollQuoteWired) {
      wireAutocomplete(rerollQuoteWeaponEl, rerollQuoteWeaponsEl,
        () => createOptions.weapons.map((weapon) => ({ value: weapon.slug, label: weapon.name })),
        rerollQuoteWeaponChanged);
      rerollQuoteWired = true;
    }
    rerollQuoteDetailEl.hidden = true;
    rerollQuoteDetailEl.textContent = "";
  } catch (error) {
    if (rerollQuoteEl.hidden) return;
    rerollQuoteDetailEl.hidden = true;
    rerollQuoteDetailEl.textContent = "";
    showRerollQuoteError(error.message || "Не удалось загрузить справочники");
  }
}

function closeRerollQuote() {
  if (rerollQuoteEl.hidden) return;
  rerollQuoteTicket += 1;
  rerollQuoteWeaponEl.autocompleteHide?.();
  rerollQuoteEl.hidden = true;
  rerollQuoteOpenEl.focus();
}

function paintRerollQuote(payload) {
  rerollQuoteEstimate = payload.estimate;
  rerollQuoteCreateEl.hidden = false;
  rerollQuoteResultEl.value = `${countFormat.format(payload.estimate)} п.`;
  const date = new Date(payload.requestedAt);
  const stamp = Number.isNaN(date.getTime())
    ? ""
    : date.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
  const source = payload.source === "archive"
    ? `По данным на ${stamp || "—"}`
    : "По свежим данным маркета";
  const count = Number.isInteger(payload.count) ? ` · предложений: ${countFormat.format(payload.count)}` : "";
  rerollQuoteDetailEl.textContent = source + count;
  rerollQuoteDetailEl.hidden = false;
}

async function openRerollContract() {
  const weapon = rerollQuoteWeaponEl.dataset.slug;
  const price = rerollQuoteEstimate;
  if (!weapon || !Number.isInteger(price)) return;
  closeRerollQuote();
  await openCreate(null, {
    weapon,
    attributes: [],
    name: "",
    mastery: 8,
    rank: 0,
    rerolls: 0,
    polarity: "madurai",
    price,
  }, "reroll-quote");
}

async function startRerollQuote(event) {
  event?.preventDefault();
  const weapon = rerollQuoteWeaponEl.dataset.slug;
  if (!weapon) return;
  const mine = ++rerollQuoteTicket;
  rerollQuoteFormEl.setAttribute("aria-busy", "true");
  rerollQuoteResultEl.value = "";
  rerollQuoteEstimate = null;
  rerollQuoteCreateEl.hidden = true;
  rerollQuoteDetailEl.textContent = "Считаю…";
  rerollQuoteDetailEl.hidden = false;
  showRerollQuoteError("");
  try {
    const response = await fetch("/api/rivens/reroll-quote", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ weapon }),
    });
    const payload = await response.json();
    if (mine !== rerollQuoteTicket) return;
    if (response.status === 401) {
      location.href = "/login";
      return;
    }
    if (!response.ok || payload.error) throw new Error(payload.error || "Не удалось получить цену");
    if (!Number.isInteger(payload.estimate) || payload.estimate < 1) {
      throw new Error("Недостаточно предложений модов под реролл для оценки");
    }
    paintRerollQuote(payload);
  } catch (error) {
    if (mine !== rerollQuoteTicket) return;
    rerollQuoteDetailEl.hidden = true;
    rerollQuoteDetailEl.textContent = "";
    showRerollQuoteError(error.message || "Маркет не ответил");
  } finally {
    if (mine === rerollQuoteTicket) rerollQuoteFormEl.setAttribute("aria-busy", "false");
  }
}

function collapseRollHelper() {
  rollHelperMotion?.cancel();
  rollHelperMotion = null;
  rollHelperEl.querySelector(".roll-helper-dialog").classList.remove("is-analysis");
}

function expandRollHelper() {
  const dialog = rollHelperEl.querySelector(".roll-helper-dialog");
  if (dialog.classList.contains("is-analysis")) return;
  rollHelperMotion?.cancel();
  const before = dialog.getBoundingClientRect();
  dialog.classList.add("is-analysis");
  const after = dialog.getBoundingClientRect();
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches || typeof dialog.animate !== "function") return;
  rollHelperMotion = dialog.animate([
    { width: `${before.width}px`, height: `${before.height}px` },
    { width: `${after.width}px`, height: `${after.height}px` },
  ], { duration: 300, easing: "cubic-bezier(0.16, 1, 0.3, 1)" });
  rollHelperMotion.onfinish = () => {
    rollHelperMotion = null;
  };
}

function stopRollHelper() {
  rollHelperTicket += 1;
  clearTimeout(rollHelperPollTimer);
  rollHelperPollTimer = null;
  rollHelperRunning = false;
  rollHelperJobId = null;
}

function rollHelperWeaponChanged() {
  stopRollHelper();
  collapseRollHelper();
  rollHelperAnalyzeEl.disabled = !rollHelperWeaponEl.dataset.slug;
  rollHelperProgressEl.textContent = "";
  rollHelperResultsEl.hidden = true;
  showRollHelperError("");
}

function showRollHelperError(text) {
  rollHelperErrorEl.hidden = !text;
  rollHelperErrorEl.textContent = text;
}

function paintRollHelperList(target, rows) {
  const visible = rows.filter((row) => (row.count || 0) > 0);
  if (!visible.length) {
    if (target.children.length !== 1 || !target.firstElementChild?.dataset.empty) {
      const empty = document.createElement("li");
      empty.className = "roll-helper-empty";
      empty.dataset.empty = "true";
      empty.textContent = "Нет предложений";
      target.replaceChildren(empty);
    }
    return;
  }
  const existing = new Map();
  for (const item of target.children) {
    if (item.dataset.slug) existing.set(item.dataset.slug, item);
  }
  const keep = new Set();
  for (const [index, row] of visible.entries()) {
    let item = existing.get(row.slug);
    if (!item) {
      item = document.createElement("li");
      item.dataset.slug = row.slug;
      const name = document.createElement("span");
      name.className = "roll-helper-stat";
      const nameText = document.createElement("span");
      nameText.className = "roll-helper-name";
      const markers = document.createElement("span");
      markers.className = "roll-helper-markers";
      name.append(nameText, markers);
      const refresh = document.createElement("button");
      refresh.type = "button";
      refresh.className = "roll-helper-refresh";
      refresh.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 11a8 8 0 1 0-2.3 5.7M20 5v6h-6" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>';
      const kind = target === rollHelperPositivesEl ? "positive" : "negative";
      refresh.addEventListener("click", () => refreshRollHelperStat(row, kind, item, refresh));
      const value = document.createElement("span");
      value.className = "roll-helper-value";
      value.appendChild(document.createTextNode(""));
      const count = document.createElement("span");
      count.className = "roll-helper-count";
      value.appendChild(count);
      item.append(name, refresh, value);
    }
    const name = item.querySelector(".roll-helper-name");
    if (name.textContent !== row.name) name.textContent = row.name;
    const markers = item.querySelector(".roll-helper-markers");
    const codes = Array.isArray(row.markers) ? row.markers : [];
    const tooltip = codes.map((code) => row.notes?.[code]).filter(Boolean).join("\n");
    markers.textContent = codes.join("");
    markers.title = tooltip;
    markers.setAttribute("aria-label", tooltip);
    markers.hidden = codes.length === 0;
    const refresh = item.querySelector(".roll-helper-refresh");
    refresh.title = `Обновить «${row.name}»`;
    refresh.setAttribute("aria-label", `Обновить «${row.name}»`);
    const value = item.querySelector(".roll-helper-value");
    const medianText = Number.isInteger(row.median) ? `${countFormat.format(row.median)} п.` : "—";
    if (value.firstChild.textContent !== medianText) value.firstChild.textContent = medianText;
    const countText = `${countFormat.format(row.count || 0)} объявл.`;
    const count = item.querySelector(".roll-helper-count");
    if (count.textContent !== countText) count.textContent = countText;
    const current = target.children[index];
    if (current !== item) target.insertBefore(item, current || null);
    keep.add(item);
  }
  for (const item of [...target.children]) {
    if (!keep.has(item)) item.remove();
  }
}

async function refreshRollHelperStat(row, kind, item, button) {
  const weapon = rollHelperWeaponEl.dataset.slug;
  if (!weapon || button.disabled) return;
  button.disabled = true;
  button.classList.add("is-spinning");
  item.classList.add("is-refreshing");
  try {
    const response = await fetch("/api/rivens/roll-helper/refresh", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ weapon, kind, slug: row.slug }),
    });
    const payload = await response.json();
    if (response.status === 401) {
      location.href = "/login";
      return;
    }
    if (!response.ok || payload.error) throw new Error(payload.error || "Не удалось обновить характеристику");
    if (!rollHelperEl.hidden && rollHelperWeaponEl.dataset.slug === weapon) {
      paintRollHelperList(rollHelperPositivesEl, payload.positives || []);
      paintRollHelperList(rollHelperNegativesEl, payload.negatives || []);
      showRollHelperError("");
    }
  } catch (error) {
    if (!rollHelperEl.hidden && rollHelperWeaponEl.dataset.slug === weapon) {
      showRollHelperError(error.message || "Не удалось обновить характеристику");
    }
  } finally {
    if (item.isConnected) {
      item.classList.remove("is-refreshing");
      button.classList.remove("is-spinning");
      button.disabled = false;
    }
  }
}

function paintRollHelper(payload) {
  rollHelperRunning = Boolean(payload.running);
  paintRollHelperList(rollHelperPositivesEl, payload.positives || []);
  paintRollHelperList(rollHelperNegativesEl, payload.negatives || []);
  rollHelperResultsEl.hidden = false;
  const done = payload.doneCount || 0;
  const total = payload.total || 0;
  rollHelperProgressEl.textContent = rollHelperRunning
    ? `Анализ: ${done} / ${total}`
    : total > 0 && done >= total
      ? `Готово: ${total} характеристик`
      : `Остановлено: ${done} / ${total}`;
  rollHelperAnalyzeEl.disabled = rollHelperRunning || !rollHelperWeaponEl.dataset.slug;
  rollHelperAnalyzeEl.textContent = rollHelperRunning ? "Анализ…" : "Анализ";
  showRollHelperError(payload.notice || payload.error || "");
}

async function startRollHelper() {
  const weapon = rollHelperWeaponEl.dataset.slug;
  if (!weapon || rollHelperRunning) return;
  stopRollHelper();
  const mine = ++rollHelperTicket;
  rollHelperRunning = true;
  rollHelperAnalyzeEl.disabled = true;
  rollHelperAnalyzeEl.textContent = "Анализ…";
  rollHelperProgressEl.textContent = "Подготовка анализа…";
  expandRollHelper();
  rollHelperResultsEl.hidden = false;
  paintRollHelperList(rollHelperPositivesEl, []);
  paintRollHelperList(rollHelperNegativesEl, []);
  showRollHelperError("");
  try {
    const response = await fetch("/api/rivens/roll-helper/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ weapon }),
    });
    const payload = await response.json();
    if (mine !== rollHelperTicket) return;
    if (response.status === 401) {
      location.href = "/login";
      return;
    }
    if (!response.ok || payload.error) throw new Error(payload.error || "Не удалось запустить анализ");
    rollHelperJobId = payload.id;
    paintRollHelper(payload);
    if (payload.running) rollHelperPollTimer = setTimeout(() => pollRollHelper(mine), 600);
  } catch (error) {
    if (mine !== rollHelperTicket) return;
    rollHelperRunning = false;
    rollHelperAnalyzeEl.disabled = false;
    rollHelperAnalyzeEl.textContent = "Анализ";
    rollHelperProgressEl.textContent = "";
    showRollHelperError(error.message || "Не удалось запустить анализ");
  }
}

async function pollRollHelper(mine) {
  if (mine !== rollHelperTicket || rollHelperJobId == null) return;
  try {
    const response = await fetch("/api/rivens/roll-helper/status", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: rollHelperJobId }),
    });
    const payload = await response.json();
    if (mine !== rollHelperTicket) return;
    if (response.status === 401) {
      location.href = "/login";
      return;
    }
    if (!response.ok || (payload.error && payload.id == null)) throw new Error(payload.error || "Не удалось получить анализ");
    paintRollHelper(payload);
    if (payload.running) rollHelperPollTimer = setTimeout(() => pollRollHelper(mine), 600);
  } catch (error) {
    if (mine !== rollHelperTicket) return;
    rollHelperRunning = false;
    rollHelperAnalyzeEl.disabled = false;
    rollHelperAnalyzeEl.textContent = "Анализ";
    showRollHelperError(error.message || "Связь с анализом потеряна");
  }
}

function resetCreateForm() {
  createFormEl.reset();
  createDraftBannerEl.hidden = true;
  paintCreatePolarity();
  hideCreatePolarities();
  for (const input of createFormEl.querySelectorAll(".autocomplete > input")) input.dataset.slug = "";
  paintQuoteDetails(createQuoteDetailEl, null);
  showCreateError("");
}

function isEmptyCreateDraft(draft) {
  return !draft.weapon && !draft.weaponName.trim() && draft.attributes.length === 0 && !draft.name
    && String(draft.mastery) === "8" && String(draft.rank) === "0" && String(draft.rerolls) === "0"
    && draft.polarity === "madurai" && !String(draft.price).trim();
}

function scheduleCreateDraftSave() {
  if (!["manual", "reroll-quote"].includes(createMode) || creating || createEl.hidden) return;
  createDraftTicket += 1;
  clearTimeout(createDraftTimer);
  createDraftTimer = setTimeout(() => saveCreateDraft(), 400);
}

function saveCreateDraft(keepalive = false) {
  if (!["manual", "reroll-quote"].includes(createMode) || creating || createEl.hidden) return createDraftSaveQueue;
  clearTimeout(createDraftTimer);
  const draft = serializeCreateDraft();
  const empty = isEmptyCreateDraft(draft);
  const save = createDraftSaveQueue.catch(() => {}).then(async () => {
    try {
      const response = await fetch(empty ? "/api/rivens/create/draft/clear" : "/api/rivens/create/draft", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(empty ? {} : { draft }),
        keepalive,
      });
      const payload = await response.json();
      if (response.status === 401) {
        location.href = "/login";
        return;
      }
      if (!response.ok || payload.error) throw new Error(payload.error || "Не удалось сохранить черновик");
    } catch (error) {
      if (!createEl.hidden) showCreateError("Не удалось сохранить черновик");
    }
  });
  createDraftSaveQueue = save;
  return save;
}

async function loadCreateDraft() {
  await createDraftSaveQueue.catch(() => {});
  const response = await fetch("/api/rivens/create/draft");
  const payload = await response.json();
  if (response.status === 401) {
    location.href = "/login";
    throw new Error("Нужен вход");
  }
  if (!response.ok || payload.error) throw new Error(payload.error || "Не удалось восстановить черновик");
  return payload.draft || null;
}

function queueCreateDraftClear() {
  const clear = createDraftSaveQueue.catch(() => {}).then(async () => {
    const response = await fetch("/api/rivens/create/draft/clear", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
    });
    const payload = await response.json();
    if (response.status === 401) {
      location.href = "/login";
      return;
    }
    if (!response.ok || payload.error) throw new Error(payload.error || "Не удалось удалить черновик");
  });
  createDraftSaveQueue = clear;
  return clear;
}

async function clearCreateDraft() {
  if (!["manual", "reroll-quote"].includes(createMode)) return;
  const mine = ++createDraftTicket;
  clearTimeout(createDraftTimer);
  createDraftClearEl.disabled = true;
  showCreateError("");
  try {
    await queueCreateDraftClear();
    if (mine !== createDraftTicket) return;
    resetCreateForm();
    refreshStatOptions();
    refreshCreateQuoteText();
    createWeaponEl.focus();
  } catch (error) {
    showCreateError(error.message || "Не удалось удалить черновик");
  } finally {
    createDraftClearEl.disabled = false;
  }
}

async function openCreate(row = null, initialDraft = null, returnTo = "") {
  if (creating || !createEl.hidden) return;
  editingRow = row;
  createReturnTo = returnTo;
  createMode = row ? "edit" : returnTo === "reroll-quote" ? "reroll-quote" : "manual";
  const restoreTicket = ++createDraftTicket;
  clearTimeout(createDraftTimer);
  if (!quoteEl.hidden) closeQuote();
  resetCreateForm();
  createTitleEl.textContent = row ? "Редактирование мода разлома" : "Новый мод разлома";
  createSubmitEl.disabled = true;
  createQuoteEl.disabled = true;
  createSubmitEl.textContent = "Загрузка справочников…";
  createEl.hidden = false;
  animateCreate(true);
  createWeaponEl.focus();
  try {
    const options = await loadCreateOptions();
    if (createEl.hidden) return;
    fillCreateOptions(options);
    if (row) fillCreateDraft(row.draft);
    else if (initialDraft && createMode === "reroll-quote") {
      let record = null;
      try {
        record = await loadCreateDraft();
      } catch (error) {
        if (!createEl.hidden) showCreateError(error.message || "Не удалось восстановить черновик");
      }
      if (createEl.hidden) return;
      if (createDraftTicket === restoreTicket) {
        if (record?.payload?.mode === "reroll-quote") {
          fillCreateDraft({
            ...record.payload,
            weapon: initialDraft.weapon,
            price: initialDraft.price,
          });
          createDraftBannerEl.hidden = false;
        } else {
          if (record) {
            try {
              await queueCreateDraftClear();
            } catch (error) {
              if (!createEl.hidden) showCreateError("Старый черновик не удалось удалить");
            }
          }
          if (createDraftTicket === restoreTicket) fillCreateDraft(initialDraft);
        }
      }
    } else if (initialDraft) fillCreateDraft(initialDraft);
    else if (createMode === "manual") {
      try {
        const record = await loadCreateDraft();
        if (createEl.hidden) return;
        if (createDraftTicket === restoreTicket && createMode === "manual" && record) {
          fillCreateDraft(record.payload);
          createDraftBannerEl.hidden = false;
        }
      } catch (error) {
        if (!createEl.hidden) showCreateError(error.message || "Не удалось восстановить черновик");
      }
    }
    refreshCreateQuoteText();
    createSubmitEl.disabled = false;
    createQuoteEl.disabled = false;
    createSubmitEl.textContent = row ? "Сохранить" : "Создать";
  } catch (error) {
    if (createEl.hidden) return;
    showCreateError(error.message || "Не удалось загрузить справочники");
    createSubmitEl.textContent = row ? "Сохранить" : "Создать";
  }
}

function closeCreate(force = false, saveDraft = true) {
  if (createEl.hidden || createEl.classList.contains("is-closing") || (creating && !force)) return;
  if (saveDraft && ["manual", "reroll-quote"].includes(createMode)) saveCreateDraft();
  animateCreate(false);
}

function animateCreate(open) {
  if (createMotion) {
    for (const animation of createMotion) animation.cancel();
    createMotion = null;
  }
  createEl.classList.remove("is-closing");
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (reducedMotion || typeof createEl.animate !== "function") {
    createEl.hidden = !open;
    return;
  }
  const dialog = createEl.querySelector(".create-dialog");
  const duration = open ? 180 : 140;
  const animations = [
    createEl.animate(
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
  createMotion = animations;
  if (!open) createEl.classList.add("is-closing");
  animations[0].onfinish = () => {
    if (createMotion !== animations) return;
    createMotion = null;
    for (const animation of animations) animation.cancel();
    createEl.classList.remove("is-closing");
    if (!open) createEl.hidden = true;
  };
}

function polarityIcon(slug) {
  const icon = document.createElement("img");
  icon.src = `/polarity/${slug}.svg`;
  icon.alt = "";
  return icon;
}

function polarityLabel(slug) {
  const label = document.createElement("span");
  label.textContent = POLARITY_NAMES[slug] || slug;
  return label;
}

function paintCreatePolarity() {
  const slug = POLARITIES.has(createPolarityEl.value) ? createPolarityEl.value : "madurai";
  createPolarityButtonEl.replaceChildren(polarityIcon(slug), polarityLabel(slug));
}

function hideCreatePolarities() {
  createPolarityListEl.hidden = true;
  createPolarityButtonEl.setAttribute("aria-expanded", "false");
}

createPolarityButtonEl.addEventListener("click", () => {
  const opening = createPolarityListEl.hidden;
  createPolarityListEl.hidden = !opening;
  createPolarityButtonEl.setAttribute("aria-expanded", String(opening));
});
createPolarityButtonEl.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    event.stopPropagation();
    hideCreatePolarities();
  }
});

function fillCreateOptions(options) {
  createPolarityListEl.replaceChildren();
  for (const slug of options.polarities) {
    const option = document.createElement("button");
    option.type = "button";
    option.className = "autocomplete-option polarity-option";
    option.setAttribute("role", "option");
    option.append(polarityIcon(slug), polarityLabel(slug));
    option.addEventListener("click", () => {
      createPolarityEl.value = slug;
      paintCreatePolarity();
      hideCreatePolarities();
      createPolarityButtonEl.focus();
      scheduleCreateDraftSave();
    });
    createPolarityListEl.appendChild(option);
  }
  createPolarityEl.value = "madurai";
  paintCreatePolarity();
  hideCreatePolarities();
  wireAutocomplete(createWeaponEl, createWeaponsEl,
    () => createOptions.weapons.map((weapon) => ({ value: weapon.slug, label: weapon.name })),
    () => {
      refreshStatOptions();
      scheduleCreateDraftSave();
    });
  for (const row of createFormEl.querySelectorAll("[data-stat]")) {
    const input = row.querySelector(".create-stat-name");
    wireAutocomplete(input, row.querySelector(".autocomplete-list"), () => {
      const weapon = selectedWeapon();
      const positive = row.dataset.positive === "true";
      return createOptions.attributes.filter((stat) => {
        if (positive && stat.negativeOnly) return false;
        if (!positive && stat.positiveOnly) return false;
        return !weapon || !stat.exclusiveTo.length || stat.exclusiveTo.includes(weapon.rivenType);
      }).map((stat) => ({ value: stat.slug, label: stat.name }));
    }, () => {
      paintStatUnit(row);
      refreshRivenNames();
      refreshCreateQuoteText();
      scheduleCreateDraftSave();
    });
  }
  refreshStatOptions();
}

function fillCreateDraft(draft) {
  const weapon = createOptions.weapons.find((item) => item.slug === draft.weapon);
  if (draft.weapon && !weapon) throw new Error("Оружие этого разлома отсутствует в справочнике");
  createWeaponEl.value = weapon?.name || String(draft.weaponName || "");
  createWeaponEl.dataset.slug = weapon?.slug || "";
  const attributes = Array.isArray(draft.attributes) ? draft.attributes : [];
  const positives = attributes.filter((stat) => stat.positive);
  const negatives = attributes.filter((stat) => !stat.positive);
  const indexed = attributes.some((stat) => Number.isInteger(stat.index));
  for (const row of createFormEl.querySelectorAll("[data-stat]")) {
    const positive = row.dataset.positive === "true";
    const index = Number(row.dataset.stat);
    const stat = indexed
      ? attributes.find((item) => item.index === index && item.positive === positive)
      : positive ? positives[index] : negatives[0];
    if (!stat) continue;
    const attribute = createOptions.attributes.find((item) => item.slug === stat.slug);
    const nameInput = row.querySelector(".create-stat-name");
    nameInput.value = attribute?.name || String(stat.name || "");
    nameInput.dataset.slug = attribute?.slug || "";
    const value = typeof stat.value === "number" ? Math.abs(stat.value) : stat.value ?? "";
    row.querySelector(".create-stat-value").value = String(value);
  }
  document.querySelector("#create-mastery").value = String(draft.mastery ?? 8);
  document.querySelector("#create-rank").value = String(draft.rank ?? 0);
  document.querySelector("#create-rerolls").value = String(draft.rerolls ?? 0);
  createPriceEl.value = String(draft.price ?? "");
  createPolarityEl.value = POLARITIES.has(draft.polarity) ? draft.polarity : "madurai";
  paintCreatePolarity();
  refreshStatOptions();
  const currentName = String(draft.name || "");
  const name = [...createNameEl.options].find((option) => option.value.toLowerCase() === currentName.toLowerCase());
  if (name) createNameEl.value = name.value;
}

function wireAutocomplete(input, list, getItems, onChange) {
  let matches = [];
  let active = -1;
  const hide = () => {
    list.hidden = true;
    active = -1;
  };
  const show = () => {
    const query = input.value.trim().toLocaleLowerCase("ru");
    list.replaceChildren();
    active = -1;
    if (!query) {
      hide();
      return;
    }
    matches = getItems().filter((item) => {
      const label = item.label.toLocaleLowerCase("ru");
      return label.includes(query);
    }).sort((left, right) => {
      const leftLabel = left.label.toLocaleLowerCase("ru");
      const rightLabel = right.label.toLocaleLowerCase("ru");
      const rank = (label) => label === query ? 0 : label.startsWith(query) ? 1 : 2;
      return rank(leftLabel) - rank(rightLabel);
    }).slice(0, 10);
    for (const item of matches) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "autocomplete-option";
      button.textContent = item.label;
      button.addEventListener("mousedown", (event) => event.preventDefault());
      button.addEventListener("click", () => {
        input.value = item.label;
        input.dataset.slug = item.value;
        hide();
        onChange();
        input.focus();
      });
      list.appendChild(button);
    }
    list.hidden = matches.length === 0;
  };
  input.addEventListener("input", () => {
    input.dataset.slug = "";
    onChange();
    show();
  });
  input.addEventListener("focus", show);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !list.hidden) {
      event.stopPropagation();
      hide();
      return;
    }
    if (list.hidden || !matches.length) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      active = (active + (event.key === "ArrowDown" ? 1 : -1) + matches.length) % matches.length;
      for (const [index, button] of [...list.children].entries()) {
        button.classList.toggle("is-active", index === active);
        if (index === active) button.scrollIntoView({ block: "nearest" });
      }
    } else if (event.key === "Enter" && active >= 0) {
      event.preventDefault();
      list.children[active].click();
    }
  });
  input.autocompleteHide = hide;
}

function selectedWeapon() {
  if (!createOptions) return null;
  const name = createWeaponEl.value.trim().toLocaleLowerCase("ru");
  return createOptions.weapons.find((weapon) => weapon.name.toLocaleLowerCase("ru") === name) || null;
}

function refreshStatOptions() {
  if (!createOptions) return;
  const weapon = selectedWeapon();
  for (const row of createFormEl.querySelectorAll("[data-stat]")) {
    const input = row.querySelector(".create-stat-name");
    const stat = createOptions.attributes.find((item) => item.slug === input.dataset.slug);
    if (stat && weapon && stat.exclusiveTo.length && !stat.exclusiveTo.includes(weapon.rivenType)) {
      input.value = "";
      input.dataset.slug = "";
    }
    paintStatUnit(row);
  }
  refreshRivenNames();
  refreshCreateQuoteText();
}

function paintStatUnit(row) {
  const input = row.querySelector(".create-stat-name");
  const stat = createOptions?.attributes.find((item) => item.slug === input.dataset.slug);
  const units = { percent: "%", multiply: "×", seconds: "с" };
  row.querySelector(".create-unit").textContent = units[stat?.unit] || "";
  row.querySelector(".create-stat-value").required = input.required || Boolean(stat);
}

function refreshRivenNames() {
  if (!createOptions) return;
  const positives = [...createFormEl.querySelectorAll('[data-positive="true"] .create-stat-name')]
    .map((input) => input.dataset.slug)
    .filter(Boolean);
  const current = createNameEl.value;
  createNameEl.replaceChildren();
  const names = [];
  for (const core of positives) {
    for (const last of positives) {
      if (core === last) continue;
      const left = createOptions.attributes.find((stat) => stat.slug === core);
      const right = createOptions.attributes.find((stat) => stat.slug === last);
      if (!left?.prefix || !right?.suffix) continue;
      const prefixes = positives.filter((slug) => slug !== core && slug !== last);
      const coreName = left.prefix.charAt(0).toUpperCase() + left.prefix.slice(1).toLowerCase();
      if (!prefixes.length) {
        names.push(`${coreName}${right.suffix.toLowerCase()}`);
        continue;
      }
      for (const prefix of prefixes) {
        const stat = createOptions.attributes.find((item) => item.slug === prefix);
        if (stat?.prefix) {
          const prefixName = stat.prefix.charAt(0).toUpperCase() + stat.prefix.slice(1).toLowerCase();
          names.push(`${prefixName}-${coreName}${right.suffix.toLowerCase()}`);
        }
      }
    }
  }
  createNameEl.disabled = names.length === 0;
  if (!names.length) {
    const option = document.createElement("option");
    option.value = "";
    option.textContent = "Сначала выберите две характеристики";
    createNameEl.appendChild(option);
    return;
  }
  for (const name of names) {
    const option = document.createElement("option");
    option.value = name;
    option.textContent = name;
    createNameEl.appendChild(option);
  }
  if (names.includes(current)) createNameEl.value = current;
}

function serializeCreateDraft() {
  const attributes = [];
  for (const row of createFormEl.querySelectorAll("[data-stat]")) {
    const nameInput = row.querySelector(".create-stat-name");
    const value = row.querySelector(".create-stat-value").value;
    const slug = nameInput.dataset.slug || "";
    if (!slug && !nameInput.value.trim() && !value.trim()) continue;
    attributes.push({
      index: Number(row.dataset.stat),
      slug,
      name: nameInput.value,
      value,
      positive: row.dataset.positive === "true",
    });
  }
  return {
    mode: createMode,
    weapon: createWeaponEl.dataset.slug || "",
    weaponName: createWeaponEl.value,
    attributes,
    name: createNameEl.value,
    mastery: document.querySelector("#create-mastery").value,
    rank: document.querySelector("#create-rank").value,
    rerolls: document.querySelector("#create-rerolls").value,
    polarity: createPolarityEl.value,
    price: createPriceEl.value,
  };
}

function createDraft() {
  const serialized = serializeCreateDraft();
  const weapon = selectedWeapon();
  if (!weapon) throw new Error("Выберите оружие из списка.");
  const attributes = [];
  for (const stat of serialized.attributes) {
    if (stat.name.trim() && !stat.slug) throw new Error("Выберите характеристику из подсказок.");
    if (!stat.slug) {
      if (stat.value.trim()) throw new Error("Выберите характеристику для введённого значения.");
      continue;
    }
    const normalized = stat.value.trim().replace(",", ".");
    const value = Number(normalized);
    if (!normalized || !Number.isFinite(value) || value === 0) throw new Error("У всех выбранных характеристик должно быть ненулевое числовое значение.");
    attributes.push({ slug: stat.slug, value, positive: stat.positive });
  }
  if (attributes.length < 2) throw new Error("Выберите хотя бы две положительные характеристики.");
  if (new Set(attributes.map((stat) => stat.slug)).size !== attributes.length) throw new Error("Характеристики не должны повторяться.");
  const mastery = Number(serialized.mastery);
  const rank = Number(serialized.rank);
  const rerolls = Number(serialized.rerolls);
  const price = Number(serialized.price);
  if (![mastery, rank, rerolls, price].every(Number.isInteger)) throw new Error("MR, ранг, рероллы и цена должны быть целыми числами.");
  const draft = {
    weapon: weapon.slug,
    attributes,
    name: serialized.name,
    mastery,
    rank,
    rerolls,
    polarity: serialized.polarity,
    price,
  };
  if (editingRow) draft.replaceId = editingRow.id;
  return draft;
}

function isFullRollDraft(draft) {
  const positives = draft.attributes.filter((stat) => stat.positive).length;
  return positives === 3 && draft.attributes.some((stat) => !stat.positive);
}

function refreshCreateQuoteText() {
  if (creating) return;
  const positives = [...createFormEl.querySelectorAll('[data-positive="true"] .create-stat-name')]
    .filter((input) => input.dataset.slug).length;
  const negative = createFormEl.querySelector('[data-positive="false"] .create-stat-name').dataset.slug;
  createQuoteEl.textContent = positives === 3 && negative ? "Начать оценку" : "Оценить";
}

createFormEl.addEventListener("input", () => {
  refreshCreateQuoteText();
  scheduleCreateDraftSave();
});
createFormEl.addEventListener("change", () => {
  refreshCreateQuoteText();
  scheduleCreateDraftSave();
});
window.addEventListener("pagehide", () => saveCreateDraft(true));

function askValuation(request) {
  valuationRequest = request;
  valuationConfirmErrorEl.hidden = true;
  valuationConfirmGoEl.disabled = false;
  valuationConfirmEl.hidden = false;
}

function closeValuationConfirm() {
  valuationConfirmEl.hidden = true;
  valuationRequest = null;
}

async function startValuation() {
  if (!valuationRequest) return;
  const request = valuationRequest;
  valuationConfirmGoEl.disabled = true;
  valuationConfirmErrorEl.hidden = true;
  try {
    const response = await fetch("/api/rivens/valuation/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(request),
    });
    const payload = await response.json();
    if (response.status === 401) {
      location.href = "/login";
      return;
    }
    if (!response.ok || payload.error) throw new Error(payload.error || "Не удалось начать оценку");
    if (request.id) closeQuote();
    else closeCreate(true);
    closeValuationConfirm();
  } catch (error) {
    valuationConfirmErrorEl.textContent = error.message || "Не удалось начать оценку";
    valuationConfirmErrorEl.hidden = false;
    valuationConfirmGoEl.disabled = false;
  }
}

async function openRivenTask(id) {
  try {
    const response = await fetch("/api/rivens/task", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id }),
    });
    const task = await response.json();
    if (response.status === 401) {
      location.href = "/login";
      return;
    }
    if (!response.ok || task.error && !task.id) throw new Error(task.error || "Задача не найдена");
    history.replaceState({}, "", "/rivens");
    if (task.kind === "roll-helper") await showRollHelperTask(task);
    else await showValuationTask(task);
  } catch (error) {
    errorEl.hidden = false;
    errorEl.textContent = error.message || "Не удалось открыть результат задачи";
  }
}

async function showRollHelperTask(task) {
  await openRollHelper();
  const weapon = createOptions.weapons.find((item) => item.slug === task.weapon);
  if (!weapon) {
    showRollHelperError("Оружие этой задачи отсутствует в справочнике");
    return;
  }
  rollHelperWeaponEl.value = weapon.name;
  rollHelperWeaponEl.dataset.slug = weapon.slug;
  rollHelperAnalyzeEl.disabled = false;
  expandRollHelper();
  paintRollHelper(task);
}

async function showValuationTask(task) {
  const origin = task.origin || {};
  if ((origin.type === "create" || origin.type === "advanced-edit") && !createEl.hidden) {
    let sameDraft = false;
    try {
      sameDraft = JSON.stringify(createDraft()) === JSON.stringify(origin.draft);
    } catch (error) {
      sameDraft = false;
    }
    if (!sameDraft) {
      valuationResultTask = task;
      const estimate = task.result?.estimate;
      valuationResultTextEl.textContent = `${origin.label || "Оценка разлома"}. ${Number.isInteger(estimate) ? `Оценка: ${countFormat.format(estimate)} п.` : task.error || "Оценка недоступна"} Текущий черновик не изменён.`;
      valuationResultEl.hidden = false;
      return;
    }
  }
  await openValuationOrigin(task);
}

async function openValuationOrigin(task) {
  const origin = task.origin || {};
  if (origin.type === "price") {
    if (!createEl.hidden) closeCreate(true);
    const current = rivenCards.get(origin.auctionId);
    const row = current?.row || origin.row;
    if (!row) {
      showQuoteError("Исходный разлом больше не найден");
      return;
    }
    openQuote(row, current?.priceNode || document.createElement("span"), current?.card || { remove() {} });
    const estimate = task.result?.estimate;
    openEstimate = Number.isInteger(estimate) ? estimate : null;
    paintEstimate(openEstimate);
    paintQuoteDetails(quoteDetailEl, task.result);
    goEl.textContent = openEstimate == null ? "Начать оценку" : "Принять оценку";
    showQuoteError(task.error || "");
    return;
  }
  const draft = origin.draft;
  if (!draft) return;
  if (createEl.hidden) {
    if (origin.type === "advanced-edit") await openCreate({ id: draft.replaceId, draft });
    else if (origin.type === "reroll-quote") await openCreate(null, draft, "reroll-quote");
    else await openCreate(null, draft);
  }
  const estimate = task.result?.estimate;
  if (Number.isInteger(estimate)) createPriceEl.value = String(estimate);
  paintQuoteDetails(createQuoteDetailEl, task.result);
  showCreateError(task.error || "");
}

valuationConfirmCancelEl.addEventListener("click", closeValuationConfirm);
valuationConfirmGoEl.addEventListener("click", startValuation);
valuationResultCloseEl.addEventListener("click", () => {
  valuationResultEl.hidden = true;
  valuationResultTask = null;
});
valuationResultOpenEl.addEventListener("click", async () => {
  const task = valuationResultTask;
  valuationResultEl.hidden = true;
  valuationResultTask = null;
  if (!createEl.hidden) {
    closeCreate(true);
    await new Promise((resolve) => setTimeout(resolve, 160));
  }
  if (task) await openValuationOrigin(task);
});
window.addEventListener("ninja:task", (event) => openRivenTask(event.detail));

newEl.addEventListener("click", () => openCreate());
rollHelperOpenEl.addEventListener("click", openRollHelper);
rollHelperCloseEl.addEventListener("click", closeRollHelper);
rollHelperAnalyzeEl.addEventListener("click", startRollHelper);
rerollQuoteOpenEl.addEventListener("click", openRerollQuote);
rerollQuoteCloseEl.addEventListener("click", closeRerollQuote);
rerollQuoteFormEl.addEventListener("submit", startRerollQuote);
rerollQuoteCreateEl.addEventListener("click", openRerollContract);
rollHelperEl.addEventListener("click", (event) => {
  if (event.target === rollHelperEl) closeRollHelper();
});
editEl.addEventListener("click", () => {
  if (!openRow) return;
  if (!openRow.draft) {
    showQuoteError("Данные для редактирования ещё загружаются.");
    return;
  }
  openCreate(openRow);
});
createCancelEl.addEventListener("click", closeCreate);
createDraftClearEl.addEventListener("click", clearCreateDraft);
createEl.addEventListener("click", (event) => {
  if (!event.target.closest(".create-polarity-select")) hideCreatePolarities();
  if (!event.target.closest(".autocomplete")) {
    for (const input of createEl.querySelectorAll(".autocomplete > input")) input.autocompleteHide?.();
  }
  // Форму разлома закрываем только крестиком или Escape.
});
createQuoteEl.addEventListener("click", async () => {
  if (creating || createQuoteEl.disabled) return;
  let draft;
  try {
    draft = createDraft();
  } catch (error) {
    showCreateError(error.message);
    return;
  }
  if (isFullRollDraft(draft)) {
    const source = editingRow ? "advanced-edit" : createReturnTo === "reroll-quote" ? "reroll-quote" : "create";
    askValuation({ source, draft });
    return;
  }
  creating = true;
  createQuoteEl.disabled = true;
  createSubmitEl.disabled = true;
  createQuoteEl.textContent = "Оценка…";
  paintQuoteDetails(createQuoteDetailEl, null);
  showCreateError("");
  try {
    const response = await fetch("/api/rivens/quote-new", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(draft),
    });
    const payload = await response.json();
    if (response.status === 401) {
      location.href = "/login";
      return;
    }
    if (!response.ok || payload.error) {
      showCreateError(payload.error || "Маркет не ответил");
      return;
    }
    if (!Number.isInteger(payload.estimate) || payload.estimate < 1) {
      showCreateError("Недостаточно похожих предложений для оценки.");
      return;
    }
    createPriceEl.value = String(payload.estimate);
    paintQuoteDetails(createQuoteDetailEl, payload);
  } catch (error) {
    showCreateError("Маркет не ответил");
  } finally {
    creating = false;
    createQuoteEl.disabled = false;
    createSubmitEl.disabled = false;
    createQuoteEl.textContent = "Оценить";
  }
});

createFormEl.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (creating || createSubmitEl.disabled) return;
  let draft;
  try {
    draft = createDraft();
  } catch (error) {
    showCreateError(error.message);
    return;
  }
  creating = true;
  const replaced = Boolean(editingRow);
  createSubmitEl.disabled = true;
  createQuoteEl.disabled = true;
  createSubmitEl.textContent = replaced ? "Сохранение…" : "Создание…";
  showCreateError("");
  try {
    const response = await fetch("/api/rivens/create", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(draft),
    });
    const payload = await response.json();
    if (response.status === 401) {
      location.href = "/login";
      return;
    }
    if (!response.ok || payload.error) {
      showCreateError(payload.error || "Маркет не ответил");
      return;
    }
    const returnTo = createReturnTo;
    let warning = payload.warning || "";
    if (["manual", "reroll-quote"].includes(createMode)) {
      createDraftTicket += 1;
      clearTimeout(createDraftTimer);
      try {
        await queueCreateDraftClear();
      } catch (error) {
        warning = [warning, "Мод создан, но локальный черновик не удалось удалить"].filter(Boolean).join(" ");
      }
    }
    createReturnTo = "";
    editingRow = null;
    closeCreate(true, false);
    await start();
    if (warning) {
      errorEl.hidden = false;
      errorEl.textContent = warning;
    }
    if (returnTo === "reroll-quote") {
      await new Promise((resolve) => setTimeout(resolve, 160));
      await openRerollQuote();
    }
  } catch (error) {
    showCreateError("Маркет не ответил");
  } finally {
    creating = false;
    createSubmitEl.disabled = false;
    createQuoteEl.disabled = false;
    createSubmitEl.textContent = replaced ? "Сохранить" : "Создать";
  }
});

start();
const taskFromUrl = new URLSearchParams(location.search).get("task");
if (taskFromUrl) openRivenTask(taskFromUrl);
