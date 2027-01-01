const newGroupEl = document.querySelector("#new-group");
const statusEl = document.querySelector("#status");
const errorEl = document.querySelector("#error");
const repriceEl = document.querySelector("#reprice");
const repriceFillEl = document.querySelector("#reprice-fill");
const repriceNoteEl = document.querySelector("#reprice-note");
const gateEl = document.querySelector("#gate");
const searchEl = document.querySelector("#search");
const nameLangEl = document.querySelector("#name-lang");
const rowsEl = document.querySelector("#rows");
const emptyEl = document.querySelector("#empty");
const confirmEl = document.querySelector("#confirm");
const confirmText = document.querySelector("#confirm-text");
const confirmYes = document.querySelector("#confirm-yes");
const confirmNo = document.querySelector("#confirm-no");
const editEl = document.querySelector("#edit");
const editForm = document.querySelector("#edit-form");
const editName = document.querySelector("#edit-name");
const editImage = document.querySelector("#edit-image");
const editStrategy = document.querySelector("#edit-strategy");
const editPriceLabel = document.querySelector("#edit-price-label");
const editPrice = document.querySelector("#edit-price");
const editQuantity = document.querySelector("#edit-quantity");
const editPinLabel = document.querySelector("#edit-pin-label");
const editPin = document.querySelector("#edit-pin");
const editLinkLabel = document.querySelector("#edit-link-label");
const editLink = document.querySelector("#edit-link");
const editVisibility = document.querySelector("#edit-visibility");
const editSubmit = document.querySelector("#edit-submit");
const editRankLabel = document.querySelector("#edit-rank-label");
const editRank = document.querySelector("#edit-rank");
const editRankHint = document.querySelector("#edit-rank-hint");
const editError = document.querySelector("#edit-error");
const editDelete = document.querySelector("#edit-delete");
const editCancel = document.querySelector("#edit-cancel");
const newOrderEl = document.querySelector("#new-order");
const newOrderModal = document.querySelector("#new-order-modal");
const newOrderForm = document.querySelector("#new-order-form");
const newOrderClose = document.querySelector("#new-order-close");
const newOrderCancel = document.querySelector("#new-order-cancel");
const newOrderSubmit = document.querySelector("#new-order-submit");
const newItemEl = document.querySelector("#new-item");
const newItemList = document.querySelector("#new-item-list");
const newPriceEl = document.querySelector("#new-price");
const newQuantityEl = document.querySelector("#new-quantity");
const newPerTradeLabel = document.querySelector("#new-per-trade-label");
const newPerTradeEl = document.querySelector("#new-per-trade");
const newRankLabel = document.querySelector("#new-rank-label");
const newRankEl = document.querySelector("#new-rank");
const newSubtypeLabel = document.querySelector("#new-subtype-label");
const newSubtypeEl = document.querySelector("#new-subtype");
const newStarsEl = document.querySelector("#new-stars");
const newCyanEl = document.querySelector("#new-cyan");
const newAmberEl = document.querySelector("#new-amber");
const newStrategyEl = document.querySelector("#new-strategy");
const newGroupIdEl = document.querySelector("#new-group-id");
const newAutoHint = document.querySelector("#new-auto-hint");
const newPin = document.querySelector("#new-pin");
const newLinkLabel = document.querySelector("#new-link-label");
const newLink = document.querySelector("#new-link");
const newOrderError = document.querySelector("#new-order-error");
const buyOpenEl = document.querySelector("#buy-open");
const buyModalEl = document.querySelector("#buy-modal");
const baronOpenEl = document.querySelector("#baron-open");
const baronModalEl = document.querySelector("#baron");
const countFormat = new Intl.NumberFormat("ru-RU");
const FOLD_KEY = "nm-portfolio-folded";
const NAME_LANG_KEY = "nm-name-lang";
const NEW_ORDER_DEFAULTS_KEY = "nm-portfolio-new-order-defaults";

paintSkeletonRows(rowsEl, 8, 6);

let nameLang = localStorage.getItem(NAME_LANG_KEY) === "en" ? "en" : "ru";
let query = "";
let renamingId = "";

const langThumbEl = nameLangEl.querySelector(".lang-thumb");

function paintLangButton() {
  nameLangEl.querySelectorAll("span[data-lang]").forEach((span) => {
    span.classList.toggle("is-on", span.dataset.lang === nameLang);
  });
  nameLangEl.setAttribute("aria-pressed", nameLang === "en" ? "true" : "false");
  moveLangThumb();
}

/* Подложка плавно подползает под активный язык. */
function moveLangThumb() {
  if (!langThumbEl) return;
  const active = nameLangEl.querySelector(`span[data-lang="${nameLang}"]`);
  if (!active) return;
  langThumbEl.style.width = `${active.offsetWidth}px`;
  langThumbEl.style.transform = `translateX(${active.offsetLeft}px)`;
}

window.addEventListener("resize", moveLangThumb);
requestAnimationFrame(moveLangThumb);

paintLangButton();

nameLangEl.addEventListener("click", () => {
  nameLang = nameLang === "ru" ? "en" : "ru";
  localStorage.setItem(NAME_LANG_KEY, nameLang);
  paintLangButton();
  render(true);
});

searchEl.addEventListener("input", () => {
  query = searchEl.value.trim().toLowerCase();
  render(true);
});

function displayName(row) {
  return nameLang === "en" && row.nameEn ? row.nameEn : row.name;
}

function matchesQuery(row) {
  if (!query) return true;
  const haystack = `${row.name || ""}\n${row.nameEn || ""}`.toLowerCase();
  return haystack.includes(query);
}

const STRATEGIES = [
  ["manual", "Вручную"],
  ["lightning", "Молниеносная"],
  ["fast", "Быстрая"],
  ["balanced", "Сбалансированная"],
];

const state = {
  me: null,
  board: null,
  focusGroup: "",
  dragging: "",
  folding: false,
  editing: "",
  editChanges: { market: false, pin: false, link: false },
  typedPrice: "",
  onYes: null,
  onNo: null,
  createItems: null,
  creating: false,
};

let createItemsPromise = null;
let newOrderMotion = null;
let newItemActiveMatch = -1;

const folded = new Set(readFolded());

newGroupEl.addEventListener("click", () => {
  if (!state.me || state.me.kind !== "user") return;
  createGroup("");
});

confirmYes.addEventListener("click", () => {
  const run = state.onYes;
  closeConfirm();
  if (run) run();
});

