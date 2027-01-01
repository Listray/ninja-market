const buyCloseEl = document.querySelector("#buy-close");
const buyCancelEl = document.querySelector("#buy-cancel");
const buyItemEl = document.querySelector("#buy-item");
const buyItemList = document.querySelector("#buy-item-list");
const buyLoadingEl = document.querySelector("#buy-loading");
const buyResultEl = document.querySelector("#buy-result");
const buyOfferEl = document.querySelector("#buy-offer");
const buyPriceEl = document.querySelector("#buy-price");
const buySellerEl = document.querySelector("#buy-seller");
const buyVariantEl = document.querySelector("#buy-variant");
const buyEmptyEl = document.querySelector("#buy-empty");
const buyWeekMedianEl = document.querySelector("#buy-week-median");
const buyCopyEl = document.querySelector("#buy-copy");
const buySkipEl = document.querySelector("#buy-skip");
const buyErrorEl = document.querySelector("#buy-error");
const buyPriceFormat = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 1 });

let buyActiveMatch = -1;
let buyController = null;
let buyRequest = 0;
let buyOffer = null;
let buyCopyTimer = 0;
const buySkipped = new Set();

buyOpenEl.addEventListener("click", openBuy);
buyCloseEl.addEventListener("click", closeBuy);
buyCancelEl.addEventListener("click", closeBuy);
buyCopyEl.addEventListener("click", copyBuyMessage);
buySkipEl.addEventListener("click", skipBuyOffer);
buyItemEl.addEventListener("input", () => {
  buyItemEl.dataset.itemId = "";
  clearBuyQuote();
  showBuyMatches();
});
buyItemEl.addEventListener("focus", showBuyMatches);
buyItemEl.addEventListener("keydown", (event) => {
  const count = buyItemList.children.length;
  if (!buyItemList.hidden && count && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
    event.preventDefault();
    buyActiveMatch = event.key === "ArrowDown"
      ? (buyActiveMatch + 1) % count
      : buyActiveMatch <= 0 ? count - 1 : buyActiveMatch - 1;
    paintBuyActiveMatch();
    return;
  }
  if (event.key === "Enter" && !buyItemList.hidden && buyActiveMatch >= 0) {
    event.preventDefault();
    buyItemList.children[buyActiveMatch].click();
  }
});

document.addEventListener("click", (event) => {
  if (event.target !== buyItemEl && !buyItemList.contains(event.target)) buyItemList.hidden = true;
});
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || buyModalEl.hidden) return;
  if (buyItemList.hidden) closeBuy();
  else buyItemList.hidden = true;
});

function selectedBuyItem() {
  return (state.createItems || []).find((item) => item.id === buyItemEl.dataset.itemId) || null;
}

function showBuyMatches() {
  buyActiveMatch = -1;
  buyItemList.replaceChildren();
  const text = buyItemEl.value.trim().toLocaleLowerCase("ru");
  if (!text || !state.createItems) {
    buyItemList.hidden = true;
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
      buyItemEl.value = newItemName(item);
      buyItemEl.dataset.itemId = item.id;
      buyItemList.hidden = true;
      buySkipped.clear();
      buyItemEl.focus();
      loadBuyQuote(item);
    });
    buyItemList.appendChild(button);
  }
  buyItemList.hidden = matches.length === 0;
}

function paintBuyActiveMatch() {
  for (const [index, button] of [...buyItemList.children].entries()) {
    button.classList.toggle("is-active", index === buyActiveMatch);
    if (index === buyActiveMatch) button.scrollIntoView({ block: "nearest" });
  }
}

function showBuyError(text) {
  buyErrorEl.hidden = !text;
  buyErrorEl.textContent = text;
}

function resetBuyCopy() {
  window.clearTimeout(buyCopyTimer);
  buyCopyEl.classList.remove("is-copied");
  buyCopyEl.querySelector("span").textContent = "Купить";
}

function clearBuyQuote(message = "Выберите предмет из подсказок.") {
  buyRequest += 1;
  buyController?.abort();
  buyController = null;
  buyOffer = null;
  resetBuyCopy();
  buySkipEl.disabled = true;
  buyResultEl.hidden = true;
  buyLoadingEl.hidden = !message;
  buyLoadingEl.textContent = message;
  showBuyError("");
}

