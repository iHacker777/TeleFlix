const state = {
  auth: null,
  hubState: null,
  library: null,
  allChats: [],
  setupFilterType: "",
  setupSearch: "",
  setupSelectedIds: new Set(),
  settingsFilterType: "",
  settingsSearch: "",
  settingsSelectedIds: new Set(),
  navMode: "home", // "home" | "watchlist"
  collection: null, // a Home row shown in full (See All): "top_rated", "4k", "1080p" or "720p"
  homeScrollY: 0,
  filterChatId: "",
  searchQuery: "",
  selectedHeroKey: null,
  activeItem: null,
  lastProgressSentAt: 0,
  hlsInstance: null,
  hlsPlayingItem: null,
  hlsTracks: null,
  hlsAudioIdx: 0,
  hlsTriedFallback: false,
  hlsProbePromises: new Map(),
  pendingResumeSeconds: 0,
  botList: null,
  botConfig: null,
  subtitleTrackObj: null,
  subtitlePollTimer: null,
  addedCueKeys: new Set(),
  prefs: null, // { language } from /api/preferences
  savedSourceIds: new Set(),
  settingsPane: null,
  lastSettingsPane: null,
};

const el = (id) => document.getElementById(id);

const reducedMotionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
const prefersReducedMotion = () => reducedMotionQuery.matches;

function escapeHtml(text) {
  return String(text)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function iconSvg(name) {
  return `<svg class="icon" aria-hidden="true"><use href="#i-${name}"></use></svg>`;
}

// Set a button's icon and text. While the button shows a spinner, the new label is used when it stops.
function setLabel(btn, icon, text) {
  if (!btn) return;
  const html = `${icon ? iconSvg(icon) : ""}<span>${escapeHtml(text)}</span>`;
  if (btn.classList.contains("is-loading")) btn.dataset.origHtml = html;
  else btn.innerHTML = html;
}

// Play a short entrance animation (Web Animations API). Skipped when Reduce Motion is on.
function animateIn(node, keyframes, options = {}) {
  if (!node || prefersReducedMotion() || typeof node.animate !== "function") return null;
  return node.animate(keyframes, { duration: 320, easing: "cubic-bezier(0.22, 1, 0.36, 1)", fill: "backwards", ...options });
}

const FADE_UP = [
  { opacity: 0, transform: "translateY(10px)" },
  { opacity: 1, transform: "none" },
];

function showToast(msg) {
  const toast = el("toast");
  toast.textContent = msg;
  toast.classList.remove("hidden");
  toast.classList.remove("is-visible");
  void toast.offsetWidth; // restart the entrance
  toast.classList.add("is-visible");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => toast.classList.remove("is-visible"), 2800);
}

/* ---------- Sheets (dialogs) ---------- */

const openSheets = [];
const sheetCloseHandlers = {};

// Safari doesn't focus a button when it's clicked, so remember what was clicked last:
// closing a sheet gives focus back to whatever opened it.
let lastActivated = null;
let lastActivatedAt = 0;
document.addEventListener(
  "click",
  (e) => {
    lastActivated = e.target instanceof Element ? e.target.closest("a[href], button, [tabindex]") : null;
    lastActivatedAt = performance.now();
  },
  true,
);

function openSheet(id) {
  const backdrop = el(id);
  if (!backdrop) return;
  const alreadyOpen = !backdrop.classList.contains("hidden") && !backdrop.classList.contains("is-closing");
  if (alreadyOpen) return;
  clearTimeout(backdrop._closeTimer);
  const clickedJustNow = lastActivated && performance.now() - lastActivatedAt < 3000;
  backdrop._returnFocus = clickedJustNow ? lastActivated : document.activeElement;
  backdrop.classList.remove("hidden", "is-closing");
  void backdrop.offsetWidth; // start the transition from the closed position
  backdrop.classList.add("is-open");
  if (!openSheets.includes(id)) openSheets.push(id);
  const root = document.documentElement;
  if (!root.classList.contains("sheet-open")) root.classList.toggle("keep-gutter", window.innerWidth > root.clientWidth);
  root.classList.add("sheet-open");
  const sheet = backdrop.querySelector(".sheet");
  // Focus the sheet, unless something in it (like the chosen language) already has focus.
  requestAnimationFrame(() => {
    if (sheet && !sheet.contains(document.activeElement)) sheet.focus({ preventScroll: true });
  });
}

function closeSheet(id) {
  const backdrop = el(id);
  if (!backdrop || backdrop.classList.contains("hidden")) return;
  backdrop.classList.remove("is-open");
  backdrop.classList.add("is-closing");
  const idx = openSheets.indexOf(id);
  if (idx >= 0) openSheets.splice(idx, 1);
  if (!openSheets.length) document.documentElement.classList.remove("sheet-open", "keep-gutter");
  clearTimeout(backdrop._closeTimer);
  backdrop._closeTimer = setTimeout(() => {
    backdrop.classList.add("hidden");
    backdrop.classList.remove("is-closing");
  }, prefersReducedMotion() ? 0 : 240);
  const back = backdrop._returnFocus;
  if (back && document.contains(back) && typeof back.focus === "function") back.focus({ preventScroll: true });
}

function requestCloseSheet(id) {
  if (sheetCloseHandlers[id]) sheetCloseHandlers[id]();
  else closeSheet(id);
}

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, video[controls], [tabindex]:not([tabindex="-1"])';

document.addEventListener("keydown", (e) => {
  if (!openSheets.length) return;
  const topId = openSheets[openSheets.length - 1];
  if (e.key === "Escape") {
    e.preventDefault();
    requestCloseSheet(topId);
    return;
  }
  if (e.key !== "Tab") return;
  // Keep keyboard focus inside the open sheet.
  const sheet = el(topId).querySelector(".sheet");
  const items = Array.from(sheet.querySelectorAll(FOCUSABLE)).filter((n) => n.offsetParent !== null);
  if (!items.length) return;
  const first = items[0];
  const last = items[items.length - 1];
  if (e.shiftKey && (document.activeElement === first || document.activeElement === sheet)) {
    e.preventDefault();
    last.focus();
  } else if (!e.shiftKey && document.activeElement === last) {
    e.preventDefault();
    first.focus();
  }
});

// On phones, pull a sheet down by its header to close it.
function enableSheetDrag(id) {
  const backdrop = el(id);
  const sheet = backdrop?.querySelector(".sheet");
  const handle = sheet?.querySelector(".sheet-header");
  if (!handle) return;
  const phone = window.matchMedia("(max-width: 760px)");
  let startY = null;
  let dy = 0;
  handle.addEventListener("pointerdown", (e) => {
    if (!phone.matches || e.pointerType === "mouse" || e.target.closest("button, a, input, select")) return;
    startY = e.clientY;
    dy = 0;
    sheet.classList.add("is-dragging");
    handle.setPointerCapture(e.pointerId);
  });
  handle.addEventListener("pointermove", (e) => {
    if (startY === null) return;
    dy = Math.max(0, e.clientY - startY);
    sheet.style.transform = `translateY(${dy}px)`;
  });
  const end = () => {
    if (startY === null) return;
    startY = null;
    sheet.classList.remove("is-dragging");
    sheet.style.transform = "";
    if (dy > 110) requestCloseSheet(id);
  };
  handle.addEventListener("pointerup", end);
  handle.addEventListener("pointercancel", end);
}

function setButtonLoading(btn, loading, loadingText = t("common.loading")) {
  if (!btn) return;
  if (loading) {
    if (btn.dataset.origHtml === undefined) {
      btn.dataset.origHtml = btn.innerHTML;
    }
    btn.disabled = true;
    btn.classList.add("is-loading");
    btn.innerHTML = `<span class="btn-spinner" aria-hidden="true"></span><span></span>`;
    btn.querySelector("span:last-child").textContent = loadingText;
  } else {
    btn.classList.remove("is-loading");
    if (btn.dataset.origHtml !== undefined) {
      btn.innerHTML = btn.dataset.origHtml;
      delete btn.dataset.origHtml;
    }
    btn.disabled = false;
  }
}

async function apiFetch(url, options = {}) {
  let resp;
  try {
    resp = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
  } catch (networkErr) {
    const err = new Error(t("errors.server_unreachable"));
    err.code = "server_unreachable";
    err.localize = () => t("errors.server_unreachable");
    throw err;
  }
  const contentType = resp.headers.get("content-type") || "";
  const data = contentType.includes("application/json") ? await resp.json() : null;
  if (!resp.ok) {
    const detail = data?.detail;
    const english = Array.isArray(detail) ? detail.map((d) => d.msg).join("; ") : detail;
    // The server names its message (reason or code); show it in the page's language when there's a translation.
    const localize = () =>
      serverText(data?.reason || data?.code, english, data?.params) || t("errors.requestFailed", { status: resp.status });
    const err = new Error(localize());
    err.code = data?.code || null;
    err.status = resp.status;
    err.localize = localize;
    throw err;
  }
  return data;
}

// An error's text for setAlert/setFieldError: from the server's code when there is one, so it can change language.
function errorText(err) {
  return err?.localize || err?.message || "";
}

// "about 5 minutes", for messages that say how long to wait.
function describeWait(seconds) {
  if (seconds < 10) return t("wait.fewSeconds");
  if (seconds < 60) return t("wait.seconds", { count: seconds });
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return t("wait.minutes", { count: minutes });
  return t("wait.hours", { count: Math.round(seconds / 3600) });
}

// A message from the server in the page's language: its translation when there is one, else its English text.
function serverText(code, english, params = {}) {
  if (!code) return english || "";
  const values = { ...(params || {}) };
  if (Number.isFinite(values.seconds)) values.wait = describeWait(values.seconds);
  return I18n.maybe(`errors.${code}`, values) || english || "";
}

function formatBytes(bytes) {
  return I18n.formatBytes(bytes);
}

function formatDuration(seconds) {
  if (!Number.isFinite(seconds) || seconds <= 0) return "";
  return I18n.formatDuration(Math.round(seconds));
}

// "1080p" stays as written; "4k" becomes "4K".
function formatQuality(quality) {
  const text = String(quality || "").trim();
  return /^\d{3,4}p$/i.test(text) ? text.toLowerCase() : text.toUpperCase();
}

const VIDEO_FORMATS = {
  "video/x-matroska": "MKV",
  "video/mp4": "MP4",
  "video/x-m4v": "M4V",
  "video/webm": "WebM",
  "video/quicktime": "MOV",
  "video/x-msvideo": "AVI",
  "video/mp2t": "MPEG-TS",
  "video/mpeg": "MPEG",
  "video/x-ms-wmv": "WMV",
  "video/x-flv": "FLV",
  "video/3gpp": "3GP",
};

// A short file-type name people recognise (MKV, MP4) instead of a MIME type.
function formatName(item) {
  const mime = String(item.resolved_mime_type || item.mime_type || "").toLowerCase();
  if (VIDEO_FORMATS[mime]) return VIDEO_FORMATS[mime];
  const name = String(item.file_name || "");
  const dot = name.lastIndexOf(".");
  const ext = dot > 0 ? name.slice(dot + 1) : "";
  return ext && ext.length <= 5 ? ext.toUpperCase() : "";
}

