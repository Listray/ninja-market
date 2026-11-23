const enabledEl = document.querySelector("#enabled");
const newGroupEl = document.querySelector("#new-group");
const floorEl = document.querySelector("#floor");
const statusEl = document.querySelector("#status");
const errorEl = document.querySelector("#error");
const gateEl = document.querySelector("#gate");
const rowsEl = document.querySelector("#rows");
const emptyEl = document.querySelector("#empty");
const confirmEl = document.querySelector("#confirm");
const confirmText = document.querySelector("#confirm-text");
const confirmYes = document.querySelector("#confirm-yes");
const confirmNo = document.querySelector("#confirm-no");
const countFormat = new Intl.NumberFormat("ru-RU");
const FOLD_KEY = "nm-portfolio-folded";

const STRATEGIES = [
  ["manual", "Вручную"],
  ["lightning", "Молниеносная"],
  ["fast", "Быстрая"],
  ["balanced", "Сбалансированная"],
];

const state = {
  me: null,
  board: null,
  enabled: null,
  floor: null,
  saveGen: 0,
  focusGroup: "",
  dragging: "",
  onYes: null,
  onNo: null,
};

const folded = new Set(readFolded());

enabledEl.addEventListener("click", () => {
  if (!state.me || state.me.kind !== "user") return;
  state.enabled = !currentEnabled();
  render();
  saveSettings();
});

newGroupEl.addEventListener("click", () => {
  if (!state.me || state.me.kind !== "user") return;
  createGroup("");
});

