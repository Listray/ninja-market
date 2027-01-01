document.body.insertAdjacentHTML("beforeend", `
  <div id="buy-modal" class="modal" hidden>
    <section class="modal-card create-dialog buy-dialog" role="dialog" aria-modal="true" aria-labelledby="buy-title">
      <button type="button" id="buy-close" class="chip modal-close" aria-label="Закрыть">×</button>
      <h2 id="buy-title">Покупка</h2>
      <div class="controls-segments buy-tabs" role="tablist" aria-label="Тип покупки">
        <button type="button" id="buy-tab-items" class="controls-segment is-on" role="tab" data-buy-tab="items" aria-controls="buy-panel" aria-selected="true">Портфель</button>
        <button type="button" id="buy-tab-rivens" class="controls-segment" role="tab" data-buy-tab="rivens" aria-controls="buy-panel" aria-selected="false" tabindex="-1">Моды разлома</button>
      </div>
      <div id="buy-panel" role="tabpanel" aria-labelledby="buy-tab-items">
        <label class="create-field" for="buy-item"><span id="buy-item-label">Предмет</span>
          <span class="autocomplete">
            <input id="buy-item" autocomplete="off" placeholder="Начните вводить название">
            <span id="buy-item-list" class="autocomplete-list" hidden></span>
          </span>
        </label>
        <p id="buy-loading" class="hint">Выберите предмет из подсказок.</p>
        <div id="buy-result" class="buy-result" hidden>
          <div id="buy-offer" class="buy-offer">
            <div class="buy-offer-info">
              <span id="buy-caption" class="buy-caption">Самый дешёвый ордер</span>
              <div class="buy-price-line">
                <strong id="buy-price"></strong>
                <span id="buy-seller"></span>
              </div>
              <span id="buy-variant" class="buy-variant" hidden></span>
            </div>
            <div class="buy-actions">
              <button type="button" id="buy-copy" class="refresh is-tonal buy-action" disabled>
                <img class="tradable-icon" src="/marks/tradable.png" alt="" aria-hidden="true">
                <span>Купить</span>
              </button>
              <button type="button" id="buy-skip" class="icon-button buy-skip" title="Пропустить ордер" aria-label="Пропустить ордер" disabled>
                <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 4l8 8M12 4 4 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>
              </button>
            </div>
          </div>
          <p id="buy-empty" class="hint" hidden>Сейчас нет продавцов в сети или в игре.</p>
          <div class="buy-week">
            <span id="buy-secondary-label">Медиана за неделю</span>
            <strong id="buy-secondary-value">—</strong>
          </div>
        </div>
      </div>
      <p id="buy-error" class="error" hidden></p>
      <div class="modal-actions">
        <button type="button" id="buy-cancel" class="chip">Закрыть</button>
      </div>
    </section>
  </div>
`);

const buyOpenEl = document.querySelector("#buy-open");
const buyModalEl = document.querySelector("#buy-modal");
const buyPanelEl = document.querySelector("#buy-panel");
const buyCloseEl = document.querySelector("#buy-close");
const buyCancelEl = document.querySelector("#buy-cancel");
const buyTabEls = [...document.querySelectorAll(".buy-tabs [data-buy-tab]")];
const buyItemLabelEl = document.querySelector("#buy-item-label");
const buyItemEl = document.querySelector("#buy-item");
const buyItemList = document.querySelector("#buy-item-list");
const buyLoadingEl = document.querySelector("#buy-loading");
const buyResultEl = document.querySelector("#buy-result");
const buyOfferEl = document.querySelector("#buy-offer");
const buyCaptionEl = document.querySelector("#buy-caption");
const buyPriceEl = document.querySelector("#buy-price");
const buySellerEl = document.querySelector("#buy-seller");
const buyVariantEl = document.querySelector("#buy-variant");
const buyEmptyEl = document.querySelector("#buy-empty");
const buySecondaryLabelEl = document.querySelector("#buy-secondary-label");
const buySecondaryValueEl = document.querySelector("#buy-secondary-value");
const buyCopyEl = document.querySelector("#buy-copy");
const buySkipEl = document.querySelector("#buy-skip");
const buyErrorEl = document.querySelector("#buy-error");
const buyCountFormat = new Intl.NumberFormat("ru-RU");
const buyPriceFormat = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 1 });

