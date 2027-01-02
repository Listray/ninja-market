const nativeFetch = window.fetch.bind(window);
window.fetch = async (...args) => {
  const response = await nativeFetch(...args);
  if (response.status === 401 && location.pathname !== "/login") {
    let payload = null;
    try {
      payload = await response.clone().json();
    } catch (error) {
      return response;
    }
    if (payload.expired) location.replace("/login?expired=1");
  }
  return response;
};

const dock = document.createElement("div");
dock.className = "dock";
dock.innerHTML = `
  <div id="toast" class="toast" hidden></div>
  <section id="inbox" class="inbox" hidden>
    <h2>Уведомления</h2>
    <div id="inbox-list"></div>
  </section>
  <section id="tasks" class="inbox" hidden>
    <h2>Задачи</h2>
    <div id="tasks-list"></div>
  </section>
  <section id="controls" class="inbox controls" hidden>
    <h2>Управление</h2>
    <div class="controls-segments controls-tabs" role="tablist" aria-label="Категории управления">
      <button type="button" id="controls-tab-trade" class="controls-segment is-on" role="tab" data-controls-tab="trade" aria-controls="controls-list" aria-selected="true">Портфель</button>
      <button type="button" id="controls-tab-flip" class="controls-segment" role="tab" data-controls-tab="flip" aria-controls="controls-list" aria-selected="false" tabindex="-1">Перекуп</button>
      <button type="button" id="controls-tab-ducats" class="controls-segment" role="tab" data-controls-tab="ducats" aria-controls="controls-list" aria-selected="false" tabindex="-1">Дуканатор</button>
      <button type="button" id="controls-tab-vosfor" class="controls-segment" role="tab" data-controls-tab="vosfor" aria-controls="controls-list" aria-selected="false" tabindex="-1">Восфоронатор</button>
      <button type="button" id="controls-tab-rivens" class="controls-segment" role="tab" data-controls-tab="rivens" aria-controls="controls-list" aria-selected="false" tabindex="-1">Моды разлома</button>
    </div>
    <div id="controls-list" role="tabpanel" aria-labelledby="controls-tab-trade"></div>
  </section>
  <div class="dock-actions">
    <button type="button" id="bell" class="bell" aria-label="Уведомления">
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d="M6 9a6 6 0 1 1 12 0c0 5 2 6 2 6H4s2-1 2-6Z" fill="none" stroke="currentColor" stroke-width="2"></path>
        <path d="M10 18a2 2 0 0 0 4 0" fill="none" stroke="currentColor" stroke-width="2"></path>
      </svg>
      <span id="bell-badge" class="badge-dot" hidden></span>
    </button>
    <button type="button" id="tasks-btn" class="bell" aria-label="Задачи">
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d="M9 6h10M9 12h10M9 18h10M4 6h1M4 12h1M4 18h1" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>
      </svg>
      <span id="tasks-badge" class="badge-dot" hidden></span>
    </button>
    <button type="button" id="controls-btn" class="bell" aria-label="Управление модулями">
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d="M4 7h10M18 7h2M4 17h4M12 17h8" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"></path>
        <circle cx="16" cy="7" r="2.4" fill="none" stroke="currentColor" stroke-width="2"></circle>
        <circle cx="10" cy="17" r="2.4" fill="none" stroke="currentColor" stroke-width="2"></circle>
      </svg>
    </button>
  </div>
`;
document.body.appendChild(dock);
if (location.pathname === "/login") dock.hidden = true;

const versionEl = document.createElement("span");
versionEl.className = "app-version";
versionEl.hidden = true;
document.body.appendChild(versionEl);
fetch("/api/version")
  .then((response) => response.ok ? response.json() : Promise.reject(new Error("version")))
  .then((payload) => {
    versionEl.textContent = `v${payload.version}`;
    versionEl.hidden = false;
  })
  .catch(() => {});

const toastEl = dock.querySelector("#toast");
const inboxEl = dock.querySelector("#inbox");
const listEl = dock.querySelector("#inbox-list");
const badgeEl = dock.querySelector("#bell-badge");
const tasksEl = dock.querySelector("#tasks");
const tasksListEl = dock.querySelector("#tasks-list");
const tasksBadgeEl = dock.querySelector("#tasks-badge");
let taskItems = [];
let items = [];
let toastTimer = 0;
let shownToast = "";
const toasted = new Set();
const panelAnimations = new WeakMap();

function isPanelOpening(panel) {
  return panel.hidden || panel.classList.contains("is-closing");
}

