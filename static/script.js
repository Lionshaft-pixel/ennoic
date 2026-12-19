/* yes, I vibecoded the frontend */

"use strict";

const API_URL = "/api/chat";
const TASKS_URL = "/api/tasks";
const USER_ID = document.getElementById("app").dataset.userId;
const STORAGE_KEY = `ennoic-mind:conversations:${USER_ID}`;
const ACTIVE_ID_KEY = `ennoic-mind:active-conversation:${USER_ID}`;
const LANGUAGE_KEY = `ennoic-mind:language:${USER_ID}`;
const NICKNAME_UPDATE_KEY = `ennoic-mind:nickname-update:${USER_ID}`;
const PANEL_SIZE_KEY = "ennoic-mind:panel-size";
const TASK_PANEL_KEY = "ennoic-mind:task-panel";

const $ = (id) => document.getElementById(id);
const els = {
  app: $("app"), sidebar: $("sidebar"), toggle: $("toggle-sidebar"),
  mobileToggle: $("mobile-menu-toggle"), sidebarBackdrop: $("sidebar-backdrop"),
  sidebarClose: $("sidebar-close"), main: document.querySelector(".main"),
  mobileViewSwitch: document.querySelector(".mobile-view-switch"),
  mobileChat: $("show-chat-view"), mobileTasks: $("show-tasks-view"),
  chatPanel: $("chat-panel"),
  taskDashboard: $("task-dashboard"), collapseTasks: $("collapse-tasks"), restoreTasks: $("restore-tasks"),
  panelDivider: $("panel-divider"), workspaceGrid: $("workspace-grid"),
  newChat: $("new-chat"), search: $("search"), list: $("history-list"), listEmpty: $("history-empty"),
  historyStatus: $("history-status"),
  thread: $("thread"), stage: $("stage"), greeting: $("greeting"), empty: $("empty-state"), messages: $("messages"),
  starter: $("conversation-starter"), accountName: $("open-settings"),
  avatars: [...document.querySelectorAll(".rail .avatar, .dashboard-avatar")],
  form: $("composer"), input: $("composer-input"), send: $("send"),
  openSettings: $("open-settings"),
  upgrade: $("app-upgrade"),
  taskFilters: $("task-filters"), taskSearch: $("task-search"), taskList: $("task-list"),
  taskStatus: $("task-status"), createTask: $("create-task"), taskEditor: $("task-editor"),
  taskEditorForm: $("task-editor-form"), taskEditorTitle: $("task-editor-title"),
  taskTitle: $("task-title-input"), taskDescription: $("task-description-input"),
  taskProject: $("task-project-input"), taskDeadline: $("task-deadline-input"),
  taskDueTime: $("task-due-time-input"), taskPriority: $("task-priority-input"), taskFormError: $("task-form-error"),
  cancelTask: $("cancel-task"), saveTask: $("save-task"),
};

let conversations = loadConversations();
let activeId = loadActiveConversationId(); // null means "new conversation, nothing sent yet"
let language = loadLanguagePreference();
let panelSizes = loadPanelSizes();
let loading = false;
let taskView = "today";
let editingTaskId = null;
const mobile = window.matchMedia("(max-width: 940px)");
const stackedPanels = window.matchMedia("(max-width: 940px)");
const t = (key, values) => EnnoicI18n.translate(language, key, values);
let hasMoreConversationHistory = false;
let conversationHistoryLimit = null;
let initialHistoryLoaded = false;
const conversationsStartedDuringLoad = new Set();
let previousConversationStarter = els.starter.textContent;

function chooseConversationStarter() {
  previousConversationStarter = window.EnnoicConversationStarters.choose(language, previousConversationStarter);
  els.starter.textContent = previousConversationStarter;
}

function updateGreeting() {
  const hour = new Date().getHours();
  const nickname = els.app.dataset.userNickname.trim();
  if (hour >= 21 || hour < 5) {
    els.greeting.textContent = nickname
      ? t("greetingLateNamed", { nickname })
      : t("greetingLate");
    document.documentElement.classList.add("greeting-ready");
    return;
  }
  const greetingKey = hour < 12 ? "greetingMorning"
    : hour < 17 ? "greetingAfternoon" : "greetingEvening";
  els.greeting.textContent = `${t(greetingKey)}${nickname ? `, ${nickname}` : ""}.`;
  document.documentElement.classList.add("greeting-ready");
}

function applyDashboardNickname(nickname) {
  const savedNickname = typeof nickname === "string" ? nickname.trim() : "";
  const accountName = savedNickname || t("accountFallback");
  els.app.dataset.userNickname = savedNickname;
  els.accountName.textContent = accountName;
  els.avatars.forEach((avatar) => {
    avatar.textContent = [...accountName][0].toLocaleUpperCase(language);
    if (avatar.classList.contains("avatar")) avatar.setAttribute("aria-label", accountName);
  });
}

function applyNicknameUpdate(serialized) {
  if (!serialized) return;
  try {
    const update = JSON.parse(serialized);
    if (typeof update.nickname === "string") applyDashboardNickname(update.nickname);
  } catch { /* Ignore malformed local profile notifications. */ }
}

window.addEventListener("storage", (event) => {
  if (event.key === NICKNAME_UPDATE_KEY && event.newValue) applyNicknameUpdate(event.newValue);
});
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) updateGreeting();
});

function loadConversations() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY));
    return Array.isArray(saved)
      ? saved.filter((conversation) => conversation && typeof conversation.id === "string"
        && typeof conversation.title === "string" && Array.isArray(conversation.messages))
      : [];
  } catch { return []; }
}
function saveConversations() {
  let previousConversations;
  let previousActiveId;
  let snapshotRead = false;
  try {
    previousConversations = localStorage.getItem(STORAGE_KEY);
    previousActiveId = localStorage.getItem(ACTIVE_ID_KEY);
    snapshotRead = true;
    localStorage.setItem(STORAGE_KEY, JSON.stringify(conversations));
    if (activeId && conversations.some((convo) => convo.id === activeId)) {
      localStorage.setItem(ACTIVE_ID_KEY, activeId);
    } else {
      localStorage.setItem(ACTIVE_ID_KEY, "");
    }
    return true;
  } catch {
    if (snapshotRead) {
      try {
        if (previousConversations === null) localStorage.removeItem(STORAGE_KEY);
        else localStorage.setItem(STORAGE_KEY, previousConversations);
        if (previousActiveId === null) localStorage.removeItem(ACTIVE_ID_KEY);
        else localStorage.setItem(ACTIVE_ID_KEY, previousActiveId);
      } catch { /* keep the original storage error visible to the caller */ }
    }
    return false;
  }
}
function loadActiveConversationId() {
  try {
    const savedId = localStorage.getItem(ACTIVE_ID_KEY);
    // Older installs saved conversations but not the selected conversation.
    if (savedId === null) return conversations.at(-1)?.id ?? null;
    return conversations.some((convo) => convo.id === savedId) ? savedId : null;
  } catch { return null; }
}
const activeConversation = () => conversations.find((c) => c.id === activeId);

function loadLanguagePreference() {
  try {
    const saved = localStorage.getItem(LANGUAGE_KEY) ?? localStorage.getItem("ennoic-mind:language");
    return EnnoicI18n.supportedLanguages.includes(saved) ? saved : "en";
  } catch { return "en"; }
}

function loadPanelSizes() {
  try {
    const saved = JSON.parse(localStorage.getItem(PANEL_SIZE_KEY));
    return {
      desktop: Number.isFinite(saved?.desktop) ? Math.min(0.65, Math.max(0.3, saved.desktop)) : 0.375,
      mobile: Number.isFinite(saved?.mobile) ? Math.min(0.65, Math.max(0.32, saved.mobile)) : 0.42,
    };
  } catch {
    return { desktop: 0.375, mobile: 0.42 };
  }
}

function loadTaskPanelPreference() {
  try { return localStorage.getItem(TASK_PANEL_KEY) !== "closed"; } catch { return true; }
}

function setSidebar(open) {
  els.app.dataset.sidebar = open ? "open" : "closed";
  els.toggle.setAttribute("aria-expanded", String(open));
  els.toggle.setAttribute("aria-label", t(open ? "collapseSidebar" : "expandSidebar"));
  els.toggle.title = t(open ? "collapseSidebar" : "expandSidebar");
  els.mobileToggle.setAttribute("aria-expanded", String(open));
  els.mobileToggle.setAttribute("aria-label", t(open ? "collapseSidebar" : "expandSidebar"));
  els.sidebarBackdrop.hidden = !open || !mobile.matches;
  els.sidebar.inert = mobile.matches && !open;
  els.main.inert = mobile.matches && open;
  if (mobile.matches && open) {
    els.sidebar.setAttribute("role", "dialog");
    els.sidebar.setAttribute("aria-modal", "true");
  } else {
    els.sidebar.setAttribute("role", "complementary");
    els.sidebar.removeAttribute("aria-modal");
  }
}
function updateResponsiveControls() {
  [els.mobileToggle, els.mobileViewSwitch, els.sidebarClose]
    .forEach((control) => { control.hidden = !mobile.matches; });
  $("sidebar-divider").hidden = mobile.matches;
}
const sidebarIsOpen = () => els.app.dataset.sidebar === "open";