let buyActiveTab = "items";
let buyActiveMatch = -1;
let buyController = null;
let buyRequest = 0;
let buyOffer = null;
let buyCopyTimer = 0;
let buyItems = null;
let buyWeapons = null;
let buyItemsPromise = null;
let buyWeaponsPromise = null;
const buySkipped = new Set();

buyOpenEl?.addEventListener("click", () => openBuy(buyOpenEl.dataset.buyTab || "items"));
buyCloseEl.addEventListener("click", closeBuy);
buyCancelEl.addEventListener("click", closeBuy);
buyCopyEl.addEventListener("click", copyBuyMessage);
buySkipEl.addEventListener("click", skipBuyOffer);
for (const button of buyTabEls) {
  button.addEventListener("click", () => switchBuyTab(button.dataset.buyTab));
  button.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const next = buyActiveTab === "items" ? "rivens" : "items";
    switchBuyTab(next);
    document.querySelector(`#buy-tab-${next}`).focus();
  });
}
buyItemEl.addEventListener("input", () => {
  buyItemEl.dataset.itemKey = "";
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

function buyItemKey(item) {
  return String(item.id || item.slug || "");
}

function buyItemName(item) {
  const english = localStorage.getItem("nm-name-lang") === "en";
  return english && item.nameEn ? item.nameEn : item.name;
}

function buyCatalog() {
  return (buyActiveTab === "items" ? buyItems : buyWeapons) || [];
}

function selectedBuyItem() {
  return buyCatalog().find((item) => buyItemKey(item) === buyItemEl.dataset.itemKey) || null;
}

function showBuyMatches() {
  buyActiveMatch = -1;
  buyItemList.replaceChildren();
  const text = buyItemEl.value.trim().toLocaleLowerCase("ru");
  if (!text) {
    buyItemList.hidden = true;
    return;
  }
  const matches = buyCatalog().filter((item) =>
    `${item.name || ""}\n${item.nameEn || ""}`.toLocaleLowerCase("ru").includes(text)
  ).slice(0, 10);
  for (const item of matches) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "autocomplete-option";
    button.textContent = buyItemName(item);
    button.title = (localStorage.getItem("nm-name-lang") === "en" ? item.name : item.nameEn) || "";
    button.addEventListener("mousedown", (event) => event.preventDefault());
    button.addEventListener("click", () => {
      buyItemEl.value = buyItemName(item);
      buyItemEl.dataset.itemKey = buyItemKey(item);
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
  buyCopyEl.disabled = true;
  buySkipEl.disabled = true;
  buyResultEl.hidden = true;
  buyLoadingEl.hidden = !message;
  buyLoadingEl.textContent = message;
  showBuyError("");
}

function paintBuyTabs() {
  for (const button of buyTabEls) {
    const active = button.dataset.buyTab === buyActiveTab;
    button.classList.toggle("is-on", active);
    button.setAttribute("aria-selected", active ? "true" : "false");
    button.tabIndex = active ? 0 : -1;
  }
  const rivens = buyActiveTab === "rivens";
  buyPanelEl.setAttribute("aria-labelledby", `buy-tab-${buyActiveTab}`);
  buyItemLabelEl.textContent = rivens ? "Оружие разлома" : "Предмет";
  buyCaptionEl.textContent = rivens ? "Самый дешёвый контракт" : "Самый дешёвый ордер";
  buySecondaryLabelEl.textContent = rivens ? "Цена под ролл" : "Медиана за неделю";
}

async function prepareBuyTab() {
  const tab = buyActiveTab;
  buyItemEl.value = "";
  buyItemEl.dataset.itemKey = "";
  buyItemEl.disabled = true;
  buyItemEl.placeholder = "Загрузка каталога…";
  buyItemList.hidden = true;
  clearBuyQuote("Загрузка каталога…");
  paintBuyTabs();
  try {
    await (tab === "items" ? loadBuyItems() : loadBuyWeapons());
    if (tab !== buyActiveTab || buyModalEl.hidden) return;
    buyItemEl.disabled = false;
    buyItemEl.placeholder = "Начните вводить название";
    buyLoadingEl.textContent = tab === "items" ? "Выберите предмет из подсказок." : "Выберите оружие из подсказок.";
    buyItemEl.focus();
  } catch (error) {
    if (tab !== buyActiveTab || buyModalEl.hidden) return;
    buyItemEl.placeholder = "Каталог недоступен";
    buyLoadingEl.hidden = true;
    showBuyError(error.message || "Не удалось загрузить каталог.");
  }
}

function openBuy(tab = "items") {
  buySkipped.clear();
  buyActiveTab = tab === "rivens" ? "rivens" : "items";
  buyModalEl.hidden = false;
  prepareBuyTab();
}

function switchBuyTab(tab) {
  if (tab !== "items" && tab !== "rivens") return;
  if (tab === buyActiveTab) return;
  buySkipped.clear();
  buyActiveTab = tab;
  prepareBuyTab();
}

function closeBuy() {
  if (buyModalEl.hidden) return;
  buySkipped.clear();
  clearBuyQuote();
  buyItemList.hidden = true;
  buyModalEl.hidden = true;
}

function buyResponseError(response, payload) {
  if (response.status === 401) return Object.assign(new Error("Нужен вход"), { status: 401 });
  return new Error(payload.error || "Не удалось загрузить каталог.");
}

function loadBuyItems() {
  if (buyItems) return Promise.resolve(buyItems);
  if (!buyItemsPromise) {
    buyItemsPromise = fetch("/api/trade/items").then(async (response) => {
      const payload = await response.json();
      if (!response.ok || payload.error) throw buyResponseError(response, payload);
      buyItems = payload.items || [];
      return buyItems;
    }).catch((error) => {
      buyItemsPromise = null;
      throw error;
    });
  }
  return buyItemsPromise;
}

function loadBuyWeapons() {
  if (buyWeapons) return Promise.resolve(buyWeapons);
  if (!buyWeaponsPromise) {
    buyWeaponsPromise = fetch("/api/rivens/options").then(async (response) => {
      const payload = await response.json();
      if (!response.ok || payload.error) throw buyResponseError(response, payload);
      buyWeapons = payload.weapons || [];
      return buyWeapons;
    }).catch((error) => {
      buyWeaponsPromise = null;
      throw error;
    });
  }
  return buyWeaponsPromise;
}

async function loadBuyQuote(item) {
  const request = ++buyRequest;
  const tab = buyActiveTab;
  buyController?.abort();
  const controller = new AbortController();
  buyController = controller;
  buyOffer = null;
  resetBuyCopy();
  buyCopyEl.disabled = true;
  buySkipEl.disabled = true;
  showBuyError("");
  buyResultEl.hidden = true;
  buyLoadingEl.hidden = false;
  buyLoadingEl.textContent = tab === "items" ? "Ищу продавцов и статистику…" : "Ищу контракты и цену под ролл…";
  try {
    const params = new URLSearchParams(tab === "items" ? { itemId: item.id } : { weapon: item.slug });
    for (const id of buySkipped) params.append("exclude", id);
    const response = await fetch(`${tab === "items" ? "/api/trade/buy" : "/api/rivens/buy"}?${params}`, { signal: controller.signal });
    if (response.status === 401) {
      closeBuy();
      return;
    }
    const payload = await response.json();
    if (request !== buyRequest || tab !== buyActiveTab) return;
    if (!response.ok || payload.error) throw new Error(payload.error || "Не удалось получить цены.");
    buyOffer = payload.offer || null;
    paintBuyQuote(payload);
  } catch (error) {
    if (error.name === "AbortError" || request !== buyRequest || tab !== buyActiveTab) return;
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
  const secondary = buyActiveTab === "items" ? payload.weekMedian : payload.rollCost?.estimate;
  buySecondaryValueEl.textContent = Number.isFinite(secondary)
    ? `${buyPriceFormat.format(secondary)} п`
    : "—";
  buyOfferEl.hidden = !buyOffer;
  buyEmptyEl.hidden = Boolean(buyOffer);
  buyEmptyEl.textContent = buySkipped.size
    ? "Других продавцов в сети или в игре нет. Пропуски сбросятся при новом выборе, смене вкладки или повторном открытии окна."
    : "Сейчас нет продавцов в сети или в игре.";
  buyCopyEl.disabled = !buyOffer;
  buySkipEl.disabled = !buyOffer?.id;
  if (!buyOffer) return;
  buyPriceEl.textContent = `${buyCountFormat.format(buyOffer.price)} п`;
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
  const riven = buyActiveTab === "rivens";
  const text = window.whisperText({
    seller: buyOffer.seller,
    name: riven ? buyOffer.name : item.name,
    nameEn: riven ? buyOffer.nameEn : item.nameEn,
    rank: riven ? null : buyOffer.rank,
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