confirmNo.addEventListener("click", () => {
  const run = state.onNo;
  closeConfirm();
  if (run) run();
});

function reveal(id, groups) {
  if (!id) return;
  folded.delete(id);
  let current = groups.find((group) => group.id === id);
  const guard = new Set();
  while (current && current.parentId && !guard.has(current.parentId)) {
    guard.add(current.parentId);
    folded.delete(current.parentId);
    current = groups.find((group) => group.id === current.parentId);
  }
  localStorage.setItem(FOLD_KEY, JSON.stringify([...folded]));
}

function readFolded() {
  try {
    const stored = JSON.parse(localStorage.getItem(FOLD_KEY) || "[]");
    return Array.isArray(stored) ? stored : [];
  } catch {
    return [];
  }
}

function closeConfirm() {
  state.onYes = null;
  state.onNo = null;
  confirmEl.hidden = true;
}

function ask(text, onYes, onNo, yesLabel) {
  confirmText.textContent = text;
  confirmYes.textContent = yesLabel || "Поставить";
  state.onYes = onYes;
  state.onNo = onNo;
  confirmEl.hidden = false;
}

const LINK_HINT = "После подтверждения изменений создастся ордер максимального ранга с той же ценой, количеством и видимостью. На маркете это два разных ордера, а здесь они один запас: продажа одного списывает штуку у другого. Если у связанного осталась одна штука, он удаляется. Прокачка в игре остаётся на вас: на максимальный ранг может уйти много эндо.";
const UNLINK_HINT = "После подтверждения изменений связь снимется. Ордер максимального ранга удалится с маркета и из портфеля. Ордер нулевого ранга останется.";

function confirmNewLink() {
  if (!newLink.checked) return;
  newLink.checked = false;
  ask(LINK_HINT, () => { newLink.checked = true; }, null, "Продолжить");
}

function confirmEditLink() {
  const next = editLink.checked;
  const current = editLink.dataset.linked === "1";
  if (next === current) {
    state.editChanges.link = false;
    return;
  }
  editLink.checked = current;
  ask(next ? LINK_HINT : UNLINK_HINT, () => {
    editLink.checked = next;
    state.editChanges.link = true;
  }, null, "Продолжить");
}

function busy() {
  const el = document.activeElement;
  return Boolean(state.folding || state.dragging || (el && rowsEl.contains(el)) || !confirmEl.hidden || !editEl.hidden || !newOrderModal.hidden || !buyModalEl.hidden || !baronModalEl.hidden);
}

editCancel.addEventListener("click", () => closeEdit());
editDelete.addEventListener("click", () => {
  if (state.editing) postAction("/api/trade/delete", state.editing, true);
});
editVisibility.addEventListener("click", () => {
  if (!state.editing) return;
  const orderId = state.editing;
  if (editVisibility.dataset.visible !== "1") {
    closeEdit();
    setOrderVisibility(orderId, true);
    return;
  }
  ask(
    "Ордер будет деактивирован. Вы сможете активировать его повторно с помощью редактирования.",
    () => {
      closeEdit();
      setOrderVisibility(orderId, false);
    },
    null,
    "Скрыть",
  );
});
editForm.addEventListener("submit", (event) => {
  event.preventDefault();
  saveEdit();
});
editStrategy.addEventListener("change", () => {
  state.editChanges.market = true;
  applyStrategy(editStrategy.value);
});
for (const input of [editPrice, editQuantity, editRank]) {
  input.addEventListener("input", () => { state.editChanges.market = true; });
}
editPin.addEventListener("change", () => { state.editChanges.pin = true; });
editLink.addEventListener("change", confirmEditLink);
for (const [value, label] of STRATEGIES) {
  const option = document.createElement("option");
  option.value = value;
  option.textContent = label;
  editStrategy.appendChild(option);
}

for (const [value, label] of STRATEGIES) {
  const option = document.createElement("option");
  option.value = value;
  option.textContent = label;
  newStrategyEl.appendChild(option);
}

newOrderEl.addEventListener("click", openNewOrder);
newOrderClose.addEventListener("click", closeNewOrder);
newOrderCancel.addEventListener("click", closeNewOrder);
newOrderForm.addEventListener("submit", createOrder);
newStrategyEl.addEventListener("change", updateNewStrategy);
newRankEl.addEventListener("change", paintNewItemFields);
newLink.addEventListener("change", confirmNewLink);
newItemEl.addEventListener("input", () => {
  newItemEl.dataset.itemId = "";
  paintNewItemFields();
  showNewItemMatches();
});
newItemEl.addEventListener("focus", showNewItemMatches);
newItemEl.addEventListener("keydown", (event) => {
  const count = newItemList.children.length;
  if (!newItemList.hidden && count && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
    event.preventDefault();
    newItemActiveMatch = event.key === "ArrowDown"
      ? (newItemActiveMatch + 1) % count
      : newItemActiveMatch <= 0 ? count - 1 : newItemActiveMatch - 1;
    paintNewItemActiveMatch();
    return;
  }
  if (event.key === "Enter" && !newItemList.hidden && newItemActiveMatch >= 0) {
    event.preventDefault();
    newItemList.children[newItemActiveMatch].click();
  }
});
document.addEventListener("click", (event) => {
  if (event.target !== newItemEl && !newItemList.contains(event.target)) newItemList.hidden = true;
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !newOrderModal.hidden && newItemList.hidden) closeNewOrder();
});

function selectedNewItem() {
  return (state.createItems || []).find((item) => item.id === newItemEl.dataset.itemId) || null;
}

function newItemName(item) {
  return nameLang === "en" && item.nameEn ? item.nameEn : item.name;
}

function showNewItemMatches() {
  newItemActiveMatch = -1;
  newItemList.replaceChildren();
  const text = newItemEl.value.trim().toLocaleLowerCase("ru");
  if (!text || !state.createItems) {
    newItemList.hidden = true;
    return;
  }
  const matches = state.createItems.filter((item) =>
    `${item.name || ""}\n${item.nameEn || ""}`.toLocaleLowerCase("ru").includes(text)
  ).slice(0, 10);
  for (const item of matches) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "autocomplete-option";
    button.textContent = newItemName(item);
    button.title = nameLang === "en" ? item.name : item.nameEn;
    button.addEventListener("mousedown", (event) => event.preventDefault());
    button.addEventListener("click", () => {
      newItemEl.value = newItemName(item);
      newItemEl.dataset.itemId = item.id;
      newItemList.hidden = true;
      newRankEl.value = "0";
      newCyanEl.value = "0";
      newAmberEl.value = "0";
      paintNewItemFields();
      newItemEl.focus();
    });
    newItemList.appendChild(button);
  }
  newItemList.hidden = matches.length === 0;
}