function formatClock(seconds) {
  if (!Number.isFinite(seconds) || seconds <= 0) return "0:00";
  const total = Math.floor(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function canResumeItem(item) {
  return Boolean(item && item.watch_position_seconds >= 5 && item.progress_percent < 95);
}

function formatDate(iso) {
  return (iso && I18n.formatDate(iso)) || t("common.unknown");
}

function fullStreamUrl(path) {
  return new URL(path, window.location.origin).toString();
}

function buildM3uDataUri(item) {
  const url = fullStreamUrl(item.external_stream_url);
  const content = `#EXTM3U\n#EXTINF:-1,${item.clean_title}\n${url}\n`;
  return `data:audio/x-mpegurl;charset=utf-8,${encodeURIComponent(content)}`;
}

function isLocalHost() {
  return ["localhost", "127.0.0.1", "::1"].includes(window.location.hostname);
}

function isIosDevice() {
  return /iPad|iPhone|iPod/.test(navigator.userAgent) ||
    (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
}

function isAndroidDevice() {
  return /Android/i.test(navigator.userAgent);
}

function buildAndroidIntentUrl(externalUrl, title, packageName = null) {
  const u = new URL(externalUrl);
  const scheme = u.protocol.replace(":", "");
  const hostAndPath = `${u.host}${u.pathname}${u.search}`;
  const pkg = packageName ? `package=${packageName};` : "";
  return `intent://${hostAndPath}#Intent;scheme=${scheme};action=android.intent.action.VIEW;${pkg}type=video/*;S.title=${encodeURIComponent(title)};end`;
}

async function copyToClipboard(text) {
  if (navigator.clipboard && window.isSecureContext) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.setAttribute("readonly", "");
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.select();
  ta.setSelectionRange(0, text.length);
  const ok = document.execCommand("copy");
  ta.remove();
  if (!ok) throw new Error(t("common.copyFailed"));
}

async function openInVlc(item, btn = null) {
  const externalUrl = fullStreamUrl(item.external_stream_url);

  if (isIosDevice()) {
    window.location.href = `vlc-x-callback://x-callback-url/stream?url=${encodeURIComponent(externalUrl)}`;
    return;
  }

  if (isAndroidDevice()) {
    window.location.href = buildAndroidIntentUrl(externalUrl, item.clean_title, "org.videolan.vlc");
    return;
  }

  if (isLocalHost()) {
    const tokenParam = new URL(externalUrl).search;
    setButtonLoading(btn, true, t("detail.openingVlc"));
    try {
      await apiFetch(`/api/stream/${item.chat_id}/${item.message_id}/open-vlc${tokenParam}`, {
        method: "POST",
      });
      showToast(t("detail.openingInVlc", { title: item.clean_title }));
      return;
    } catch (err) {
      showToast(err.message);
    } finally {
      setButtonLoading(btn, false);
    }
  }

  // Fallback for remote desktop browsers
  const link = document.createElement("a");
  link.href = buildM3uDataUri(item);
  link.download = `${item.file_name}.m3u`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  showToast(t("detail.playlistDownloaded"));
}

// Alerts and field errors take their text, or a function that returns it: those are drawn again
// in the new language when the language changes (see liveMessages).
const liveMessages = new Set();

function showMessage(box, message) {
  if (typeof message === "function") {
    box._message = message;
    liveMessages.add(box);
    return message();
  }
  liveMessages.delete(box);
  return message;
}

function setAlert(boxId, message = "") {
  const box = el(boxId);
  const text = showMessage(box, message);
  if (!text) {
    box.classList.add("hidden");
    box.textContent = "";
    return;
  }
  box.textContent = text;
  box.classList.remove("hidden");
}

function showView(viewName) {
  const changed = state.currentView !== viewName;
  const animate = changed && Boolean(state.currentView);
  state.currentView = viewName;
  el("authSection").classList.toggle("hidden", viewName !== "auth");
  el("setupSection").classList.toggle("hidden", viewName !== "setup");
  // In Settings the library stays in the page, ready but not drawn, so going back is instant.
  el("hubSection").classList.toggle("hidden", viewName !== "hub" && viewName !== "settings");
  el("hubSection").classList.toggle("is-stashed", viewName === "settings");
  el("settingsSection").classList.toggle("hidden", viewName !== "settings");
  if (animate) {
    animateIn(el(`${viewName}Section`), [
      { opacity: 0, transform: "translateY(14px) scale(0.99)" },
      { opacity: 1, transform: "none" },
    ], { duration: 420 });
  }
  if (viewName !== "settings") state.settingsPane = null;

  const isHub = viewName === "hub";
  const isSettings = viewName === "settings";
  el("hubNavLinks").classList.toggle("hidden", !isHub);
  el("hubSearchWrap").classList.toggle("hidden", !isHub);
  el("botSearchOpenBtn").classList.toggle("hidden", !isHub);
  el("syncBtn").classList.toggle("hidden", !isHub);
  el("settingsBtn").classList.toggle("hidden", !isHub && !isSettings);
  el("settingsBtn").classList.toggle("is-active", isSettings);
  if (isSettings) el("settingsBtn").setAttribute("aria-current", "page");
  else el("settingsBtn").removeAttribute("aria-current");
  updateLanguageSwitch();
  scheduleNavFit();
}

/* Top bar: words are longer in some languages, so rather than fixed widths per language the bar
   checks whether everything fits and, one step at a time, shows icons instead of button words,
   uses two rows, and only then narrows the channel picker. The right side is aligned to the end,
   so when it runs out of room its first item slides past its left edge. */
const NAV_FIT_STEPS = ["nav-fit-icons", "nav-fit-wrap", "nav-fit-narrow"];
let navFitFrame = 0;

function navOverflows() {
  const right = el("navbar").querySelector(".nav-right");
  const first = Array.from(right.children).find((node) => node.getClientRects().length);
  return Boolean(first) && first.getBoundingClientRect().left < right.getBoundingClientRect().left - 1;
}

function fitNavbar() {
  const navbar = el("navbar");
  navbar.classList.remove(...NAV_FIT_STEPS);
  for (const step of NAV_FIT_STEPS) {
    if (!navOverflows()) return;
    navbar.classList.add(step);
  }
}

function scheduleNavFit() {
  cancelAnimationFrame(navFitFrame);
  navFitFrame = requestAnimationFrame(fitNavbar);
}

window.addEventListener("resize", scheduleNavFit);
document.fonts?.ready.then(scheduleNavFit);

function renderAuthBar(auth) {
  const userBadge = el("userBadge");
  const logoutBtn = el("logoutBtn");
  if (auth.state === "authorized") {
    const name = accountName(auth);
    userBadge.textContent = name;
    userBadge.classList.remove("hidden");
    logoutBtn.classList.remove("hidden");
    el("accountInitial").textContent = accountInitial(auth);
    el("accountBtn").classList.remove("hidden");
  } else {
    userBadge.classList.add("hidden");
    logoutBtn.classList.add("hidden");
    el("accountBtn").classList.add("hidden");
    setAccountMenu(false);
  }
}

function accountName(auth) {
  return auth?.user?.username
    ? `@${auth.user.username}`
    : [auth?.user?.first_name, auth?.user?.last_name].filter(Boolean).join(" ") || t("account.connected");
}

function accountInitial(auth) {
  const source = (auth?.user?.first_name || auth?.user?.username || "T").replace(/^@/, "");
  return (Array.from(source)[0] || "T").toLocaleUpperCase(I18n.locale);
}

function setAccountMenu(open) {
  el("accountMenu").classList.toggle("hidden", !open);
  el("accountBtn").setAttribute("aria-expanded", String(open));
  if (open) el("accountSettingsLink").focus({ preventScroll: true });
}

el("accountSettingsLink").addEventListener("click", () => setAccountMenu(false));

el("accountBtn").addEventListener("click", (e) => {
  e.stopPropagation();
  setAccountMenu(el("accountMenu").classList.contains("hidden"));
});

document.addEventListener("click", (e) => {
  if (!el("accountMenu").classList.contains("hidden") && !e.target.closest(".account")) setAccountMenu(false);
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !el("accountMenu").classList.contains("hidden")) {
    setAccountMenu(false);
    el("accountBtn").focus();
  }
});

/* ---------- Guided Telegram sign-in ---------- */

const AUTH_FORMS = {
  language: "languageForm",
  keys: "keysForm",
  phone: "startAuthForm",
  code: "verifyCodeForm",
  password: "verifyPasswordForm",
};
const AUTH_FIRST_FIELD = {
  language: null, // focus goes to the chosen language (see renderLanguageLists)
  keys: "apiIdInput",
  phone: "phoneInput",
  code: "otpInput",
  password: "passwordInput",
};
// Which step to show when the server reports an error code (see TelegramAuthError.code).
const AUTH_ERROR_STEP = {
  api_id_invalid: "keys",
  keys_missing: "keys",
  phone_invalid: "phone",
  code_expired: "phone",
  no_pending_login: "phone",
  code_invalid: "code",
  password_invalid: "password",
};

function setFieldError(errorId, inputId, message = "") {
  const box = el(errorId);
  const text = showMessage(box, message);
  box.textContent = text;
  box.classList.toggle("hidden", !text);
  el(inputId)?.classList.toggle("has-error", Boolean(text));
}

const AUTH_ORDER = ["language", "keys", "phone", "code", "password"];
// Which dot in the progress row each step lights up (the password belongs to the code step).
const AUTH_STEP_DOT = { language: 0, keys: 1, phone: 2, code: 3, password: 3 };

function setAuthStep(step) {
  const previous = state.authStep;
  for (const [name, formId] of Object.entries(AUTH_FORMS)) {
    el(formId).classList.toggle("hidden", name !== step);
  }
  // Slide the new step in from the side it comes from.
  if (previous && previous !== step && !prefersReducedMotion()) {
    const form = el(AUTH_FORMS[step]);
    const forward = AUTH_ORDER.indexOf(step) > AUTH_ORDER.indexOf(previous);
    form.classList.remove("slide-forward", "slide-back");
    void form.offsetWidth;
    form.classList.add(forward ? "slide-forward" : "slide-back");
    form.addEventListener("animationend", () => form.classList.remove("slide-forward", "slide-back"), { once: true });
  }
  const activeIdx = AUTH_STEP_DOT[step];
  document.querySelectorAll("#authSteps li").forEach((li, idx) => {
    li.classList.toggle("is-active", idx === activeIdx);
    li.classList.toggle("is-done", idx < activeIdx);
    if (idx === activeIdx) li.setAttribute("aria-current", "step");
    else li.removeAttribute("aria-current");
  });
  state.authStep = step;
  updateLanguageSwitch();
  if (step === "language") {
    renderLanguageLists();
    setTimeout(() => el("setupLanguageList").querySelector('[aria-checked="true"]')?.focus(), 0);
  } else {
    setTimeout(() => el(AUTH_FIRST_FIELD[step])?.focus(), 0);
  }
}

function renderCodeSentText(phone) {
  el("codeSentText").innerHTML = phone
    ? I18n.html("auth.code.sentTo_html", { phone })
    : I18n.html("auth.code.sent_html");
}

function renderAuthForm(auth, forcedStep = null) {
  showView("auth");
  let step = forcedStep;
  if (!step) {
    if (auth.state === "awaiting_code") step = "code";
    else if (auth.state === "awaiting_password") step = "password";
    else if (!state.prefs?.language) step = "language"; // first start: choose the language first
    else if (!auth.has_credentials && !state.pendingKeys) step = "keys";
    else step = "phone";
  }
  if (step === "phone" && auth.phone && !el("phoneInput").value) {
    el("phoneInput").value = auth.phone;
  }
  if (step === "code") {
    renderCodeSentText(auth.phone);
  }
  setAuthStep(step);
}

function showAuthError(err) {
  const step = AUTH_ERROR_STEP[err.code];
  if (step === "keys" && state.auth) {
    // Telegram rejected the keys, and the server has forgotten them: ask for them again.
    state.auth = { ...state.auth, has_credentials: false };
    state.pendingKeys = null;
  }
  if (step && step !== state.authStep) {
    renderAuthForm(state.auth || { state: "disconnected", has_credentials: false }, step);
  }
  setAlert("authAlert", errorText(err));
}

// Finds the API ID and API Hash in pasted text, e.g. the whole my.telegram.org page.
function extractTelegramKeys(text) {
  const found = {};
  const labeledHash = text.match(/api[\s_-]*hash[^0-9a-f]{0,40}([0-9a-f]{32})(?![0-9a-z])/i);
  const bareHash = text.match(/(?:^|[^0-9a-z])([0-9a-f]{32})(?![0-9a-z])/i);
  const hash = labeledHash || bareHash;
  if (hash) found.apiHash = hash[1].toLowerCase();
  const labeledId = text.match(/api[\s_-]*id\D{0,40}?(\d{3,12})(?!\d)/i);
  if (labeledId) found.apiId = labeledId[1];
  return found;
}

function handleKeysPaste(event) {
  const text = event.clipboardData?.getData("text") || "";
  const found = extractTelegramKeys(text);
  const target = event.target;
  if (found.apiId && found.apiHash) {
    event.preventDefault();
    el("apiIdInput").value = found.apiId;
    el("apiHashInput").value = found.apiHash;
    setFieldError("apiIdError", "apiIdInput");
    setFieldError("apiHashError", "apiHashInput");
    showToast(t("auth.keys.found"));
  } else if (target.id === "apiHashInput" && found.apiHash && text.trim().length !== 32) {
    event.preventDefault();
    target.value = found.apiHash;
  } else if (target.id === "apiIdInput" && found.apiId && !/^\s*\d+\s*$/.test(text)) {
    event.preventDefault();
    target.value = found.apiId;
  }
}

function readKeys() {
  const apiId = el("apiIdInput").value.replace(/\s+/g, "");
  const apiHash = el("apiHashInput").value.trim().toLowerCase();
  let ok = true;
  if (!/^\d{3,12}$/.test(apiId)) {
    setFieldError(
      "apiIdError",
      "apiIdInput",
      () => (apiId ? t("auth.keys.apiIdInvalid") : t("auth.keys.apiIdMissing")),
    );
    ok = false;
  } else {
    setFieldError("apiIdError", "apiIdInput");
  }
  if (!/^[0-9a-f]{32}$/.test(apiHash)) {
    setFieldError(
      "apiHashError",
      "apiHashInput",
      () => (apiHash ? t("auth.keys.apiHashInvalid", { count: apiHash.length }) : t("auth.keys.apiHashMissing")),
    );
    ok = false;
  } else {
    setFieldError("apiHashError", "apiHashInput");
  }
  return ok ? { apiId: Number(apiId), apiHash } : null;
}

function readPhone() {
  let phone = el("phoneInput").value.trim().replace(/[\s().\- ]/g, "");
  if (phone.startsWith("00")) phone = `+${phone.slice(2)}`;
  let problem = "";
  if (!phone) problem = "auth.phone.missing";
  else if (!phone.startsWith("+")) problem = "auth.phone.needsCountryCode";
  else if (!/^\+\d{7,15}$/.test(phone)) problem = "auth.phone.incomplete";
  setFieldError("phoneError", "phoneInput", problem ? () => t(problem) : "");
  return problem ? null : phone;
}

function readCode() {
  const code = el("otpInput").value.replace(/\D/g, "");
  const problem = code.length < 4;
  setFieldError("otpError", "otpInput", problem ? () => t("auth.code.missing") : "");
  return problem ? null : code;
}

async function applyAuthResponse(auth) {
  state.auth = auth;
  renderAuthBar(auth);
  if (auth.state === "authorized") await bootstrap();
  else renderAuthForm(auth);
}

async function bootstrap() {
  const [auth, prefs] = await Promise.all([
    apiFetch("/api/auth/status"),
    apiFetch("/api/preferences").catch(() => null),
  ]);
  if (prefs) state.prefs = prefs;
  // The language chosen for TeleFlix wins over this browser's own.
  if (state.prefs?.language && state.prefs.language !== I18n.locale) await I18n.setLocale(state.prefs.language);
  state.auth = auth;
  renderAuthBar(auth);

  if (auth.state !== "authorized") {
    clearRoute();
    renderAuthForm(auth);
    return;
  }

  const hubState = await apiFetch("/api/hub/state");
  state.hubState = hubState;
  if (!hubState.setup_completed) {
    clearRoute();
    await openOnboardingSetup();
    return;
  }
  const route = parseRoute();
  state.collection = route.collection;
  await loadHubLibrary({ show: route.view !== "settings" });
  if (route.view === "settings") openSettings(route.pane);
}

/* ---------- Source Picker (shared by Onboarding Setup & Settings Modal) ---------- */

async function fetchAllChats() {
  const all = [];
  let offset = 0;
  const pageSize = 200;
  for (let page = 0; page < 5; page += 1) {
    const data = await apiFetch(`/api/chats?limit=${pageSize}&offset=${offset}`);
    const items = data.items || [];
    all.push(...items);
    if (!data.has_more || items.length === 0) break;
    offset += items.length;
  }
  state.allChats = all;
}

const CHAT_KINDS = {
  channel: "picker.kindChannel",
  group: "picker.kindGroup",
  supergroup: "picker.kindGroup",
  private: "picker.kindPrivate",
  saved: "picker.kindSaved",
};

function renderSourcePicker({ gridId, countId, searchText, filterType, selectedSet, submitBtnId, onChange = null }) {
  const grid = el(gridId);
  grid.innerHTML = "";
  const allowedTypes = filterType ? new Set(filterType.split(",")) : null;
  const query = searchText.trim().toLowerCase();

  const filtered = state.allChats.filter((c) => {
    if (allowedTypes && !allowedTypes.has(c.chat_type)) return false;
    if (query) {
      const hay = `${c.title} ${c.username || ""} ${c.id}`.toLowerCase();
      if (!hay.includes(query)) return false;
    }
    return true;
  });

  const updateCount = () => {
    el(countId).textContent = t("picker.selected", { count: selectedSet.size });
    if (submitBtnId) el(submitBtnId).disabled = selectedSet.size === 0;
    onChange?.();
  };

  if (filtered.length === 0) {
    const empty = document.createElement("p");
    empty.className = "muted small";
    empty.textContent = t("picker.noMatches");
    grid.appendChild(empty);
  } else {
    for (const chat of filtered) {
      // A real checkbox for keyboards and screen readers; it changes in place, so focus stays put.
      const card = document.createElement("button");
      card.type = "button";
      card.setAttribute("role", "checkbox");
      const isSelected = selectedSet.has(chat.id);
      card.setAttribute("aria-checked", String(isSelected));
      card.className = `source-card${isSelected ? " selected" : ""}`;
      card.onclick = () => {
        const nowSelected = !selectedSet.has(chat.id);
        if (nowSelected) selectedSet.add(chat.id);
        else selectedSet.delete(chat.id);
        card.classList.toggle("selected", nowSelected);
        card.setAttribute("aria-checked", String(nowSelected));
        updateCount();
      };

      const check = document.createElement("span");
      check.className = "source-check";
      check.setAttribute("aria-hidden", "true");

      const info = document.createElement("div");
      info.className = "source-info";

      const title = document.createElement("div");
      title.className = "source-title";
      title.textContent = chat.title;

      const sub = document.createElement("div");
      sub.className = "source-sub";
      const kind = t(CHAT_KINDS[chat.chat_type] || "picker.kindChat");
      sub.textContent = chat.username ? `${kind} • @${chat.username}` : kind;

      info.appendChild(title);
      info.appendChild(sub);
      card.appendChild(check);
      card.appendChild(info);
      grid.appendChild(card);
    }
  }

  updateCount();
}

function renderSetupPicker() {
  renderSourcePicker({
    gridId: "setupChatGrid",
    countId: "setupSelectedCount",
    searchText: state.setupSearch,
    filterType: state.setupFilterType,
    selectedSet: state.setupSelectedIds,
    submitBtnId: "completeSetupBtn",
  });
}

async function openOnboardingSetup() {
  showView("setup");
  setAlert("setupAlert", "");
  state.setupSelectedIds = new Set();
  state.setupChatsLoaded = false;
  el("setupSelectedCount").textContent = t("picker.selected", { count: 0 });
  el("setupChatGrid").innerHTML = `<p class="muted small">${escapeHtml(t("picker.loading"))}</p>`;
  try {
    await fetchAllChats();
    state.setupChatsLoaded = true;
    renderSetupPicker();
  } catch (err) {
    setAlert("setupAlert", errorText(err));
  }
}

/* ---------- Netflix TeleFlix Rendering ---------- */

function showLibrarySkeleton() {
  const rows = el("hubRowsContainer");
  if (state.library || rows.childElementCount) return;
  const row = '<div class="skeleton-row" aria-hidden="true">' + '<div class="skeleton-card"></div>'.repeat(6) + "</div>";
  rows.innerHTML = row + row;
}

// Cards glide in when what's shown changes (first load, Home / My List, a filter or a search).
// Only what's on screen moves: the first rows, and the first cards in each.
function animateCards(container) {
  const key = `${state.navMode}|${state.collection}|${state.filterChatId}|${state.searchQuery.trim()}`;
  if (state.animatedLibraryKey === key) return;
  state.animatedLibraryKey = key;
  const isGrid = container.classList.contains("poster-grid");
  const groups = isGrid ? [container] : Array.from(container.querySelectorAll(".carousel-track")).slice(0, ROWS_FILLED_AT_ONCE);
  groups.forEach((group, rowIndex) => {
    Array.from(group.children).slice(0, isGrid ? 12 : 8).forEach((card, i) => {
      if (!card.classList.contains("card-placeholder")) {
        animateIn(card.querySelector(".card-lift"), FADE_UP, { duration: 460, delay: rowIndex * 60 + i * 35 });
      }
    });
  });
}

// Loads the library and shows it. With show: false it only refreshes the data (from Settings).
async function loadHubLibrary({ show = true } = {}) {
  if (show) {
    showView("hub");
    showLibrarySkeleton();
  }
  const params = new URLSearchParams();
  if (state.filterChatId) params.set("chat_id", state.filterChatId);
  if (state.searchQuery.trim()) params.set("search", state.searchQuery.trim());
  if (state.navMode === "watchlist") params.set("watchlist_only", "true");
  if (state.collection) params.set("collection", state.collection);

  let data;
  try {
    data = await apiFetch(`/api/hub/library?${params.toString()}`);
  } catch (err) {
    if (!state.library) el("hubRowsContainer").innerHTML = "";
    throw err;
  }
  state.library = data;
  renderSourceDropdown(data.sources);
  renderHub(data);
}

function renderSourceDropdown(sources) {
  const select = el("sourceFilterSelect");
  const prev = state.filterChatId;
  select.innerHTML = "";
  select.add(new Option(t("nav.allSources", { count: sources.length }), ""));
  for (const s of sources) {
    const opt = document.createElement("option");
    opt.value = String(s.chat_id);
    opt.textContent = t("nav.sourceWithCount", { title: s.title, count: s.item_count });
    select.appendChild(opt);
  }
  select.value = sources.some((s) => String(s.chat_id) === prev) ? prev : "";
  state.filterChatId = select.value;
  scheduleNavFit();
}

function bestPreviewImage(item) {
  return item.tmdb_backdrop_url || item.tmdb_poster_url || item.preview_url || null;
}

/* ---------- Ratings: IMDb, Rotten Tomatoes, TMDB ---------- */

const RATING_SITES = {
  imdb: { logo: "logo-imdb", site: "IMDb" },
  rt: { logo: "logo-rt", site: "Rotten Tomatoes" },
  tmdb: { logo: "logo-tmdb", site: "TMDB" },
};

// Every rating TeleFlix has for a title. "low" (shown in red) means under 50%.
function itemRatings(item) {
  const list = [];
  const decimal = (value) => I18n.formatNumber(value, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  if (Number.isFinite(item.imdb_rating) && item.imdb_rating > 0) {
    const text = decimal(item.imdb_rating);
    list.push({ source: "imdb", text, low: item.imdb_rating < 5, url: item.imdb_url, label: t("ratings.imdbLabel", { score: text }) });
  }
  if (Number.isInteger(item.rt_score)) {
    const text = I18n.formatNumber(item.rt_score / 100, { style: "percent" });
    list.push({ source: "rt", text, low: item.rt_score < 50, url: item.rt_url, label: t("ratings.rtLabel", { score: text }) });
  }
  if (Number.isFinite(item.tmdb_rating) && item.tmdb_rating > 0) {
    const text = decimal(item.tmdb_rating);
    list.push({ source: "tmdb", text, low: item.tmdb_rating < 5, url: item.tmdb_url, label: t("ratings.tmdbLabel", { score: text }) });
  }
  return list;
}

// Cards and the banner show two ratings: IMDb and Rotten Tomatoes when both are known,
// otherwise whichever of them is known plus TMDB's. A movie's details show every rating.
function displayRatings(item, { all = false } = {}) {
  const list = itemRatings(item);
  if (all) return list;
  const omdb = list.filter((r) => r.source !== "tmdb");
  return omdb.length >= 2 ? omdb : list.slice(0, 2);
}

// A rating with its site's logo. It opens the title's page on that site, in the browser.
function createRatingChip(rating, className) {
  const site = RATING_SITES[rating.source];
  const chip = document.createElement(rating.url ? "a" : "span");
  chip.className = `${className} rating-${rating.source}${rating.low ? " is-low" : ""}`;
  if (rating.url) {
    chip.href = rating.url;
    chip.target = "_blank";
    chip.rel = "noopener noreferrer";
    chip.title = t("ratings.openOn", { site: site.site });
    chip.setAttribute("aria-label", t("ratings.opensSite", { label: rating.label, site: site.site }));
    chip.addEventListener("click", (e) => e.stopPropagation()); // open the site, not the movie's details
  } else {
    chip.setAttribute("role", "img");
    chip.setAttribute("aria-label", rating.label);
  }
  chip.innerHTML = `<svg class="rating-logo" aria-hidden="true" focusable="false"><use href="#${site.logo}"></use></svg><span class="rating-value" aria-hidden="true"></span>`;
  chip.querySelector(".rating-value").textContent = rating.text;
  return chip;
}

function ratingsStatusText(s) {
  if (!s.omdb_configured) {
    return s.tmdb_configured ? t("ratings.status.tmdbOnly") : t("ratings.status.off");
  }
  switch (s.ratings_status) {
    case "needs_tmdb":
      return t("ratings.status.needsTmdb");
    case "invalid_key":
      return t("ratings.status.invalidKey");
    case "limit_reached":
      return t("ratings.status.limitReached");
    default:
      return t("ratings.status.on");
  }
}

function selectHero(item) {
  state.selectedHeroKey = item ? `${item.chat_id}:${item.message_id}` : null;
  renderHero(item);
}

function createMovieCard(item) {
  const card = document.createElement("article");
  card.className = "movie-card";
  // Rows keep their cards between updates; card._item is always the newest copy of the item.
  card._item = item;
  card.onclick = () => {
    selectHero(card._item);
    openDetailModal(card._item, false);
  };

  const poster = document.createElement("div");
  poster.className = "card-poster";

  const imgSrc = bestPreviewImage(item);
  if (imgSrc) {
    const img = document.createElement("img");
    img.loading = "lazy";
    img.src = imgSrc;
    img.alt = item.clean_title;
    img.onerror = () => {
      if (img.src !== item.preview_url && item.preview_url && !img.dataset.triedFallback) {
        img.dataset.triedFallback = "1";
        img.src = item.preview_url;
        return;
      }
      img.replaceWith(Object.assign(document.createElement("div"), {
        className: "poster-fallback",
        textContent: item.clean_title,
      }));
    };
    poster.appendChild(img);
  } else {
    const fb = document.createElement("div");
    fb.className = "poster-fallback";
    fb.textContent = item.clean_title;
    poster.appendChild(fb);
  }

  if (item.quality) {
    const q = document.createElement("span");
    q.className = "card-pill-tl";
    q.textContent = formatQuality(item.quality);
    poster.appendChild(q);
  }

  const dur = formatDuration(item.duration_seconds);
  if (dur || !item.browser_playable) {
    const br = document.createElement("span");
    br.className = "card-pill-br";
    br.textContent = dur || "VLC";
    poster.appendChild(br);
  }

  if (item.progress_percent > 1) {
    const track = document.createElement("div");
    track.className = "progress-track";
    const fill = document.createElement("div");
    fill.className = "progress-fill";
    fill.style.width = `${Math.min(100, item.progress_percent)}%`;
    track.appendChild(fill);
    poster.appendChild(track);
  }

  const info = document.createElement("div");
  info.className = "card-info";

  const title = document.createElement("h3");
  title.className = "card-title";
  title.textContent = item.clean_title;

  const sub = document.createElement("div");
  sub.className = "card-sub";
  const parts = [
    item.release_year,
    formatBytes(item.file_size),
    item.chat_name,
  ].filter(Boolean);
  sub.textContent = parts.join(" • ");

  const text = document.createElement("div");
  text.className = "card-text";
  text.append(title, sub);
  info.appendChild(text);

  const ratings = displayRatings(item);
  if (ratings.length) {
    const box = document.createElement("div");
    box.className = "card-ratings";
    for (const rating of ratings) box.appendChild(createRatingChip(rating, "card-rating"));
    info.appendChild(box);
  }
  const lift = document.createElement("div");
  lift.className = "card-lift";
  lift.append(poster, info);
  card.appendChild(lift);
  return card;
}

function renderHero(hero) {
  const section = el("heroSection");
  if (!hero) {
    section.classList.add("hidden");
    return;
  }
  section.classList.remove("hidden");

  const backdrop = el("heroBackdrop");
  const heroImg = bestPreviewImage(hero);
  backdrop.style.backgroundImage = heroImg
    ? `url("${heroImg}")`
    : "linear-gradient(135deg, #3a3a3c 0%, #1c1c1e 100%)";
  const heroKey = `${hero.chat_id}:${hero.message_id}`;
  if (state.renderedHeroKey !== heroKey) {
    state.renderedHeroKey = heroKey;
    animateIn(backdrop, [
      { opacity: 0, transform: "scale(1.06)" },
      { opacity: 1, transform: "scale(1.02)" },
    ], { duration: 700 });
    animateIn(section.querySelector(".hero-content"), FADE_UP, { duration: 420, delay: 80 });
  }

  const badges = el("heroBadges");
  badges.innerHTML = "";
  const badgeList = [
    hero.quality ? { text: formatQuality(hero.quality), cls: "quality" } : null,
    hero.release_year ? { text: String(hero.release_year), cls: "" } : null,
    ...displayRatings(hero).map((rating) => ({ rating })),
    { text: hero.chat_name, cls: "" },
    !hero.browser_playable ? { text: t("hero.vlcRecommended"), cls: "vlc" } : null,
  ].filter(Boolean);

  for (const b of badgeList) {
    if (b.rating) {
      badges.appendChild(createRatingChip(b.rating, "tag-badge rating-badge"));
      continue;
    }
    const span = document.createElement("span");
    span.className = `tag-badge ${b.cls}`;
    span.textContent = b.text;
    badges.appendChild(span);
  }

  el("heroTitle").textContent = hero.clean_title;
  el("heroMeta").textContent = [
    hero.tmdb_genres?.length ? I18n.formatList(hero.tmdb_genres.slice(0, 3), { type: "unit" }) : null,
    formatDuration(hero.duration_seconds),
    formatBytes(hero.file_size),
    hero.upload_date ? formatDate(hero.upload_date) : null,
  ].filter(Boolean).join(" • ");

  const cap = el("heroCaption");
  const overview = hero.tmdb_overview || hero.caption;
  if (overview) {
    cap.textContent = overview;
    cap.classList.remove("hidden");
  } else {
    cap.classList.add("hidden");
  }

  setLabel(el("heroWatchlistBtn"), hero.in_watchlist ? "check" : "plus", t(hero.in_watchlist ? "detail.inMyList" : "nav.myList"));
  const heroResume = canResumeItem(hero);
  setLabel(el("heroPlayBtn"), "play", heroResume ? t("detail.resumeAt", { time: formatClock(hero.watch_position_seconds) }) : t("detail.play"));
  el("heroRestartBtn").classList.toggle("hidden", !heroResume);
  el("heroPlayBtn").onclick = () => openDetailModal(hero, true, false);
  el("heroRestartBtn").onclick = () => openDetailModal(hero, true, true);
  el("heroVlcBtn").onclick = () => openInVlc(hero, el("heroVlcBtn"));
  el("heroInfoBtn").onclick = () => openDetailModal(hero, false, false);
  el("heroWatchlistBtn").onclick = () => toggleWatchlist(hero, el("heroWatchlistBtn"));
}

// TeleFlix's own rows; rows named after a channel or genre keep their name.
const ROW_TITLES = {
  continue: "rows.continue",
  watchlist: "nav.myList",
  recent: "rows.recent",
  top_rated: "rows.topRated",
  "quality:4k": "rows.quality4k",
  "quality:1080p": "rows.quality1080p",
  "quality:720p": "rows.quality720p",
};

// Rows that open in full with See All, at #/browse/<collection>.
const COLLECTION_TITLES = {
  top_rated: "rows.topRated",
  "4k": "rows.quality4k",
  "1080p": "rows.quality1080p",
  "720p": "rows.quality720p",
};
const COLLECTIONS = Object.keys(COLLECTION_TITLES);
const ROW_COLLECTIONS = { top_rated: "top_rated", "quality:4k": "4k", "quality:1080p": "1080p", "quality:720p": "720p" };

/* ---------- Home rows ---------- */

// A library can have hundreds of cards. A row gets its cards when it comes within a screen of
// view, and an update (a new My List item, a new language) rebuilds only the rows that changed,
// so scrolling, hovering and coming back to Home stay smooth and every row keeps its place.
const ROWS_FILLED_AT_ONCE = 2;
const FIRST_CARDS = 8; // a row gets its first cards at once and the rest just after
const PLACEHOLDER_CARDS = 6;
const GRID_CHUNK = 24;
let rowIds = 0;

const rowFillQueue = [];
let rowFillTimer = 0;
const rowObserver = "IntersectionObserver" in window
  ? new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        rowObserver.unobserve(entry.target);
        rowFillQueue.push(entry.target);
      }
      scheduleRowFill();
    }, { rootMargin: "100% 0px" })
  : null;

