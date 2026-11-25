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
const editEl = document.querySelector("#edit");
const editForm = document.querySelector("#edit-form");
const editName = document.querySelector("#edit-name");
const editImage = document.querySelector("#edit-image");
const editAuto = document.querySelector("#edit-auto");
const editStrategy = document.querySelector("#edit-strategy");
const editPrice = document.querySelector("#edit-price");
const editQuantity = document.querySelector("#edit-quantity");
const editRankLabel = document.querySelector("#edit-rank-label");
const editRank = document.querySelector("#edit-rank");
const editRankHint = document.querySelector("#edit-rank-hint");
const editError = document.querySelector("#edit-error");
const editDelete = document.querySelector("#edit-delete");
const editCancel = document.querySelector("#edit-cancel");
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
  folding: false,
  editing: "",
  typedPrice: "",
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

function ask(text, onYes, onNo, yesLabel) {
  confirmText.textContent = text;
  confirmYes.textContent = yesLabel || "Поставить";
  state.onYes = onYes;
  state.onNo = onNo;
  confirmEl.hidden = false;
}

function busy() {
  const el = document.activeElement;
  return Boolean(state.folding || state.dragging || (el && rowsEl.contains(el)) || !confirmEl.hidden || !editEl.hidden);
}

editCancel.addEventListener("click", () => closeEdit());
editDelete.addEventListener("click", () => {
  if (state.editing) postAction("/api/trade/delete", state.editing, true);
});
editForm.addEventListener("submit", (event) => {
  event.preventDefault();
  saveEdit();
});
editAuto.addEventListener("change", () => {
  if (editAuto.checked && editPrice.value && editPrice.value !== "9999") state.typedPrice = editPrice.value;
  applyAuto(editAuto.checked, editStrategy.dataset.chosen || "balanced");
});
editStrategy.addEventListener("change", () => {
  editStrategy.dataset.chosen = editStrategy.value;
});
for (const [value, label] of STRATEGIES) {
  if (value === "manual") continue;
  const option = document.createElement("option");
  option.value = value;
  option.textContent = label;
  editStrategy.appendChild(option);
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
  enabledEl.classList.toggle("is-on", enabled);
  enabledEl.setAttribute("aria-pressed", enabled ? "true" : "false");
  enabledEl.disabled = !user;
  const rows = (board?.rows || []).filter((row) => row.type === "sell");
  const groups = board?.groups || [];
  statusEl.textContent = user
    ? `${enabled ? "Цены обновляются" : "Ведение выключено"} · ордеров ${countFormat.format(rows.length)}`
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
  placeRows(orders.get("") || [], 0, false);
  function walk(parentId, depth, collapsed) {
    for (const group of byParent.get(parentId) || []) {
      const header = renderGroup(group, depth, rows, byParent);
      if (collapsed) header.classList.add("is-collapsed");
      rowsEl.appendChild(header);
      const hideChildren = collapsed || folded.has(group.id);
      placeRows(orders.get(group.id) || [], depth + 1, hideChildren);
      walk(group.id, depth + 1, hideChildren);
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
  const nested = glyphButton("Подгруппа", plusIcon(), () => createGroup(group.id));
  const remove = glyphButton("Удалить", crossIcon(), () => deleteGroup(group.id));
  line.append(tally, input);
  name.appendChild(line);
  const tools = document.createElement("td");
  tools.className = "actions";
  const box = document.createElement("span");
  box.className = "row-actions";
  box.append(nested, remove);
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
  select.addEventListener("change", () => saveStrategy(row.id, select.value));
  const strategy = document.createElement("td");
  strategy.appendChild(select);
  tr.append(
    name,
    actions,
    textCell(amount(row.price)),
    textCell(amount(row.quantity)),
    strategy,
  );
  bindOrderDrag(tr, row.id, row.linkId || "");
  bindDrop(tr, row.groupId || "");
  return tr;
}

function rowActions(row) {
  const box = document.createElement("span");
  box.className = "row-actions";
  const sold = iconButton("Продано", soldIcon(), () => sellOrder(row.id));
  const edit = iconButton("Изменить", pencilIcon(), () => openEdit(row));
  box.append(sold, edit);
  if ((row.mod && row.rank === 0 && row.maxRank > 0) || row.linkId) {
    const linked = Boolean(row.linkId);
    const button = iconButton(linked ? "Снять связь" : "Связать ранги", linkIcon(), () => confirmLink(row));
    if (linked) button.classList.add("is-linked");
    box.appendChild(button);
  }
  return box;
}

function confirmLink(row) {
  if (row.linkId) {
    ask(
      "Связь снимется. Ордер максимального ранга удалится с маркета и из портфеля. Ордер нулевого ранга останется.",
      () => postAction("/api/trade/unlink", row.id),
      null,
      "Удалить",
    );
    return;
  }
  ask(
    "Создастся ордер максимального ранга с той же ценой, количеством и видимостью. На маркете это два разных ордера, а здесь они один запас: продажа одного списывает штуку у другого. Если у связанного осталась одна штука, он удаляется. Прокачка в игре остаётся на вас: на максимальный ранг может уйти много эндо.",
    () => postAction("/api/trade/link", row.id),
    null,
    "Создать",
  );
}

async function sellOrder(id) {
  await postAction("/api/trade/sold", id);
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

function openEdit(row) {
  state.editing = row.id;
  editName.textContent = row.name;
  const picture = row.icon || row.thumb || "";
  editImage.hidden = !picture;
  editImage.src = picture;
  state.typedPrice = row.price == null || Number(row.price) === 9999 ? "" : String(row.price);
  editQuantity.value = row.quantity == null ? "" : String(row.quantity);
  const auto = Boolean(row.strategy && row.strategy !== "manual");
  editStrategy.dataset.chosen = auto ? row.strategy : "";
  applyAuto(auto, auto ? row.strategy : "balanced");
  const ranked = Number.isInteger(row.rank) && Number.isInteger(row.maxRank);
  editRankLabel.hidden = !ranked;
  editRankHint.hidden = !ranked;
  if (ranked) {
    editRank.value = String(row.rank);
    editRankHint.textContent = `От 0 до ${countFormat.format(row.maxRank)}.`;
  }
  showEditError("");
  editEl.hidden = false;
  if (editPrice.disabled) editQuantity.focus();
  else editPrice.focus();
}

function applyAuto(on, strategy) {
  editAuto.checked = on;
  editStrategy.hidden = !on;
  editPrice.disabled = on;
  editPrice.placeholder = on ? "Цена выставится автоматически" : "";
  if (on) {
    editStrategy.value = strategy || "balanced";
    editPrice.value = "";
    return;
  }
  editPrice.value = state.typedPrice;
}

function closeEdit() {
  state.editing = "";
  editEl.hidden = true;
  showEditError("");
}

function showEditError(text) {
  editError.hidden = !text;
  editError.textContent = text;
}

async function saveEdit() {
  const auto = editAuto.checked;
  const price = auto ? 9999 : countInput(editPrice.value, 1);
  const quantity = countInput(editQuantity.value, 1);
  if (price == null || quantity == null) {
    showEditError("Цена и количество — целые числа от 1.");
    return;
  }
  const body = {
    id: state.editing,
    price,
    quantity,
    strategy: auto ? editStrategy.value : "manual",
  };
  if (!editRankLabel.hidden) {
    const rank = countInput(editRank.value, 0);
    if (rank == null) {
      showEditError("Ранг — целое число от нуля.");
      return;
    }
    body.rank = rank;
  }
  const payload = await post("/api/trade/edit", body);
  if (!payload) return;
  state.board = payload;
  if (payload.error) {
    showEditError(payload.error);
    return;
  }
  closeEdit();
  render(true);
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
  return '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2.2 5.2h6.2v7.2H2.2z" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M3.4 5.2 5.3 3h4.4l1.9 2.2" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><path d="M10.2 8.2H14M12.2 6.4 14 8.2l-1.8 1.8" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>';
}

function pencilIcon() {
  return '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M9.2 3.2 12.8 6.8 6 13.6H2.4V10z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><path d="M8.2 4.2 11.8 7.8" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>';
}

function linkIcon() {
  return '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M6.6 9.4 9.4 6.6" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><path d="M8.8 4.2 10 3a2.4 2.4 0 0 1 3.4 3.4L12.2 7.6" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/><path d="M7.2 11.8 6 13a2.4 2.4 0 0 1-3.4-3.4l1.2-1.2" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg>';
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