function paintNewItemActiveMatch() {
  for (const [index, button] of [...newItemList.children].entries()) {
    button.classList.toggle("is-active", index === newItemActiveMatch);
    if (index === newItemActiveMatch) button.scrollIntoView({ block: "nearest" });
  }
}

function paintNewItemFields() {
  const item = selectedNewItem();
  const ranked = Number.isInteger(item?.maxRank);
  newRankLabel.hidden = !ranked;
  if (ranked) {
    newRankEl.max = String(item.maxRank);
  }
  newPerTradeLabel.hidden = !item?.perTradeAllowed;
  newPerTradeEl.required = !!item?.perTradeAllowed;
  const subtypes = item?.subtypes || [];
  newSubtypeLabel.hidden = subtypes.length === 0;
  newSubtypeEl.replaceChildren();
  for (const subtype of subtypes) {
    const option = document.createElement("option");
    option.value = subtype;
    option.textContent = subtype;
    newSubtypeEl.appendChild(option);
  }
  newStarsEl.hidden = !item?.sculpture;
  const canLink = Boolean(item?.mod && item.maxRank > 0 && countInput(newRankEl.value, 0) === 0);
  newLinkLabel.hidden = !canLink;
  if (!canLink) newLink.checked = false;
  updateCreateSubmit();
}

function updateNewStrategy() {
  const auto = newStrategyEl.value !== "manual";
  newPriceEl.disabled = auto;
  newAutoHint.hidden = !auto;
}

function updateCreateSubmit() {
  newOrderSubmit.disabled = state.creating || !selectedNewItem();
}

function fillNewGroups() {
  newGroupIdEl.replaceChildren();
  const root = document.createElement("option");
  root.value = "";
  root.textContent = "Вне групп";
  newGroupIdEl.appendChild(root);
  const groups = state.board?.groups || [];
  const walked = new Set();
  function walk(parentId, depth) {
    for (const group of groups.filter((item) => (item.parentId || "") === parentId)) {
      if (walked.has(group.id)) continue;
      walked.add(group.id);
      const option = document.createElement("option");
      option.value = group.id;
      option.textContent = `${" ".repeat(depth * 2)}${group.name}`;
      newGroupIdEl.appendChild(option);
      walk(group.id, depth + 1);
    }
  }
  walk("", 0);
}

function readNewOrderDefaults() {
  const fallback = { strategy: "manual", groupId: "" };
  try {
    const stored = JSON.parse(sessionStorage.getItem(NEW_ORDER_DEFAULTS_KEY) || "null");
    if (!stored || !STRATEGIES.some(([value]) => value === stored.strategy) || typeof stored.groupId !== "string") {
      return fallback;
    }
    return { strategy: stored.strategy, groupId: stored.groupId };
  } catch {
    return fallback;
  }
}

async function loadNewItems() {
  if (state.createItems) return state.createItems;
  if (!createItemsPromise) {
    createItemsPromise = fetch("/api/trade/items").then(async (response) => {
      if (response.status === 401) {
        state.me = { kind: "guest" };
        closeNewOrder();
        render(true);
        return null;
      }
      const payload = await response.json();
      if (payload.error) throw new Error(payload.error);
      state.createItems = payload.items || [];
      return state.createItems;
    }).catch((error) => {
      createItemsPromise = null;
      throw error;
    });
  }
  return createItemsPromise;
}

async function openNewOrder() {
  if (!state.me || state.me.kind !== "user") return;
  newOrderForm.reset();
  newItemEl.dataset.itemId = "";
  newItemEl.disabled = true;
  newItemEl.placeholder = "Загрузка каталога…";
  const defaults = readNewOrderDefaults();
  newStrategyEl.value = defaults.strategy;
  updateNewStrategy();
  fillNewGroups();
  newGroupIdEl.value = defaults.groupId;
  paintNewItemFields();
  showNewOrderError("");
  animateNewOrder(true);
  try {
    await loadNewItems();
    newItemEl.disabled = false;
    newItemEl.placeholder = "Начните вводить название";
    if (!newOrderModal.hidden) newItemEl.focus();
  } catch (error) {
    newItemEl.placeholder = "Каталог недоступен";
    showNewOrderError(error.message || "Не удалось загрузить каталог.");
  }
}

function closeNewOrder() {
  if (state.creating || newOrderModal.hidden || newOrderModal.classList.contains("is-closing")) return;
  newItemList.hidden = true;
  showNewOrderError("");
  animateNewOrder(false);
}

function animateNewOrder(open) {
  if (newOrderMotion) {
    for (const animation of newOrderMotion) animation.cancel();
    newOrderMotion = null;
  }
  newOrderModal.classList.remove("is-closing");
  if (open) newOrderModal.hidden = false;
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (reducedMotion || typeof newOrderModal.animate !== "function") {
    newOrderModal.hidden = !open;
    return;
  }
  const duration = open ? 180 : 140;
  const animations = [
    newOrderModal.animate(
      open ? [{ opacity: 0 }, { opacity: 1 }] : [{ opacity: 1 }, { opacity: 0 }],
      { duration, easing: "ease-out", fill: open ? "none" : "forwards" },
    ),
    newOrderForm.animate(
      open
        ? [{ opacity: 0, transform: "translateY(12px) scale(0.97)" }, { opacity: 1, transform: "translateY(0) scale(1)" }]
        : [{ opacity: 1, transform: "translateY(0) scale(1)" }, { opacity: 0, transform: "translateY(12px) scale(0.97)" }],
      { duration, easing: open ? "cubic-bezier(0.16, 1, 0.3, 1)" : "ease-in", fill: open ? "none" : "forwards" },
    ),
  ];
  newOrderMotion = animations;
  if (!open) newOrderModal.classList.add("is-closing");
  animations[0].onfinish = () => {
    if (newOrderMotion !== animations) return;
    newOrderMotion = null;
    for (const animation of animations) animation.cancel();
    newOrderModal.hidden = !open;
    newOrderModal.classList.remove("is-closing");
  };
}

function showNewOrderError(text) {
  newOrderError.hidden = !text;
  newOrderError.textContent = text;
}