// One step per task (a row's first cards, or the rest of a row), so the page keeps drawing
// frames in between.
function scheduleRowFill() {
  if (rowFillTimer || !rowFillQueue.length) return;
  rowFillTimer = setTimeout(() => {
    rowFillTimer = 0;
    const rowEl = rowFillQueue.shift();
    if (rowEl?.isConnected) {
      if (!rowEl._filled) fillRow(rowEl, FIRST_CARDS);
      else if (rowEl._partial) fillRow(rowEl);
    }
    scheduleRowFill();
  }, 0);
}

// Everything a card shows: a card is rebuilt only when this changes.
function cardSignature(item) {
  return JSON.stringify([
    document.documentElement.lang, item.chat_id, item.message_id, item.clean_title, item.release_year,
    item.file_size, item.chat_name, item.quality, item.duration_seconds, item.browser_playable,
    Math.round(item.progress_percent || 0), item.imdb_rating, item.imdb_url, item.rt_score, item.rt_url,
    item.tmdb_rating, item.tmdb_url, bestPreviewImage(item), item.preview_url,
  ]);
}

function createRow(key) {
  const rowEl = document.createElement("div");
  rowEl.className = "carousel-row";
  rowEl.dataset.rowKey = key;
  const header = document.createElement("div");
  header.className = "row-header";
  const title = document.createElement("h2");
  title.className = "row-title";
  title.id = `rowTitle${++rowIds}`;
  header.appendChild(title);
  const collection = ROW_COLLECTIONS[key];
  if (collection) {
    const link = document.createElement("a");
    link.className = "row-see-all";
    link.href = `#/browse/${collection}`;
    link.setAttribute("aria-describedby", title.id);
    link.innerHTML = `<span></span>${iconSvg("chevron-right")}`;
    header.appendChild(link);
  }
  const track = document.createElement("div");
  track.className = "carousel-track";
  rowEl.append(header, track);
  return rowEl;
}