let sidebarPinned = !mobile.matches;
let sidebarHoverTimer = null;
const desktopHover = window.matchMedia("(min-width: 941px) and (hover: hover) and (pointer: fine)");
function previewSidebar() {
  clearTimeout(sidebarHoverTimer);
  if (!desktopHover.matches || sidebarPinned) return;
  setSidebar(true);
  els.app.dataset.sidebarPreview = "true";
}
function leaveSidebarPreview() {
  clearTimeout(sidebarHoverTimer);
  sidebarHoverTimer = setTimeout(() => {
    if (els.app.dataset.sidebarPreview !== "true" || els.sidebar.matches(":focus-within")) return;
    els.app.dataset.sidebarPreview = "false";
    setSidebar(false);
  }, 280);
}
[els.toggle, els.sidebar, $("sidebar-hover-zone")].forEach(target => {
  target.addEventListener("pointerenter", previewSidebar);
  target.addEventListener("pointerleave", leaveSidebarPreview);
});
els.sidebar.addEventListener("focusout", leaveSidebarPreview);
els.toggle.addEventListener("blur", leaveSidebarPreview);
desktopHover.addEventListener("change", () => {
  if (els.app.dataset.sidebarPreview === "true") {
    els.app.dataset.sidebarPreview = "false";
    setSidebar(false);
  }
});
els.toggle.addEventListener("click", () => {
  sidebarPinned = els.app.dataset.sidebarPreview === "true" || !sidebarIsOpen();
  els.app.dataset.sidebarPreview = "false";
  setSidebar(sidebarPinned);
});
const sidebarDivider = $("sidebar-divider");
function resizeSidebar(width, persist = false) {
  const maximum = Math.min(360, Math.max(220, window.innerWidth - 646));
  const size = Math.min(maximum, Math.max(220, Math.round(width)));
  els.app.style.setProperty("--conversation-sidebar-width", `${size}px`);
  sidebarDivider.setAttribute("aria-valuenow", String(size));
  sidebarDivider.setAttribute("aria-valuemax", String(maximum));
  if (persist) { try { localStorage.setItem("ennoic-mind:sidebar-width", String(size)); } catch { /* optional */ } }
}
try {
  const width = Number(localStorage.getItem("ennoic-mind:sidebar-width"));
  if (width >= 220 && width <= 360) resizeSidebar(width);
} catch { /* optional */ }
let sidebarResize = null;
sidebarDivider.addEventListener("pointerdown", event => {
  sidebarResize = { x: event.clientX, width: els.sidebar.getBoundingClientRect().width };
  sidebarDivider.setPointerCapture(event.pointerId);
  event.preventDefault();
});
sidebarDivider.addEventListener("pointermove", event => {
  if (sidebarResize) resizeSidebar(sidebarResize.width + event.clientX - sidebarResize.x);
});
sidebarDivider.addEventListener("pointerup", () => {
  if (sidebarResize) resizeSidebar(els.sidebar.getBoundingClientRect().width, true);
  sidebarResize = null;
});
sidebarDivider.addEventListener("pointercancel", () => { sidebarResize = null; });
window.addEventListener("resize", () => {
  if (!mobile.matches && els.app.style.getPropertyValue("--conversation-sidebar-width")) resizeSidebar(parseFloat(els.app.style.getPropertyValue("--conversation-sidebar-width")));
});
sidebarDivider.addEventListener("keydown", event => {
  const size = els.sidebar.getBoundingClientRect().width;
  const width = { ArrowLeft: size - 12, ArrowRight: size + 12, Home: 220, End: 360 }[event.key];
  if (width !== undefined) { event.preventDefault(); resizeSidebar(width, true); }
});
els.mobileToggle.addEventListener("click", (event) => {
  if (suppressSidebarToggleClick && event.detail > 0) {
    suppressSidebarToggleClick = false;
    event.preventDefault();
    return;
  }
  const opening = !sidebarIsOpen();
  setSidebar(opening);
  if (opening) els.sidebarClose.focus();
});
els.sidebarClose.addEventListener("click", () => {
  setSidebar(false);
  els.mobileToggle.focus();
});
els.sidebarBackdrop.addEventListener("click", () => {
  setSidebar(false);
  els.mobileToggle.focus();
});
let sidebarSwipe = null;
let suppressSidebarRowClick = false;
let suppressSidebarToggleClick = false;
const sidebarSwipeEdge = 48;
const sidebarSwipeDistance = 56;
const swipeInteractiveSelector = "a, button, input, textarea, select, option, summary, label, [role='button'], [role='link'], [role='menuitem'], [role='tab'], [role='switch'], [role='checkbox'], [role='radio'], [role='slider'], [contenteditable='true'], [tabindex]:not([tabindex='-1'])";
const hasTextSelection = () => window.getSelection()?.isCollapsed === false;
document.addEventListener("pointerdown", (event) => {
  if (!mobile.matches || event.pointerType !== "touch" || !event.isPrimary || sidebarSwipe || hasTextSelection()) return;
  const target = event.target instanceof Element ? event.target : null;
  if (!target) return;

  if (sidebarIsOpen()) {
    const bounds = els.sidebar.getBoundingClientRect();
    if (event.clientX < bounds.left || event.clientX > bounds.right) return;
    const historyItem = target.closest(".history-item");
    if (target.closest(swipeInteractiveSelector) && !historyItem) return;
    sidebarSwipe = { id: event.pointerId, x: event.clientX, y: event.clientY, action: "close", historyItem };
  } else if (event.clientX <= sidebarSwipeEdge) {
    const startedOnToggle = Boolean(target.closest("#mobile-menu-toggle"));
    if (target.closest(swipeInteractiveSelector) && !startedOnToggle) return;
    sidebarSwipe = { id: event.pointerId, x: event.clientX, y: event.clientY, action: "open", startedOnToggle };
  }
}, { passive: true, capture: true });
document.addEventListener("pointerup", (event) => {
  if (!sidebarSwipe || event.pointerId !== sidebarSwipe.id) return;
  const gesture = sidebarSwipe;
  sidebarSwipe = null;
  const deltaX = event.clientX - gesture.x;
  const deltaY = event.clientY - gesture.y;
  if (!mobile.matches || hasTextSelection()
    || Math.abs(deltaX) < sidebarSwipeDistance || Math.abs(deltaX) < Math.abs(deltaY) * 1.5) return;

  if (gesture.startedOnToggle) {
    suppressSidebarToggleClick = true;
    window.setTimeout(() => { suppressSidebarToggleClick = false; }, 500);
  }
  if (gesture.action === "open" && deltaX > 0 && !sidebarIsOpen()) {
    setSidebar(true);
    els.sidebarClose.focus();
  } else if (gesture.action === "close" && deltaX < 0 && sidebarIsOpen()) {
    if (gesture.historyItem) {
      suppressSidebarRowClick = true;
      window.setTimeout(() => { suppressSidebarRowClick = false; }, 500);
    }
    setSidebar(false);
    els.mobileToggle.focus();
  }
}, { passive: true, capture: true });
document.addEventListener("pointercancel", (event) => {
  if (sidebarSwipe?.id === event.pointerId) sidebarSwipe = null;
}, { passive: true, capture: true });
window.addEventListener("blur", () => { sidebarSwipe = null; });
mobile.addEventListener("change", () => {
  sidebarPinned = false;
  els.app.dataset.sidebarPreview = "false";
  updateResponsiveControls();
  setSidebar(false);
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !e.defaultPrevented && sidebarIsOpen()
    && !document.querySelector("dialog[open]")
    && !els.list.querySelector(".conversation-menu:not([hidden]), .conversation-rename input")) {
    e.preventDefault();
    sidebarPinned = false;
    els.app.dataset.sidebarPreview = "false";
    setSidebar(false);
    (mobile.matches ? els.mobileToggle : els.toggle).focus();
    return;
  }
  if (mobile.matches && sidebarIsOpen() && e.key === "Tab") {
    const focusable = [...els.sidebar.querySelectorAll(
      'a[href], button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])',
    )].filter((element) => !element.hidden && element.getAttribute("aria-hidden") !== "true");
    if (!focusable.length) {
      e.preventDefault();
      els.sidebarClose.focus();
      return;
    }
    const first = focusable[0];
    const last = focusable.at(-1);
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  }
});

function setMobileView(view) {
  const selected = view === "tasks" ? "tasks" : "chat";
  els.app.dataset.mobileView = selected;
  els.mobileChat.setAttribute("aria-pressed", String(selected === "chat"));
  els.mobileTasks.setAttribute("aria-pressed", String(selected === "tasks"));
  els.chatPanel.inert = mobile.matches && selected !== "chat";
  els.taskDashboard.inert = mobile.matches
    ? selected !== "tasks"
    : els.app.dataset.taskPanel === "closed";
  if (mobile.matches && selected === "tasks") loadTasks();
}
els.mobileChat.addEventListener("click", () => setMobileView("chat"));
els.mobileTasks.addEventListener("click", () => setMobileView("tasks"));
mobile.addEventListener("change", () => setMobileView(els.app.dataset.mobileView || "chat"));
function openSettings(event) {
  window.EnnoicNavigation?.start(event.currentTarget);
  window.location.assign("/settings");
}