async function createOrder(event) {
  event.preventDefault();
  if (state.creating) return;
  const item = selectedNewItem();
  if (!item) {
    showNewOrderError("Выберите предмет из подсказок.");
    return;
  }
  const strategy = newStrategyEl.value;
  const price = strategy === "manual" ? countInput(newPriceEl.value, 1) : null;
  const quantity = countInput(newQuantityEl.value, 1);
  const perTrade = item.perTradeAllowed ? countInput(newPerTradeEl.value, 1) : null;
  if ((strategy === "manual" && price == null) || quantity == null) {
    showNewOrderError("Цена и количество — целые числа от 1.");
    return;
  }
  if (item.perTradeAllowed && (perTrade == null || perTrade > 6 || quantity % perTrade !== 0)) {
    showNewOrderError("За одну сделку — целое число от 1 до 6, на которое делится общее количество.");
    return;
  }
  const body = {
    itemId: item.id,
    price,
    quantity,
    strategy,
    groupId: newGroupIdEl.value,
    pinned: newPin.checked,
    linked: newLink.checked,
  };
  if (item.perTradeAllowed) body.perTrade = perTrade;
  if (Number.isInteger(item.maxRank)) {
    const rank = countInput(newRankEl.value, 0);
    if (rank == null || rank > item.maxRank) {
      showNewOrderError(`Ранг — целое число от 0 до ${item.maxRank}.`);
      return;
    }
    body.rank = rank;
  }
  if (item.subtypes.length) body.subtype = newSubtypeEl.value;
  if (item.sculpture) {
    const cyanStars = countInput(newCyanEl.value, 0);
    const amberStars = countInput(newAmberEl.value, 0);
    if (cyanStars == null || cyanStars > 3 || amberStars == null || amberStars > 2) {
      showNewOrderError("У скульптуры: циановых звёзд 0–3, янтарных 0–2.");
      return;
    }
    body.cyanStars = cyanStars;
    body.amberStars = amberStars;
  }
  state.creating = true;
  updateCreateSubmit();
  showNewOrderError("");
  try {
    const payload = await post("/api/trade/create", body);
    if (!payload) return;
    state.board = payload;
    if (payload.error) {
      showNewOrderError(payload.error);
      return;
    }
    try {
      sessionStorage.setItem(NEW_ORDER_DEFAULTS_KEY, JSON.stringify({ strategy, groupId: body.groupId }));
    } catch {}
    state.creating = false;
    closeNewOrder();
    reveal(body.groupId, payload.groups || []);
    render(true);
  } catch {
    showNewOrderError("Не удалось связаться с сервером. Проверьте ордер на маркете перед повторной попыткой.");
  } finally {
    state.creating = false;
    updateCreateSubmit();
  }
}

async function post(url, body) {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (response.status === 401) {
    state.me = { kind: "guest" };
    render(true);
    return null;
  }
  return response.json();
}

async function saveStrategy(id, strategy) {
  const payload = await post("/api/trade/strategy", { id, strategy });
  if (!payload) return;
  state.board = payload;
  render(true);
}

async function saveGroupStrategy(id, strategy) {
  const payload = await post("/api/trade/group/strategy", { id, strategy });
  if (!payload) return;
  state.board = payload;
  render(true);
}

async function createGroup(parentId) {
  const payload = await post("/api/trade/group", { name: "Новая группа", parentId });
  if (!payload) return;
  state.board = payload;
  reveal(payload.createdId || "", payload.groups || []);
  state.focusGroup = payload.createdId || "";
  render(true);
}

function startRename(id) {
  renamingId = id;
  render(true);
  const input = rowsEl.querySelector(`[data-rename="${CSS.escape(id)}"]`);
  if (input) {
    input.focus();
    input.select();
  }
}

function commitRename() {
  const id = renamingId;
  const input = rowsEl.querySelector(`[data-rename="${CSS.escape(id)}"]`);
  renamingId = "";
  const group = (state.board?.groups || []).find((item) => item.id === id);
  const title = input ? input.value.trim() : "";
  if (group && title && title !== group.name) {
    renameGroup(id, title);
  } else {
    render(true);
  }
}

function cancelRename() {
  renamingId = "";
  render(true);
}

/* Клик вне редактируемого названия применяет переименование. */
document.addEventListener("mousedown", (event) => {
  if (!renamingId) return;
  if (event.target.closest(`[data-rename="${CSS.escape(renamingId)}"]`)) return;
  if (event.target.closest(".row-actions") && event.target.closest("tr")?.dataset.groupId === renamingId) return;
  commitRename();
});

async function renameGroup(id, name) {
  const payload = await post("/api/trade/group/rename", { id, name });
  if (!payload) return;
  state.board = payload;
  render(true);
}

async function deleteGroup(id) {
  const payload = await post("/api/trade/group/delete", { id });
  if (!payload) return;
  state.board = payload;
  render(true);
}

async function moveOrder(orderId, groupId) {
  const payload = await post("/api/trade/group/move", { orderId, groupId });
  if (!payload) return;
  state.board = payload;
  if (groupId) reveal(groupId, payload.groups || []);
  render(true);
}

async function tick() {
  if (!state.me) {
    const me = await fetch("/api/me");
    if (me.status === 401) {
      statusEl.textContent = "Нужен вход";
      gateEl.hidden = false;
      location.href = "/login";
      return;
    }
    state.me = await me.json();
  }
  if (state.me.kind !== "user") {
    render();
    return;
  }
  const hidden = document.visibilityState === "hidden";
  const response = await fetch(hidden ? "/api/trade" : "/api/trade/watch", {
    method: hidden ? "GET" : "POST",
  });
  if (response.status === 401) {
    state.me = { kind: "guest" };
    render();
    return;
  }
  state.board = await response.json();
  render();
}

