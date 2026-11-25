const dock = document.createElement("div");
dock.className = "dock";
dock.innerHTML = `
  <div id="toast" class="toast" hidden></div>
  <section id="inbox" class="inbox" hidden>
    <h2>Уведомления</h2>
    <div id="inbox-list"></div>
  </section>
  <button type="button" id="bell" class="bell" aria-label="Уведомления">
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <path d="M6 9a6 6 0 1 1 12 0c0 5 2 6 2 6H4s2-1 2-6Z" fill="none" stroke="currentColor" stroke-width="2"></path>
      <path d="M10 18a2 2 0 0 0 4 0" fill="none" stroke="currentColor" stroke-width="2"></path>
    </svg>
    <span id="bell-badge" class="badge-dot" hidden></span>
  </button>
`;
document.body.appendChild(dock);

const toastEl = dock.querySelector("#toast");
const inboxEl = dock.querySelector("#inbox");
const listEl = dock.querySelector("#inbox-list");
const badgeEl = dock.querySelector("#bell-badge");
let items = [];
let toastTimer = 0;
let shownToast = "";
const toasted = new Set();

dock.querySelector("#bell").addEventListener("click", () => {
  inboxEl.hidden = !inboxEl.hidden;
  renderList();
});

toastEl.addEventListener("click", () => openItem(shownToast));
listEl.addEventListener("click", (event) => {
  const button = event.target.closest("[data-id]");
  if (button) openItem(button.dataset.id);
});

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
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.id = item.id;
    button.className = item.read ? "note is-read" : "note";
    const title = document.createElement("strong");
    title.textContent = item.title;
    const body = document.createElement("span");
    body.textContent = item.body;
    button.append(title, body);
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

async function openItem(id) {
  const item = items.find((entry) => entry.id === id);
  if (!item) return;
  await fetch("/api/notifications/read", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id }),
  });
  if (shownToast === id) sinkToast();
  if (item.href) location.href = item.href;
  else refreshInbox();
}

refreshInbox();
setInterval(refreshInbox, 4000);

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
  try {
    const response = await fetch("/api/profile/status", {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    });
    const payload = await response.json();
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
    for (const button of buttons) button.disabled = false;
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