function setPanelOpen(panel, open) {
  const closing = panel.classList.contains("is-closing");
  if ((open && !panel.hidden && !closing) || (!open && (panel.hidden || closing))) return;
  panelAnimations.get(panel)?.cancel();
  panelAnimations.delete(panel);
  panel.classList.remove("is-closing");
  if (open) panel.hidden = false;

  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (reducedMotion || typeof panel.animate !== "function") {
    panel.hidden = !open;
    return;
  }

  const animation = panel.animate(
    open
      ? [
          { opacity: 0, transform: "translateY(12px) scale(0.97)" },
          { opacity: 1, transform: "translateY(0) scale(1)" },
        ]
      : [
          { opacity: 1, transform: "translateY(0) scale(1)" },
          { opacity: 0, transform: "translateY(12px) scale(0.97)" },
        ],
    { duration: open ? 180 : 140, easing: open ? "cubic-bezier(0.16, 1, 0.3, 1)" : "ease-in", fill: open ? "none" : "forwards" },
  );
  panelAnimations.set(panel, animation);
  if (!open) panel.classList.add("is-closing");
  animation.onfinish = () => {
    if (panelAnimations.get(panel) !== animation) return;
    panelAnimations.delete(panel);
    if (open) return;
    panel.hidden = true;
    panel.classList.remove("is-closing");
    animation.cancel();
  };
}

dock.querySelector("#bell").addEventListener("click", () => {
  const opening = isPanelOpening(inboxEl);
  setPanelOpen(inboxEl, opening);
  setPanelOpen(tasksEl, false);
  setPanelOpen(controlsEl, false);
  if (opening) renderList();
  else markAllRead();
});

/* Мастер-панель: жизненный цикл модулей и их уведомления. */
const controlsEl = dock.querySelector("#controls");
const controlsListEl = dock.querySelector("#controls-list");

dock.querySelector("#controls-btn").addEventListener("click", () => {
  const opening = isPanelOpening(controlsEl);
  setPanelOpen(controlsEl, opening);
  setPanelOpen(inboxEl, false);
  setPanelOpen(tasksEl, false);
  if (opening) loadControls();
});

dock.querySelector("#tasks-btn").addEventListener("click", () => {
  const opening = isPanelOpening(tasksEl);
  setPanelOpen(tasksEl, opening);
  setPanelOpen(inboxEl, false);
  setPanelOpen(controlsEl, false);
  if (opening) {
    renderTasks();
    refreshTasks();
  }
});

async function loadControls() {
  try {
    const response = await fetch("/api/controls");
    if (!response.ok) return;
    renderControls(await response.json());
  } catch (error) {
    return;
  }
}

async function saveControls(patch) {
  try {
    const response = await fetch("/api/controls", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    });
    if (!response.ok) return;
    renderControls(await response.json());
  } catch (error) {
    return;
  }
}

function controlSwitch(label, on, handler, disabled = false) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = `switch${on ? " is-on" : ""}`;
  button.disabled = disabled;
  button.setAttribute("aria-pressed", on ? "true" : "false");
  button.innerHTML = `<span class="switch-label"></span><span class="switch-track" aria-hidden="true"><span class="switch-knob"></span></span>`;
  button.querySelector(".switch-label").textContent = label;
  button.addEventListener("click", () => handler(!on));
  return button;
}

function controlNumber(label, value, handler, minimum = 0) {
  const wrap = document.createElement("label");
  wrap.className = "controls-number";
  const caption = document.createElement("span");
  caption.textContent = label;
  const input = document.createElement("input");
  input.type = "number";
  input.min = String(minimum);
  input.step = "1";
  input.value = String(value);
  input.addEventListener("change", () => handler(Math.max(minimum, Number(input.value) || minimum)));
  wrap.append(caption, input);
  return wrap;
}

let controlsActiveTab = "trade";

function paintControlsTabs() {
  for (const button of document.querySelectorAll("[data-controls-tab]")) {
    const active = button.dataset.controlsTab === controlsActiveTab;
    button.classList.toggle("is-on", active);
    button.setAttribute("aria-selected", active ? "true" : "false");
    button.tabIndex = active ? 0 : -1;
  }
  for (const panel of controlsListEl.children) {
    panel.hidden = panel.dataset.controlsPanel !== controlsActiveTab;
    panel.setAttribute("aria-labelledby", `controls-tab-${panel.dataset.controlsPanel}`);
  }
  controlsListEl.setAttribute("aria-labelledby", `controls-tab-${controlsActiveTab}`);
}

let controlsMeasureFrame = 0;

function measureControlsPanels() {
  if (controlsEl.hidden || !controlsListEl.children.length) return;
  controlsListEl.style.visibility = "hidden";
  controlsListEl.style.minHeight = "0px";
  let height = 0;
  for (const panel of controlsListEl.children) {
    panel.hidden = false;
    height = Math.max(height, panel.scrollHeight);
  }
  controlsListEl.style.minHeight = `${Math.ceil(height)}px`;
  controlsListEl.style.visibility = "";
  paintControlsTabs();
}

window.addEventListener("resize", () => {
  cancelAnimationFrame(controlsMeasureFrame);
  controlsMeasureFrame = requestAnimationFrame(measureControlsPanels);
});

for (const button of document.querySelectorAll("[data-controls-tab]")) {
  button.addEventListener("click", () => {
    controlsActiveTab = button.dataset.controlsTab;
    paintControlsTabs();
  });
  button.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const tabs = [...document.querySelectorAll("[data-controls-tab]")];
    const direction = event.key === "ArrowRight" ? 1 : -1;
    const current = tabs.findIndex((item) => item.dataset.controlsTab === controlsActiveTab);
    const next = tabs[(current + direction + tabs.length) % tabs.length];
    controlsActiveTab = next.dataset.controlsTab;
    paintControlsTabs();
    next.focus();
  });
}