function render(force) {
  const user = state.me && state.me.kind === "user";
  clearSkeletons(rowsEl);
  gateEl.hidden = user;
  newGroupEl.disabled = !user;
  newOrderEl.disabled = !user;
  buyOpenEl.disabled = !user;
  baronOpenEl.disabled = !user;
  const board = state.board;
  errorEl.hidden = !board?.error;
  errorEl.textContent = board?.error || "";
  const enabled = Boolean(board?.enabled);
  const rows = (board?.rows || []).filter((row) => row.type === "sell").filter(matchesQuery);
  const groups = board?.groups || [];
  statusEl.textContent = user
    ? `${enabled ? "Цены обновляются" : "Ведение выключено"} · ордеров ${countFormat.format(rows.length)}`
    : "Нужен вход";
  const reprice = board?.reprice;
  const done = reprice?.done || 0;
  const total = reprice?.total || 0;
  repriceEl.hidden = !user || !total || done >= total;
  if (!repriceEl.hidden) {
    repriceFillEl.style.width = `${total ? Math.round((done / total) * 100) : 0}%`;
    repriceNoteEl.textContent = `переоценка ${done}/${total}`;
  }
  emptyEl.hidden = !user || rows.length !== 0 || groups.length !== 0;
  emptyEl.textContent = query ? "Ничего не найдено." : "Ордеров продажи нет.";
  if (!user) return;
  if (!force && busy()) return;
  rowsEl.replaceChildren();
  const byParent = new Map();
  for (const group of groups) {
    const key = group.parentId || "";
    if (!byParent.has(key)) byParent.set(key, []);
    byParent.get(key).push(group);
  }
  for (const list of byParent.values()) {
    list.sort((left, right) => left.position - right.position || left.name.localeCompare(right.name, "ru"));
  }
  const orders = new Map();
  for (const row of rows) {
    const key = row.groupId || "";
    if (!orders.has(key)) orders.set(key, []);
    orders.get(key).push(row);
  }
  placeRows(orders.get("") || [], 0, false);
  function walk(parentId, depth, collapsed) {
    for (const group of byParent.get(parentId) || []) {
      if (query && !ordersInSubtree(rows, groups, group.id).length) continue;
      const header = renderGroup(group, depth, rows, byParent);
      if (collapsed) header.classList.add("is-collapsed");
      rowsEl.appendChild(header);
      const hideChildren = !query && (collapsed || folded.has(group.id));
      placeRows(orders.get(group.id) || [], depth + 1, hideChildren);
      walk(group.id, depth + 1, hideChildren);
    }
  }
  walk("", 0);
  if (state.focusGroup) {
    const id = state.focusGroup;
    state.focusGroup = "";
    startRename(id);
  }
}

function childrenOf(groups, parentId) {
  return groups.filter((group) => (group.parentId || "") === parentId);
}

function ordersInSubtree(rows, groups, groupId) {
  if (!groupId) return rows.filter((row) => !row.groupId);
  const ids = new Set([groupId]);
  const stack = [groupId];
  while (stack.length) {
    const current = stack.pop();
    for (const child of childrenOf(groups, current)) {
      if (!ids.has(child.id)) {
        ids.add(child.id);
        stack.push(child.id);
      }
    }
  }
  return rows.filter((row) => ids.has(row.groupId));
}

function strategyOf(list) {
  if (!list.length) return "";
  const first = list[0].strategy;
  return list.every((row) => row.strategy === first) ? first : "mixed";
}

function renderGroup(group, depth, rows, byParent) {
  const tr = document.createElement("tr");
  tr.className = "is-group";
  tr.dataset.groupId = group.id;
  tr.dataset.depth = String(depth);
  const name = document.createElement("td");
  const line = document.createElement("div");
  line.className = "tree";
  line.style.setProperty("--depth", String(depth));
  const open = !folded.has(group.id);
  line.appendChild(foldButton(group.id, open));
  const groups = groupList(byParent);
  const tally = document.createElement("span");
  tally.className = "group-count";
  tally.textContent = `(${countFormat.format(ordersInSubtree(rows, groups, group.id).length)})`;
  line.appendChild(tally);
  if (renamingId === group.id) {
    const input = document.createElement("input");
    input.className = "group-name";
    input.value = group.name;
    input.setAttribute("aria-label", "Название группы");
    input.dataset.rename = group.id;
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        commitRename();
      }
      if (event.key === "Escape") {
        event.preventDefault();
        cancelRename();
      }
    });
    line.appendChild(input);
  } else {
    const title = document.createElement("span");
    title.className = "group-title";
    title.textContent = group.name;
    line.appendChild(title);
  }
  name.appendChild(line);
  const tools = document.createElement("td");
  tools.className = "actions";
  const box = document.createElement("span");
  box.className = "row-actions";
  if (renamingId === group.id) {
    const save = glyphButton("Сохранить название", checkIcon(), () => commitRename());
    box.appendChild(save);
  } else {
    const pencil = glyphButton("Переименовать", pencilIcon(), () => startRename(group.id));
    const nested = glyphButton("Подгруппа", plusIcon(), () => createGroup(group.id));
    const remove = glyphButton("Удалить", crossIcon(), () => deleteGroup(group.id));
    box.append(pencil, nested, remove);
  }
  tools.appendChild(box);
  const covered = ordersInSubtree(rows, groups, group.id);
  tr.append(name, tools, blank(), blank(), strategyCell(group.id, group.name, covered, childrenOf(groups, group.id).length > 0));
  tr.addEventListener("click", (event) => {
    if (event.target.closest("input, button, select")) return;
    toggleFold(group.id);
  });
  bindDrop(tr, group.id);
  return tr;
}

function glyphButton(label, svg, onClick) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "group-icon";
  button.title = label;
  button.setAttribute("aria-label", label);
  button.innerHTML = svg;
  button.addEventListener("click", (event) => {
    event.preventDefault();
    event.stopPropagation();
    onClick();
  });
  return button;
}

function plusIcon() {
  return '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 3v10M3 8h10" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>';
}

function pencilIcon() {
  return '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M11.5 2.7a1.4 1.4 0 0 1 2 2L6.4 11.8 3.6 12.4l.6-2.8L11.5 2.7Z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/></svg>';
}

function checkIcon() {
  return '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 8.5l3.2 3.2L13 4.5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>';
}

function crossIcon() {
  return '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 4l8 8M12 4 4 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>';
}

function groupList(byParent) {
  const groups = [];
  for (const list of byParent.values()) groups.push(...list);
  return groups;
}

function toggleFold(id) {
  if (state.folding) return;
  const opening = folded.has(id);
  if (!opening) {
    const rows = descendantRows(id).filter((row) => !row.classList.contains("is-collapsed"));
    if (!rows.length || prefersReducedMotion()) {
      folded.add(id);
      rememberFold();
      render(true);
      return;
    }
    state.folding = true;
    slideRows(rows, false, () => {
      folded.add(id);
      rememberFold();
      state.folding = false;
      render(true);
    });
    return;
  }
  folded.delete(id);
  rememberFold();
  render(true);
  const rows = descendantRows(id).filter((row) => !row.classList.contains("is-collapsed"));
  if (!rows.length || prefersReducedMotion()) return;
  state.folding = true;
  slideRows(rows, true, () => {
    state.folding = false;
    render(true);
  });
}