function placeholderCard() {
  const card = document.createElement("div");
  card.className = "movie-card card-placeholder";
  card.setAttribute("aria-hidden", "true");
  card.innerHTML = '<div class="card-lift"><div class="card-poster"></div><div class="card-info"></div></div>';
  return card;
}

function setRowItems(rowEl, row) {
  rowEl.querySelector(".row-title").textContent = ROW_TITLES[row.key] ? t(ROW_TITLES[row.key]) : row.title;
  const seeAll = rowEl.querySelector(".row-see-all span");
  if (seeAll) seeAll.textContent = t("rows.seeAll");

  rowEl._items = row.items;
  const sigs = row.items.map(cardSignature);
  const sig = sigs.join("\n");
  if (rowEl._sig === sig) {
    if (rowEl._filled) {
      Array.from(rowEl.querySelector(".carousel-track").children).forEach((card, i) => { card._item = row.items[i]; });
    }
    return;
  }
  rowEl._sig = sig;
  rowEl._cardSigs = sigs;
  if (rowEl._filled) {
    fillRow(rowEl);
  } else {
    const count = Math.min(row.items.length, PLACEHOLDER_CARDS);
    rowEl.querySelector(".carousel-track").replaceChildren(...Array.from({ length: count }, placeholderCard));
  }
}

function newCard(item, sig) {
  const card = createMovieCard(item);
  card._sig = sig;
  return card;
}

// Puts the row's cards in (up to limit; the rest follow in a later step), reusing the ones that
// haven't changed. The row keeps its scroll place.
function fillRow(rowEl, limit = Infinity) {
  const track = rowEl.querySelector(".carousel-track");
  const items = rowEl._items;
  const sigs = rowEl._cardSigs;
  const count = Math.min(limit, items.length);
  const current = rowEl._filled ? Array.from(track.children) : [];
  const onlyLonger = rowEl._filled && current.length <= count && current.every((card, i) => card._sig === sigs[i]);
  if (onlyLonger) {
    // The cards in the row are still right: add the rest after them.
    current.forEach((card, i) => { card._item = items[i]; });
    const more = [];
    for (let i = current.length; i < count; i++) more.push(newCard(items[i], sigs[i]));
    track.append(...more);
  } else {
    const spare = new Map(current.map((card) => [card._sig, card]));
    const left = track.scrollLeft;
    const cards = [];
    for (let i = 0; i < count; i++) {
      const kept = spare.get(sigs[i]);
      if (kept) {
        spare.delete(sigs[i]);
        kept._item = items[i];
        cards.push(kept);
      } else {
        cards.push(newCard(items[i], sigs[i]));
      }
    }
    track.replaceChildren(...cards);
    if (left) track.scrollLeft = left;
  }
  rowEl._filled = true;
  rowEl._partial = count < items.length;
  if (rowEl._partial) {
    rowFillQueue.push(rowEl);
    scheduleRowFill();
  }
}

function renderRows(rows) {
  const container = el("hubRowsContainer");
  const wanted = new Set(rows.map((row) => row.key));
  const existing = new Map();
  for (const node of Array.from(container.children)) {
    if (node.dataset.rowKey && wanted.has(node.dataset.rowKey) && !existing.has(node.dataset.rowKey)) {
      existing.set(node.dataset.rowKey, node);
    } else {
      rowObserver?.unobserve(node);
      node.remove();
    }
  }
  rows.forEach((row, index) => {
    const rowEl = existing.get(row.key) || createRow(row.key);
    existing.delete(row.key);
    setRowItems(rowEl, row);
    const at = container.children[index];
    if (at !== rowEl) container.insertBefore(rowEl, at || null);
    if (!rowEl._filled) {
      if (!rowObserver) fillRow(rowEl);
      else if (index < ROWS_FILLED_AT_ONCE) fillRow(rowEl, FIRST_CARDS);
      else rowObserver.observe(rowEl);
    }
  });
}

// A long list (a See All view, My List, a search) shows its first cards at once, the rest just after.
let gridRenderToken = 0;
function renderGrid(items) {
  const grid = el("hubGrid");
  const token = ++gridRenderToken;
  grid.replaceChildren(...items.slice(0, GRID_CHUNK).map(createMovieCard));
  animateCards(grid);
  let next = GRID_CHUNK;
  const more = () => {
    if (token !== gridRenderToken || next >= items.length) return;
    grid.append(...items.slice(next, next + GRID_CHUNK).map(createMovieCard));
    next += GRID_CHUNK;
    setTimeout(more, 0);
  };
  setTimeout(more, 0);
}