function renderControls(data) {
  controlsListEl.replaceChildren();
  const columns = new Map();

  const trade = document.createElement("div");
  trade.className = "controls-module";
  trade.appendChild(controlSwitch("Ведение цен", !!data.trade?.enabled, (on) => saveControls({ trade: { enabled: on } })));
  trade.appendChild(controlSwitch("Уведомления", !!data.trade?.notify, (on) => saveControls({ trade: { notify: on } }), !data.trade?.enabled));
  trade.appendChild(controlNumber("Минимальная цена, п.", data.trade?.floor ?? 4, (value) => saveControls({ trade: { floor: value } }), 1));
  columns.set("trade", trade);

  const flip = document.createElement("div");
  flip.className = "controls-module";
  flip.appendChild(controlSwitch("Поиск сделок", !!data.flip?.enabled, (on) => saveControls({ flip: { enabled: on } })));
  flip.appendChild(controlSwitch("Уведомления", !!data.flip?.notify, (on) => saveControls({ flip: { notify: on } }), !data.flip?.enabled));
  flip.appendChild(controlNumber("Порог уведомлений, п.", data.flip?.notifyMin ?? 8, (value) => saveControls({ flip: { notifyMin: value } })));
  columns.set("flip", flip);

  const ducats = document.createElement("div");
  ducats.className = "controls-module";
  ducats.appendChild(controlSwitch("Поиск ордеров", !!data.orders?.enabled, (on) => saveControls({ orders: { enabled: on } })));
  ducats.appendChild(controlSwitch("Уведомления", !!data.orders?.notify, (on) => saveControls({ orders: { notify: on } }), !data.orders?.enabled));
  ducats.appendChild(controlNumber("Дукатов за трейд", data.orders?.notifyDucats ?? 600, (value) => saveControls({ orders: { notifyDucats: value } })));
  ducats.appendChild(controlNumber("Дукатов за платину", data.orders?.notifyRatio ?? 10, (value) => saveControls({ orders: { notifyRatio: value } })));
  columns.set("ducats", ducats);

  const vosfor = document.createElement("div");
  vosfor.className = "controls-module";
  const segments = document.createElement("div");
  segments.className = "controls-segments";
  const mode = data.vosfor?.mode || "all";
  for (const [value, label] of [["off", "Выкл"], ["all", "Все"], ["packs", "Паки"]]) {
    const option = document.createElement("button");
    option.type = "button";
    option.textContent = label;
    option.className = `controls-segment${mode === value ? " is-on" : ""}`;
    option.setAttribute("aria-pressed", mode === value ? "true" : "false");
    option.addEventListener("click", () => saveControls({ vosfor: { mode: value } }));
    segments.appendChild(option);
  }
  vosfor.appendChild(segments);
  columns.set("vosfor", vosfor);

  const rivens = document.createElement("div");
  rivens.className = "controls-module";
  const archiveSetting = document.createElement("div");
  archiveSetting.className = "controls-setting";
  archiveSetting.appendChild(controlSwitch("Фоновое пополнение базы", data.rivens?.archiveEnabled !== false, (on) => saveControls({ rivens: { archiveEnabled: on } })));
  const archiveHelp = document.createElement("span");
  archiveHelp.className = "help";
  archiveHelp.innerHTML = `
    <button type="button" class="help-mark" aria-label="Что делает фоновое пополнение" aria-describedby="archive-help">?</button>
    <span class="help-tip" id="archive-help" role="tooltip">В фоне ищет контракты и сохраняет их в локальную базу для оценок и цены под ролл. Выключение останавливает новые запросы, уже собранные данные остаются.</span>
  `;
  archiveSetting.appendChild(archiveHelp);
  rivens.appendChild(archiveSetting);
  columns.set("rivens", rivens);

  for (const [key, column] of columns) {
    column.dataset.controlsPanel = key;
    column.id = `controls-panel-${key}`;
    controlsListEl.appendChild(column);
  }
  paintControlsTabs();
  measureControlsPanels();
}

function isLinkSuggestion(item) {
  return item.action?.type === "trade-link";
}

function notificationActions(item) {
  const actions = document.createElement("div");
  actions.className = "note-actions";
  for (const [decision, text, label] of [["accept", "✓", "Связать ордера"], ["reject", "×", "Отклонить предложение"]]) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `note-decision is-${decision}`;
    button.dataset.id = item.id;
    button.dataset.decision = decision;
    button.textContent = text;
    button.title = label;
    button.setAttribute("aria-label", label);
    actions.appendChild(button);
  }
  return actions;
}