function rememberFold() {
  localStorage.setItem(FOLD_KEY, JSON.stringify([...folded]));
}

function prefersReducedMotion() {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function descendantRows(groupId) {
  const header = rowsEl.querySelector(`tr.is-group[data-group-id="${CSS.escape(groupId)}"]`);
  if (!header) return [];
  const depth = Number(header.dataset.depth);
  const rows = [];
  let next = header.nextElementSibling;
  while (next) {
    if (next.classList.contains("is-group") && Number(next.dataset.depth) <= depth) break;
    rows.push(next);
    next = next.nextElementSibling;
  }
  return rows;
}

function slideRows(rows, opening, done) {
  const releaseWidth = holdTableWidth();
  const clips = rows.map((tr) => {
    const style = getComputedStyle(tr.firstElementChild);
    const nodes = [];
    for (const td of tr.children) {
      const box = getComputedStyle(td);
      nodes.push({
        el: td,
        max: tr.getBoundingClientRect().height,
        pad: style.paddingTop,
        border: style.borderBottomWidth,
        borderColor: box.borderBottomColor,
        line: style.lineHeight,
        cell: true,
      });
    }
    for (const el of tr.querySelectorAll("td *")) {
      const height = el.getBoundingClientRect().height;
      if (height <= 0) continue;
      const box = getComputedStyle(el);
      nodes.push({
        el,
        max: height,
        cell: false,
        pad: box.paddingTop,
        padBottom: box.paddingBottom,
        border: box.borderTopWidth,
        borderBottom: box.borderBottomWidth,
        width: el.tagName === "SELECT" ? el.getBoundingClientRect().width : 0,
      });
    }
    return nodes;
  });
  applyFold(clips, opening ? 0 : 1, false);
  void rowsEl.offsetHeight;
  applyFold(clips, opening ? 1 : 0, true);
  window.setTimeout(() => {
    for (const nodes of clips) {
      const row = nodes[0].el.parentElement;
      row.style.opacity = "";
      row.style.transition = "";
      for (const node of nodes) {
        node.el.style.height = "";
        node.el.style.maxHeight = "";
        node.el.style.minHeight = "";
        node.el.style.overflow = "";
        node.el.style.transition = "";
        node.el.style.paddingTop = "";
        node.el.style.paddingBottom = "";
        node.el.style.marginTop = "";
        node.el.style.marginBottom = "";
        node.el.style.borderTopWidth = "";
        node.el.style.borderBottomWidth = "";
        node.el.style.borderBottomColor = "";
        node.el.style.lineHeight = "";
        node.el.style.fontSize = "";
        node.el.style.width = "";
        node.el.style.boxSizing = "";
      }
    }
    releaseWidth();
    done();
  }, 210);
}

function holdTableWidth() {
  const table = rowsEl.closest("table");
  const head = table.tHead.rows[0];
  const widths = [...head.cells].map((cell) => cell.getBoundingClientRect().width);
  table.style.tableLayout = "fixed";
  table.style.width = `${table.getBoundingClientRect().width}px`;
  [...head.cells].forEach((cell, index) => {
    cell.style.width = `${widths[index]}px`;
  });
  return () => {
    table.style.tableLayout = "";
    table.style.width = "";
    [...head.cells].forEach((cell) => {
      cell.style.width = "";
    });
  };
}

function applyFold(clips, ratio, animate) {
  const transition = animate
    ? "height 180ms ease, max-height 180ms ease, padding 180ms ease, margin 180ms ease, border-width 180ms ease, border-color 180ms ease, line-height 180ms ease"
    : "none";
  for (const nodes of clips) {
    const row = nodes[0].el.parentElement;
    row.style.transition = animate ? "opacity 180ms ease" : "none";
    row.style.opacity = String(ratio);
    for (const node of nodes) {
      node.el.style.transition = transition;
      node.el.style.overflow = "hidden";
      node.el.style.minHeight = "0";
      node.el.style.height = `${node.max * ratio}px`;
      node.el.style.maxHeight = `${node.max * ratio}px`;
      node.el.style.paddingTop = ratio ? node.pad : "0px";
      node.el.style.paddingBottom = ratio ? (node.padBottom || node.pad) : "0px";
      if (node.cell) {
        node.el.style.borderBottomWidth = ratio ? node.border : "0px";
        node.el.style.borderBottomColor = ratio ? node.borderColor : "transparent";
      } else {
        node.el.style.borderTopWidth = ratio ? (node.border || "0px") : "0px";
        node.el.style.borderBottomWidth = ratio ? (node.borderBottom || "0px") : "0px";
        node.el.style.marginTop = ratio ? "" : "0px";
        node.el.style.marginBottom = ratio ? "" : "0px";
        if (node.width) {
          node.el.style.boxSizing = "border-box";
          node.el.style.width = `${node.width}px`;
        }
        continue;
      }
      node.el.style.lineHeight = ratio ? node.line : "0px";
    }
  }
}

function foldButton(id, open) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "fold";
  button.textContent = open ? "▾" : "▸";
  button.setAttribute("aria-expanded", open ? "true" : "false");
  button.setAttribute("aria-label", open ? "Свернуть" : "Развернуть");
  button.addEventListener("click", () => toggleFold(id));
  return button;
}

function strategyCell(groupId, groupName, covered, nested) {
  const td = document.createElement("td");
  const select = document.createElement("select");
  select.className = "strategy";
  const current = strategyOf(covered);
  if (!covered.length) {
    select.disabled = true;
    select.title = "В группе пока нет ордеров";
  }
  if (current === "mixed") {
    const mixed = document.createElement("option");
    mixed.value = "mixed";
    mixed.textContent = "Разные";
    mixed.selected = true;
    select.appendChild(mixed);
  }
  for (const [value, label] of STRATEGIES) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    option.selected = current !== "mixed" && (current || "manual") === value;
    select.appendChild(option);
  }
  select.dataset.current = current || "manual";
  select.addEventListener("change", () => {
    const next = select.value;
    if (!next || next === "mixed" || next === select.dataset.current) return;
    const label = STRATEGIES.find((item) => item[0] === next)[1];
    const nestedText = nested ? " Ордера во вложенных группах тоже." : "";
    ask(
      `Для всех ордеров группы «${groupName}» будет установлена стратегия «${label}».${nestedText}`,
      () => saveGroupStrategy(groupId, next),
      () => {
        select.value = select.dataset.current;
      },
    );
  });
  td.appendChild(select);
  return td;
}