floorEl.addEventListener("change", () => {
  const floor = Math.max(1, Number(floorEl.value) || 1);
  state.floor = floor;
  floorEl.value = String(floor);
  saveSettings();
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

function currentEnabled() {
  if (state.enabled !== null) return state.enabled;
  return Boolean(state.board?.enabled);
}

function closeConfirm() {
  state.onYes = null;
  state.onNo = null;
  confirmEl.hidden = true;
}

function ask(text, onYes, onNo) {
  confirmText.textContent = text;
  state.onYes = onYes;
  state.onNo = onNo;
  confirmEl.hidden = false;
}

function busy() {
  const el = document.activeElement;
  return Boolean(state.dragging || (el && rowsEl.contains(el)) || !confirmEl.hidden);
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

async function saveSettings() {
  const gen = ++state.saveGen;
  const payload = await post("/api/trade/settings", {
    enabled: currentEnabled(),
    floor: state.floor == null ? Number(floorEl.value) || 4 : state.floor,
  });
  if (!payload || gen !== state.saveGen) return;
  state.board = payload;
  state.enabled = payload.enabled;
  state.floor = payload.floor;
  render();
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
  if (state.enabled === null) state.enabled = state.board.enabled;
  if (state.floor === null) {
    state.floor = state.board.floor;
    floorEl.value = String(state.board.floor);
  }
  render();
}

function render(force) {
  const user = state.me && state.me.kind === "user";
  gateEl.hidden = user;
  newGroupEl.disabled = !user;
  const board = state.board;
  errorEl.hidden = !board?.error;
  errorEl.textContent = board?.error || "";
  const enabled = currentEnabled();
  enabledEl.textContent = enabled ? "Ведение включено" : "Ведение выключено";
  enabledEl.classList.toggle("is-on", enabled);
  enabledEl.disabled = !user;
  const rows = (board?.rows || []).filter((row) => row.type === "sell");
  const groups = board?.groups || [];
  statusEl.textContent = user
    ? `${enabled ? "Цены обновляются" : "Цены только считаются"} · ордеров ${countFormat.format(rows.length)}`
    : "Нужен вход";
  emptyEl.hidden = !user || rows.length !== 0 || groups.length !== 0;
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
  for (const row of orders.get("") || []) {
    rowsEl.appendChild(renderRow(row, board.checking, 0));
  }
  function walk(parentId, depth) {
    for (const group of byParent.get(parentId) || []) {
      rowsEl.appendChild(renderGroup(group, depth, rows, byParent));
      if (!folded.has(group.id)) {
        for (const row of orders.get(group.id) || []) {
          rowsEl.appendChild(renderRow(row, board.checking, depth + 1));
        }
        walk(group.id, depth + 1);
      }
    }
  }
  walk("", 0);
  if (state.focusGroup) {
    const input = rowsEl.querySelector(`[data-group="${CSS.escape(state.focusGroup)}"]`);
    state.focusGroup = "";
    if (input) {
      input.focus();
      input.select();
    }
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
  const name = document.createElement("td");
  const line = document.createElement("div");
  line.className = "tree";
  line.style.setProperty("--depth", String(depth));
  const open = !folded.has(group.id);
  line.appendChild(foldButton(group.id, open));
  const input = document.createElement("input");
  input.className = "group-name";
  input.value = group.name;
  input.setAttribute("aria-label", "Название группы");
  input.dataset.group = group.id;
  input.addEventListener("change", () => {
    const title = input.value.trim();
    if (!title || title === group.name) {
      input.value = group.name;
      return;
    }
    renameGroup(group.id, title);
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") input.blur();
    if (event.key === "Escape") {
      input.value = group.name;
      input.blur();
    }
  });
  const nested = document.createElement("button");
  nested.type = "button";
  nested.className = "text-button";
  nested.textContent = "Подгруппа";
  nested.addEventListener("click", () => createGroup(group.id));
  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "text-button";
  remove.textContent = "Удалить";
  remove.addEventListener("click", () => deleteGroup(group.id));
  line.append(input, nested, remove);
  name.appendChild(line);
  const covered = ordersInSubtree(rows, groupList(byParent), group.id);
  tr.append(name, blank(), blank(), blank(), strategyCell(group.id, group.name, covered, childrenOf(groupList(byParent), group.id).length > 0));
  bindDrop(tr, group.id);
  return tr;
}

function groupList(byParent) {
  const groups = [];
  for (const list of byParent.values()) groups.push(...list);
  return groups;
}

function foldButton(id, open) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "fold";
  button.textContent = open ? "▾" : "▸";
  button.setAttribute("aria-expanded", open ? "true" : "false");
  button.setAttribute("aria-label", open ? "Свернуть" : "Развернуть");
  button.addEventListener("click", () => {
    if (folded.has(id)) folded.delete(id);
    else folded.add(id);
    localStorage.setItem(FOLD_KEY, JSON.stringify([...folded]));
    render(true);
  });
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

function renderRow(row, checking, depth) {
  const tr = document.createElement("tr");
  const name = document.createElement("td");
  const wrap = document.createElement("div");
  wrap.className = "name tree";
  wrap.style.setProperty("--depth", String(depth));
  const link = document.createElement("a");
  link.href = row.slug ? `https://warframe.market/items/${row.slug}` : "#";
  link.target = "_blank";
  link.rel = "noopener";
  link.textContent = row.name;
  if (row.thumb) {
    const img = document.createElement("img");
    img.className = "item-thumb";
    img.src = row.thumb;
    img.alt = "";
    img.draggable = false;
    wrap.appendChild(img);
  }
  wrap.appendChild(link);
  if (row.variant) {
    const variant = document.createElement("span");
    variant.className = "rank";
    variant.textContent = row.variant;
    wrap.appendChild(variant);
  }
  if (!row.visible) {
    const hidden = document.createElement("span");
    hidden.className = "rank";
    hidden.textContent = "скрыт";
    wrap.appendChild(hidden);
  }
  name.appendChild(wrap);
  const select = document.createElement("select");
  select.className = "strategy";
  for (const [value, label] of STRATEGIES) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    option.selected = row.strategy === value;
    select.appendChild(option);
  }
  select.addEventListener("change", () => saveStrategy(row.id, select.value));
  const strategy = document.createElement("td");
  strategy.appendChild(select);
  tr.append(
    name,
    textCell(amount(row.price)),
    textCell(amount(row.quantity)),
    targetCell(row, checking),
    strategy,
  );
  bindOrderDrag(tr, row.id);
  bindDrop(tr, row.groupId || "");
  return tr;
}

function bindOrderDrag(tr, orderId) {
  tr.draggable = true;
  tr.dataset.orderId = orderId;
  tr.addEventListener("dragstart", (event) => {
    if (event.target.closest("select, button, input")) {
      event.preventDefault();
      return;
    }
    state.dragging = orderId;
    event.dataTransfer.setData("text/plain", orderId);
    event.dataTransfer.effectAllowed = "move";
    tr.classList.add("is-dragging");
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
    const current = (state.board?.rows || []).find((item) => item.id === orderId);
    if (current && (current.groupId || "") === groupId) return;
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

function targetCell(row, checking) {
  const td = document.createElement("td");
  const wrap = document.createElement("div");
  wrap.className = "target";
  if (checking === row.id) wrap.appendChild(mark("spin", "Считается"));
  const text = document.createElement("span");
  text.textContent = amount(row.target);
  wrap.appendChild(text);
  td.appendChild(wrap);
  return td;
}

function mark(kind, title) {
  const span = document.createElement("span");
  span.className = `mark mark-${kind}`;
  span.title = title;
  span.textContent = "";
  return span;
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