function setTaskPanelOpen(open, persist = true) {
  els.app.dataset.taskPanel = open ? "open" : "closed";
  document.documentElement.dataset.taskPanelPreference = open ? "open" : "closed";
  els.collapseTasks.setAttribute("aria-expanded", String(open));
  els.collapseTasks.setAttribute("aria-label", t(open ? "hideTasks" : "showTasks"));
  els.collapseTasks.title = t(open ? "hideTasks" : "showTasks");
  els.restoreTasks.hidden = open;
  els.restoreTasks.setAttribute("aria-expanded", String(open));
  els.taskDashboard.inert = mobile.matches
    ? els.app.dataset.mobileView !== "tasks"
    : !open;
  els.panelDivider.hidden = !open;
  if (persist) {
    try { localStorage.setItem(TASK_PANEL_KEY, open ? "open" : "closed"); } catch { /* preference is optional */ }
  }
}

function currentPanelAxis() {
  return stackedPanels.matches ? "mobile" : "desktop";
}

function applyPanelSize(size, persist = false) {
  const axis = currentPanelAxis();
  const bounds = axis === "mobile" ? [0.32, 0.65] : [0.3, 0.65];
  const styles = getComputedStyle(els.workspaceGrid);
  const padding = axis === "mobile"
    ? parseFloat(styles.paddingTop) + parseFloat(styles.paddingBottom)
    : parseFloat(styles.paddingLeft) + parseFloat(styles.paddingRight);
  const extent = axis === "mobile" ? els.workspaceGrid.clientHeight : els.workspaceGrid.clientWidth;
  const available = Math.max(1, extent - padding - (axis === "desktop" ? 6 : 30));
  const chatMinimum = axis === "mobile" ? 360 : 320;
  const maximum = Math.min(bounds[1], Math.max(bounds[0], (available - chatMinimum) / available));
  panelSizes[axis] = Math.min(maximum, Math.max(bounds[0], size));
  els.panelDivider.setAttribute("aria-valuemin", String(Math.round(bounds[0] * 100)));
  els.panelDivider.setAttribute("aria-valuemax", String(Math.round(maximum * 100)));
  els.panelDivider.setAttribute("aria-valuenow", String(Math.round(panelSizes[axis] * 100)));
  els.workspaceGrid.style.setProperty(
    axis === "mobile" ? "--task-panel-mobile-size" : "--task-panel-size",
    `${panelSizes[axis] * 100}%`,
  );
  if (persist) {
    try { localStorage.setItem(PANEL_SIZE_KEY, JSON.stringify(panelSizes)); } catch { /* preference is optional */ }
  }
}

function updateDividerOrientation() {
  const orientation = stackedPanels.matches ? "horizontal" : "vertical";
  els.panelDivider.setAttribute("aria-orientation", orientation);
  applyPanelSize(panelSizes[currentPanelAxis()]);
}

let resizePointer = null;
els.panelDivider.addEventListener("pointerdown", (event) => {
  if (els.panelDivider.hidden) return;
  resizePointer = { id: event.pointerId, axis: currentPanelAxis() };
  els.panelDivider.setPointerCapture(event.pointerId);
  event.preventDefault();
});
els.panelDivider.addEventListener("pointermove", (event) => {
  if (!resizePointer || resizePointer.id !== event.pointerId) return;
  const rect = els.workspaceGrid.getBoundingClientRect();
  const styles = getComputedStyle(els.workspaceGrid);
  const isMobile = resizePointer.axis === "mobile";
  const start = isMobile
    ? rect.top + parseFloat(styles.paddingTop)
    : rect.right - parseFloat(styles.paddingRight);
  const extent = isMobile ? els.workspaceGrid.clientHeight : els.workspaceGrid.clientWidth;
  const padding = isMobile
    ? parseFloat(styles.paddingTop) + parseFloat(styles.paddingBottom)
    : parseFloat(styles.paddingLeft) + parseFloat(styles.paddingRight);
  const available = Math.max(1, extent - padding - (isMobile ? 30 : 6));
  const coordinate = isMobile ? event.clientY : event.clientX;
  applyPanelSize(isMobile ? (coordinate - start - 15) / available : (start - coordinate - 3) / available);
});
els.panelDivider.addEventListener("pointerup", (event) => {
  if (!resizePointer || resizePointer.id !== event.pointerId) return;
  applyPanelSize(panelSizes[resizePointer.axis], true);
  resizePointer = null;
});
els.panelDivider.addEventListener("pointercancel", () => { resizePointer = null; });
els.panelDivider.addEventListener("keydown", (event) => {
  const axis = currentPanelAxis();
  const increase = axis === "mobile" ? event.key === "ArrowDown" : event.key === "ArrowLeft";
  const decrease = axis === "mobile" ? event.key === "ArrowUp" : event.key === "ArrowRight";
  if (increase || decrease) {
    event.preventDefault();
    applyPanelSize(panelSizes[axis] + (increase ? 0.02 : -0.02), true);
  } else if (event.key === "Home" || event.key === "End") {
    event.preventDefault();
    applyPanelSize(event.key === "Home" ? 0.3 : 0.65, true);
  }
});
els.collapseTasks.addEventListener("click", () => setTaskPanelOpen(false));
els.restoreTasks.addEventListener("click", () => {
  setTaskPanelOpen(true);
  loadTasks();
});
window.addEventListener("resize", updateDividerOrientation);
stackedPanels.addEventListener("change", updateDividerOrientation);

/* ---------- Rendering ---------- */
function render() { renderHistory(); renderThread(); }

function showHistoryStatus(message, isError = false) {
  els.historyStatus.textContent = message;
  els.historyStatus.classList.toggle("error", isError);
  els.historyStatus.hidden = !message;
}

function showHistoryPlanNotice(limit) {
  els.historyStatus.replaceChildren();
  els.historyStatus.classList.remove("error");
  els.historyStatus.append(document.createTextNode(t("historyLimitNotice", { limit })));
  const link = document.createElement("a");
  link.href = "/pricing";
  link.textContent = t("viewPlans");
  els.historyStatus.append(document.createTextNode(" "), link);
  els.historyStatus.hidden = false;
}

function closeConversationMenus(except = null) {
  els.list.querySelectorAll(".conversation-menu").forEach((menu) => {
    if (menu === except) return;
    menu.hidden = true;
    const trigger = menu.parentElement.querySelector(".conversation-menu-trigger");
    trigger?.setAttribute("aria-expanded", "false");
  });
}

function createConversationMenu(conversation) {
  const wrapper = document.createElement("div");
  wrapper.className = "conversation-menu-wrap";

  const trigger = document.createElement("button");
  trigger.type = "button";
  trigger.className = "conversation-menu-trigger";
  trigger.textContent = "⋯";
  trigger.setAttribute("aria-label", t("conversationMenu", { title: conversation.title }));
  trigger.setAttribute("aria-haspopup", "menu");
  trigger.setAttribute("aria-expanded", "false");
  trigger.addEventListener("click", () => {
    const open = wrapper.querySelector(".conversation-menu");
    const shouldOpen = open.hidden;
    closeConversationMenus(open);
    open.hidden = !shouldOpen;
    trigger.setAttribute("aria-expanded", String(shouldOpen));
    if (shouldOpen) {
      const triggerRect = trigger.getBoundingClientRect();
      const menuRect = open.getBoundingClientRect();
      const top = triggerRect.bottom + menuRect.height + 8 <= window.innerHeight
        ? triggerRect.bottom + 3
        : Math.max(8, triggerRect.top - menuRect.height - 3);
      const left = Math.min(
        window.innerWidth - menuRect.width - 8,
        Math.max(8, triggerRect.right - menuRect.width),
      );
      open.style.top = `${top}px`;
      open.style.left = `${left}px`;
      open.querySelector("button")?.focus();
    }
  });

  const menu = document.createElement("div");
  menu.className = "conversation-menu";
  menu.setAttribute("role", "menu");
  menu.hidden = true;
  menu.addEventListener("keydown", (event) => {
    if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
    const actions = [...menu.querySelectorAll('[role="menuitem"]')];
    const current = actions.indexOf(document.activeElement);
    const index = event.key === "Home" ? 0
      : event.key === "End" ? actions.length - 1
        : (current + (event.key === "ArrowDown" ? 1 : actions.length - 1)) % actions.length;
    event.preventDefault();
    actions[index]?.focus();
  });
  const menuAction = (key, action, danger = false) => {
    const button = document.createElement("button");
    button.type = "button";
    button.setAttribute("role", "menuitem");
    button.textContent = t(key);
    if (danger) button.classList.add("danger");
    button.addEventListener("click", () => {
      menu.hidden = true;
      trigger.setAttribute("aria-expanded", "false");
      action();
    });
    menu.append(button);
  };
  menuAction("rename", () => renameConversation(conversation.id));
  menuAction(conversation.pinned ? "unpin" : "pin", () => toggleConversationPin(conversation.id));
  menuAction("delete", () => deleteConversation(conversation.id), true);
  wrapper.append(trigger, menu);
  return wrapper;
}