function renderCollectionTabs() {
  const tabs = el("collectionTabs");
  tabs.classList.toggle("hidden", !state.collection);
  for (const link of tabs.querySelectorAll("a[data-collection]")) {
    const on = link.dataset.collection === state.collection;
    link.classList.toggle("active", on);
    if (on) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
}

function renderHub(data) {
  const isFiltered = Boolean(state.collection || state.filterChatId || state.searchQuery.trim() || state.navMode === "watchlist");
  const rowsContainer = el("hubRowsContainer");
  const gridSection = el("hubGridSection");
  const emptyState = el("hubEmptyState");

  if (!isFiltered && data.items.length === 0) {
    el("heroSection").classList.add("hidden");
    gridSection.classList.add("hidden");
    rowsContainer.replaceChildren();
    emptyState.classList.remove("hidden");
    return;
  }
  emptyState.classList.add("hidden");

  if (isFiltered) {
    // Home stays in the page, ready but not drawn, so going back to it is instant.
    el("heroSection").classList.add("is-stashed");
    rowsContainer.classList.add("is-stashed");
    rowsContainer.querySelectorAll(":scope > :not(.carousel-row)").forEach((node) => node.remove());
    gridSection.classList.remove("hidden");
    renderCollectionTabs();
    el("clearFiltersBtn").classList.toggle("hidden", Boolean(state.collection));
    el("hubGridTitle").textContent = state.collection
      ? t("hub.collectionCount", { name: t(COLLECTION_TITLES[state.collection]), count: data.total })
      : state.navMode === "watchlist"
        ? t("hub.myListCount", { count: data.total })
        : t("hub.matchingCount", { count: data.total });
    if (data.items.length === 0) {
      gridRenderToken++;
      el("hubGrid").innerHTML = `<p class="muted">${escapeHtml(t(state.collection ? "hub.collectionEmpty" : "hub.noMatches"))}</p>`;
    } else {
      renderGrid(data.items);
    }
    return;
  }

  gridSection.classList.add("hidden");
  gridRenderToken++;
  el("hubGrid").replaceChildren();
  el("heroSection").classList.remove("is-stashed");
  rowsContainer.classList.remove("is-stashed");
  const selectedHero = state.selectedHeroKey
    ? data.items.find((i) => `${i.chat_id}:${i.message_id}` === state.selectedHeroKey)
    : null;
  renderHero(selectedHero || data.hero);
  renderRows(data.rows);
  animateCards(rowsContainer);
}

/* ---------- Detail Modal & Browser Playback ---------- */

function setPlayerLoading(isLoading, text = t("player.loadingStream"), previewItem = null) {
  const overlay = el("playerLoadingOverlay");
  if (!overlay) return;
  el("playerLoadingText").textContent = text;
  if (!isLoading) {
    overlay.style.backgroundImage = "";
  } else if (previewItem) {
    const bg = bestPreviewImage(previewItem);
    if (bg) {
      overlay.style.backgroundImage = `linear-gradient(rgba(10, 10, 16, 0.48), rgba(10, 10, 16, 0.72)), url("${bg}")`;
    }
  }
  overlay.classList.toggle("hidden", !isLoading);
}

function stopSubtitlePolling() {
  if (state.subtitlePollTimer) {
    clearInterval(state.subtitlePollTimer);
    state.subtitlePollTimer = null;
  }
}

function clearSubtitleTrack() {
  stopSubtitlePolling();
  state.addedCueKeys.clear();
  if (state.subtitleTrackObj) {
    const cues = Array.from(state.subtitleTrackObj.cues || []);
    for (const c of cues) {
      try {
        state.subtitleTrackObj.removeCue(c);
      } catch {
        // Ignore
      }
    }
    state.subtitleTrackObj.mode = "disabled";
  }
}

function stopPlayer() {
  const video = el("videoPlayer");
  setPlayerLoading(false);
  clearSubtitleTrack();
  state.pendingResumeSeconds = 0;
  if (state.hlsInstance) {
    state.hlsInstance.destroy();
    state.hlsInstance = null;
  }
  if (state.hlsPlayingItem) {
    const prev = state.hlsPlayingItem;
    state.hlsPlayingItem = null;
    const tokenParam = new URL(fullStreamUrl(prev.stream_url)).search;
    fetch(`/api/hls/${prev.chat_id}/${prev.message_id}/stop${tokenParam}`, {
      method: "POST",
      keepalive: true,
    }).catch(() => {});
  }
  state.hlsTracks = null;
  state.hlsAudioIdx = 0;
  el("modalPlayerWrap").classList.remove("app-fullscreen");
  el("audioTrackWrap").classList.add("hidden");
  el("subtitleTrackWrap").classList.add("hidden");
  el("hlsStatusText").textContent = "";
  video.pause();
  video.removeAttribute("src");
  video.load();
}

function openDetailModal(item, autoPlay = false, startOver = false) {
  state.activeItem = item;
  const modal = el("detailModal");
  const playerWrap = el("modalPlayerWrap");
  const banner = el("modalHeroPreview");
  const thumbImg = el("modalThumbImg");
  const warning = el("playerWarning");
  const caption = el("modalCaption");

  stopPlayer();
  playerWrap.classList.add("hidden");
  banner.classList.remove("hidden");

  const modalImg = bestPreviewImage(item);
  if (modalImg) {
    thumbImg.src = modalImg;
    thumbImg.classList.remove("hidden");
  } else {
    thumbImg.classList.add("hidden");
  }

  const badges = el("modalBadges");
  badges.innerHTML = "";
  if (item.quality) {
    const b = document.createElement("span");
    b.className = "tag-badge quality";
    b.textContent = formatQuality(item.quality);
    badges.appendChild(b);
  }
  if (item.release_year) {
    const b = document.createElement("span");
    b.className = "tag-badge";
    b.textContent = String(item.release_year);
    badges.appendChild(b);
  }
  for (const rating of displayRatings(item, { all: true })) {
    badges.appendChild(createRatingChip(rating, "tag-badge rating-badge"));
  }
  const srcBadge = document.createElement("span");
  srcBadge.className = "tag-badge";
  srcBadge.textContent = item.chat_name;
  badges.appendChild(srcBadge);

  el("modalTitle").textContent = item.clean_title;
  setLabel(el("modalWatchlistBtn"), item.in_watchlist ? "check" : "plus", t(item.in_watchlist ? "detail.inMyList" : "nav.myList"));

  if (!item.browser_playable && item.streaming_note) {
    const format = formatName(item);
    warning.textContent = format ? t("detail.needsVlcFormat", { format }) : t("detail.needsVlc");
    warning.classList.remove("hidden");
  } else {
    warning.classList.add("hidden");
  }

  const modalOverview = item.tmdb_overview || item.caption;
  if (modalOverview) {
    caption.textContent = modalOverview;
    caption.classList.remove("hidden");
  } else {
    caption.classList.add("hidden");
  }

  const metaGrid = el("modalMetaGrid");
  metaGrid.innerHTML = "";
  // Plain words, and only what's known.
  const entries = [
    ["detail.meta.length", formatDuration(item.duration_seconds)],
    ["detail.meta.genres", item.tmdb_genres?.length ? I18n.formatList(item.tmdb_genres, { type: "unit" }) : ""],
    ["detail.meta.picture", item.width && item.height ? `${item.width} × ${item.height}` : ""],
    ["detail.meta.size", item.file_size ? formatBytes(item.file_size) : ""],
    ["detail.meta.fileType", formatName(item)],
    ["detail.meta.from", item.chat_name],
    ["detail.meta.added", item.upload_date ? formatDate(item.upload_date) : ""],
    ["detail.meta.fileName", item.file_name],
  ].filter(([, val]) => val);
  for (const [labelKey, val] of entries) {
    const div = document.createElement("div");
    div.className = labelKey === "detail.meta.fileName" ? "detail-meta-item wide" : "detail-meta-item";
    div.innerHTML = `<span></span><strong></strong>`;
    div.querySelector("span").textContent = t(labelKey);
    div.querySelector("strong").textContent = val;
    metaGrid.appendChild(div);
  }

  const externalUrl = fullStreamUrl(item.external_stream_url);
  el("modalStreamUrl").textContent = externalUrl;
  el("modalM3uLink").href = buildM3uDataUri(item);
  el("modalM3uLink").download = `${item.file_name}.m3u`;

  const mxLink = el("modalMxLink");
  if (isAndroidDevice()) {
    mxLink.href = buildAndroidIntentUrl(externalUrl, item.clean_title);
    mxLink.classList.remove("hidden");
  } else {
    mxLink.classList.add("hidden");
  }

  const modalResume = canResumeItem(item);
  setLabel(el("modalPlayBtn"), "play", modalResume ? t("detail.resumeAt", { time: formatClock(item.watch_position_seconds) }) : t("detail.play"));
  el("modalRestartBtn").classList.toggle("hidden", !modalResume);

  el("modalPlayBtn").onclick = () => startBrowserPlayback(item, false, false);
  el("modalRestartBtn").onclick = () => startBrowserPlayback(item, false, true);
  const hlsBtn = el("modalHlsBtn");
  hlsBtn.classList.toggle("hidden", !item.browser_playable);
  hlsBtn.onclick = () => startBrowserPlayback(item, true, false);
  el("modalVlcBtn").onclick = () => openInVlc(item, el("modalVlcBtn"));
  el("modalWatchlistBtn").onclick = () => toggleWatchlist(item, el("modalWatchlistBtn"));
  el("modalCopyUrlBtn").onclick = async () => {
    try {
      await copyToClipboard(externalUrl);
      showToast(t("detail.linkCopied"));
    } catch {
      showToast(t("detail.copyManually"));
    }
  };

  openSheet("detailModal");
  if (autoPlay) {
    startBrowserPlayback(item, false, startOver);
  } else {
    prefetchHlsTracks(item);
  }
}

function applyPendingSeek() {
  const target = state.pendingResumeSeconds;
  if (!target || target <= 2) return;
  const video = el("videoPlayer");
  try {
    if (video.seekable && video.seekable.length > 0) {
      const end = video.seekable.end(video.seekable.length - 1);
      if (end >= target || video.readyState >= 2) {
        video.currentTime = target;
        state.pendingResumeSeconds = 0;
      }
    } else if (video.readyState >= 2) {
      video.currentTime = target;
      state.pendingResumeSeconds = 0;
    }
  } catch {
    // Retry on next media event
  }
}

function attachHlsStream(playlistUrl, resumeSeconds) {
  const video = el("videoPlayer");
  if (state.hlsInstance) {
    state.hlsInstance.destroy();
    state.hlsInstance = null;
  }

  state.pendingResumeSeconds = resumeSeconds > 2 ? resumeSeconds : 0;
  const keepBackdrop = el("videoPlayer").readyState < 2 ? state.activeItem : null;
  setPlayerLoading(
    true,
    resumeSeconds > 2 ? t("player.resumingAt", { time: formatClock(resumeSeconds) }) : t("player.buffering"),
    keepBackdrop
  );

  const canNativeHls = Boolean(video.canPlayType("application/vnd.apple.mpegurl"));
  if (canNativeHls) {
    video.src = playlistUrl;
    video.onloadedmetadata = () => {
      applyPendingSeek();
      applySubtitleSelection();
    };
    video.oncanplay = () => {
      applyPendingSeek();
      applySubtitleSelection();
    };
    video.play().catch(() => {});
    return;
  }

  if (window.Hls && window.Hls.isSupported()) {
    const hls = new window.Hls({
      startPosition: resumeSeconds > 2 ? resumeSeconds : -1,
      enableWebVTT: true,
      renderTextTracksNatively: true,
    });
    state.hlsInstance = hls;
    hls.loadSource(playlistUrl);
    hls.attachMedia(video);
    hls.on(window.Hls.Events.MANIFEST_PARSED, () => {
      state.pendingResumeSeconds = 0;
      applySubtitleSelection();
      video.play().catch(() => {});
    });
    hls.on(window.Hls.Events.SUBTITLE_TRACKS_UPDATED, () => {
      applySubtitleSelection();
    });
    hls.on(window.Hls.Events.LEVEL_LOADED, () => {
      applySubtitleSelection();
    });
    return;
  }

  setPlayerLoading(false);
  el("hlsStatusText").textContent = t("player.hlsUnsupported");
}

function populateHlsSelectors(tracks, item) {
  const audioWrap = el("audioTrackWrap");
  const subWrap = el("subtitleTrackWrap");
  const audioSel = el("audioTrackSelect");
  const subSel = el("subtitleTrackSelect");

  audioSel.innerHTML = "";
  if (tracks.audio_tracks.length === 0) {
    audioSel.add(new Option(t("player.defaultAudio"), "0"));
    audioSel.disabled = true;
  } else {
    audioSel.disabled = tracks.audio_tracks.length <= 1;
    for (const a of tracks.audio_tracks) {
      audioSel.add(new Option(a.label, String(a.index)));
    }
  }
  audioSel.value = String(state.hlsAudioIdx);
  audioWrap.classList.remove("hidden");

  subSel.innerHTML = "";
  subSel.add(new Option(t("player.subtitlesOff"), "-1"));
  const textSubs = tracks.subtitle_tracks.filter((s) => s.is_text);
  for (const s of textSubs) {
    subSel.add(new Option(s.label, String(s.index)));
  }
  for (const s of tracks.subtitle_tracks.filter((s) => !s.is_text)) {
    const opt = new Option(s.label, "-1");
    opt.disabled = true;
    subSel.add(opt);
  }
  const savedSub = item?.selected_subtitle_idx;
  const hasSaved =
    savedSub !== null &&
    savedSub !== undefined &&
    (savedSub === -1 || textSubs.some((s) => s.index === savedSub));
  if (hasSaved) {
    subSel.value = String(savedSub);
  } else {
    subSel.value = textSubs.length > 0 ? String(textSubs[0].index) : "-1";
  }
  subWrap.classList.remove("hidden");
}

function ensureTextTrack(label = t("player.subtitles")) {
  const video = el("videoPlayer");
  if (!state.subtitleTrackObj) {
    state.subtitleTrackObj = video.addTextTrack("subtitles", label, "en");
  }
  return state.subtitleTrackObj;
}

async function fetchAndSyncSubtitleCues() {
  const item = state.hlsPlayingItem;
  if (!item) return;
  const subIdx = Number(el("subtitleTrackSelect").value);
  if (!Number.isInteger(subIdx) || subIdx < 0) return;

  const tokenParam = new URL(fullStreamUrl(item.stream_url)).search;
  const qAmp = tokenParam ? tokenParam.replace("?", "&") : "";
  try {
    const data = await apiFetch(
      `/api/hls/${item.chat_id}/${item.message_id}/subtitles/${subIdx}/cues?audio=${state.hlsAudioIdx}${qAmp}`
    );
    const track = ensureTextTrack();
    track.mode = "showing";
    const CueClass = window.VTTCue || window.TextTrackCue;
    for (const c of data.cues || []) {
      const key = `${c.start.toFixed(2)}|${c.end.toFixed(2)}|${c.text}`;
      if (state.addedCueKeys.has(key)) continue;
      state.addedCueKeys.add(key);
      try {
        track.addCue(new CueClass(c.start, c.end, c.text));
      } catch {
        // Ignore malformed cue
      }
    }
  } catch {
    // Retry on next poll
  }
}

function applySubtitleSelection({ resetCues = false } = {}) {
  const val = Number(el("subtitleTrackSelect").value);
  if (resetCues) {
    clearSubtitleTrack();
  }
  if (!Number.isInteger(val) || val < 0) {
    stopSubtitlePolling();
    if (state.subtitleTrackObj) {
      state.subtitleTrackObj.mode = "disabled";
    }
    return;
  }

  const track = ensureTextTrack();
  track.mode = "showing";
  fetchAndSyncSubtitleCues();
  if (!state.subtitlePollTimer) {
    state.subtitlePollTimer = setInterval(fetchAndSyncSubtitleCues, 2000);
  }
}

async function saveTrackPreferences(item, prefs) {
  if (!item) return;
  if (prefs.audio_idx !== undefined && prefs.audio_idx !== null) {
    item.selected_audio_idx = prefs.audio_idx;
  }
  if (prefs.subtitle_idx !== undefined && prefs.subtitle_idx !== null) {
    item.selected_subtitle_idx = prefs.subtitle_idx;
  }
  try {
    await fetch(`/api/hub/media/${item.chat_id}/${item.message_id}/tracks`, {
      method: "POST",
      keepalive: true,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(prefs),
    });
  } catch {
    // Non-fatal track preference save
  }
}

function fetchHlsTracksCached(item) {
  const key = `${item.chat_id}:${item.message_id}`;
  const existing = state.hlsProbePromises.get(key);
  if (existing) return existing;

  const tokenParam = new URL(fullStreamUrl(item.stream_url)).search;
  const req = apiFetch(`/api/hls/${item.chat_id}/${item.message_id}/tracks${tokenParam}`).catch(
    (err) => {
      state.hlsProbePromises.delete(key);
      throw err;
    }
  );
  state.hlsProbePromises.set(key, req);
  return req;
}

function prefetchHlsTracks(item) {
  fetchHlsTracksCached(item).catch(() => {});
}

async function startHlsPlayback(item, resumeSeconds) {
  const statusText = el("hlsStatusText");
  const warning = el("playerWarning");
  const playBtn = el("modalPlayBtn");

  setButtonLoading(playBtn, true, t("player.startingConverter"));
  setPlayerLoading(true, t("player.inspectingTracks"), item);
  statusText.textContent = t("player.checkingTracks");
  warning.classList.add("hidden");

  const tokenParam = new URL(fullStreamUrl(item.stream_url)).search;
  try {
    const tracks = await fetchHlsTracksCached(item);
    state.hlsPlayingItem = item;
    state.hlsTracks = tracks;
    const maxAudioIdx = Math.max(0, tracks.audio_tracks.length - 1);
    const savedAudio = Number.isInteger(item.selected_audio_idx) ? item.selected_audio_idx : 0;
    state.hlsAudioIdx = Math.min(Math.max(0, savedAudio), maxAudioIdx);
    populateHlsSelectors(tracks, item);
    statusText.textContent = t("player.converterOn");
    const qAmp = tokenParam ? tokenParam.replace("?", "&") : "";
    const masterUrl = fullStreamUrl(
      `/api/hls/${item.chat_id}/${item.message_id}/master.m3u8?audio=${state.hlsAudioIdx}${qAmp}`
    );
    attachHlsStream(masterUrl, resumeSeconds);
  } catch (err) {
    setPlayerLoading(false);
    statusText.textContent = t("player.converterUnavailable", { error: err.message });
    warning.textContent = t("player.converterFailed", { error: err.message });
    warning.classList.remove("hidden");
  } finally {
    setButtonLoading(playBtn, false);
  }
}

function startBrowserPlayback(item, forceHls = false, startOver = false) {
  const video = el("videoPlayer");
  stopPlayer();
  el("modalHeroPreview").classList.add("hidden");
  el("modalPlayerWrap").classList.remove("hidden");
  animateIn(el("modalPlayerWrap"), [{ opacity: 0 }, { opacity: 1 }], { duration: 260 });
  state.hlsTriedFallback = false;

  const resumePos = !startOver && canResumeItem(item) ? item.watch_position_seconds : 0;

  if (forceHls || !item.browser_playable) {
    startHlsPlayback(item, resumePos);
    return;
  }

  state.pendingResumeSeconds = resumePos;
  setPlayerLoading(
    true,
    resumePos > 2 ? t("player.resumingAt", { time: formatClock(resumePos) }) : t("player.loadingStream"),
    item
  );
  el("hlsStatusText").textContent = t("player.direct");
  video.src = fullStreamUrl(item.stream_url);
  video.onloadedmetadata = applyPendingSeek;
  video.oncanplay = applyPendingSeek;
  video.play().catch(() => {});
}

async function persistProgress(item, positionSeconds, durationSeconds) {
  if (!item || !Number.isFinite(positionSeconds) || positionSeconds <= 0) return;
  const effDur = Number.isFinite(durationSeconds) && durationSeconds > 0
    ? durationSeconds
    : item.duration_seconds || null;

  item.watch_position_seconds = positionSeconds;
  if (effDur && effDur > 0) {
    item.watch_duration_seconds = effDur;
    item.progress_percent = Math.min(100, Math.round((positionSeconds / effDur) * 1000) / 10);
  }

  try {
    await fetch(`/api/hub/media/${item.chat_id}/${item.message_id}/progress`, {
      method: "POST",
      keepalive: true,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        position_seconds: positionSeconds,
        duration_seconds: effDur,
      }),
    });
  } catch {
    // Non-fatal background progress update
  }
}