toastEl.addEventListener("click", (event) => {
  const button = event.target.closest("[data-decision]");
  if (button) {
    event.stopPropagation();
    resolveItem(button.dataset.id, button.dataset.decision === "accept");
  } else {
    openItem(shownToast);
  }
});
listEl.addEventListener("click", (event) => {
  const button = event.target.closest("[data-id]");
  if (!button) return;
  if (button.dataset.decision) {
    event.stopPropagation();
    resolveItem(button.dataset.id, button.dataset.decision === "accept");
  } else {
    openItem(button.dataset.id);
  }
});

async function refreshTasks() {
  try {
    const response = await fetch("/api/tasks");
    if (!response.ok) return;
    const payload = await response.json();
    taskItems = payload.items || [];
    tasksBadgeEl.hidden = !taskItems.some((task) => task.running);
    if (!tasksEl.hidden) renderTasks();
  } catch (error) {
    return;
  }
}

function renderTasks() {
  tasksListEl.replaceChildren();
  if (!taskItems.length) {
    const empty = document.createElement("p");
    empty.className = "hint";
    empty.textContent = "Пока нет задач.";
    tasksListEl.appendChild(empty);
    return;
  }
  const statusNames = { queued: "В очереди", running: "Выполняется", done: "Готово", error: "Ошибка", cancelled: "Отменено" };
  for (const task of taskItems) {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.taskId = task.id;
    button.className = task.status === "done" ? "note is-read" : "note";
    const title = document.createElement("strong");
    title.textContent = task.kind === "baron" ? "Дукатный киоск" : task.kind === "roll-helper" ? "Сбор цен статов" : "Оценка разлома";
    const body = document.createElement("span");
    const label = task.origin?.label || task.origin?.weaponName || task.weapon || "Фоновая задача";
    const status = statusNames[task.status] || task.status;
    const progress = task.running ? ` · ${task.doneCount || 0}/${task.total || 0}` : "";
    body.textContent = `${label} · ${status}${progress}`;
    button.append(title, body);
    tasksListEl.appendChild(button);
  }
}

tasksListEl.addEventListener("click", (event) => {
  const button = event.target.closest("[data-task-id]");
  if (button) openTaskLocation(button.dataset.taskId);
});

function openTaskLocation(id) {
  const task = taskItems.find((item) => String(item.id) === String(id));
  const isBaron = task?.kind === "baron";
  const target = new URL(isBaron ? "/trade?baron=result" : `/rivens?task=${encodeURIComponent(id)}`, location.origin);
  setPanelOpen(tasksEl, false);
  if (target.pathname === location.pathname) {
    history.pushState({}, "", target.href);
    window.dispatchEvent(new CustomEvent(isBaron ? "ninja:baron" : "ninja:task", { detail: id }));
  } else {
    location.href = target.href;
  }
}

async function refreshInbox() {
  try {
    const response = await fetch("/api/notifications");
    if (!response.ok) return;
    const payload = await response.json();
    items = payload.items || [];
    const unread = items.filter((item) => !item.read);
    badgeEl.hidden = unread.length === 0;
    renderList();
    const newest = unread.find((item) => !toasted.has(item.id));
    if (newest) {
      toasted.add(newest.id);
      showToast(newest);
    }
  } catch (error) {
    return;
  }
}

function renderList() {
  listEl.replaceChildren();
  if (items.length === 0) {
    const empty = document.createElement("p");
    empty.className = "hint";
    empty.textContent = "Пока пусто.";
    listEl.appendChild(empty);
    return;
  }
  for (const item of items) {
    const actionable = isLinkSuggestion(item);
    const button = document.createElement(actionable ? "div" : "button");
    if (!actionable) button.type = "button";
    button.dataset.id = item.id;
    button.className = item.read ? "note is-read" : "note";
    const title = document.createElement("strong");
    title.textContent = item.title;
    const body = document.createElement("span");
    body.textContent = item.body;
    button.append(title, body);
    if (actionable) button.appendChild(notificationActions(item));
    listEl.appendChild(button);
  }
}

function showToast(item) {
  window.clearTimeout(toastTimer);
  if (!toastEl.hidden && shownToast && shownToast !== item.id) {
    toastEl.classList.add("is-sinking");
    window.setTimeout(() => present(item), 280);
    return;
  }
  present(item);
}

function present(item) {
  toastEl.classList.remove("is-sinking");
  toastEl.hidden = false;
  toastEl.replaceChildren();
  const title = document.createElement("strong");
  title.textContent = item.title;
  const body = document.createElement("span");
  body.textContent = item.body;
  toastEl.append(title, body);
  if (isLinkSuggestion(item)) toastEl.appendChild(notificationActions(item));
  shownToast = item.id;
  toastTimer = window.setTimeout(() => sinkToast(), 6000);
}

function sinkToast() {
  if (toastEl.hidden) return;
  toastEl.classList.add("is-sinking");
  window.setTimeout(() => {
    toastEl.hidden = true;
    toastEl.classList.remove("is-sinking");
    shownToast = "";
  }, 280);
}

