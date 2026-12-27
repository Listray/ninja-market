const baronModal = document.querySelector("#baron");
const baronOpenButton = document.querySelector("#baron-open");
const baronCloseButton = document.querySelector("#baron-close");
const baronError = document.querySelector("#baron-error");
const baronSeparate = document.querySelector("#baron-separate");
const baronRatio = document.querySelector("#baron-ratio");
const baronMinPrice = document.querySelector("#baron-min-price");
const baronCombinedSettings = document.querySelector("#baron-combined-settings");
const baronSplitSettings = document.querySelector("#baron-split-settings");
const baronSettingsNext = document.querySelector("#baron-settings-next");
const baronItemInput = document.querySelector("#baron-item-input");
const baronItemMatches = document.querySelector("#baron-item-matches");
const baronItemList = document.querySelector("#baron-item-list");
const baronItemsEmpty = document.querySelector("#baron-items-empty");
const baronItemsNext = document.querySelector("#baron-items-next");
const baronSaleList = document.querySelector("#baron-sale-list");
const baronSaleEmpty = document.querySelector("#baron-sale-empty");
const baronStrategy = document.querySelector("#baron-strategy");
const baronGroup = document.querySelector("#baron-group");
const baronSaleOptions = document.querySelector("#baron-sale-options");
const baronPublish = document.querySelector("#baron-publish");
const baronPublishStatus = document.querySelector("#baron-publish-status");
const baronResultList = document.querySelector("#baron-result-list");
const baronResultEmpty = document.querySelector("#baron-result-empty");
const baronCreatedTitle = document.querySelector("#baron-created-title");
const baronCreatedList = document.querySelector("#baron-created-list");
const baronFailedTitle = document.querySelector("#baron-failed-title");
const baronFailedList = document.querySelector("#baron-failed-list");
const baronNumber = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });

const baronState = {
  screen: "settings",
  separate: false,
  groupId: "",
  appliedSettings: null,
  items: [],
  catalog: null,
  catalogPromise: null,
  selectedItemId: "",
  task: null,
  resultLoading: false,
};
let baronActiveMatch = -1;

async function baronApi(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  const response = await fetch(path, options);
  const payload = await response.json();
  if (!response.ok || payload.error) throw new Error(payload.error || "Не удалось выполнить запрос");
  return payload;
}

function baronShowError(message) {
  baronError.hidden = !message;
  baronError.textContent = message || "";
}

function baronPositionHelp(help) {
  const tip = help.querySelector(".help-tip");
  if (!tip) return;
  const anchor = help.getBoundingClientRect();
  const margin = 12;
  const width = Math.min(300, window.innerWidth - margin * 2);
  tip.style.width = `${width}px`;
  tip.style.maxHeight = `${window.innerHeight - margin * 2}px`;
  const left = Math.max(margin, Math.min(anchor.left, window.innerWidth - width - margin));
  let top = anchor.bottom + 8;
  const height = tip.offsetHeight;
  if (top + height > window.innerHeight - margin) top = Math.max(margin, anchor.top - height - 8);
  tip.style.left = `${left}px`;
  tip.style.top = `${top}px`;
}

for (const help of document.querySelectorAll("#baron .help")) {
  const position = () => requestAnimationFrame(() => baronPositionHelp(help));
  help.addEventListener("mouseenter", position);
  help.addEventListener("focusin", position);
}
window.addEventListener("resize", () => {
  const help = document.querySelector("#baron .help:hover");
  if (help) baronPositionHelp(help);
});

function baronShowScreen(name) {
  baronState.screen = name;
  document.querySelectorAll("[data-baron-screen]").forEach((screen) => {
    screen.hidden = screen.dataset.baronScreen !== name;
  });
  document.querySelectorAll("[data-baron-step]").forEach((step) => {
    const stepName = step.dataset.baronStep;
    const active = stepName === name;
    step.classList.toggle("is-active", active);
  });
  baronShowError("");
}

function baronFillSettings(settings) {
  baronState.appliedSettings = { ...settings, minPrices: { ...settings.minPrices } };
  baronState.separate = settings.separate;
  baronState.groupId = settings.groupId || "";
  baronRatio.value = String(settings.ratio);
  baronMinPrice.value = String(settings.minPrice);
  document.querySelectorAll("[data-baron-bucket]").forEach((input) => {
    input.value = String(settings.minPrices[input.dataset.baronBucket]);
  });
  baronPaintSeparate();
}