function placeRows(list, depth, collapsed) {
  const arranged = arrange(list);
  arranged.forEach((row, index) => {
    const prev = arranged[index - 1];
    const next = arranged[index + 1];
    let edge = "";
    if (row.linkId && next && next.id === row.linkId) edge = "top";
    else if (row.linkId && prev && prev.id === row.linkId) edge = "bottom";
    const tr = renderRow(row, depth, edge);
    if (collapsed) tr.classList.add("is-collapsed");
    rowsEl.appendChild(tr);
  });
}

function arrange(list) {
  const byId = new Map(list.map((row) => [row.id, row]));
  const used = new Set();
  const out = [];
  for (const row of list) {
    if (used.has(row.id)) continue;
    const peer = row.linkId && byId.get(row.linkId);
    if (peer && !used.has(peer.id)) {
      const pair = [row, peer].sort((left, right) => (left.rank ?? 0) - (right.rank ?? 0));
      out.push(...pair);
      used.add(row.id);
      used.add(peer.id);
    } else {
      out.push(row);
      used.add(row.id);
    }
  }
  return out;
}

function renderRow(row, depth, edge) {
  const tr = document.createElement("tr");
  tr.dataset.depth = String(depth);
  if (row.completed) tr.classList.add("is-completed");
  if (edge) tr.classList.add(edge === "top" ? "is-link-top" : "is-link-bottom");
  const name = document.createElement("td");
  const wrap = document.createElement("div");
  wrap.className = "name tree";
  wrap.style.setProperty("--depth", String(depth));
  if (edge) {
    const rail = document.createElement("span");
    rail.className = "link-rail";
    rail.setAttribute("aria-hidden", "true");
    wrap.appendChild(rail);
  }
  const link = document.createElement("a");
  link.href = row.slug ? `https://warframe.market/items/${row.slug}` : "#";
  link.target = "_blank";
  link.rel = "noopener";
  link.textContent = displayName(row);
  if (row.thumb) {
    const img = document.createElement("img");
    img.className = "item-thumb";
    img.src = row.thumb;
    img.alt = "";
    img.draggable = false;
    img.loading = "lazy";
    img.decoding = "async";
    wrap.appendChild(img);
  }
  wrap.appendChild(link);
  if (row.variant) {
    const variant = document.createElement("span");
    variant.className = "rank";
    variant.textContent = row.variant;
    wrap.appendChild(variant);
  }
  if (row.completed) {
    const pinned = document.createElement("span");
    pinned.className = "rank pinned-label";
    pinned.textContent = "закреплено";
    wrap.appendChild(pinned);
  } else if (!row.visible) {
    const hidden = document.createElement("span");
    hidden.className = "rank";
    hidden.textContent = row.held === "price"
      ? "отложен, ждёт цену"
      : row.held === "presence"
        ? "отложен"
        : "скрыт";
    wrap.appendChild(hidden);
  }
  name.appendChild(wrap);
  const actions = document.createElement("td");
  actions.className = "actions";
  actions.appendChild(rowActions(row));
  const select = document.createElement("select");
  select.className = "strategy";
  for (const [value, label] of STRATEGIES) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    option.selected = row.strategy === value;
    select.appendChild(option);
  }
  select.disabled = Boolean(row.completed);
  select.addEventListener("change", () => saveStrategy(row.id, select.value));
  const strategy = document.createElement("td");
  strategy.appendChild(select);
  const price = textCell(row.pricePending ? "?" : amount(row.price));
  if (row.pricePending) {
    price.className = "price-pending";
    price.title = "Цена будет рассчитана автоматически";
  }
  tr.append(
    name,
    actions,
    price,
    textCell(amount(row.quantity)),
    strategy,
  );
  if (!row.completed) bindOrderDrag(tr, row.id, row.linkId || "");
  bindDrop(tr, row.groupId || "");
  return tr;
}

function rowActions(row) {
  const box = document.createElement("span");
  box.className = "row-actions";
  if (row.completed) {
    const repeat = iconButton("Выставить снова", plusIcon(), () => repeatOrder(row));
    repeat.title = "Выставить снова в количестве 1";
    box.appendChild(repeat);
    return box;
  }
  const sold = iconButton("Продать", soldIcon(), () => sellOrder(row.id));
  const edit = iconButton("Изменить", pencilIcon(), () => openEdit(row));
  box.append(sold, edit);
  return box;
}

async function sellOrder(id) {
  await postAction("/api/trade/sold", id);
}

async function repeatOrder(row) {
  const payload = await post("/api/trade/repeat", {
    id: row.id,
    price: row.price,
    quantity: 1,
    strategy: row.strategy,
  });
  if (!payload) return;
  state.board = payload;
  render(true);
}

async function postAction(url, id, closeEditor) {
  const payload = await post(url, { id });
  if (!payload) return;
  state.board = payload;
  if (payload.error) {
    showEditError(payload.error);
    return;
  }
  if (closeEditor) closeEdit();
  render(true);
}

async function setOrderVisibility(orderId, visible) {
  try {
    const payload = await post("/api/trade/visibility", { id: orderId, visible });
    if (!payload) return;
    state.board = payload;
  } catch {
    state.board = {
      ...(state.board || {}),
      error: "Не удалось связаться с сервером. Проверьте состояние ордера на маркете.",
    };
  }
  render(true);
}

function openEdit(row) {
  state.editing = row.id;
  state.editChanges = { market: false, pin: false, link: false };
  editName.textContent = row.name;
  const picture = row.icon || row.thumb || "";
  editImage.hidden = !picture;
  editImage.src = picture;
  state.typedPrice = row.pricePending || row.price == null ? "" : String(row.price);
  editQuantity.value = row.quantity == null ? "" : String(row.quantity);
  editStrategy.value = row.strategy || "manual";
  applyStrategy(editStrategy.value);
  editPinLabel.hidden = false;
  editPin.checked = Boolean(row.pinned);
  editLink.checked = Boolean(row.linkId);
  editLink.dataset.linked = row.linkId ? "1" : "0";
  editLinkLabel.hidden = !(row.linkId || (row.mod && row.rank === 0 && row.maxRank > 0));
  editVisibility.dataset.visible = row.visible ? "1" : "0";
  editVisibility.textContent = row.visible ? "Скрыть ордер" : "Показать ордер";
  editDelete.textContent = "Удалить ордер";
  editSubmit.textContent = "Применить изменения";
  const ranked = Number.isInteger(row.rank) && Number.isInteger(row.maxRank);
  editRankLabel.hidden = !ranked;
  editRankHint.hidden = !ranked;
  if (ranked) {
    editRank.value = String(row.rank);
    editRankHint.textContent = `От 0 до ${countFormat.format(row.maxRank)}.`;
  }
  showEditError("");
  editEl.hidden = false;
  editQuantity.focus();
}