const historyTitleObserver = typeof ResizeObserver === "function" ? new ResizeObserver(entries => {
  entries.forEach(({ target }) => target.classList.toggle("is-overflowing", target.scrollWidth > target.clientWidth + 1));
}) : null;
function updateHistoryTitleFades() {
  els.list.querySelectorAll(".history-item-title").forEach(title => {
    title.classList.toggle("is-overflowing", title.scrollWidth > title.clientWidth + 1);
    historyTitleObserver?.observe(title);
  });
}
window.addEventListener("resize", updateHistoryTitleFades);
document.fonts?.ready.then(updateHistoryTitleFades);
let conversationLongPress = null;
function cancelConversationLongPress(pointerId = null) {
  if (!conversationLongPress || (pointerId !== null && conversationLongPress.id !== pointerId)) return;
  window.clearTimeout(conversationLongPress.timer);
  conversationLongPress.row.classList.remove("is-long-pressing", "is-long-pressed");
  conversationLongPress = null;
}
document.addEventListener("pointermove", (event) => {
  if (!conversationLongPress || conversationLongPress.id !== event.pointerId) return;
  if (Math.hypot(event.clientX - conversationLongPress.x, event.clientY - conversationLongPress.y) > 10) {
    cancelConversationLongPress(event.pointerId);
  }
}, { passive: true });
document.addEventListener("pointerup", (event) => cancelConversationLongPress(event.pointerId), { passive: true });
document.addEventListener("pointercancel", (event) => cancelConversationLongPress(event.pointerId), { passive: true });

function renderHistory() {
  historyTitleObserver?.disconnect();
  $("conversation-title").textContent = activeConversation()?.title || t("newConversation");
  const query = els.search.value.trim().toLowerCase();
  const shown = conversations
    .filter((c) => c.title.toLowerCase().includes(query))
    .sort((a, b) => Number(Boolean(b.pinned)) - Number(Boolean(a.pinned)));
  els.list.replaceChildren(...shown.map((c) => {
    const li = document.createElement("li");
    li.className = "history-row";
    li.dataset.conversationId = c.id;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "history-item";
    let longPressHandled = false;
    const title = document.createElement("span");
    title.className = "history-item-title";
    title.textContent = c.title;
    btn.title = c.title;
    btn.append(title);
    if (c.id === activeId) btn.setAttribute("aria-current", "true");
    btn.addEventListener("click", (event) => {
      if (longPressHandled || (suppressSidebarRowClick && event.detail > 0)) {
        longPressHandled = false;
        suppressSidebarRowClick = false;
        event.preventDefault();
        event.stopPropagation();
        return;
      }
      const previousActiveId = activeId;
      activeId = c.id;
      if (!saveConversations()) {
        activeId = previousActiveId;
        showHistoryStatus(t("conversationSaveFailed"), true);
      } else {
        showHistoryStatus("");
      }
      render();
      if (conversations.length) {
        els.list.querySelector(".conversation-menu-trigger")?.focus();
      } else {
        els.newChat.focus();
      }
      if (mobile.matches) setSidebar(false);
    });
    btn.addEventListener("pointerdown", (event) => {
      if (!mobile.matches || event.pointerType !== "touch" || !event.isPrimary || hasTextSelection()) return;
      cancelConversationLongPress();
      li.classList.add("is-long-pressing");
      conversationLongPress = {
        id: event.pointerId,
        x: event.clientX,
        y: event.clientY,
        row: li,
        timer: window.setTimeout(() => {
          if (!conversationLongPress || conversationLongPress.id !== event.pointerId || !li.isConnected) return;
          li.classList.remove("is-long-pressing");
          li.classList.add("is-long-pressed");
          longPressHandled = true;
          li.querySelector(".conversation-menu-trigger")?.click();
        }, 520),
      };
    }, { passive: true });
    li.append(btn);
    if (c.pinned) {
      const pin = document.createElement("span");
      pin.className = "pinned-indicator";
      pin.textContent = t("pinned");
      btn.append(pin);
    }
    li.append(createConversationMenu(c));
    return li;
  }));
  els.listEmpty.textContent = query ? t("noMatches") : t("conversationsEmpty");
  els.listEmpty.hidden = shown.length > 0;
  updateHistoryTitleFades();
}

function renameConversation(id) {
  const conversation = conversations.find((item) => item.id === id);
  const row = els.list.querySelector(`[data-conversation-id="${CSS.escape(id)}"]`);
  if (!conversation || !row) return;
  const oldTitle = conversation.title;
  const form = document.createElement("form");
  form.className = "conversation-rename";
  const input = document.createElement("input");
  input.type = "text";
  input.maxLength = 120;
  input.required = true;
  input.value = oldTitle;
  input.setAttribute("aria-label", t("renameConversation"));
  const save = document.createElement("button");
  save.type = "submit";
  save.textContent = t("save");
  const cancel = document.createElement("button");
  cancel.type = "button";
  cancel.textContent = t("cancel");
  cancel.addEventListener("click", () => {
    renderHistory();
    els.list.querySelector(`[data-conversation-id="${CSS.escape(id)}"] .history-item`)?.focus();
  });
  form.append(input, save, cancel);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const title = input.value.trim();
    if (!title) {
      showHistoryStatus(t("conversationTitleRequired"), true);
      input.focus();
      return;
    }
    const oldTitle = conversation.title;
    conversation.titleManuallySet = true;
    conversation.title = title;
    try {
      await requestJSON(`/api/conversations/${encodeURIComponent(id)}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title }),
      });
      saveConversations();
      showHistoryStatus("");
    } catch (err) {
      conversation.title = oldTitle;
      showHistoryStatus(err.message || t("conversationSaveFailed"), true);
    }
    renderHistory();
    els.list.querySelector(`[data-conversation-id="${CSS.escape(id)}"] .history-item`)?.focus();
  });
  row.querySelector(".history-item").replaceWith(form);
  input.focus();
  input.select();
}

async function toggleConversationPin(id) {
  const conversation = conversations.find((item) => item.id === id);
  if (!conversation) return;
  const wasPinned = Boolean(conversation.pinned);
  conversation.pinned = !wasPinned;
  try {
    await requestJSON(`/api/conversations/${encodeURIComponent(id)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pinned: conversation.pinned }),
    });
    saveConversations();
    showHistoryStatus("");
  } catch (err) {
    conversation.pinned = wasPinned;
    showHistoryStatus(err.message || t("conversationSaveFailed"), true);
  }
  renderHistory();
  els.list.querySelector(`[data-conversation-id="${CSS.escape(id)}"] .conversation-menu-trigger`)?.focus();
}

async function deleteConversation(id) {
  const conversation = conversations.find((item) => item.id === id);
  if (!conversation || !await window.EnnoicConfirmation.confirm({
    title: t("delete"),
    message: t("deleteConversationConfirm", { title: conversation.title }),
    confirmLabel: t("delete"), cancelLabel: t("cancel"), danger: true,
  })) return;
  const oldConversations = conversations;
  const oldActiveId = activeId;
  conversations = conversations.filter((item) => item.id !== id);
  if (activeId === id) activeId = null;
  try {
    await requestJSON(`/api/conversations/${encodeURIComponent(id)}`, { method: "DELETE" });
    saveConversations();
    showHistoryStatus("");
  } catch (err) {
    conversations = oldConversations;
    activeId = oldActiveId;
    showHistoryStatus(err.message || t("conversationSaveFailed"), true);
  }
  render();
}

document.addEventListener("click", (event) => {
  if (!event.target.closest(".conversation-menu-wrap")) closeConversationMenus();
});
window.addEventListener("resize", () => closeConversationMenus());
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || event.defaultPrevented) return;
  const openMenu = els.list.querySelector(".conversation-menu:not([hidden])");
  if (openMenu) {
    event.preventDefault();
    const trigger = openMenu.parentElement.querySelector(".conversation-menu-trigger");
    openMenu.hidden = true;
    trigger.setAttribute("aria-expanded", "false");
    trigger.focus();
    return;
  }
  if (els.list.querySelector(".conversation-rename input")) {
    event.preventDefault();
    renderHistory();
  }
});

// The verified Android bridge reuses existing UI actions without browser history.
window.EnnoicAppBack = {
  closePanel() {
    const menu = els.list.querySelector(".conversation-menu:not([hidden])");
    if (menu) {
      const trigger = menu.parentElement.querySelector(".conversation-menu-trigger");
      closeConversationMenus();
      trigger?.focus();
      return true;
    }
    if (els.list.querySelector(".conversation-rename input")) {
      renderHistory();
      return true;
    }
    if (mobile.matches && sidebarIsOpen()) {
      setSidebar(false);
      els.mobileToggle.focus();
      return true;
    }
    if (mobile.matches && els.app.dataset.mobileView === "tasks") {
      setMobileView("chat");
      els.mobileChat.focus();
      return true;
    }
    return false;
  },
};

function renderThread() {
  const convo = activeConversation();
  els.stage.dataset.chatState = convo && convo.messages.length ? "active" : "empty";
  els.empty.hidden = Boolean(convo);
  els.messages.replaceChildren(...(convo ? convo.messages.map(messageEl) : []));
  scrollLatestUserToTop();
}

function scrollLatestUserToTop() {
  const latestUser = [...els.messages.querySelectorAll(".message.user")].at(-1);
  if (!latestUser) {
    els.thread.scrollTo({ top: 0 });
    return;
  }
  const threadTop = els.thread.getBoundingClientRect().top;
  const messageTop = latestUser.getBoundingClientRect().top;
  els.thread.scrollTop += messageTop - threadTop;
}