async function resolveItem(id, accept) {
  const buttons = dock.querySelectorAll(`[data-id="${id}"][data-decision]`);
  for (const button of buttons) button.disabled = true;
  try {
    const response = await fetch("/api/trade/link-suggestion", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id, accept }),
    });
    const payload = await response.json();
    if (!response.ok || !payload.ok) throw new Error(payload.error || "Не удалось обработать предложение");
    items = payload.items || [];
    badgeEl.hidden = !items.some((item) => !item.read);
    renderList();
    if (shownToast === id) sinkToast();
  } catch (error) {
    for (const button of buttons) button.disabled = false;
    showToast({ id: `link-error-${Date.now()}`, title: "Ошибка линковки", body: error.message });
  }
}

async function markAllRead() {
  if (!items.some((item) => !item.read)) return;
  for (const item of items) item.read = true;
  badgeEl.hidden = true;
  renderList();
  try {
    await fetch("/api/notifications/read", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ all: true }),
    });
  } catch (error) {
    return;
  }
  refreshInbox();
}

async function openItem(id) {
  const item = items.find((entry) => entry.id === id);
  if (!item) return;
  await fetch("/api/notifications/read", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id }),
  });
  if (shownToast === id) sinkToast();
  if (item.href) {
    const target = new URL(item.href, location.origin);
    const task = target.searchParams.get("task");
    const baron = target.searchParams.has("baron");
    if (target.origin === location.origin && target.pathname === location.pathname && (task || baron)) {
      history.pushState({}, "", target.href);
      window.dispatchEvent(new CustomEvent(baron ? "ninja:baron" : "ninja:task", { detail: task }));
    } else {
      location.href = item.href;
    }
  } else refreshInbox();
}

refreshInbox();
refreshTasks();
setInterval(refreshInbox, 4000);
setInterval(refreshTasks, 2000);

window.paintSkeletonRows = function (tbody, count, columns) {
  if (!tbody) return;
  tbody.replaceChildren();
  for (let i = 0; i < count; i += 1) {
    const tr = document.createElement("tr");
    tr.className = "skel-row";
    tr.setAttribute("aria-hidden", "true");
    for (let c = 0; c < columns; c += 1) {
      const td = document.createElement("td");
      const bar = document.createElement("span");
      bar.className = "skel";
      bar.style.width = `${48 + ((i * 17 + c * 29) % 45)}%`;
      td.appendChild(bar);
      tr.appendChild(td);
    }
    tbody.appendChild(tr);
  }
};

window.clearSkeletons = function (root) {
  if (!root) return;
  root.querySelectorAll(".skel-row, .skel-card").forEach((node) => node.remove());
};

window.whisperText = function ({ seller, name, nameEn = "", rank = null, quantity = 1, price, totalPrice = null, side = "buy" }) {
  if (!seller || !name || !Number.isFinite(price)) return "";
  const tradeName = nameEn || name;
  const total = Number.isFinite(totalPrice) ? Math.round(totalPrice) : Math.round(price * Math.max(1, quantity || 1));
  const label = rank == null ? tradeName : `${tradeName} (rank ${rank})`;
  const qty = quantity > 1 ? ` (x${quantity})` : "";
  const action = side === "sell" ? "sell" : "buy";
  return `/w ${seller} Hi! I want to ${action}: "${label}"${qty} for ${total} platinum. (ninja.market)`;
};

window.copyText = async function (text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch (error) {
    const area = document.createElement("textarea");
    area.value = text;
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    let ok = false;
    try {
      ok = document.execCommand("copy");
    } catch (error2) {
      ok = false;
    }
    area.remove();
    return ok;
  }
};

window.whisperButton = function (fields) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "icon-button whisper-button";
  button.title = "Скопировать сообщение торговцу";
  button.setAttribute("aria-label", `Скопировать сообщение для ${fields.seller || "торговца"}`);
  button.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">
    <path d="M4 6h16v10H9l-5 4V6Z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"></path>
    <path d="M8 10h8M8 13h5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"></path>
  </svg>`;
  button.addEventListener("click", async () => {
    const text = window.whisperText(fields);
    if (!text) return;
    if (await window.copyText(text)) {
      button.classList.add("is-busy");
      window.setTimeout(() => button.classList.remove("is-busy"), 1200);
    }
  });
  return button;
};

document.body.insertAdjacentHTML("beforeend", `
  <div id="settings-modal" class="modal" hidden>
    <section class="modal-card create-dialog settings-dialog" role="dialog" aria-modal="true" aria-labelledby="settings-title">
      <button type="button" id="settings-close" class="icon-button modal-close" aria-label="Закрыть" title="Закрыть">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>
      </button>
      <h2 id="settings-title">Настройки</h2>
      <h3>Хранилище данных
        <span class="help">
          <button type="button" class="help-mark" aria-label="Как работает хранилище" aria-describedby="settings-storage-help">?</button>
          <span class="help-tip" id="settings-storage-help" role="tooltip">Переносятся база, каталог и данные WebView. Логи и временные файлы не переносятся. Существующие файлы в новой папке не перезаписываются. После успешной синхронизации старая папка удаляется.</span>
        </span>
      </h3>
      <label class="create-field" for="settings-current">Текущая папка
        <input id="settings-current" readonly>
      </label>
      <label class="create-field" for="settings-path">Новая папка
        <span class="settings-path-controls">
          <input id="settings-path" readonly placeholder="Папка не выбрана">
          <button type="button" id="settings-browse" class="refresh is-tonal">Выбрать</button>
        </span>
      </label>
      <div class="settings-size-row">
        <span>Текущий размер:</span>
        <span id="settings-size">—</span>
        <label for="settings-limit">Максимум</label>
        <div class="controls-number settings-limit-control">
          <input id="settings-limit" type="number" min="400" step="100" value="1024">
          <span class="create-unit">МБ</span>
          <span class="help">
            <button type="button" class="help-mark" aria-label="Как работает ограничение размера" aria-describedby="settings-limit-help">?</button>
            <span class="help-tip" id="settings-limit-help" role="tooltip">Ограничение касается прежде всего архива модов разлома, который нужен для точной и оперативной работы с ними. При превышении удаляются самые старые контракты до примерно 80% лимита. Настройки, ордера и другие пользовательские данные не затрагиваются.</span>
          </span>
        </div>
      </div>
      <p id="settings-progress" class="hint" role="status"></p>
      <p id="settings-error" class="error" hidden></p>
      <div class="modal-actions">
        <button type="button" id="settings-start" class="refresh is-tonal" disabled>Начать перенос</button>
        <button type="button" id="settings-restart" class="refresh" hidden>Завершить и перезапустить</button>
      </div>
    </section>
  </div>