async function toggleWatchlist(item, btn = null) {
  const nextVal = !item.in_watchlist;
  setButtonLoading(btn, true, t("common.saving"));
  try {
    await apiFetch(`/api/hub/media/${item.chat_id}/${item.message_id}/watchlist`, {
      method: "POST",
      body: JSON.stringify({ in_watchlist: nextVal }),
    });
    item.in_watchlist = nextVal;
    showToast(t(nextVal ? "detail.addedToList" : "detail.removedFromList", { title: item.clean_title }));
    await loadHubLibrary();
    if (state.activeItem && state.activeItem.message_id === item.message_id && state.activeItem.chat_id === item.chat_id) {
      setLabel(el("modalWatchlistBtn"), nextVal ? "check" : "plus", t(nextVal ? "detail.inMyList" : "nav.myList"));
    }
  } catch (err) {
    showToast(err.message);
  } finally {
    setButtonLoading(btn, false);
  }
}

/* ---------- Event Listeners ---------- */

el("languageForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  setAlert("authAlert", "");
  const btn = el("languageContinueBtn");
  setButtonLoading(btn, true, t("common.saving"));
  try {
    await saveLanguage(I18n.locale);
    renderAuthForm(state.auth);
  } catch (err) {
    setAlert("authAlert", errorText(err));
  } finally {
    setButtonLoading(btn, false);
  }
});

el("apiIdInput").addEventListener("paste", handleKeysPaste);
el("apiHashInput").addEventListener("paste", handleKeysPaste);

el("keysForm").addEventListener("submit", (e) => {
  e.preventDefault();
  setAlert("authAlert", "");
  const keys = readKeys();
  if (!keys) return;
  state.pendingKeys = keys;
  renderAuthForm(state.auth, "phone");
});

el("changeKeysBtn").addEventListener("click", () => {
  setAlert("authAlert", "");
  if (state.pendingKeys) {
    el("apiIdInput").value = String(state.pendingKeys.apiId);
    el("apiHashInput").value = state.pendingKeys.apiHash;
  }
  renderAuthForm(state.auth, "keys");
});

async function requestLoginCode(btn, phone) {
  const payload = { phone };
  if (state.pendingKeys) {
    payload.api_id = state.pendingKeys.apiId;
    payload.api_hash = state.pendingKeys.apiHash;
  }
  setButtonLoading(btn, true, t("auth.phone.sending"));
  try {
    const auth = await apiFetch("/api/auth/start", { method: "POST", body: JSON.stringify(payload) });
    state.pendingKeys = null;
    el("otpInput").value = "";
    await applyAuthResponse(auth);
    return true;
  } catch (err) {
    showAuthError(err);
    return false;
  } finally {
    setButtonLoading(btn, false);
  }
}

el("startAuthForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  setAlert("authAlert", "");
  const phone = readPhone();
  if (!phone) return;
  await requestLoginCode(el("sendCodeBtn"), phone);
});

el("resendCodeBtn").addEventListener("click", async () => {
  setAlert("authAlert", "");
  const phone = state.auth?.phone;
  if (!phone) {
    renderAuthForm(state.auth, "phone");
    return;
  }
  if (await requestLoginCode(el("resendCodeBtn"), phone)) {
    showToast(t("auth.code.resent"));
  }
});

el("verifyCodeForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  setAlert("authAlert", "");
  const code = readCode();
  if (!code) return;
  const btn = el("verifyCodeBtn");
  setButtonLoading(btn, true, t("auth.code.signingIn"));
  try {
    const auth = await apiFetch("/api/auth/verify-code", {
      method: "POST",
      body: JSON.stringify({ code }),
    });
    el("otpInput").value = "";
    await applyAuthResponse(auth);
  } catch (err) {
    showAuthError(err);
  } finally {
    setButtonLoading(btn, false);
  }
});

el("verifyPasswordForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  setAlert("authAlert", "");
  const password = el("passwordInput").value;
  setFieldError("passwordError", "passwordInput", password ? "" : () => t("auth.password.missing"));
  if (!password) return;
  const btn = el("verifyPasswordBtn");
  setButtonLoading(btn, true, t("auth.password.unlocking"));
  try {
    const auth = await apiFetch("/api/auth/verify-password", {
      method: "POST",
      body: JSON.stringify({ password }),
    });
    el("passwordInput").value = "";
    await applyAuthResponse(auth);
  } catch (err) {
    showAuthError(err);
  } finally {
    setButtonLoading(btn, false);
  }
});

function updatePasswordToggle() {
  el("togglePasswordBtn").textContent = t(el("passwordInput").type === "password" ? "auth.password.show" : "auth.password.hide");
}

el("togglePasswordBtn").addEventListener("click", () => {
  const input = el("passwordInput");
  input.type = input.type === "password" ? "text" : "password";
  updatePasswordToggle();
});

el("restartAuthBtn").addEventListener("click", () => {
  setAlert("authAlert", "");
  el("otpInput").value = "";
  renderAuthForm({ ...state.auth, state: "disconnected" }, "phone");
});

async function signOut(btn) {
  setButtonLoading(btn, true, t("account.signingOut"));
  try {
    stopPlayer();
    const auth = await apiFetch("/api/auth/logout", { method: "POST" });
    state.library = null;
    state.hubState = null;
    state.botList = null;
    state.botConfig = null;
    clearRoute();
    renderAuthBar(auth);
    renderAuthForm(auth);
  } catch (err) {
    showToast(err.message);
  } finally {
    setButtonLoading(btn, false);
  }
}

el("logoutBtn").addEventListener("click", () => signOut(el("logoutBtn")));
el("settingsLogoutBtn").addEventListener("click", () => signOut(el("settingsLogoutBtn")));

// Setup picker filters & submit
el("setupChatSearch").addEventListener("input", (e) => {
  state.setupSearch = e.target.value;
  renderSetupPicker();
});

el("setupTypeFilters").addEventListener("click", (e) => {
  const btn = e.target.closest(".pill");
  if (!btn) return;
  for (const p of el("setupTypeFilters").querySelectorAll(".pill")) p.classList.remove("active");
  btn.classList.add("active");
  state.setupFilterType = btn.dataset.type || "";
  renderSetupPicker();
});

el("completeSetupBtn").addEventListener("click", async () => {
  setAlert("setupAlert", "");
  const btn = el("completeSetupBtn");
  setButtonLoading(btn, true, t("setup.building"));
  try {
    const res = await apiFetch("/api/hub/setup", {
      method: "POST",
      body: JSON.stringify({ source_ids: Array.from(state.setupSelectedIds) }),
    });
    state.hubState = { ...(state.hubState || {}), setup_completed: true };
    showToast(t("setup.ready", { count: res.total_items }));
    await loadHubLibrary();
  } catch (err) {
    setAlert("setupAlert", errorText(err));
  } finally {
    setButtonLoading(btn, false);
    btn.disabled = state.setupSelectedIds.size === 0;
  }
});

/* ---------- Language ---------- */

// The language lists: in the first-time setup, in Settings and in the language window.
const LANGUAGE_LISTS = ["setupLanguageList", "settingsLanguageList", "sheetLanguageList"];

function renderLanguageList(container) {
  const selected = I18n.locale;
  container.innerHTML = "";
  for (const lang of I18n.LANGUAGES) {
    const on = lang.code === selected;
    const option = document.createElement("button");
    option.type = "button";
    option.className = `language-option${on ? " selected" : ""}`;
    option.setAttribute("role", "radio");
    option.setAttribute("aria-checked", String(on));
    option.tabIndex = on ? 0 : -1;
    option.dataset.code = lang.code;

    const text = document.createElement("span");
    text.className = "language-text";
    const name = document.createElement("span");
    name.className = "language-name";
    name.lang = lang.code;
    name.textContent = lang.name;
    text.appendChild(name);
    // Each language in its own script, and under it its name in the current language.
    const localName = I18n.languageName(lang.code);
    if (localName && localName !== lang.name) {
      const sub = document.createElement("span");
      sub.className = "language-sub";
      sub.textContent = localName;
      text.appendChild(sub);
    }
    const check = document.createElement("span");
    check.className = "language-check";
    check.setAttribute("aria-hidden", "true");
    check.innerHTML = iconSvg("check");
    option.append(text, check);
    container.appendChild(option);
  }
}

function renderLanguageLists() {
  for (const id of LANGUAGE_LISTS) renderLanguageList(el(id));
}

// The language button on the setup screens shows the current language's own name.
function updateLanguageSwitch() {
  const current = I18n.LANGUAGES.find((l) => l.code === I18n.locale);
  document.querySelectorAll(".lang-switch").forEach((btn) => {
    const name = btn.querySelector(".lang-switch-name");
    name.textContent = current?.name || "";
    name.lang = I18n.locale;
    btn.classList.toggle("hidden", state.currentView === "auth" && state.authStep === "language");
  });
}

async function saveLanguage(code) {
  state.prefs = await apiFetch("/api/preferences", { method: "PUT", body: JSON.stringify({ language: code }) });
}

// In the first-time setup a choice shows at once and is saved by Continue;
// in Settings and the language window it's saved straight away.
async function chooseLanguage(code, listId) {
  const changed = await I18n.setLocale(code);
  if (!changed) return;
  if (listId === "setupLanguageList") {
    el(listId).querySelector('[aria-checked="true"]')?.focus();
    return;
  }
  try {
    await saveLanguage(code);
    showToast(t("language.changed"));
  } catch (err) {
    showToast(err.message);
  }
  el(listId).querySelector('[aria-checked="true"]')?.focus();
}

// Radio group keyboard pattern (WAI-ARIA): arrows move and choose, Home and End jump.
for (const id of LANGUAGE_LISTS) {
  const list = el(id);
  list.addEventListener("click", (e) => {
    const option = e.target.closest(".language-option");
    if (option) chooseLanguage(option.dataset.code, id);
  });
  list.addEventListener("keydown", (e) => {
    const keys = ["ArrowDown", "ArrowRight", "ArrowUp", "ArrowLeft", "Home", "End"];
    if (!keys.includes(e.key)) return;
    e.preventDefault();
    const codes = I18n.LANGUAGES.map((l) => l.code);
    const idx = codes.indexOf(I18n.locale);
    let next = idx;
    if (e.key === "Home") next = 0;
    else if (e.key === "End") next = codes.length - 1;
    else if (e.key === "ArrowDown" || e.key === "ArrowRight") next = (idx + 1) % codes.length;
    else next = (idx - 1 + codes.length) % codes.length;
    chooseLanguage(codes[next], id);
  });
}

/* Light and dark. index.html's TeleFlixTheme applies the choice before the page draws; the switch in
   the top bar (on = dark) and Settings > Appearance change it. Kept on this device only. */
const APPEARANCES = [
  { value: "auto", name: "appearance.automatic", sub: "appearance.automaticSub" },
  { value: "light", name: "appearance.light" },
  { value: "dark", name: "appearance.dark" },
];

function renderAppearanceList() {
  const list = el("appearanceList");
  const chosen = TeleFlixTheme.choice();
  list.innerHTML = "";
  for (const look of APPEARANCES) {
    const on = look.value === chosen;
    const option = document.createElement("button");
    option.type = "button";
    option.className = `language-option${on ? " selected" : ""}`;
    option.setAttribute("role", "radio");
    option.setAttribute("aria-checked", String(on));
    option.tabIndex = on ? 0 : -1;
    option.dataset.value = look.value;
    const text = document.createElement("span");
    text.className = "language-text";
    const name = document.createElement("span");
    name.className = "language-name";
    name.textContent = t(look.name);
    text.appendChild(name);
    if (look.sub) {
      const sub = document.createElement("span");
      sub.className = "language-sub";
      sub.textContent = t(look.sub);
      text.appendChild(sub);
    }
    const check = document.createElement("span");
    check.className = "language-check";
    check.setAttribute("aria-hidden", "true");
    check.innerHTML = iconSvg("check");
    option.append(text, check);
    list.appendChild(option);
  }
}

// The two looks cross-fade where the browser can, except with Reduce Motion.
function chooseAppearance(value) {
  if (value === TeleFlixTheme.choice()) return;
  const change = () => TeleFlixTheme.set(value);
  if (document.startViewTransition && !reducedMotionQuery.matches) document.startViewTransition(change);
  else change();
}

function syncAppearanceControls(theme) {
  el("themeSwitch").setAttribute("aria-checked", String(theme === "dark"));
  if (state.settingsPane === "appearance") {
    const focused = el("appearanceList").contains(document.activeElement);
    renderAppearanceList();
    if (focused) el("appearanceList").querySelector('[aria-checked="true"]')?.focus();
  }
}

el("themeSwitch").addEventListener("click", () => {
  chooseAppearance(TeleFlixTheme.current() === "dark" ? "light" : "dark");
});

el("appearanceList").addEventListener("click", (e) => {
  const option = e.target.closest(".language-option");
  if (option) chooseAppearance(option.dataset.value);
});

// Radio group keyboard pattern (WAI-ARIA), as for languages.
el("appearanceList").addEventListener("keydown", (e) => {
  const keys = ["ArrowDown", "ArrowRight", "ArrowUp", "ArrowLeft", "Home", "End"];
  if (!keys.includes(e.key)) return;
  e.preventDefault();
  const values = APPEARANCES.map((look) => look.value);
  const idx = values.indexOf(TeleFlixTheme.choice());
  let next = idx;
  if (e.key === "Home") next = 0;
  else if (e.key === "End") next = values.length - 1;
  else if (e.key === "ArrowDown" || e.key === "ArrowRight") next = (idx + 1) % values.length;
  else next = (idx - 1 + values.length) % values.length;
  chooseAppearance(values[next]);
});

TeleFlixTheme.onChange(syncAppearanceControls);
syncAppearanceControls(TeleFlixTheme.current());

document.addEventListener("click", (e) => {
  if (!e.target.closest("[data-open-language]")) return;
  renderLanguageList(el("sheetLanguageList"));
  openSheet("languageSheet");
  setTimeout(() => el("sheetLanguageList").querySelector('[aria-checked="true"]')?.focus(), 0);
});
el("closeLanguageBtn").addEventListener("click", () => closeSheet("languageSheet"));
el("languageSheet").addEventListener("click", (e) => {
  if (e.target === el("languageSheet")) closeSheet("languageSheet");
});

