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
const createEl = document.querySelector("#create");
const createFormEl = document.querySelector("#create-form");
const createTitleEl = document.querySelector("#create-title");
const createCancelEl = document.querySelector("#create-cancel");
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
let loadPromise = null;
let loadTimer = null;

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
  goEl.textContent = "Оценить";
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
  if (!createEl.hidden) closeCreate();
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

async function openCreate(row = null) {
  if (creating || !createEl.hidden) return;
  editingRow = row;
  if (!quoteEl.hidden) closeQuote();
  createFormEl.reset();
  createTitleEl.textContent = row ? "Редактирование мода разлома" : "Новый мод разлома";
  paintCreatePolarity();
  hideCreatePolarities();
  for (const input of createFormEl.querySelectorAll(".autocomplete > input")) input.dataset.slug = "";
  paintQuoteDetails(createQuoteDetailEl, null);
  showCreateError("");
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
    createSubmitEl.disabled = false;
    createQuoteEl.disabled = false;
    createSubmitEl.textContent = row ? "Сохранить" : "Создать";
  } catch (error) {
    if (createEl.hidden) return;
    showCreateError(error.message || "Не удалось загрузить справочники");
    createSubmitEl.textContent = row ? "Сохранить" : "Создать";
  }
}

function closeCreate(force = false) {
  if (createEl.hidden || createEl.classList.contains("is-closing") || (creating && !force)) return;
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
    });
    createPolarityListEl.appendChild(option);
  }
  createPolarityEl.value = "madurai";
  paintCreatePolarity();
  hideCreatePolarities();
  wireAutocomplete(createWeaponEl, createWeaponsEl,
    () => createOptions.weapons.map((weapon) => ({ value: weapon.slug, label: weapon.name })),
    () => refreshStatOptions());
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
    });
  }
  refreshStatOptions();
}

function fillCreateDraft(draft) {
  const weapon = createOptions.weapons.find((item) => item.slug === draft.weapon);
  if (!weapon) throw new Error("Оружие этого разлома отсутствует в справочнике");
  createWeaponEl.value = weapon.name;
  createWeaponEl.dataset.slug = weapon.slug;
  const positives = draft.attributes.filter((stat) => stat.positive);
  const negatives = draft.attributes.filter((stat) => !stat.positive);
  for (const row of createFormEl.querySelectorAll("[data-stat]")) {
    const positive = row.dataset.positive === "true";
    const index = Number(row.dataset.stat);
    const stat = positive ? positives[index] : negatives[0];
    if (!stat) continue;
    const attribute = createOptions.attributes.find((item) => item.slug === stat.slug);
    if (!attribute) continue;
    const nameInput = row.querySelector(".create-stat-name");
    nameInput.value = attribute.name;
    nameInput.dataset.slug = attribute.slug;
    row.querySelector(".create-stat-value").value = String(Math.abs(stat.value));
  }
  document.querySelector("#create-mastery").value = String(draft.mastery);
  document.querySelector("#create-rank").value = String(draft.rank);
  document.querySelector("#create-rerolls").value = String(draft.rerolls);
  createPriceEl.value = String(draft.price);
  createPolarityEl.value = POLARITIES.has(draft.polarity) ? draft.polarity : "madurai";
  paintCreatePolarity();
  refreshStatOptions();
  const name = [...createNameEl.options].find((option) => option.value.toLowerCase() === draft.name.toLowerCase());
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

function createDraft() {
  const weapon = selectedWeapon();
  if (!weapon) throw new Error("Выберите оружие из списка.");
  const attributes = [];
  for (const row of createFormEl.querySelectorAll("[data-stat]")) {
    const nameInput = row.querySelector(".create-stat-name");
    const slug = nameInput.dataset.slug || "";
    const input = row.querySelector(".create-stat-value");
    if (nameInput.value.trim() && !slug) throw new Error("Выберите характеристику из подсказок.");
    if (!slug) {
      if (input.value.trim()) throw new Error("Выберите характеристику для введённого значения.");
      continue;
    }
    const normalized = input.value.trim().replace(",", ".");
    const value = Number(normalized);
    if (!normalized || !Number.isFinite(value) || value === 0) throw new Error("У всех выбранных характеристик должно быть ненулевое числовое значение.");
    attributes.push({ slug, value, positive: row.dataset.positive === "true" });
  }
  if (attributes.length < 2) throw new Error("Выберите хотя бы две положительные характеристики.");
  if (new Set(attributes.map((stat) => stat.slug)).size !== attributes.length) throw new Error("Характеристики не должны повторяться.");
  const mastery = Number(document.querySelector("#create-mastery").value);
  const rank = Number(document.querySelector("#create-rank").value);
  const rerolls = Number(document.querySelector("#create-rerolls").value);
  const price = Number(document.querySelector("#create-price").value);
  if (![mastery, rank, rerolls, price].every(Number.isInteger)) throw new Error("MR, ранг, рероллы и цена должны быть целыми числами.");
  const draft = {
    weapon: weapon.slug,
    attributes,
    name: createNameEl.value,
    mastery,
    rank,
    rerolls,
    polarity: createPolarityEl.value,
    price,
  };
  if (editingRow) draft.replaceId = editingRow.id;
  return draft;
}

newEl.addEventListener("click", () => openCreate());
editEl.addEventListener("click", () => {
  if (!openRow) return;
  if (!openRow.draft) {
    showQuoteError("Данные для редактирования ещё загружаются.");
    return;
  }
  openCreate(openRow);
});
createCancelEl.addEventListener("click", closeCreate);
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
    editingRow = null;
    closeCreate(true);
    await start();
    if (payload.warning) {
      errorEl.hidden = false;
      errorEl.textContent = payload.warning;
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