`);

const settingsModalEl = document.querySelector("#settings-modal");
const settingsCurrentEl = document.querySelector("#settings-current");
const settingsPathEl = document.querySelector("#settings-path");
const settingsBrowseEl = document.querySelector("#settings-browse");
const settingsStartEl = document.querySelector("#settings-start");
const settingsRestartEl = document.querySelector("#settings-restart");
const settingsCloseEl = document.querySelector("#settings-close");
const settingsProgressEl = document.querySelector("#settings-progress");
const settingsErrorEl = document.querySelector("#settings-error");
const settingsSizeEl = document.querySelector("#settings-size");
const settingsLimitEl = document.querySelector("#settings-limit");
let settingsPollTimer = 0;
let settingsDesktop = false;

function settingsShowError(text) {
  settingsErrorEl.hidden = !text;
  settingsErrorEl.textContent = text;
}

function settingsFormatBytes(value) {
  if (!Number.isFinite(value)) return "—";
  return `${(value / 1024 ** 2).toFixed(1)} МБ`;
}

function settingsPaint(data) {
  settingsDesktop = Boolean(data.desktop);
  if (Number.isFinite(data.currentBytes)) settingsSizeEl.textContent = settingsFormatBytes(data.currentBytes);
  if (Number.isFinite(data.limitMb) && document.activeElement !== settingsLimitEl) settingsLimitEl.value = data.limitMb;
  settingsCurrentEl.value = data.currentPath || "";
  if (data.destination) settingsPathEl.value = data.destination;
  const state = data.state || "idle";
  const copying = state === "copying";
  const finalizing = state === "finalizing" || state === "done";
  const ready = state === "ready";
  settingsBrowseEl.disabled = !settingsDesktop || copying || finalizing || ready;
  settingsStartEl.hidden = ready || finalizing;
  settingsStartEl.disabled = !settingsDesktop || !settingsPathEl.value.trim() || copying;
  settingsRestartEl.hidden = !ready;
  settingsRestartEl.disabled = !ready;
  settingsLimitEl.disabled = !settingsDesktop || finalizing;
  settingsProgressEl.textContent = copying
    ? `Копирование: ${data.done || 0}/${data.total || 0} файлов. Окно можно закрыть, приложение продолжит работать.`
    : ready
      ? "Копия готова. При завершении приложение синхронизирует изменения и перезапустится."
      : finalizing
        ? "Перезапуск…"
        : settingsDesktop ? "" : "Перенос доступен в desktop-версии.";
  settingsShowError(data.error || "");
  window.clearTimeout(settingsPollTimer);
  if (copying && !settingsModalEl.hidden) settingsPollTimer = window.setTimeout(settingsLoad, 500);
}

async function settingsLoad() {
  try {
    const response = await fetch("/api/settings/storage");
    const payload = await response.json();
    settingsPaint(payload);
  } catch (error) {
    settingsShowError("Не удалось получить настройки хранилища.");
  }
}

function openSettings() {
  settingsModalEl.hidden = false;
  settingsShowError("");
  settingsLoad();
}

function closeSettings() {
  settingsModalEl.hidden = true;
  window.clearTimeout(settingsPollTimer);
}

async function settingsAction(body) {
  settingsBrowseEl.disabled = true;
  settingsStartEl.disabled = true;
  try {
    const response = await fetch("/api/settings/storage", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const payload = await response.json();
    if (body.action === "browse") {
      if (payload.path) settingsPathEl.value = payload.path;
      settingsStartEl.disabled = !payload.path;
      settingsBrowseEl.disabled = !settingsDesktop;
      settingsShowError(payload.error || "");
    } else if (body.action === "restart" && payload.ok) {
      settingsRestartEl.disabled = true;
      settingsProgressEl.textContent = "Перезапуск…";
    } else if (payload.error && !payload.state) {
      settingsShowError(payload.error);
      settingsBrowseEl.disabled = !settingsDesktop;
      settingsStartEl.disabled = !settingsDesktop || !settingsPathEl.value.trim();
      settingsRestartEl.disabled = false;
    } else {
      settingsPaint(payload);
      if (body.action === "limit" && !payload.error) {
        window.clearTimeout(settingsPollTimer);
        settingsPollTimer = window.setTimeout(settingsLoad, 1000);
      }
    }
  } catch (error) {
    settingsBrowseEl.disabled = !settingsDesktop;
    settingsStartEl.disabled = !settingsDesktop || !settingsPathEl.value.trim();
    settingsShowError("Не удалось связаться с локальным сервером.");
  }
}

settingsLimitEl.addEventListener("change", () => settingsAction({ action: "limit", limitMb: Number(settingsLimitEl.value) }));
settingsBrowseEl.addEventListener("click", () => settingsAction({ action: "browse" }));
settingsStartEl.addEventListener("click", () => settingsAction({ action: "start", path: settingsPathEl.value }));
settingsRestartEl.addEventListener("click", () => settingsAction({ action: "restart" }));
settingsCloseEl.addEventListener("click", closeSettings);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !settingsModalEl.hidden) {
    event.stopImmediatePropagation();
    closeSettings();
  }
}, true);

function positionModalHelp(help) {
  const tip = help.querySelector(".help-tip");
  if (!tip) return;
  const anchor = help.getBoundingClientRect();
  const margin = 12;
  const width = Math.min(360, window.innerWidth - margin * 2);
  tip.style.width = `${width}px`;
  tip.style.maxHeight = `${window.innerHeight - margin * 2}px`;
  tip.style.left = `${Math.max(margin, Math.min(anchor.left, window.innerWidth - width - margin))}px`;
  let top = anchor.bottom + 8;
  const height = tip.offsetHeight;
  if (top + height > window.innerHeight - margin) top = Math.max(margin, anchor.top - height - 8);
  tip.style.top = `${top}px`;
}

function scheduleModalHelp(help) {
  requestAnimationFrame(() => positionModalHelp(help));
}

document.addEventListener("mouseover", (event) => {
  const help = event.target.closest(".modal .help, .inbox .help");
  if (help) scheduleModalHelp(help);
});
document.addEventListener("focusin", (event) => {
  const help = event.target.closest(".modal .help, .inbox .help");
  if (help) scheduleModalHelp(help);
});
window.addEventListener("resize", () => {
  const help = document.querySelector(".modal .help:hover, .modal .help:focus-within, .inbox .help:hover, .inbox .help:focus-within");
  if (help) positionModalHelp(help);
});
document.addEventListener("scroll", () => {
  const help = document.querySelector(".modal .help:hover, .modal .help:focus-within, .inbox .help:hover, .inbox .help:focus-within");
  if (help) positionModalHelp(help);
}, true);

const STATUS_LABEL = {
  ingame: "В игре",
  online: "В сети",
  invisible: "Невидимый",
  offline: "Не в сети",
};

const profile = document.createElement("div");
profile.className = "profile";
profile.tabIndex = 0;
profile.hidden = true;
let lastProfile = null;
let localStatusPending = false;

function mountProfile() {
  const top = document.querySelector(".top");
  if (!top) {
    profile.classList.add("is-fixed");
    document.body.appendChild(profile);
    return;
  }
  const side = document.createElement("div");
  side.className = "top-side";
  for (const node of [...top.children].slice(1)) side.appendChild(node);
  side.prepend(profile);
  top.appendChild(side);
}

function paintProfile(me) {
  lastProfile = me;
  profile.hidden = false;
  profile.replaceChildren();
  const letter = (me.name || "?").slice(0, 1);
  const avatar = document.createElement(me.avatar ? "img" : "span");
  avatar.className = "profile-avatar";
  if (me.avatar) {
    avatar.src = me.avatar;
    avatar.alt = "";
    avatar.draggable = false;
    avatar.addEventListener("error", () => {
      const fallback = document.createElement("span");
      fallback.className = "profile-avatar";
      fallback.textContent = letter;
      avatar.replaceWith(fallback);
    });
  } else {
    avatar.textContent = letter;
  }
  const text = document.createElement("div");
  text.className = "profile-text";
  const name = document.createElement("strong");
  name.className = "profile-name";
  name.textContent = me.name || "";
  const status = document.createElement("span");
  const current = me.status || "offline";
  status.className = me.error ? "profile-status is-error" : `profile-status is-${me.kind === "user" ? current : "guest"}`;
  status.textContent = me.error || (me.kind === "user" ? STATUS_LABEL[current] || "Не в сети" : "Гостевой вход");
  if ((localStatusPending || me.pending) && !me.error) {
    status.textContent = "Ожидание";
    status.title = "Идёт изменение статуса на Маркете";
    setTimeout(loadProfile, 3000);
  }
  text.append(name, status);
  profile.append(avatar, text);
  const menu = document.createElement("div");
  menu.className = "profile-menu";
  const card = document.createElement("div");
  card.className = "profile-menu-card";
  if (me.kind === "user" && !me.error) {
    for (const key of ["ingame", "online", "invisible"]) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = key === current ? "is-current" : "";
      button.textContent = STATUS_LABEL[key];
      button.addEventListener("click", () => chooseStatus(key));
      card.appendChild(button);
    }
    const rule = document.createElement("div");
    rule.className = "profile-menu-rule";
    card.appendChild(rule);
  }
  const settings = document.createElement("button");
  settings.type = "button";
  settings.className = "profile-settings";
  settings.textContent = "Настройки";
  settings.addEventListener("click", openSettings);
  card.appendChild(settings);
  const logout = document.createElement("button");
  logout.type = "button";
  logout.className = "profile-logout";
  logout.textContent = "Выйти";
  logout.addEventListener("click", async () => {
    await fetch("/api/logout", { method: "POST", credentials: "include" });
    location.href = "/login";
  });
  card.appendChild(logout);
  menu.appendChild(card);
  profile.appendChild(menu);
}

async function chooseStatus(status) {
  const buttons = profile.querySelectorAll(".profile-menu-card button:not(.profile-logout)");
  for (const button of buttons) button.disabled = true;
  localStatusPending = true;
  const statusNode = profile.querySelector(".profile-status");
  if (statusNode) {
    statusNode.textContent = "Ожидание";
    statusNode.title = "Идёт изменение статуса на Маркете";
  }
  try {
    const response = await fetch("/api/profile/status", {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    });
    const payload = await response.json();
    localStatusPending = false;
    if (!response.ok) {
      const name = profile.querySelector(".profile-name");
      paintProfile({
        kind: "user",
        name: name ? name.textContent : "",
        status,
        error: payload.error || "Не удалось сменить статус",
      });
      return;
    }
    paintProfile(payload);
  } catch (error) {
    localStatusPending = false;
    if (lastProfile) paintProfile(lastProfile);
    loadProfile();
  } finally {
    for (const button of profile.querySelectorAll(".profile-menu-card button:not(.profile-logout)")) {
      button.disabled = false;
    }
  }
}

async function loadProfile() {
  try {
    const response = await fetch("/api/me", { credentials: "include" });
    if (!response.ok) return;
    paintProfile(await response.json());
  } catch (error) {
    return;
  }
}

mountProfile();
loadProfile();

let tiltedCard = null;

function tiltFrame(card) {
  return card ? card.querySelector(".mod-frame") : null;
}

function resetTilt(card) {
  const frame = tiltFrame(card);
  if (!frame) return;
  frame.style.width = "";
  frame.style.height = "";
  frame.classList.remove("is-pressed");
  frame.style.setProperty("--yaw", "0deg");
  frame.style.setProperty("--pitch", "0deg");
  card.classList.remove("is-open");
}

function openSize(card) {
  const parent = card.parentElement;
  const gap = parent ? parseFloat(getComputedStyle(parent).columnGap || getComputedStyle(parent).gap) || 0 : 0;
  const room = Math.max(0, gap - 6);
  return {
    room,
    width: (card.offsetWidth || 188) + room * 2,
  };
}

function openFrame(card, frame) {
  card.classList.add("is-open");
  const size = openSize(card);
  if (!frame.dataset.openHeight) {
    frame.style.width = `${size.width}px`;
    frame.style.height = "auto";
    frame.dataset.openHeight = String(Math.max(frame.scrollHeight, 292));
  }
  frame.style.width = `${size.width}px`;
  frame.style.height = `${Number(frame.dataset.openHeight) + size.room * 2}px`;
}

function tiltTarget(node) {
  if (!(node instanceof Element)) return null;
  const card = node.closest(".mod-card");
  if (!card || card.closest(".quote-mod")) return null;
  if (card.classList.contains("is-sealed") || card.classList.contains("rarity-locked")) return null;
  return card;
}

document.addEventListener("pointermove", (event) => {
  const card = tiltTarget(event.target);
  if (tiltedCard && tiltedCard !== card) resetTilt(tiltedCard);
  tiltedCard = card;
  const frame = tiltFrame(card);
  if (!frame) return;
  openFrame(card, frame);
  const box = card.getBoundingClientRect();
  const across = (event.clientX - box.left) / box.width - 0.5;
  const down = (event.clientY - box.top) / box.height - 0.5;
  const pressed = Math.abs(across) > 0.18 || Math.abs(down) > 0.18;
  frame.classList.toggle("is-pressed", pressed);
  frame.style.setProperty("--yaw", `${(across * 14).toFixed(2)}deg`);
  frame.style.setProperty("--pitch", `${(down * -10).toFixed(2)}deg`);
});

document.addEventListener("pointerout", (event) => {
  if (!tiltedCard) return;
  if (tiltTarget(event.relatedTarget) === tiltedCard) return;
  resetTilt(tiltedCard);
  tiltedCard = null;
});