function resolveDuplicate(conversation, confirmation, choice, candidateId = null, button = null) {
  const card = button?.closest(".duplicate-confirmation");
  card?.querySelectorAll("button").forEach((action) => { action.disabled = true; });
  if (button) {
    button.textContent = t("saving");
  }
  requestJSON(`${TASKS_URL}/confirm-duplicate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      proposal_id: confirmation.id,
      choice,
      candidate_id: candidateId,
    }),
  }).then((result) => {
    confirmation.resolution = result.reply;
    confirmation.resolved = true;
    saveConversations();
    if (conversation.id === activeId) renderThread();
    return loadTasks(true);
  }).catch((err) => {
    const status = card?.querySelector(".confirmation-error");
    if (status) {
      status.textContent = `${t("duplicateError")} ${err.message}`;
      status.hidden = false;
    }
    card?.querySelectorAll("button").forEach((action) => {
      action.disabled = false;
      action.textContent = action.dataset.originalLabel;
    });
  });
}

function duplicateConfirmationEl(conversation, confirmation) {
  const card = document.createElement("section");
  card.className = "duplicate-confirmation";
  card.setAttribute("aria-label", t("possibleDuplicate"));

  const heading = document.createElement("h3");
  heading.textContent = t("possibleDuplicate");
  card.append(heading);

  const proposed = document.createElement("div");
  proposed.className = "confirmation-proposed";
  const proposedTitle = document.createElement("strong");
  proposedTitle.textContent = confirmation.task.title;
  proposed.append(proposedTitle);
  const proposedDetails = [
    confirmation.task.project,
    confirmation.task.due_date ? `${t("duePrefix")} ${confirmation.task.due_date}` : null,
    confirmation.task.priority && confirmation.task.priority !== "medium"
      ? `${t(confirmation.task.priority)} ${t("prioritySuffix")}`
      : null,
  ].filter(Boolean);
  if (proposedDetails.length) {
    const details = document.createElement("p");
    details.textContent = proposedDetails.join(" · ");
    proposed.append(details);
  }
  if (confirmation.task.description) {
    const description = document.createElement("p");
    description.textContent = confirmation.task.description;
    proposed.append(description);
  }
  card.append(proposed);

  for (const candidate of confirmation.candidates) {
    const existing = document.createElement("div");
    existing.className = "confirmation-existing";
    const existingLabel = document.createElement("span");
    existingLabel.className = "confirmation-label";
    existingLabel.textContent = t("possibleMatch");
    const existingTitle = document.createElement("strong");
    existingTitle.textContent = candidate.title;
    existing.append(existingLabel, existingTitle);

    const candidateDetails = [
      t(candidate.status),
      candidate.project,
      candidate.due_date ? `${t("duePrefix")} ${candidate.due_date}` : null,
      candidate.priority && candidate.priority !== "medium"
        ? `${t(candidate.priority)} ${t("prioritySuffix")}`
        : null,
    ].filter(Boolean);
    const details = document.createElement("p");
    details.textContent = [
      ...candidateDetails,
      candidate.description,
    ].filter(Boolean).join(" · ");
    existing.append(details);

    const update = document.createElement("button");
    update.type = "button";
    update.className = "btn";
    update.textContent = t("updateTask", { title: candidate.title });
    update.dataset.originalLabel = update.textContent;
    update.addEventListener("click", () => {
      resolveDuplicate(conversation, confirmation, "update_existing", candidate.id, update);
    });
    existing.append(update);
    card.append(existing);
  }

  const note = document.createElement("p");
  note.className = "confirmation-note";
  note.textContent = t("duplicatePreserveNote");
  card.append(note);

  const actions = document.createElement("div");
  actions.className = "confirmation-actions";
  const separate = document.createElement("button");
  separate.type = "button";
  separate.className = "btn primary";
  separate.textContent = t("createSeparateTask");
  separate.dataset.originalLabel = separate.textContent;
  separate.addEventListener("click", () => {
    resolveDuplicate(conversation, confirmation, "create_separate", null, separate);
  });
  const cancel = document.createElement("button");
  cancel.type = "button";
  cancel.className = "btn";
  cancel.textContent = t("cancel");
  cancel.dataset.originalLabel = cancel.textContent;
  cancel.addEventListener("click", () => {
    resolveDuplicate(conversation, confirmation, "cancel", null, cancel);
  });
  actions.append(separate, cancel);
  card.append(actions);

  const resolution = document.createElement("p");
  resolution.className = "confirmation-resolution";
  resolution.setAttribute("role", "status");
  if (confirmation.resolved) {
    resolution.textContent = confirmation.resolution || t("duplicateResolved");
    card.append(resolution);
    card.querySelectorAll("button").forEach((button) => { button.disabled = true; });
  } else {
    const error = document.createElement("p");
    error.className = "confirmation-error";
    error.setAttribute("role", "alert");
    error.hidden = true;
    card.append(error);
  }
  return card;
}

/* ---------- Tasks ---------- */
async function requestJSON(url, options = {}, csrfRetried = false) {
  const headers = new Headers(options.headers || {});
  try { headers.set("X-Ennoic-Timezone", Intl.DateTimeFormat().resolvedOptions().timeZone); } catch { /* UTC backend fallback */ }
  if (options.method && options.method.toUpperCase() !== "GET") {
    headers.set("X-CSRFToken", document.querySelector('meta[name="csrf-token"]').content);
  }
  const response = await fetch(url, { ...options, headers });
  let data;
  try {
    data = await response.json();
  } catch {
    throw new Error(t("unreadableResponse"));
  }
  if (!response.ok && response.status === 400 && data.code === "csrf_expired" && !csrfRetried) {
    const refreshResponse = await fetch("/api/csrf");
    if (refreshResponse.status === 401) {
      window.location.assign("/");
      throw new Error("Your session has expired. Please sign in again.");
    }
    let refreshed;
    try {
      refreshed = await refreshResponse.json();
    } catch {
      throw new Error(t("unreadableResponse"));
    }
    if (!refreshResponse.ok || typeof refreshed.csrf_token !== "string") {
      throw new Error(typeof refreshed.error === "string" ? refreshed.error : `The server returned status ${refreshResponse.status}.`);
    }
    document.querySelector('meta[name="csrf-token"]').content = refreshed.csrf_token;
    return requestJSON(url, options, true);
  }
  if (!response.ok) {
    if (response.status === 401) window.location.assign("/");
    const error = new Error(typeof data.error === "string" ? data.error : `The server returned status ${response.status}.`);
    Object.assign(error, data);
    throw error;
  }
  return data;
}

function setTaskStatus(message, isError = false) {
  els.taskStatus.textContent = message;
  els.taskStatus.classList.toggle("error", isError);
  if (isError) {
    const retry = document.createElement("button");
    retry.type = "button"; retry.className = "subscription-retry"; retry.textContent = t("dashboardRetry");
    retry.addEventListener("click", () => { void loadTasks(true); });
    els.taskStatus.append(document.createTextNode(" "), retry);
  }
}

function taskChip(text, className = "") {
  const chip = document.createElement("span");
  chip.className = `task-chip ${className}`.trim();
  chip.textContent = text;
  return chip;
}

function renderTaskList(tasks) {
  els.taskList.replaceChildren();
  if (!tasks.length) {
    const empty = document.createElement("li");
    empty.className = "task-empty";
    empty.textContent = els.taskSearch.value.trim()
      ? t("noSearchMatches")
      : taskView === "today"
        ? t("nothingDueToday")
        : t("noTasksInView");
    els.taskList.append(empty);
    return;
  }

  const tasksById = new Map(tasks.map((task) => [task.id, task]));
  for (const task of tasks) {
    const item = document.createElement("li");
    item.className = `task-item${task.status === "completed" ? " completed" : ""}`;
    if (task.parent_task_id) item.classList.add("subtask");

    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.className = "task-check";
    checkbox.checked = task.status === "completed";
    checkbox.setAttribute("aria-label", `${t(checkbox.checked ? "reopenTask" : "completeTask")} ${task.title}`);
    checkbox.addEventListener("change", () => changeTaskStatus(task));

    const main = document.createElement("div");
    main.className = "task-main";
    const title = document.createElement("span");
    title.className = "task-title";
    title.textContent = task.title;
    main.append(title);
    if (task.description) {
      const description = document.createElement("p");
      description.className = "task-description";
      description.textContent = task.description;
      main.append(description);
    }

    const metadata = document.createElement("div");
    metadata.className = "task-meta";
    if (task.parent_task_id && tasksById.has(task.parent_task_id)) {
      metadata.append(taskChip(`${t("subtask")} · ${tasksById.get(task.parent_task_id).title}`));
    }
    if (task.project) metadata.append(taskChip(task.project));
    if (task.due_date) {
      const dueDate = new Date(`${task.due_date}T00:00:00`);
      const overdue = task.status === "open" && dueDate < new Date(new Date().toDateString());
      metadata.append(taskChip(`${t(overdue ? "overduePrefix" : "due")} · ${dueDate.toLocaleDateString(language)}`, overdue ? "overdue" : ""));
    }
    if (task.priority && task.priority !== "medium") {
      metadata.append(taskChip(`${t(task.priority)} ${t("prioritySuffix")}`, `priority-${task.priority}`));
    } else {
      metadata.append(taskChip(t("normal"), "priority-medium"));
    }
    if (metadata.childElementCount) main.append(metadata);

    const actions = document.createElement("div");
    actions.className = "task-actions";
    const edit = document.createElement("button");
    edit.type = "button";
    edit.textContent = t("editTaskAction");
    edit.setAttribute("aria-label", `${t("editTaskAction")} ${task.title}`);
    edit.addEventListener("click", () => openTaskEditor(task));
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "delete-task";
    remove.textContent = t("delete");
    remove.setAttribute("aria-label", `${t("delete")} ${task.title}`);
    remove.addEventListener("click", () => deleteTask(task));
    actions.append(edit, remove);
    item.append(checkbox, main, actions);
    els.taskList.append(item);
  }
}

const taskState = EnnoicTaskState.create({
  fetchTasks: async () => (await requestJSON(`${TASKS_URL}?view=all`)).tasks,
  onChange: renderCachedTasks,
});
let taskLoadError = "";
function renderCachedTasks() {
  if (!taskState.loaded) return;
  const query = els.taskSearch.value;
  const shown = taskState.select(taskView, query);
  renderTaskList(shown);
  const counts = taskState.counts(query);
  els.taskFilters.querySelectorAll("[data-task-count]").forEach(counter => {
    counter.textContent = counts[counter.dataset.taskCount];
    const button = counter.closest("button");
    button.setAttribute("aria-label", `${button.querySelector("[data-i18n]").textContent} ${counter.textContent}`);
  });
  setTaskStatus(taskLoadError || t("taskCount", { count: shown.length }), Boolean(taskLoadError));
}
async function loadTasks(force = false) {
  if (!taskState.loaded) setTaskStatus(t("loadingTasks"));
  else renderCachedTasks();
  try {
    await taskState.refresh(force === true);
    taskLoadError = "";
    renderCachedTasks();
  } catch (err) {
    taskLoadError = err.message;
    if (taskState.loaded) renderCachedTasks();
    else {
      els.taskList.replaceChildren();
      const item = document.createElement("li");
      item.className = "task-empty";
      item.textContent = t("tasksCouldNotLoad");
      els.taskList.append(item);
      setTaskStatus(err.message, true);
    }
  }
}
// Do not retain account task data in browser storage. Revalidate on return and
// once a minute while visible; calendar rollover also re-renders immediately.
window.setInterval(() => { if (!document.hidden) void loadTasks(); }, 60000);
window.addEventListener("focus", () => { void loadTasks(); });
window.addEventListener("pageshow", () => { void loadTasks(); });
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) { renderCachedTasks(); void loadTasks(); }
});
function scheduleTaskMidnight() {
  const now = new Date();
  const next = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
  window.setTimeout(() => { renderCachedTasks(); void loadTasks(); scheduleTaskMidnight(); }, next - now + 100);
}
scheduleTaskMidnight();

async function changeTaskStatus(task) {
  const status = task.status === "completed" ? "open" : "completed";
  try {
    await requestJSON(`${TASKS_URL}/${encodeURIComponent(task.id)}/status`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    });
    await loadTasks(true);
  } catch (err) {
    await loadTasks(true);
    setTaskStatus(err.message, true);
  }
}

async function deleteTask(task) {
  if (!await window.EnnoicConfirmation.confirm({
    title: t("delete"),
    message: t("deleteTaskConfirm", { title: task.title }),
    confirmLabel: t("delete"), cancelLabel: t("cancel"), danger: true,
  })) return;
  try {
    await requestJSON(`${TASKS_URL}/${encodeURIComponent(task.id)}`, { method: "DELETE" });
    await loadTasks(true);
  } catch (err) {
    setTaskStatus(err.message, true);
  }
}

let resumeTaskAndroidBack = null;
els.taskEditor.addEventListener("close", () => {
  resumeTaskAndroidBack?.();
  resumeTaskAndroidBack = null;
});
function openTaskEditor(task = null) {
  editingTaskId = task?.id ?? null;
  els.taskEditorForm.reset();
  els.taskEditorTitle.textContent = task ? t("editTask") : t("newTask");
  els.saveTask.textContent = task ? t("saveChanges") : t("saveTask");
  els.taskTitle.value = task?.title ?? "";
  els.taskDescription.value = task?.description ?? "";
  els.taskProject.value = task?.project ?? "";
  els.taskDeadline.value = task?.due_date ?? "";
  if(els.taskDueTime)els.taskDueTime.value=task?.due_time??"";
  els.taskPriority.value = task?.priority ?? "medium";
  els.taskFormError.hidden = true;
  resumeTaskAndroidBack = window.EnnoicAndroidBack?.suspendDialog();
  els.taskEditor.showModal();
  els.taskTitle.focus();
}

async function saveTask(event) {
  event.preventDefault();
  els.saveTask.disabled = true;
  els.taskFormError.hidden = true;
  const task = {
    title: els.taskTitle.value.trim(),
    description: els.taskDescription.value.trim() || null,
    project: els.taskProject.value.trim() || null,
    due_date: els.taskDeadline.value || null,
    ...(els.taskDueTime?{due_time:els.taskDueTime.value||null}:{}),
    priority: els.taskPriority.value,
  };
  try {
    await requestJSON(
      editingTaskId ? `${TASKS_URL}/${encodeURIComponent(editingTaskId)}` : TASKS_URL,
      {
        method: editingTaskId ? "PATCH" : "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(task),
      },
    );
    els.taskEditor.close();
    await loadTasks(true);
  } catch (err) {
    els.taskFormError.textContent = err.message;
    els.taskFormError.hidden = false;
  } finally {
    els.saveTask.disabled = false;
  }
}

els.taskFilters.addEventListener("click", (event) => {
  const button = event.target.closest("[data-task-view]");
  if (!button) return;
  taskView = button.dataset.taskView;
  els.taskFilters.querySelectorAll("[data-task-view]").forEach((item) => {
    item.setAttribute("aria-pressed", String(item === button));
  });
  renderCachedTasks();
});
els.taskSearch.addEventListener("input", renderCachedTasks);
els.createTask.addEventListener("click", () => openTaskEditor());
els.cancelTask.addEventListener("click", () => els.taskEditor.close());
els.taskEditorForm.addEventListener("submit", saveTask);

function messageEl({ role, text, kind, reminder_proposal, truncated = false, task_confirmations = [] }) {
  const div = document.createElement("div");
  div.className = `message ${role}`;
  if (kind === "reminder_event") {
    div.className="message reminder-event";div.setAttribute("role","status");div.textContent=text;return div;
  }
  if (role === "user") div.textContent = text;
  else {
    div.append(formatReply(text));
    if (reminder_proposal && typeof reminder_proposal.id === "string") {
      const review=document.createElement("button");review.type="button";review.className="settings-button";review.textContent="Confirm reminder preference";
      review.onclick=async()=>{review.disabled=true;try{const response=await fetch("/api/reminders/proposals/"+encodeURIComponent(reminder_proposal.id)+"/confirm",{method:"POST",credentials:"same-origin",headers:{"X-CSRFToken":document.querySelector('meta[name="csrf-token"]').content}});const result=await response.json();review.textContent=response.ok?result.message:result.error||"Please ask Ennoic again.";}catch(e){review.textContent="Could not confirm. Please review reminder settings.";}};div.append(review);
    }
    if (truncated) {
      const notice = document.createElement("p");
      notice.className = "truncation-notice";
      notice.setAttribute("role", "status");
      notice.textContent = t("truncationNotice");
      div.append(notice);
    }
    if (Array.isArray(task_confirmations)) {
      const convo = activeConversation();
      for (const confirmation of task_confirmations) {
        if (convo && confirmation && typeof confirmation.id === "string") {
          div.append(duplicateConfirmationEl(convo, confirmation));
        }
      }
    }
  }
  return div;
}

// Parse Markdown, then sanitize the resulting HTML before it enters the document.
function formatReply(text) {
  if (!window.marked || !window.DOMPurify) {
    const fallback = document.createElement("p");
    fallback.className = "plain-reply";
    fallback.textContent = text;
    return fallback;
  }

  const mathExpressions = [];
  const markdown = window.katex
    ? text.replace(
      /(```[\s\S]*?```|~~~[\s\S]*?~~~|`+[^`\n]*`+)|\\\[([\s\S]+?)\\\]|\$\$([\s\S]+?)\$\$|\\\(([\s\S]+?)\\\)|\$([^\s$](?:[^$\n]*?[^\s$])?)\$/g,
      (match, code, bracket, displayDollar, parenthesized, inlineDollar) => {
        if (code) return match;
        const source = bracket ?? displayDollar ?? parenthesized ?? inlineDollar;
        const display = bracket !== undefined || displayDollar !== undefined;
        const token = `ENNOICMATH${mathExpressions.length}TOKEN`;
        mathExpressions.push({ source, display, token, raw: match });
        return token;
      },
    )
    : text;
  const html = window.marked.parse(markdown, { gfm: true });
  const fragment = window.DOMPurify.sanitize(html, {
    USE_PROFILES: { html: true },
    ALLOW_DATA_ATTR: false,
    FORBID_TAGS: ["style"],
    FORBID_ATTR: ["style"],
    RETURN_DOM_FRAGMENT: true,
  });

  if (mathExpressions.length) {
    const walker = document.createTreeWalker(fragment, NodeFilter.SHOW_TEXT);
    const textNodes = [];
    while (walker.nextNode()) textNodes.push(walker.currentNode);
    textNodes.forEach((textNode) => {
      const sourceText = textNode.textContent;
      const tokenPattern = /ENNOICMATH(\d+)TOKEN/g;
      if (textNode.parentElement?.closest("code, pre")) {
        textNode.textContent = sourceText.replace(tokenPattern, (token, index) => mathExpressions[Number(index)]?.raw || token);
        return;
      }
      const replacement = document.createDocumentFragment();
      let previousIndex = 0;
      let match;
      while ((match = tokenPattern.exec(sourceText))) {
        replacement.append(document.createTextNode(sourceText.slice(previousIndex, match.index)));
        const expression = mathExpressions[Number(match[1])];
        if (expression) {
          const rendered = document.createElement("span");
          rendered.className = expression.display ? "math-display" : "math-inline";
          window.katex.render(expression.source, rendered, {
            displayMode: expression.display,
            throwOnError: false,
            trust: false,
          });
          replacement.append(rendered);
        } else {
          replacement.append(document.createTextNode(match[0]));
        }
        previousIndex = match.index + match[0].length;
      }
      if (previousIndex > 0) {
        replacement.append(document.createTextNode(sourceText.slice(previousIndex)));
        textNode.replaceWith(replacement);
      }
    });
  }

  // The task handler already returns structured Markdown task lists. Present
  // those persisted replies as cards without inventing tasks or parsing AI prose.
  fragment.querySelectorAll("li").forEach((item) => {
    const title = item.firstElementChild;
    if (title?.tagName === "STRONG" && /^\s*\((open|completed)(?:\s*·|\))/.test(title.nextSibling?.textContent || "")) {
      item.classList.add("chat-task-card");
      item.parentElement.classList.add("chat-task-cards");
    }
  });

  fragment.querySelectorAll("pre > code").forEach((code) => {
    const pre = code.parentElement;
    const block = document.createElement("div");
    block.className = "code-block";

    const header = document.createElement("div");
    header.className = "code-header";
    const language = code.className.match(/(?:^|\s)language-([\w.+#-]+)/)?.[1] || t("code");
    const label = document.createElement("span");
    label.className = "code-language";
    label.textContent = language;

    const copy = document.createElement("button");
    copy.type = "button";
    copy.className = "copy-code";
    copy.textContent = t("copy");
    copy.setAttribute("aria-label", t("copyCode", { language }));
    copy.addEventListener("click", async () => {
      try {
        if (!navigator.clipboard?.writeText) throw new Error("Clipboard unavailable");
        await navigator.clipboard.writeText(code.textContent);
        copy.textContent = t("copied");
      } catch {
        copy.textContent = t("copyFailed");
      }
      window.setTimeout(() => { copy.textContent = t("copy"); }, 1800);
    });

    header.append(label, copy);
    pre.replaceWith(block);
    block.append(header, pre);
  });

  return fragment;
}

function loadingEl() {
  const div = document.createElement("div");
  div.className = "message assistant";
  const dots = document.createElement("span");
  dots.className = "dots";
  dots.setAttribute("aria-hidden", "true");
  dots.append(document.createElement("i"), document.createElement("i"), document.createElement("i"));
  const label = document.createElement("span");
  label.className = "sr-only";
  label.textContent = t("loading");
  div.append(dots, label);
  return div;
}

function errorEl(convo, err) {
  const div = document.createElement("div");
  div.className = "message error";
  div.setAttribute("role", "alert");
  const p = document.createElement("p");
  const limitMessages = {
    ai_usage_limit: t("aiLimitReached", {
      limit: err.limit,
      date: typeof err.resets_at === "string" ? err.resets_at.slice(0, 10) : "",
    }),
    memory_capacity_limit: t("memoryLimitReached"),
    conversation_history_limit: t("historyLimitReached"),
  };
  const limitMessage = limitMessages[err.code];
  const detail = err instanceof TypeError ? t("cannotReachServer") : err.message;
  p.textContent = limitMessage || t("responseError", { detail });
  if (typeof err.reference === "string") p.textContent += ` (${t("errorReference")}: ${err.reference})`;
  div.append(p);
  if (limitMessage) {
    const latestUser = [...convo.messages].reverse().find((message) => message.role === "user");
    if (latestUser && !els.input.value) {
      els.input.value = latestUser.text;
      autoGrow();
      updateSendButton();
    }
    const upgrade = document.createElement("a");
    upgrade.href = typeof err.upgrade_url === "string" && err.upgrade_url.startsWith("/")
      ? err.upgrade_url
      : "/pricing";
    upgrade.textContent = t("upgradeForMore");
    div.append(upgrade);
  } else {
    const retry = document.createElement("button");
    retry.type = "button";
    retry.className = "retry";
    retry.textContent = t("retry");
    retry.addEventListener("click", () => { div.remove(); getReply(convo); });
    div.append(retry);
  }
  return div;
}

/* ---------- Sending ---------- */
async function submitThought(text) {
  let convo = activeConversation();
  if (!convo) {
    const title = text.split(/\s+/).slice(0, 8).join(" ").slice(0, 80);
    convo = {
      id: `draft-${crypto.randomUUID()}`,
      title,
      messages: [],
      pinned: false,
      serverPersisted: false,
    };
    conversations.unshift(convo);
    activeId = convo.id;
  }
  convo.messages.push({ role: "user", text, request_id: crypto.randomUUID() });
  if (!initialHistoryLoaded) conversationsStartedDuringLoad.add(convo);
  saveConversations();
  render();
  scrollLatestUserToTop();
  await getReply(convo);
}

async function getReply(convo) {
  setLoading(true);
  const pending = loadingEl();
  els.messages.append(pending);
  scrollLatestUserToTop();
  try {
    const result = await requestReply(convo);
    if (result.resolved_proposal_id) {
      for (const message of convo.messages) {
        for (const confirmation of message.task_confirmations || []) {
          if (confirmation.id === result.resolved_proposal_id) {
            confirmation.resolved = true;
            confirmation.resolution = result.reply;
          }
        }
      }
    }
    convo.messages.push({
      role: "assistant",
      text: result.reply,
      truncated: result.truncated,
      task_confirmations: result.task_confirmations,
      reminder_proposal: result.reminder_proposal,
    });
    saveConversations();
    if (convo.id === activeId) renderThread();
    if (result.title_token) void generateTitle(convo, result.title_token);
    // Render the answer immediately; refreshing the task sidebar is independent
    // and shouldn't keep the user waiting after the chat API has replied.
    void loadTasks(true);
  } catch (err) {
    pending.replaceWith(errorEl(convo, err));
  } finally {
    setLoading(false);
  }
}

async function requestReply(convo) {
  if (!convo.serverPersisted) {
    const created = await requestJSON("/api/conversations", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: convo.title }),
    });
    const previousId = convo.id;
    convo.id = created.conversation.id;
    convo.serverPersisted = true;
    if (activeId === previousId) activeId = convo.id;
    saveConversations();
    renderHistory();
  }
  const userMessage = convo.messages[convo.messages.length - 1];
  const message = userMessage.text;
  const data = await requestJSON(API_URL, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ conversation_id: convo.id, message, request_id: userMessage.request_id }),
  });
  if (typeof data.reply !== "string") throw new Error(t("responseMissingReply"));
  return {
    reply: data.reply,
    truncated: data.truncated === true,
    task_confirmations: Array.isArray(data.task_confirmations) ? data.task_confirmations : [],
    reminder_proposal: data.reminder_proposal,
    resolved_proposal_id: data.resolved_proposal_id,
    title_token: data.title_token,
  };
}