function baronPaintSeparate() {
  baronSeparate.classList.toggle("is-on", baronState.separate);
  baronSeparate.setAttribute("aria-pressed", String(baronState.separate));
  baronCombinedSettings.hidden = baronState.separate;
  baronSplitSettings.hidden = !baronState.separate;
}

function baronReadSettings() {
  const ratio = Number(baronRatio.value);
  const minPrice = Number(baronMinPrice.value);
  const minPrices = {};
  if (!Number.isFinite(ratio) || ratio < 0 || !Number.isInteger(minPrice) || minPrice < 1) {
    throw new Error("Проверьте фильтр дук/пл и минимальную цену.");
  }
  document.querySelectorAll("[data-baron-bucket]").forEach((input) => {
    minPrices[input.dataset.baronBucket] = Number(input.value);
  });
  if (Object.values(minPrices).some((value) => !Number.isInteger(value) || value < 1)) {
    throw new Error("Минимальные цены должны быть целыми числами от 1.");
  }
  return { separate: baronState.separate, ratio, minPrice, minPrices, groupId: baronState.groupId };
}

async function baronLoadSettings() {
  baronSettingsNext.disabled = true;
  try {
    baronFillSettings(await baronApi("/api/baron/settings"));
  } catch (error) {
    baronShowError(error.message);
  } finally {
    baronSettingsNext.disabled = false;
  }
}

async function baronOpen(restore = false) {
  baronModal.hidden = false;
  baronState.task = null;
  if (!restore) {
    baronState.items = [];
    baronState.selectedItemId = "";
    baronItemInput.value = "";
  }
  if (restore) {
    try {
      const payload = await baronApi("/api/baron/result");
      if (payload.task) {
        baronState.task = payload.task;
        baronShowScreen("result");
        baronRenderResult();
        return;
      }
    } catch (error) {
      baronShowError(error.message);
    }
  }
  baronShowScreen("settings");
  await baronLoadSettings();
}

function baronClose() {
  baronItemMatches.hidden = true;
  baronModal.hidden = true;
  const url = new URL(location.href);
  if (url.searchParams.has("baron")) {
    url.searchParams.delete("baron");
    history.replaceState({}, "", `${url.pathname}${url.search}${url.hash}`);
  }
}

function baronFiltersChanged(settings) {
  const current = baronState.appliedSettings;
  if (!current) return true;
  return current.separate !== settings.separate
    || current.ratio !== settings.ratio
    || current.minPrice !== settings.minPrice
    || Object.keys(settings.minPrices).some((key) => current.minPrices[key] !== settings.minPrices[key]);
}

async function baronAnalyzeItems() {
  for (const entry of baronState.items) entry.job = null;
  baronRenderItems();
  await Promise.all(baronState.items.map(async (entry) => {
    const payload = await baronApi("/api/baron/analyze", { itemId: entry.item.id });
    entry.job = payload.job;
  }));
}

async function baronSaveAndContinue() {
  let settings;
  try {
    settings = baronReadSettings();
  } catch (error) {
    baronShowError(error.message);
    return;
  }
  baronSettingsNext.disabled = true;
  try {
    const filtersChanged = baronFiltersChanged(settings);
    await baronApi("/api/baron/settings", settings);
    baronState.appliedSettings = { ...settings, minPrices: { ...settings.minPrices } };
    if (filtersChanged || baronState.items.some((entry) => !entry.job)) await baronAnalyzeItems();
    baronStrategy.value = "balanced";
    baronRenderItems();
    baronShowScreen("items");
    await baronLoadCatalog();
  } catch (error) {
    baronShowError(error.message);
  } finally {
    baronSettingsNext.disabled = false;
  }
}

async function baronLoadCatalog() {
  if (baronState.catalog) return baronState.catalog;
  if (!baronState.catalogPromise) {
    baronItemInput.disabled = true;
    baronItemInput.placeholder = "Загрузка каталога…";
    baronState.catalogPromise = baronApi("/api/baron/items").then((payload) => {
      baronState.catalog = payload.items || [];
      return baronState.catalog;
    }).catch((error) => {
      baronState.catalogPromise = null;
      throw error;
    });
  }
  try {
    const items = await baronState.catalogPromise;
    baronItemInput.disabled = false;
    baronItemInput.placeholder = "Начните вводить название";
    if (baronState.screen === "items") baronItemInput.focus();
    return items;
  } catch (error) {
    baronItemInput.placeholder = "Каталог недоступен";
    baronShowError(error.message);
    return [];
  }
}

