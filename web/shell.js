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
    <div id="controls-list"></div>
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

function renderControls(data) {
  controlsListEl.replaceChildren();
  const columns = [];

  const trade = document.createElement("div");
  trade.className = "controls-module";
  trade.innerHTML = "<h3>Портфель</h3>";
  trade.appendChild(controlSwitch("Ведение цен", !!data.trade?.enabled, (on) => saveControls({ trade: { enabled: on } })));
  trade.appendChild(controlSwitch("Уведомления", !!data.trade?.notify, (on) => saveControls({ trade: { notify: on } }), !data.trade?.enabled));
  trade.appendChild(controlNumber("Минимальная цена, п.", data.trade?.floor ?? 4, (value) => saveControls({ trade: { floor: value } }), 1));
  columns.push(trade);

  const flip = document.createElement("div");
  flip.className = "controls-module";
  flip.innerHTML = "<h3>Перекуп</h3>";
  flip.appendChild(controlSwitch("Поиск сделок", !!data.flip?.enabled, (on) => saveControls({ flip: { enabled: on } })));
  flip.appendChild(controlSwitch("Уведомления", !!data.flip?.notify, (on) => saveControls({ flip: { notify: on } }), !data.flip?.enabled));
  flip.appendChild(controlNumber("Порог уведомлений, п.", data.flip?.notifyMin ?? 8, (value) => saveControls({ flip: { notifyMin: value } })));
  columns.push(flip);

  const ducats = document.createElement("div");
  ducats.className = "controls-module";
  ducats.innerHTML = "<h3>Дуканатор</h3>";
  ducats.appendChild(controlSwitch("Поиск ордеров", !!data.orders?.enabled, (on) => saveControls({ orders: { enabled: on } })));
  ducats.appendChild(controlSwitch("Уведомления", !!data.orders?.notify, (on) => saveControls({ orders: { notify: on } }), !data.orders?.enabled));
  ducats.appendChild(controlNumber("Дукатов за трейд", data.orders?.notifyDucats ?? 600, (value) => saveControls({ orders: { notifyDucats: value } })));
  ducats.appendChild(controlNumber("Дукатов за платину", data.orders?.notifyRatio ?? 10, (value) => saveControls({ orders: { notifyRatio: value } })));
  columns.push(ducats);

  const vosfor = document.createElement("div");
  vosfor.className = "controls-module";
  vosfor.innerHTML = "<h3>Восфоронатор</h3>";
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
  columns.push(vosfor);

  for (const column of columns) controlsListEl.appendChild(column);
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
    title.textContent = task.kind === "roll-helper" ? "Сбор цен статов" : "Оценка разлома";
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
  const target = new URL(`/rivens?task=${encodeURIComponent(id)}`, location.origin);
  setPanelOpen(tasksEl, false);
  if (target.pathname === location.pathname) {
    history.pushState({}, "", target.href);
    window.dispatchEvent(new CustomEvent("ninja:task", { detail: id }));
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
    if (task && target.origin === location.origin && target.pathname === location.pathname) {
      history.pushState({}, "", target.href);
      window.dispatchEvent(new CustomEvent("ninja:task", { detail: task }));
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

const warmEl = document.createElement("div");
warmEl.className = "warm";
warmEl.hidden = true;
warmEl.innerHTML = `
  <div class="warm-card">
    <h2>Загружаем данные аккаунта</h2>
    <p class="hint">Портфель и моды разлома. Страницы откроются, как только всё будет на месте.</p>
    <div class="warm-track"><div id="warm-fill" class="warm-fill"></div></div>
    <p id="warm-note" class="hint"></p>
    <p id="warm-error" class="error" hidden></p>
    <button id="warm-skip" class="warm-skip" type="button">Продолжить без ожидания</button>
  </div>
`;
document.body.appendChild(warmEl);
const warmFillEl = warmEl.querySelector("#warm-fill");
const warmNoteEl = warmEl.querySelector("#warm-note");
const warmErrorEl = warmEl.querySelector("#warm-error");
const warmSkipEl = warmEl.querySelector("#warm-skip");
// Экран прогрева нужен только модулям, которые тянут данные аккаунта.
const warmNeeded = document.body.hasAttribute("data-warm");
// Пропуск помним в пределах вкладки и эпохи (запуска сервера): новый запуск
// приложения — новый прогрев, и старый пропуск не должен его скрывать.
let warmEpoch = "";
const warmSkipped = () => warmEpoch && sessionStorage.getItem("warm-skip-epoch") === warmEpoch;
warmSkipEl.addEventListener("click", () => {
  if (warmEpoch) sessionStorage.setItem("warm-skip-epoch", warmEpoch);
  warmEl.hidden = true;
});

async function checkWarmup() {
  if (!warmNeeded) return;
  let payload;
  try {
    const response = await fetch("/api/warmup", { credentials: "include" });
    if (!response.ok) return;
    payload = await response.json();
  } catch (error) {
    return;
  }
  if (payload.epoch) warmEpoch = payload.epoch;
  if (payload.guest || payload.done || warmSkipped()) {
    warmEl.hidden = true;
    return;
  }
  warmEl.hidden = false;
  warmFillEl.style.width = `${payload.percent || 0}%`;
  const parts = [];
  const trade = payload.trade;
  if (trade) {
    if (trade.stage === "orders") parts.push("портфель: получаю список ордеров");
    else if (trade.stage === "items") parts.push(`портфель: предметы ${trade.itemsDone || 0}/${trade.itemsTotal || 0}`);
    else if (trade.stage === "done") parts.push("портфель готов");
    else parts.push(`портфель ${trade.doneCount || 0}/${trade.total || 0}`);
  }
  const rivens = payload.rivens;
  if (rivens) {
    if (rivens.stage === "dictionaries") parts.push("моды разлома: справочники");
    else if (rivens.stage === "auctions") {
      parts.push((rivens.auctionsTotal || 0) > 0 ? `моды разлома: аукционы ${rivens.auctionsDone || 0}/${rivens.auctionsTotal}` : "моды разлома: получаю аукционы");
    }
    else if (rivens.stage === "done") parts.push("моды разлома готовы");
    else parts.push(`моды разлома ${rivens.doneCount || 0}/${rivens.total || 0}`);
  }
  warmNoteEl.textContent = parts.join(" · ");
  const errors = [payload.trade && payload.trade.error, payload.rivens && payload.rivens.error].filter(Boolean);
  warmErrorEl.hidden = !errors.length;
  warmErrorEl.textContent = errors.join(" ");
}

checkWarmup();
setInterval(checkWarmup, 700);