async function generateTitle(conversation, token) {
  const fallback = conversation.title;
  try {
    const result = await requestJSON(`/api/conversations/${encodeURIComponent(conversation.id)}/title`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token }),
    });
    if (result.generated && typeof result.title === "string" && conversation.title === fallback && !conversation.titleManuallySet) {
      conversation.title = result.title; saveConversations(); renderHistory();
    }
  } catch { /* A title is optional; the original subject remains usable. */ }
}

function setLoading(value) {
  loading = value;
  els.form.setAttribute("aria-busy", String(value));
  updateSendButton();
}
function updateSendButton() { els.send.disabled = loading || !els.input.value.trim(); }

/* ---------- Composer ---------- */
function autoGrow() {
  els.input.style.height = "auto";
  const style = getComputedStyle(els.input);
  const minimum = parseFloat(style.minHeight) || 0;
  const maximum = parseFloat(style.maxHeight) || 200;
  const contentHeight = els.input.value ? els.input.scrollHeight : minimum;
  els.input.style.height = Math.max(minimum, Math.min(contentHeight, maximum)) + "px";
}

els.input.addEventListener("input", () => { autoGrow(); updateSendButton(); });
window.addEventListener("resize", autoGrow);
window.addEventListener("ennoic:viewportchange", autoGrow);
// Rewrap an existing draft when the chat becomes visible again after Tasks or
// its panel width changes. Height-only changes do not create an observer loop.
if ("ResizeObserver" in window) {
  let previousComposerWidth = 0;
  new ResizeObserver(([entry]) => {
    const width = entry.contentRect.width;
    if (width === previousComposerWidth) return;
    previousComposerWidth = width;
    if (width > 0) autoGrow();
  }).observe(els.input.parentElement);
}
els.input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); els.form.requestSubmit(); }
});
els.form.addEventListener("submit", (e) => {
  e.preventDefault();
  const text = els.input.value.trim();
  if (!text || loading) return;
  els.input.value = "";
  autoGrow();
  updateSendButton();
  submitThought(text);
});