function baronItemName(item) {
  return item.name || item.nameEn;
}

function baronShowItemMatches() {
  baronActiveMatch = -1;
  baronItemMatches.replaceChildren();
  const text = baronItemInput.value.trim().toLocaleLowerCase("ru");
  if (!text || !baronState.catalog) {
    baronItemMatches.hidden = true;
    return;
  }
  const added = new Set(baronState.items.map((entry) => entry.item.id));
  const matches = baronState.catalog.filter((item) =>
    !added.has(item.id) && `${item.name}\n${item.nameEn}`.toLocaleLowerCase("ru").includes(text)
  ).slice(0, 10);
  for (const item of matches) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "autocomplete-option";
    button.textContent = baronItemName(item);
    button.title = item.nameEn;
    button.addEventListener("mousedown", (event) => event.preventDefault());
    button.addEventListener("click", () => {
      baronState.selectedItemId = item.id;
      baronItemInput.value = baronItemName(item);
      baronItemMatches.hidden = true;
      baronAddItem();
    });
    baronItemMatches.appendChild(button);
  }
  baronItemMatches.hidden = matches.length === 0;
}

function baronPaintActiveMatch() {
  for (const [index, button] of [...baronItemMatches.children].entries()) {
    button.classList.toggle("is-active", index === baronActiveMatch);
    if (index === baronActiveMatch) button.scrollIntoView({ block: "nearest" });
  }
}

async function baronAddItem() {
  const item = (baronState.catalog || []).find((row) => row.id === baronState.selectedItemId);
  if (!item || baronState.items.some((entry) => entry.item.id === item.id)) {
    baronShowError("Выберите прайм-часть из подсказок.");
    return;
  }
  baronState.items.push({ item, job: null });
  baronState.selectedItemId = "";
  baronItemInput.value = "";
  baronItemMatches.hidden = true;
  baronShowError("");
  baronRenderItems();
  try {
    const payload = await baronApi("/api/baron/analyze", { itemId: item.id });
    const entry = baronState.items.find((row) => row.item.id === item.id);
    if (entry) entry.job = payload.job;
  } catch (error) {
    baronState.items = baronState.items.filter((row) => row.item.id !== item.id);
    baronShowError(error.message);
  } finally {
    baronRenderItems();
  }
}

function baronMetricText(job) {
  const parts = [`${job.item.ducats} дук.`];
  if (Number.isFinite(job.price)) parts.push(`${baronNumber.format(job.price)} п.`);
  if (Number.isFinite(job.ratio)) parts.push(`${baronNumber.format(job.ratio)} дук/пл`);
  return parts.join(" · ");
}

function baronRenderItems() {
  baronItemList.replaceChildren();
  for (const entry of [...baronState.items].reverse()) {
    if (!entry.job) continue;
    const row = document.createElement("li");
    row.className = "baron-row";
    const text = document.createElement("div");
    text.className = "baron-row-text";
    const name = document.createElement("strong");
    name.textContent = baronItemName(entry.item);
    const detail = document.createElement("span");
    detail.textContent = baronMetricText(entry.job);
    text.append(name, detail);
    const status = document.createElement("span");
    status.className = "baron-row-status";
    status.textContent = entry.job.reason;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "baron-remove";
    remove.title = "Убрать предмет";
    remove.setAttribute("aria-label", `Убрать ${baronItemName(entry.item)}`);
    remove.textContent = "×";
    remove.addEventListener("click", () => {
      baronState.items = baronState.items.filter((row) => row.item.id !== entry.item.id);
      baronRenderItems();
    });
    row.append(text, status, remove);
    baronItemList.appendChild(row);
  }
  baronItemsEmpty.hidden = baronState.items.length > 0;
  baronItemsNext.disabled = baronState.items.length === 0 || baronState.items.some((entry) => !entry.job);
}

function baronFillGroups() {
  baronGroup.replaceChildren();
  const root = document.createElement("option");
  root.value = "";
  root.textContent = "Вне групп";
  baronGroup.appendChild(root);
  const groups = state.board?.groups || [];
  const walked = new Set();
  function walk(parentId, depth) {
    for (const group of groups.filter((item) => (item.parentId || "") === parentId)) {
      if (walked.has(group.id)) continue;
      walked.add(group.id);
      const option = document.createElement("option");
      option.value = group.id;
      option.textContent = `${" ".repeat(depth * 2)}${group.name}`;
      baronGroup.appendChild(option);
      walk(group.id, depth + 1);
    }
  }
  walk("", 0);
  baronGroup.value = baronState.groupId;
  if (!baronGroup.value) baronState.groupId = "";
}