// Redraw what the page drew itself; I18n.apply has already redone the fixed texts.
window.addEventListener("teleflix:languagechange", () => {
  renderLanguageLists();
  if (state.settingsPane === "appearance") renderAppearanceList();
  updateLanguageSwitch();
  updatePasswordToggle();
  if (state.authStep === "code") renderCodeSentText(state.auth?.phone);
  if (state.currentView === "setup") {
    if (state.setupChatsLoaded) renderSetupPicker();
    else el("setupSelectedCount").textContent = t("picker.selected", { count: state.setupSelectedIds.size });
  }
  if (state.library) {
    renderSourceDropdown(state.library.sources);
    renderHub(state.library);
  }
  if (state.currentView === "settings") redrawSettingsPane();
  for (const box of liveMessages) {
    if (!document.contains(box)) liveMessages.delete(box);
    else if (!box.classList.contains("hidden")) box.textContent = box._message();
  }
  scheduleNavFit();
});

/* ---------- Settings page ---------- */

const SETTINGS_PANES = ["language", "appearance", "channels", "movie-info", "find-movie", "phone", "account"];
const wideScreen = window.matchMedia("(min-width: 761px)");

// Addresses: #/settings and #/settings/<pane>; #/browse/<collection> for a Home row in full
// (See All); anything else is the library.
function parseRoute() {
  const [section, sub] = location.hash.replace(/^#\/?/, "").split("/");
  if (section === "settings") return { view: "settings", pane: SETTINGS_PANES.includes(sub) ? sub : null, collection: null };
  if (section === "browse" && COLLECTIONS.includes(sub)) return { view: "library", pane: null, collection: sub };
  return { view: "library", pane: null, collection: null };
}

function clearRoute() {
  if (location.hash) history.replaceState(null, "", location.pathname + location.search);
}

function canUseLibrary() {
  return state.auth?.state === "authorized" && Boolean(state.hubState?.setup_completed || state.library?.setup_completed);
}

async function route() {
  const target = parseRoute();
  if (target.view === "settings") {
    if (!canUseLibrary()) {
      clearRoute();
      return;
    }
    openSettings(target.pane);
    return;
  }
  const changed = target.collection !== state.collection;
  if (!changed && state.currentView !== "settings") return;
  if (changed && target.collection && !canUseLibrary()) {
    clearRoute();
    return;
  }
  const leavingHome = changed && !state.collection && state.currentView === "hub";
  if (leavingHome) state.homeScrollY = window.scrollY;
  state.collection = target.collection;
  if (target.collection) {
    // A See All view is part of Home, without a search.
    state.navMode = "home";
    state.searchQuery = "";
    el("hubSearchInput").value = "";
    markNavTab();
  }
  await loadHubLibrary();
  if (changed) {
    const top = target.collection || state.navMode !== "home" ? 0 : state.homeScrollY;
    window.scrollTo({ top, behavior: "instant" });
  }
}

function markNavTab() {
  for (const b of el("hubNavLinks").querySelectorAll(".nav-link")) {
    b.classList.toggle("active", b.dataset.nav === state.navMode);
  }
}

// Shows the library as the navbar now says, leaving Settings or a See All view if one is open.
function showLibraryView() {
  const current = parseRoute();
  if (current.view !== "library" || current.collection) location.hash = "#/";
  else loadHubLibrary();
}

window.addEventListener("hashchange", () => {
  route().catch((err) => showToast(err.message));
});

// Phones show the list of settings or one pane; wider screens show both.
wideScreen.addEventListener("change", () => {
  if (state.currentView === "settings") openSettings(parseRoute().pane);
});

function openSettings(pane) {
  const shown = pane || (wideScreen.matches ? state.lastSettingsPane || SETTINGS_PANES[0] : null);
  const wasSettings = state.currentView === "settings";
  showView("settings");
  el("settingsSection").classList.toggle("is-root", !shown);
  for (const id of SETTINGS_PANES) el(`settingsPane-${id}`).classList.toggle("hidden", id !== shown);
  document.querySelectorAll(".settings-nav a").forEach((link) => {
    const on = link.dataset.pane === shown;
    link.classList.toggle("is-active", on);
    if (on) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  if (!shown) {
    state.settingsPane = null;
    return;
  }
  if (shown !== state.settingsPane) {
    state.settingsPane = shown;
    state.lastSettingsPane = shown;
    enterSettingsPane(shown);
    const paneEl = el(`settingsPane-${shown}`);
    if (wasSettings) animateIn(paneEl, [{ opacity: 0, transform: "translateX(12px)" }, { opacity: 1, transform: "none" }], { duration: 300 });
    if (!wideScreen.matches) window.scrollTo({ top: 0 });
    el(`paneTitle-${shown}`).setAttribute("tabindex", "-1");
    if (wasSettings) el(`paneTitle-${shown}`).focus({ preventScroll: true });
  }
}

function enterSettingsPane(pane) {
  switch (pane) {
    case "language":
      renderLanguageList(el("settingsLanguageList"));
      break;
    case "appearance":
      renderAppearanceList();
      break;
    case "channels":
      loadChannelsPane();
      break;
    case "movie-info":
      loadMovieInfoPane();
      break;
    case "find-movie":
      loadFindSettingsPane();
      break;
    case "account":
      renderAccountPane();
      break;
    default:
      break;
  }
}

// After a language change: redraw the open pane without reloading it.
function redrawSettingsPane() {
  switch (state.settingsPane) {
    case "channels":
      if (state.allChats.length) renderChannelsPicker();
      break;
    case "movie-info":
      renderMovieInfoStatus();
      break;
    case "find-movie":
      if (state.botList) populateFindSettings();
      break;
    case "account":
      renderAccountPane();
      break;
    default:
      break;
  }
}

/* Channels */

function sameIds(a, b) {
  return a.size === b.size && [...a].every((id) => b.has(id));
}

function renderChannelsPicker() {
  renderSourcePicker({
    gridId: "settingsChatGrid",
    countId: "settingsSelectedCount",
    searchText: state.settingsSearch,
    filterType: state.settingsFilterType,
    selectedSet: state.settingsSelectedIds,
    submitBtnId: null,
    onChange: () => {
      el("saveSettingsBtn").disabled = sameIds(state.settingsSelectedIds, state.savedSourceIds);
    },
  });
}

async function loadChannelsPane() {
  setAlert("settingsAlert", "");
  el("saveSettingsBtn").disabled = true;
  el("settingsSelectedCount").textContent = "";
  el("settingsChatGrid").innerHTML = `<p class="muted small">${escapeHtml(t("picker.loading"))}</p>`;
  try {
    const [hubState] = await Promise.all([apiFetch("/api/hub/state"), fetchAllChats()]);
    state.hubState = hubState;
    // Only channels and chats this Telegram account can still open.
    const accessibleIds = new Set(state.allChats.map((c) => c.id));
    const saved = hubState.sources.map((s) => s.chat_id).filter((id) => accessibleIds.has(id));
    state.savedSourceIds = new Set(saved);
    state.settingsSelectedIds = new Set(saved);
    renderChannelsPicker();
  } catch (err) {
    el("settingsChatGrid").innerHTML = "";
    setAlert("settingsAlert", errorText(err));
  }
}

el("settingsChatSearch").addEventListener("input", (e) => {
  state.settingsSearch = e.target.value;
  renderChannelsPicker();
});

el("settingsTypeFilters").addEventListener("click", (e) => {
  const btn = e.target.closest(".pill");
  if (!btn) return;
  for (const p of el("settingsTypeFilters").querySelectorAll(".pill")) p.classList.remove("active");
  btn.classList.add("active");
  state.settingsFilterType = btn.dataset.type || "";
  renderChannelsPicker();
});

el("saveSettingsBtn").addEventListener("click", async () => {
  setAlert("settingsAlert", "");
  const btn = el("saveSettingsBtn");
  setButtonLoading(btn, true, t("channels.updating"));
  let saved = false;
  try {
    const res = await apiFetch("/api/hub/sources", {
      method: "PUT",
      body: JSON.stringify({ source_ids: Array.from(state.settingsSelectedIds) }),
    });
    state.savedSourceIds = new Set(state.settingsSelectedIds);
    saved = true;
    showToast(t("channels.updated", { count: res.total_items }));
    await loadHubLibrary({ show: false });
  } catch (err) {
    setAlert("settingsAlert", errorText(err));
  } finally {
    setButtonLoading(btn, false);
    btn.disabled = saved || sameIds(state.settingsSelectedIds, state.savedSourceIds);
  }
});

/* Movie info and ratings */

function renderMovieInfoStatus() {
  const s = state.hubState;
  if (!s) return;
  el("previewStatusNote").textContent = [
    t(s.tmdb_configured ? "movieInfo.status.tmdbOn" : "movieInfo.status.tmdbOff"),
    t("movieInfo.status.telegramPosters"),
    t(s.ffmpeg_available ? "movieInfo.status.ffmpegOn" : "movieInfo.status.ffmpegOff"),
  ].join(" • ");
  el("ratingsStatusNote").textContent = ratingsStatusText(s);
}

async function loadMovieInfoPane() {
  setAlert("movieInfoAlert", "");
  setFieldError("omdbKeyError", "omdbKeyInput", "");
  try {
    state.hubState = await apiFetch("/api/hub/state");
    renderMovieInfoStatus();
  } catch (err) {
    setAlert("movieInfoAlert", errorText(err));
  }
}

el("saveTmdbBtn").addEventListener("click", async () => {
  const btn = el("saveTmdbBtn");
  setAlert("movieInfoAlert", "");
  setButtonLoading(btn, true, t("movieInfo.applying"));
  try {
    const key = el("tmdbKeyInput").value.trim();
    const res = await apiFetch("/api/hub/settings", {
      method: "PUT",
      body: JSON.stringify({ tmdb_api_key: key || null }),
    });
    state.hubState = res;
    el("tmdbKeyInput").value = "";
    renderMovieInfoStatus();
    showToast(t(res.tmdb_configured ? "movieInfo.tmdbSaved" : "movieInfo.tmdbRemoved"));
    await loadHubLibrary({ show: false });
  } catch (err) {
    setAlert("movieInfoAlert", errorText(err));
  } finally {
    setButtonLoading(btn, false);
  }
});

el("omdbKeyInput").addEventListener("input", () => setFieldError("omdbKeyError", "omdbKeyInput", ""));

el("saveOmdbBtn").addEventListener("click", async () => {
  const btn = el("saveOmdbBtn");
  const input = el("omdbKeyInput");
  const key = input.value.trim();
  setAlert("movieInfoAlert", "");
  setFieldError("omdbKeyError", "omdbKeyInput", "");
  if (!key && !state.hubState?.omdb_configured) {
    setFieldError("omdbKeyError", "omdbKeyInput", () => t("movieInfo.omdbMissing"));
    input.focus();
    return;
  }
  setButtonLoading(btn, true, t(key ? "movieInfo.checking" : "movieInfo.removing"));
  try {
    const res = await apiFetch("/api/hub/settings", {
      method: "PUT",
      body: JSON.stringify({ omdb_api_key: key || null }),
    });
    state.hubState = res;
    input.value = "";
    renderMovieInfoStatus();
    showToast(t(res.omdb_configured ? "movieInfo.omdbSaved" : "movieInfo.omdbRemoved"));
    await loadHubLibrary({ show: false });
  } catch (err) {
    if (err.status === 400) {
      setFieldError("omdbKeyError", "omdbKeyInput", errorText(err));
      input.focus();
    } else {
      setAlert("movieInfoAlert", errorText(err));
    }
  } finally {
    setButtonLoading(btn, false);
  }
});

/* Watch on phone */

el("openPhoneSetupBtn").addEventListener("click", () => window.openMobileSheet?.());

/* Account */

function renderAccountPane() {
  el("settingsAccountName").textContent = accountName(state.auth);
  el("settingsAccountInitial").textContent = accountInitial(state.auth);
}


async function runSync(loadOlder = false, btn = el("syncBtn")) {
  setButtonLoading(btn, true, t(loadOlder ? "channels.scanning" : "nav.syncing"));
  try {
    const res = await apiFetch(`/api/hub/sync?load_older=${loadOlder}`, { method: "POST" });
    showToast(t("nav.synced", { sources: t("nav.syncedSources", { count: res.synced_sources }), count: res.new_items_indexed }));
    await loadHubLibrary({ show: state.currentView === "hub" });
  } catch (err) {
    showToast(err.message);
  } finally {
    setButtonLoading(btn, false);
  }
}

el("syncBtn").addEventListener("click", () => runSync(false, el("syncBtn")));
el("scanOlderBtn").addEventListener("click", () => runSync(true, el("scanOlderBtn")));
el("settingsScanOlderBtn").addEventListener("click", () => runSync(true, el("settingsScanOlderBtn")));

// Navbar filters & search
el("logoHome").addEventListener("click", () => {
  if (!canUseLibrary()) return;
  state.navMode = "home";
  state.filterChatId = "";
  state.searchQuery = "";
  state.selectedHeroKey = null;
  el("hubSearchInput").value = "";
  markNavTab();
  showLibraryView();
});

el("hubNavLinks").addEventListener("click", (e) => {
  const btn = e.target.closest(".nav-link");
  if (!btn) return;
  state.navMode = btn.dataset.nav;
  markNavTab();
  showLibraryView();
});

el("sourceFilterSelect").addEventListener("change", (e) => {
  state.filterChatId = e.target.value;
  loadHubLibrary();
});

el("hubSearchInput").addEventListener("input", (e) => {
  state.searchQuery = e.target.value;
  if (state.collection) {
    // Searching looks through the whole library.
    state.collection = null;
    history.replaceState(null, "", "#/");
  }
  clearTimeout(loadHubLibrary._timer);
  loadHubLibrary._timer = setTimeout(loadHubLibrary, 220);
});

el("clearFiltersBtn").addEventListener("click", () => {
  state.navMode = "home";
  state.filterChatId = "";
  state.searchQuery = "";
  el("hubSearchInput").value = "";
  el("sourceFilterSelect").value = "";
  markNavTab();
  showLibraryView();
});

// Modal close & playback progress tracking
async function closeDetailModal() {
  if (document.fullscreenElement) {
    await document.exitFullscreen().catch(() => {});
  }
  const wrap = el("modalPlayerWrap");
  if (wrap.classList.contains("app-fullscreen") && window.webkit?.messageHandlers?.teleFlix) {
    window.webkit.messageHandlers.teleFlix.postMessage({ action: "exitFullscreen" });
    wrap.classList.remove("app-fullscreen");
  }
  const video = el("videoPlayer");
  if (state.activeItem && video.currentTime > 1) {
    await persistProgress(state.activeItem, video.currentTime, video.duration);
    loadHubLibrary();
  }
  stopPlayer();
  closeSheet("detailModal");
}

window.addEventListener("pagehide", () => {
  const video = el("videoPlayer");
  if (state.activeItem && video && video.currentTime > 1) {
    persistProgress(state.activeItem, video.currentTime, video.duration);
  }
});

window.__onNativeFullscreenChange = (isFullscreen) => {
  const wrap = el("modalPlayerWrap");
  if (!isFullscreen) {
    wrap.classList.remove("app-fullscreen");
  } else if (!wrap.classList.contains("hidden")) {
    wrap.classList.add("app-fullscreen");
  }
  updateFullscreenLabel();
};

el("fullscreenBtn").addEventListener("click", async () => {
  const wrap = el("modalPlayerWrap");
  const video = el("videoPlayer");

  // Native TeleFlix.app bridge
  if (window.webkit?.messageHandlers?.teleFlix) {
    const nextFs = !wrap.classList.contains("app-fullscreen");
    wrap.classList.toggle("app-fullscreen", nextFs);
    window.webkit.messageHandlers.teleFlix.postMessage({ action: "toggleFullscreen" });
    updateFullscreenLabel();
    return;
  }

  if (document.fullscreenElement || document.webkitFullscreenElement) {
    if (document.exitFullscreen) await document.exitFullscreen().catch(() => {});
    else if (document.webkitExitFullscreen) document.webkitExitFullscreen();
    return;
  }
  if (wrap.requestFullscreen) {
    wrap.requestFullscreen().catch(() => {
      if (video.webkitEnterFullscreen) video.webkitEnterFullscreen();
    });
  } else if (wrap.webkitRequestFullscreen) {
    wrap.webkitRequestFullscreen();
  } else if (video.webkitEnterFullscreen) {
    video.webkitEnterFullscreen();
  }
});

function updateFullscreenLabel() {
  const wrap = el("modalPlayerWrap");
  const active = Boolean(
    document.fullscreenElement ||
      document.webkitFullscreenElement ||
      wrap.classList.contains("app-fullscreen")
  );
  setLabel(el("fullscreenBtn"), active ? "exit-fullscreen" : "fullscreen", t(active ? "player.exitFullScreen" : "player.fullScreen"));
}

document.addEventListener("fullscreenchange", updateFullscreenLabel);
document.addEventListener("webkitfullscreenchange", updateFullscreenLabel);

el("closeDetailBtn").addEventListener("click", closeDetailModal);
sheetCloseHandlers.detailModal = closeDetailModal;
enableSheetDrag("botSearchModal");
enableSheetDrag("languageSheet");
el("detailModal").addEventListener("click", (e) => {
  if (e.target === el("detailModal")) closeDetailModal();
});

/* ---------- Find Movie: search a Telegram bot and save what it sends ---------- */

const BOT_KINDS = { bot: "findSettings.kindBot", group: "picker.kindGroup", supergroup: "picker.kindGroup" };

async function loadBotSetup(refreshBots = false) {
  const [bots, cfg] = await Promise.all([
    !state.botList || refreshBots ? apiFetch("/api/hub/bots") : Promise.resolve(state.botList),
    apiFetch("/api/hub/bot-config"),
  ]);
  state.botList = bots;
  state.botConfig = cfg;
}

function librarySources() {
  return state.library?.sources || state.hubState?.sources || [];
}

// The Find Movie part of Settings: which bot to search, and where to save movies.
function populateFindSettings() {
  const bots = state.botList || [];
  const cfg = state.botConfig || {};
  const sel = el("settingsBotSelect");
  sel.innerHTML = "";
  sel.add(new Option(t("findSettings.chooseBot"), ""));
  for (const b of bots) {
    const val = b.username ? `@${b.username}` : String(b.id);
    const label = b.username ? `${b.title} (@${b.username})` : `${b.title} (${t(BOT_KINDS[b.kind] || "picker.kindChat")})`;
    sel.add(new Option(label, val));
  }
  sel.value = cfg.bot_peer && bots.some((b) => (b.username ? `@${b.username}` : String(b.id)) === cfg.bot_peer) ? cfg.bot_peer : "";
  el("settingsBotPeerInput").value = cfg.bot_peer || "";

  const targetSel = el("settingsBotTargetSelect");
  targetSel.innerHTML = "";
  const sources = librarySources();
  if (!sources.length) {
    targetSel.add(new Option(t("findSettings.noChannels"), ""));
  } else {
    for (const s of sources) targetSel.add(new Option(s.title, String(s.chat_id)));
    if (cfg.target_chat_id) targetSel.value = String(cfg.target_chat_id);
  }
}

async function loadFindSettingsPane() {
  setAlert("findSettingsAlert", "");
  const sel = el("settingsBotSelect");
  sel.innerHTML = "";
  sel.add(new Option(t("common.loading"), ""));
  try {
    await loadBotSetup(true);
    populateFindSettings();
  } catch (err) {
    setAlert("findSettingsAlert", errorText(err));
  }
}

el("settingsBotSelect").addEventListener("change", () => {
  if (el("settingsBotSelect").value) el("settingsBotPeerInput").value = el("settingsBotSelect").value;
});

el("findSettingsForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  setAlert("findSettingsAlert", "");
  const btn = el("saveFindSettingsBtn");
  const botPeer = el("settingsBotPeerInput").value.trim() || null;
  const rawTarget = el("settingsBotTargetSelect").value;
  setButtonLoading(btn, true, t("common.saving"));
  try {
    state.botConfig = await apiFetch("/api/hub/bot-config", {
      method: "PUT",
      body: JSON.stringify({ bot_peer: botPeer, target_chat_id: rawTarget ? Number(rawTarget) : null }),
    });
    populateFindSettings();
    showToast(t("findSettings.saved"));
  } catch (err) {
    setAlert("findSettingsAlert", errorText(err));
  } finally {
    setButtonLoading(btn, false);
  }
});

// The Find Movie window shows which bot it searches; choosing one happens in Settings.
function renderBotSummary() {
  const cfg = state.botConfig || {};
  const hasBot = Boolean(cfg.bot_peer);
  el("botSetupNeeded").classList.toggle("hidden", hasBot);
  el("botSetupSummary").classList.toggle("hidden", !hasBot);
  el("botSearchForm").classList.toggle("hidden", !hasBot);
  if (!hasBot) return;
  const bot = cfg.bot_title || cfg.bot_peer;
  const channel = cfg.target_chat_title || librarySources().find((s) => s.chat_id === cfg.target_chat_id)?.title;
  el("botSummaryText").textContent = channel ? t("find.summary", { bot, channel }) : t("find.summaryNoChannel", { bot });
}

function renderBotActionResult(res) {
  const area = el("botResultsArea");
  const replyBox = el("botReplyText");
  const buttonsGrid = el("botButtonsGrid");
  const savedList = el("botSavedList");

  area.classList.remove("hidden");
  buttonsGrid.innerHTML = "";
  savedList.innerHTML = "";
  savedList.classList.add("hidden");

  const notice = serverText(res.callback_notice_code, res.callback_notice);
  if (notice && res.status !== "timeout") {
    showToast(notice);
  }

  if (res.status === "saved" && Array.isArray(res.saved_items) && res.saved_items.length > 0) {
    replyBox.classList.add("hidden");
    savedList.classList.remove("hidden");
    const targetLabel = res.target_chat_title || t("find.yourChannel");

    for (const item of res.saved_items) {
      const card = document.createElement("div");
      card.className = "bot-saved-card";
      const info = document.createElement("div");
      const titleEl = document.createElement("strong");
      titleEl.textContent = item.clean_title || item.file_name;
      const metaEl = document.createElement("div");
      metaEl.className = "muted small";
      metaEl.textContent = t("find.savedTo", { channel: targetLabel, size: formatBytes(item.file_size) });
      info.append(titleEl, metaEl);

      const playNowBtn = document.createElement("button");
      playNowBtn.type = "button";
      playNowBtn.className = "btn btn-primary btn-sm";
      setLabel(playNowBtn, "play", t("find.playNow"));
      playNowBtn.onclick = () => {
        closeSheet("botSearchModal");
        openDetailModal(item, true, false);
      };

      card.append(info, playNowBtn);
      savedList.appendChild(card);
    }
    showToast(t("find.added", { count: res.saved_items.length, channel: targetLabel }));
    loadHubLibrary().catch(() => {});
    return;
  }

  if (res.message) {
    replyBox.textContent = res.message.text || "";
    replyBox.classList.toggle("hidden", !res.message.text);

    for (const opt of res.message.buttons || []) {
      if (opt.kind === "url" && opt.url) {
        const link = document.createElement("a");
        link.className = "btn btn-secondary bot-option-btn";
        link.href = opt.url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.textContent = `${opt.text} ↗`;
        buttonsGrid.appendChild(link);
        continue;
      }

      const optBtn = document.createElement("button");
      optBtn.type = "button";
      optBtn.className = "btn btn-secondary bot-option-btn";
      optBtn.textContent = opt.text;
      optBtn.onclick = async () => {
        setAlert("botSearchAlert", "");
        setButtonLoading(optBtn, true, t("find.waitingForBot"));
        try {
          const nextRes = await apiFetch("/api/hub/bot-click", {
            method: "POST",
            body: JSON.stringify({
              chat_id: res.message.chat_id,
              message_id: res.message.message_id,
              row: opt.row,
              col: opt.col,
              kind: opt.kind,
              url: opt.url,
              command: opt.command,
              target_chat_id: state.botConfig?.target_chat_id ?? null,
            }),
          });
          renderBotActionResult(nextRes);
        } catch (err) {
          setAlert("botSearchAlert", errorText(err));
        } finally {
          setButtonLoading(optBtn, false);
        }
      };
      buttonsGrid.appendChild(optBtn);
    }
    return;
  }

  replyBox.classList.add("hidden");
  setAlert("botSearchAlert", () => serverText(res.callback_notice_code, res.callback_notice) || t("errors.bot_no_reply"));
}

el("botSearchOpenBtn").addEventListener("click", async () => {
  setAlert("botSearchAlert", "");
  el("botResultsArea").classList.add("hidden");
  renderBotSummary();
  openSheet("botSearchModal");
  try {
    state.botConfig = await apiFetch("/api/hub/bot-config");
  } catch (err) {
    setAlert("botSearchAlert", errorText(err));
  }
  renderBotSummary();
  if (state.botConfig?.bot_peer) el("botQueryInput").focus();
});

el("closeBotSearchBtn").addEventListener("click", () => closeSheet("botSearchModal"));
el("botSearchModal").addEventListener("click", (e) => {
  if (e.target === el("botSearchModal")) closeSheet("botSearchModal");
  // "Change" and "Choose a Bot" go to Settings: close this window first.
  if (e.target.closest('a[href^="#/settings"]')) closeSheet("botSearchModal");
});

el("botSearchForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  setAlert("botSearchAlert", "");
  const btn = el("botSearchSubmitBtn");
  const query = el("botQueryInput").value.trim();
  if (!query) return;

  setButtonLoading(btn, true, t("find.searching"));
  try {
    const res = await apiFetch("/api/hub/bot-search", {
      method: "POST",
      body: JSON.stringify({
        query,
        bot_peer: state.botConfig?.bot_peer || null,
        target_chat_id: state.botConfig?.target_chat_id ?? null,
      }),
    });
    renderBotActionResult(res);
  } catch (err) {
    setAlert("botSearchAlert", errorText(err));
  } finally {
    setButtonLoading(btn, false);
  }
});

el("videoPlayer").addEventListener("waiting", () => setPlayerLoading(true, t("player.bufferingShort")));
el("videoPlayer").addEventListener("seeking", () => setPlayerLoading(true, t("player.seeking")));
el("videoPlayer").addEventListener("playing", () => {
  setPlayerLoading(false);
  applySubtitleSelection();
});
el("videoPlayer").addEventListener("canplay", () => {
  applyPendingSeek();
  setPlayerLoading(false);
});
el("videoPlayer").addEventListener("seeked", () => {
  setPlayerLoading(false);
  fetchAndSyncSubtitleCues();
});
el("videoPlayer").addEventListener("pause", () => {
  setPlayerLoading(false);
  const video = el("videoPlayer");
  if (state.activeItem && video.currentTime > 2) {
    persistProgress(state.activeItem, video.currentTime, video.duration).then(loadHubLibrary);
  }
});

el("videoPlayer").addEventListener("timeupdate", () => {
  const video = el("videoPlayer");
  const now = Date.now();
  if (state.activeItem && now - state.lastProgressSentAt > 4000 && video.currentTime > 2) {
    state.lastProgressSentAt = now;
    persistProgress(state.activeItem, video.currentTime, video.duration);
  }
});

el("audioTrackSelect").addEventListener("change", () => {
  if (!state.hlsPlayingItem || !state.hlsTracks) return;
  const video = el("videoPlayer");
  const resumePos = Number.isFinite(video.currentTime) ? video.currentTime : 0;
  const audioIdx = Number(el("audioTrackSelect").value) || 0;
  state.hlsAudioIdx = audioIdx;

  const item = state.hlsPlayingItem;
  saveTrackPreferences(item, { audio_idx: audioIdx });
  const tokenParam = new URL(fullStreamUrl(item.stream_url)).search;
  const qAmp = tokenParam ? tokenParam.replace("?", "&") : "";
  const url = fullStreamUrl(`/api/hls/${item.chat_id}/${item.message_id}/master.m3u8?audio=${audioIdx}${qAmp}`);
  el("hlsStatusText").textContent = t("player.switchingAudio");
  attachHlsStream(url, resumePos);
  applySubtitleSelection({ resetCues: true });
  el("hlsStatusText").textContent = t("player.converterOn");
});

el("subtitleTrackSelect").addEventListener("change", () => {
  applySubtitleSelection({ resetCues: true });
  if (state.hlsPlayingItem) {
    const subIdx = Number(el("subtitleTrackSelect").value);
    saveTrackPreferences(state.hlsPlayingItem, { subtitle_idx: subIdx });
  }
});

el("videoPlayer").addEventListener("error", () => {
  setPlayerLoading(false);
  if (!state.activeItem) return;
  if (!state.hlsPlayingItem && !state.hlsTriedFallback) {
    state.hlsTriedFallback = true;
    showToast(t("player.switchingToConverter"));
    startHlsPlayback(state.activeItem, 0);
    return;
  }
  const warning = el("playerWarning");
  warning.textContent = t("player.cantDecode");
  warning.classList.remove("hidden");
});

I18n.init()
  .then(() => bootstrap())
  .catch((err) => {
    showToast(t("errors.startup", { error: err.message }));
  });