/* ---------- Other controls ---------- */
function startNewChat() {
  activeId = null;
  saveConversations();
  updateGreeting();
  chooseConversationStarter();
  render();
  els.input.focus();
  if (mobile.matches) setSidebar(false);
}
els.newChat.addEventListener("click", startNewChat);
els.search.addEventListener("input", renderHistory);
els.openSettings.addEventListener("click", openSettings);
// Independent notes are saved verbatim; rendering always uses textContent.
let memoryRows = [];
function renderMemories() {
  $("memory-list").replaceChildren(...memoryRows.map(memory => {
    const item = document.createElement("li");
    item.dataset.memoryId = memory.id;
    const copy = document.createElement("p");
    copy.className = "memory-copy";
    copy.textContent = memory.content;
    const actions = document.createElement("div");
    actions.className = "memory-actions";
    const edit = document.createElement("button");
    edit.type = "button"; edit.className = "btn"; edit.textContent = t("editTaskAction");
    edit.setAttribute("aria-label", `${t("editTaskAction")} ${copy.textContent}`);
    edit.addEventListener("click", () => editMemory(item, memory));
    const remove = document.createElement("button");
    remove.type = "button"; remove.className = "btn memory-delete"; remove.textContent = t("delete");
    remove.setAttribute("aria-label", `${t("delete")} ${copy.textContent}`);
    remove.addEventListener("click", async () => {
      if (!await window.EnnoicConfirmation.confirm({ title: t("delete"), message: t("memoryDeleteConfirm"),
        confirmLabel: t("delete"), cancelLabel: t("cancel"), danger: true })) return;
      remove.disabled = true;
      try {
        await requestJSON(`/api/account/memories/${encodeURIComponent(memory.id)}`, { method: "DELETE" });
        memoryRows = memoryRows.filter(row => row.id !== memory.id);
        renderMemories(); $("memory-status").textContent = t("memoryDeleted");
        $("close-memory").focus();
      } catch (error) { $("memory-status").textContent = error.message; remove.disabled = false; }
    });
    actions.append(edit, remove); item.append(copy, actions); return item;
  }));
}
function editMemory(item, memory) {
  $("memory-list").querySelectorAll(".memory-actions button").forEach(button => { button.disabled = true; });
  const form = document.createElement("form");
  form.className = "memory-editor";
  const label = document.createElement("label"); label.textContent = t("memoryNote");
  const input = document.createElement("textarea");
  input.name = "content"; input.value = memory.content || ""; input.maxLength = 15000; input.required = true; input.rows = 5;
  input.id = `memory-content-${memory.id || "new"}`; label.htmlFor = input.id;
  form.append(label, input);
  const actions = document.createElement("div"); actions.className = "memory-actions";
  const save = document.createElement("button"); save.type = "submit"; save.className = "btn primary"; save.textContent = t("saveChanges");
  const cancel = document.createElement("button"); cancel.type = "button"; cancel.className = "btn"; cancel.textContent = t("cancel");
  cancel.addEventListener("click", () => { renderMemories(); $("add-memory").focus(); });
  const error = document.createElement("p"); error.className = "form-error"; error.setAttribute("role", "alert");
  actions.append(save, cancel); form.append(actions, error);
  form.addEventListener("submit", async event => {
    event.preventDefault(); save.disabled = true; cancel.disabled = true; error.textContent = "";
    $("add-memory").disabled = true;
    try {
      const result = await requestJSON(memory.id ? `/api/account/memories/${encodeURIComponent(memory.id)}` : "/api/account/memories", {
        method: memory.id ? "PATCH" : "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(Object.fromEntries(new FormData(form))),
      });
      if (memory.id) memoryRows = memoryRows.map(row => row.id === memory.id ? result.memory : row);
      else if (!memoryRows.some(row => row.id === result.memory.id)) memoryRows.push(result.memory);
      renderMemories(); $("memory-status").textContent = t("memorySaved");
      $("add-memory").focus();
    } catch (failure) { error.textContent = failure.message; save.disabled = false; cancel.disabled = false; }
    finally { $("add-memory").disabled = false; }
  });
  item.replaceChildren(form); form.querySelector("textarea").focus();
}
async function loadMemory() {
  $("add-memory").disabled = true;
  $("memory-status").textContent = t("dashboardMemoryLoading");
  $("memory-list").replaceChildren(); $("retry-memory").hidden = true;
  try {
    const { memories } = await requestJSON("/api/account/memories");
    memoryRows = memories; renderMemories();
    $("memory-status").textContent = memories.length ? "" : t("dashboardMemoryEmpty");
  } catch (error) {
    $("memory-status").textContent = error.message; $("retry-memory").hidden = false;
  } finally {
    $("add-memory").disabled = false;
  }
}
let resumeMemoryAndroidBack = null;
$("memory-dialog").addEventListener("close", () => { resumeMemoryAndroidBack?.(); resumeMemoryAndroidBack = null; });
$("open-memory").addEventListener("click", () => {
  resumeMemoryAndroidBack = window.EnnoicAndroidBack?.suspendDialog();
  $("memory-dialog").showModal(); void loadMemory();
});
$("retry-memory").addEventListener("click", loadMemory);
$("add-memory").addEventListener("click", () => {
  if ($("memory-list").querySelector("form")) { $("memory-list").querySelector("textarea").focus(); return; }
  const item = document.createElement("li"); $("memory-list").append(item); editMemory(item, {id: "", content: ""});
});
$("close-memory").addEventListener("click", () => $("memory-dialog").close());
const subscriptionView = EnnoicSubscriptionUI.createSubscriptionView({
  upgrade: els.upgrade,
  loading: $("app-entitlements-loading"),
  retry: $("app-entitlements-retry"),
  badge: $("account-pro-badge"),
  fetchEntitlements: () => requestJSON("/api/entitlements"),
});
$("app-entitlements-retry").addEventListener("click", subscriptionView.refresh);
window.addEventListener("pageshow", (event) => {
  setTaskPanelOpen(loadTaskPanelPreference(), false);
  if (event.persisted) {
    try {
      applyNicknameUpdate(localStorage.getItem(NICKNAME_UPDATE_KEY));
      localStorage.removeItem(NICKNAME_UPDATE_KEY);
    } catch { /* The server-rendered nickname remains available without local storage. */ }
    subscriptionView.refresh();
  } else {
    try { localStorage.removeItem(NICKNAME_UPDATE_KEY); } catch { /* The server-rendered nickname remains authoritative. */ }
  }
  updateGreeting();
});
subscriptionView.refresh();