function applyStrategy(strategy) {
  editPriceLabel.hidden = strategy !== "manual";
  editPrice.value = strategy === "manual" ? state.typedPrice : "";
}

function closeEdit() {
  state.editing = "";
  state.editChanges = { market: false, pin: false, link: false };
  editEl.hidden = true;
  showEditError("");
}

function showEditError(text) {
  editError.hidden = !text;
  editError.textContent = text;
}

async function saveEdit() {
  if (!state.editing) return;
  const changes = state.editChanges;
  if (!changes.market && !changes.pin && !changes.link) {
    closeEdit();
    return;
  }
  let body = null;
  if (changes.market) {
    const strategy = editStrategy.value;
    const price = strategy === "manual" ? countInput(editPrice.value, 1) : null;
    const quantity = countInput(editQuantity.value, 1);
    if ((strategy === "manual" && price == null) || quantity == null) {
      showEditError("Цена и количество — целые числа от 1.");
      return;
    }
    body = { id: state.editing, price, quantity, strategy, pinned: editPin.checked };
    if (!editRankLabel.hidden) {
      const rank = countInput(editRank.value, 0);
      if (rank == null) {
        showEditError("Ранг — целое число от нуля.");
        return;
      }
      body.rank = rank;
    }
  }

  editSubmit.disabled = true;
  showEditError("");
  try {
    let payload;
    if (changes.market) {
      payload = await post("/api/trade/edit", body);
    } else if (changes.pin) {
      payload = await post("/api/trade/pin", { id: state.editing, pinned: editPin.checked });
    }
    if (payload) {
      state.board = payload;
      if (payload.error) {
        showEditError(payload.error);
        return;
      }
      if (changes.market) {
        changes.market = false;
        changes.pin = false;
      } else if (changes.pin) {
        changes.pin = false;
      }
      render(true);
    } else if (changes.market || changes.pin) {
      return;
    }
    if (changes.link) {
      payload = await post(editLink.checked ? "/api/trade/link" : "/api/trade/unlink", { id: state.editing });
      if (!payload) return;
      state.board = payload;
      if (payload.error) {
        showEditError(payload.error);
        render(true);
        return;
      }
    }
    closeEdit();
    render(true);
  } catch {
    showEditError("Не удалось связаться с сервером. Проверьте ордер на маркете перед повторной попыткой.");
  } finally {
    editSubmit.disabled = false;
  }
}

function countInput(value, minimum) {
  const text = String(value).trim();
  if (!/^\d+$/.test(text)) return null;
  const number = Number(text);
  return number >= minimum ? number : null;
}

function iconButton(label, svg, onClick) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "icon-btn";
  button.title = label;
  button.setAttribute("aria-label", label);
  button.innerHTML = svg;
  button.addEventListener("click", (event) => {
    event.preventDefault();
    event.stopPropagation();
    onClick();
  });
  return button;
}

function soldIcon() {
  return '<img class="tradable-icon" src="/marks/tradable.png" alt="" aria-hidden="true">';
}

function pencilIcon() {
  return '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M9.2 3.2 12.8 6.8 6 13.6H2.4V10z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><path d="M8.2 4.2 11.8 7.8" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>';
}

function bindOrderDrag(tr, orderId, linkId) {
  tr.draggable = true;
  tr.dataset.orderId = orderId;
  if (linkId) tr.dataset.linkId = linkId;
  tr.addEventListener("dragstart", (event) => {
    if (event.target.closest("select, button, input")) {
      event.preventDefault();
      return;
    }
    state.dragging = orderId;
    event.dataTransfer.setData("text/plain", orderId);
    event.dataTransfer.effectAllowed = "move";
    tr.classList.add("is-dragging");
    const peerId = tr.dataset.linkId;
    if (peerId) document.querySelector(`tr[data-order-id="${CSS.escape(peerId)}"]`)?.classList.add("is-dragging");
    showRootDrop();
  });
  tr.addEventListener("dragend", () => finishDrag());
}

function bindDrop(tr, groupId) {
  tr.addEventListener("dragover", (event) => {
    if (!state.dragging || state.dragging === tr.dataset.orderId) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
    document.querySelectorAll(".is-drop").forEach((item) => item.classList.remove("is-drop"));
    tr.classList.add("is-drop");
  });
  tr.addEventListener("drop", (event) => {
    event.preventDefault();
    event.stopPropagation();
    const orderId = state.dragging;
    finishDrag();
    if (!orderId) return;
    const rows = state.board?.rows || [];
    const current = rows.find((item) => item.id === orderId);
    const peer = current?.linkId ? rows.find((item) => item.id === current.linkId) : null;
    const here = current?.groupId || "";
    const peerHere = peer ? peer.groupId || "" : here;
    if (here === groupId && peerHere === groupId) return;
    moveOrder(orderId, groupId);
  });
}

function showRootDrop() {
  if (document.querySelector("#drop-root")) return;
  const tr = document.createElement("tr");
  tr.id = "drop-root";
  tr.className = "drop-root";
  const cell = document.createElement("td");
  cell.colSpan = 5;
  cell.textContent = "Вне групп";
  tr.appendChild(cell);
  bindDrop(tr, "");
  rowsEl.prepend(tr);
}

function finishDrag() {
  state.dragging = "";
  document.querySelectorAll(".is-dragging, .is-drop").forEach((item) => {
    item.classList.remove("is-dragging", "is-drop");
  });
  document.querySelector("#drop-root")?.remove();
}

function blank() {
  return document.createElement("td");
}

function amount(value) {
  return value == null || value === "" ? "—" : countFormat.format(value);
}

function textCell(text) {
  const td = document.createElement("td");
  td.textContent = text;
  return td;
}

tick();
setInterval(tick, 2000);