function baronPrepareSale() {
  baronFillGroups();
  const selling = baronState.items.filter((entry) => entry.job.sell);
  baronSaleList.replaceChildren();
  for (const entry of selling) {
    const row = document.createElement("li");
    row.className = "baron-row baron-sale-row";
    row.dataset.itemId = entry.item.id;
    const check = document.createElement("input");
    check.type = "checkbox";
    check.checked = true;
    check.setAttribute("aria-label", `Выставить ${baronItemName(entry.item)}`);
    check.dataset.baronSelected = "";
    const text = document.createElement("div");
    text.className = "baron-row-text";
    const name = document.createElement("strong");
    name.textContent = baronItemName(entry.item);
    const detail = document.createElement("span");
    detail.textContent = baronMetricText(entry.job);
    text.append(name, detail);
    const quantity = document.createElement("input");
    quantity.className = "baron-quantity";
    quantity.type = "number";
    quantity.min = "1";
    quantity.step = "1";
    quantity.value = "1";
    quantity.required = true;
    quantity.dataset.baronQuantity = "";
    quantity.setAttribute("aria-label", `Количество: ${baronItemName(entry.item)}`);
    row.append(check, text, quantity);
    baronSaleList.appendChild(row);
  }
  baronSaleEmpty.hidden = selling.length > 0;
  baronSaleOptions.hidden = selling.length === 0;
  baronPublish.textContent = selling.length ? "Выставить на продажу" : "Показать итог";
  baronShowScreen("sale");
}

function baronReadPublishItems() {
  return baronState.items.map((entry) => {
    const row = [...baronSaleList.children].find((item) => item.dataset.itemId === entry.item.id);
    const selected = row ? row.querySelector("[data-baron-selected]").checked : false;
    const quantity = row ? Number(row.querySelector("[data-baron-quantity]").value) : 1;
    if (selected && (!Number.isInteger(quantity) || quantity < 1)) {
      throw new Error(`Укажите корректное количество для «${baronItemName(entry.item)}».`);
    }
    return { itemId: entry.item.id, selected, quantity };
  });
}

async function baronStartPublish() {
  let items;
  try {
    items = baronReadPublishItems();
  } catch (error) {
    baronShowError(error.message);
    return;
  }
  baronPublish.disabled = true;
  try {
    const payload = await baronApi("/api/baron/publish", { items, strategy: baronStrategy.value, groupId: baronGroup.value });
    baronState.task = payload.task;
    baronShowScreen("result");
    baronRenderResult();
  } catch (error) {
    baronShowError(error.message);
  } finally {
    baronPublish.disabled = false;
  }
}

function baronRenderResult() {
  const task = baronState.task;
  if (!task) return;
  const result = task.result || { created: 0, total: 0, leftovers: [] };
  baronPublishStatus.textContent = task.running
    ? `Выставление ордеров: ${task.doneCount || 0}/${task.total || 0}. Можно закрыть окно — работа продолжится в фоне.`
    : `Готово: выставлено ${result.created} из ${result.total}.`;
  const ducatItems = result.leftovers.filter((entry) => entry.kind !== "error");
  baronResultList.replaceChildren();
  for (const entry of ducatItems) {
    const row = document.createElement("li");
    row.className = "baron-row";
    const text = document.createElement("div");
    text.className = "baron-row-text";
    const name = document.createElement("strong");
    name.textContent = baronItemName(entry.item);
    const detail = document.createElement("span");
    detail.textContent = `${entry.item.ducats} дук.`;
    text.append(name, detail);
    const reason = document.createElement("span");
    reason.className = "baron-row-status";
    reason.textContent = entry.reason;
    row.append(text, reason);
    baronResultList.appendChild(row);
  }
  baronResultEmpty.hidden = ducatItems.length > 0;
  const createdItems = result.createdItems || [];
  baronCreatedList.replaceChildren();
  for (const entry of createdItems) {
    const row = document.createElement("li");
    row.className = "baron-row";
    const text = document.createElement("div");
    text.className = "baron-row-text";
    const name = document.createElement("strong");
    name.textContent = baronItemName(entry.item);
    const detail = document.createElement("span");
    detail.textContent = `${entry.item.ducats} дук.`;
    text.append(name, detail);
    const quantity = document.createElement("span");
    quantity.className = "baron-row-status";
    quantity.textContent = `${entry.quantity} шт.`;
    row.append(text, quantity);
    baronCreatedList.appendChild(row);
  }
  const hasCreated = createdItems.length > 0;
  baronCreatedTitle.hidden = !hasCreated;
  baronCreatedList.hidden = !hasCreated;
  const failedItems = result.leftovers.filter((entry) => entry.kind === "error");
  baronFailedList.replaceChildren();
  for (const entry of failedItems) {
    const row = document.createElement("li");
    row.className = "baron-row";
    const text = document.createElement("div");
    text.className = "baron-row-text";
    const name = document.createElement("strong");
    name.textContent = baronItemName(entry.item);
    const detail = document.createElement("span");
    detail.textContent = `${entry.item.ducats} дук.`;
    text.append(name, detail);
    const reason = document.createElement("span");
    reason.className = "baron-row-status";
    reason.textContent = entry.reason;
    row.append(text, reason);
    baronFailedList.appendChild(row);
  }
  baronFailedTitle.hidden = failedItems.length === 0;
  baronFailedList.hidden = failedItems.length === 0;
}