async function openBuy() {
  if (!state.me || state.me.kind !== "user") return;
  buySkipped.clear();
  buyItemEl.value = "";
  buyItemEl.dataset.itemId = "";
  buyItemEl.disabled = true;
  buyItemEl.placeholder = "Загрузка каталога…";
  buyItemList.hidden = true;
  clearBuyQuote("Загрузка каталога…");
  buyModalEl.hidden = false;
  try {
    const items = await loadNewItems();
    if (!items) {
      closeBuy();
      return;
    }
    buyItemEl.disabled = false;
    buyItemEl.placeholder = "Начните вводить название";
    buyLoadingEl.textContent = "Выберите предмет из подсказок.";
    if (!buyModalEl.hidden) buyItemEl.focus();
  } catch (error) {
    buyItemEl.placeholder = "Каталог недоступен";
    buyLoadingEl.hidden = true;
    showBuyError(error.message || "Не удалось загрузить каталог.");
  }
}

function closeBuy() {
  if (buyModalEl.hidden) return;
  buySkipped.clear();
  clearBuyQuote();
  buyItemList.hidden = true;
  buyModalEl.hidden = true;
}

async function loadBuyQuote(item) {
  const request = ++buyRequest;
  buyController?.abort();
  const controller = new AbortController();
  buyController = controller;
  buyOffer = null;
  resetBuyCopy();
  showBuyError("");
  buyResultEl.hidden = true;
  buyLoadingEl.hidden = false;
  buyLoadingEl.textContent = "Ищу продавцов и статистику…";
  try {
    const params = new URLSearchParams({ itemId: item.id });
    for (const id of buySkipped) params.append("exclude", id);
    const response = await fetch(`/api/trade/buy?${params}`, { signal: controller.signal });
    if (response.status === 401) {
      state.me = { kind: "guest" };
      closeBuy();
      render(true);
      return;
    }
    const payload = await response.json();
    if (request !== buyRequest) return;
    if (!response.ok || payload.error) throw new Error(payload.error || "Не удалось получить цены.");
    buyOffer = payload.offer || null;
    paintBuyQuote(payload);
  } catch (error) {
    if (error.name === "AbortError" || request !== buyRequest) return;
    buyLoadingEl.hidden = true;
    buyResultEl.hidden = true;
    showBuyError(error.message || "Не удалось получить цены.");
  } finally {
    if (request === buyRequest) buyController = null;
  }
}

function paintBuyQuote(payload) {
  buyLoadingEl.hidden = true;
  buyResultEl.hidden = false;
  buyWeekMedianEl.textContent = Number.isFinite(payload.weekMedian)
    ? `${buyPriceFormat.format(payload.weekMedian)} п`
    : "—";
  buyOfferEl.hidden = !buyOffer;
  buyEmptyEl.hidden = Boolean(buyOffer);
  buyEmptyEl.textContent = buySkipped.size
    ? "Других продавцов в сети или в игре нет. Пропуски сбросятся при выборе нового предмета или повторном открытии окна."
    : "Сейчас нет продавцов в сети или в игре.";
  buyCopyEl.disabled = !buyOffer;
  buySkipEl.disabled = !buyOffer?.id;
  if (!buyOffer) return;
  buyPriceEl.textContent = `${countFormat.format(buyOffer.price)} п`;
  buySellerEl.textContent = `${buyOffer.seller} · ${buyOffer.status === "ingame" ? "в игре" : "в сети"}`;
  buyVariantEl.hidden = !buyOffer.variant;
  buyVariantEl.textContent = buyOffer.variant || "";
  buyCopyEl.title = "Скопировать сообщение продавцу";
  buyCopyEl.setAttribute("aria-label", `Скопировать сообщение для ${buyOffer.seller}`);
  buySkipEl.setAttribute("aria-label", `Пропустить ордер продавца ${buyOffer.seller}`);
}

function skipBuyOffer() {
  const item = selectedBuyItem();
  if (!item || !buyOffer?.id) return;
  buySkipped.add(buyOffer.id);
  loadBuyQuote(item);
}

async function copyBuyMessage() {
  const item = selectedBuyItem();
  if (!item || !buyOffer) return;
  const request = buyRequest;
  const text = window.whisperText({
    seller: buyOffer.seller,
    name: item.name,
    nameEn: item.nameEn,
    rank: buyOffer.rank,
    quantity: 1,
    price: buyOffer.price,
    side: "buy",
  });
  if (!text) return;
  if (await window.copyText(text)) {
    if (request !== buyRequest) return;
    showBuyError("");
    resetBuyCopy();
    buyCopyEl.classList.add("is-copied");
    buyCopyEl.querySelector("span").textContent = "Скопировано";
    buyCopyTimer = window.setTimeout(resetBuyCopy, 1400);
  } else if (request === buyRequest) {
    showBuyError("Не удалось скопировать сообщение.");
  }
}