/* ---------- Start ---------- */
EnnoicI18n.applyTranslations(language);
applyDashboardNickname(els.app.dataset.userNickname);
updateGreeting();
setSidebar(!mobile.matches);
updateResponsiveControls();
setMobileView("chat");
setTaskPanelOpen(loadTaskPanelPreference(), false);
updateDividerOrientation();
render();
updateSendButton();
loadTasks();
requestJSON("/api/conversations")
  .then(({ conversations: saved, has_more: hasMore, history_limit: historyLimit }) => {
    hasMoreConversationHistory = hasMore === true;
    conversationHistoryLimit = historyLimit;
    // A slow initial history response must not erase a conversation the user
    // has already started (including its pending reply or newly assigned ID).
    const started = [...conversationsStartedDuringLoad];
    conversations = [...started, ...saved
      .filter((conversation) => !started.some((current) => current.id === conversation.id))
      .map((conversation) => ({ ...conversation, serverPersisted: true }))];
    if (!conversations.some((conversation) => conversation.id === activeId)) {
      activeId = null;
    }
    saveConversations();
    render();
    if (hasMore) showHistoryPlanNotice(historyLimit);
  })
  .catch((err) => showHistoryStatus(err.message || t("conversationSaveFailed"), true))
  .finally(() => {
    initialHistoryLoaded = true;
    conversationsStartedDuringLoad.clear();
  });
if (!mobile.matches) els.input.focus();


// Pull reminder/call events on return to Ennoic, respecting the existing
// conversation-history entitlement endpoint. Never replace an in-flight turn.
async function refreshReminderChatEvents(){
  if(document.hidden||loading||!initialHistoryLoaded||els.app.dataset.reminderEvents!=="true")return;
  try{
    const {conversations:saved}=await requestJSON("/api/conversations");
    if(loading)return;let changed=false;
    for(const remote of saved){
      const events=remote.messages.filter(m=>typeof m.event_id==="string");if(!events.length)continue;
      let local=conversations.find(c=>c.id===remote.id);
      if(!local){conversations.push({...remote,serverPersisted:true});changed=true;continue;}
      for(const event of events){if(!local.messages.some(m=>m.event_id===event.event_id)){local.messages.push(event);changed=true;}}
    }
    if(changed){saveConversations();render();}
  }catch{/* Existing sign-in/connection UI handles unavailable history. */}
}
document.addEventListener("visibilitychange",()=>{if(!document.hidden)void refreshReminderChatEvents();});
window.addEventListener("focus",()=>void refreshReminderChatEvents());