async function baronRefreshResult() {
  if (baronState.resultLoading || !baronState.task?.running) return;
  baronState.resultLoading = true;
  try {
    const payload = await baronApi("/api/baron/result");
    if (payload.task) baronState.task = payload.task;
    if (baronState.screen === "result") baronRenderResult();
  } catch (error) {
    baronShowError(error.message);
  } finally {
    baronState.resultLoading = false;
  }
}

baronOpenButton.addEventListener("click", () => baronOpen());
baronCloseButton.addEventListener("click", baronClose);
document.querySelector("#baron-done").addEventListener("click", baronClose);
document.querySelector("#baron-restart").addEventListener("click", () => baronOpen());
baronSeparate.addEventListener("click", () => {
  baronState.separate = !baronState.separate;
  baronPaintSeparate();
});
baronSettingsNext.addEventListener("click", baronSaveAndContinue);
document.querySelector("#baron-items-back").addEventListener("click", () => baronShowScreen("settings"));
document.querySelector("#baron-items-next").addEventListener("click", () => {
  if (!baronState.items.length || baronState.items.some((entry) => !entry.job)) return;
  baronPrepareSale();
});
document.querySelector("#baron-sale-back").addEventListener("click", () => baronShowScreen("items"));
baronGroup.addEventListener("change", () => { baronState.groupId = baronGroup.value; });
baronPublish.addEventListener("click", baronStartPublish);
baronItemInput.addEventListener("input", () => {
  baronState.selectedItemId = "";
  baronShowItemMatches();
});
baronItemInput.addEventListener("focus", baronShowItemMatches);
baronItemInput.addEventListener("keydown", (event) => {
  const count = baronItemMatches.children.length;
  if (!baronItemMatches.hidden && count && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
    event.preventDefault();
    baronActiveMatch = event.key === "ArrowDown"
      ? (baronActiveMatch + 1) % count
      : baronActiveMatch <= 0 ? count - 1 : baronActiveMatch - 1;
    baronPaintActiveMatch();
    return;
  }
  if (event.key !== "Enter") return;
  event.preventDefault();
  if (!baronItemMatches.hidden && baronActiveMatch >= 0) {
    baronItemMatches.children[baronActiveMatch].click();
    return;
  }
  if (!baronState.selectedItemId) {
    const text = baronItemInput.value.trim().toLocaleLowerCase("ru");
    const exact = (baronState.catalog || []).find((item) =>
      [item.name, item.nameEn].some((name) => name.toLocaleLowerCase("ru") === text)
    );
    if (exact) baronState.selectedItemId = exact.id;
  }
  baronAddItem();
});
document.addEventListener("click", (event) => {
  if (event.target !== baronItemInput && !baronItemMatches.contains(event.target)) baronItemMatches.hidden = true;
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !baronModal.hidden && baronItemMatches.hidden) baronClose();
});
window.addEventListener("ninja:baron", () => baronOpen(true));
setInterval(() => {
  if (!baronModal.hidden && baronState.screen === "result" && baronState.task?.running) baronRefreshResult();
}, 500);

if (new URLSearchParams(location.search).has("baron")) baronOpen(true);
