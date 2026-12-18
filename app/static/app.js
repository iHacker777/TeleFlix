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
  document.documentElement.classList.add("sheet-open");
  const sheet = backdrop.querySelector(".sheet");
  requestAnimationFrame(() => sheet?.focus({ preventScroll: true }));
}

function closeSheet(id) {
  const backdrop = el(id);
  if (!backdrop || backdrop.classList.contains("hidden")) return;
  backdrop.classList.remove("is-open");
  backdrop.classList.add("is-closing");
  const idx = openSheets.indexOf(id);
  if (idx >= 0) openSheets.splice(idx, 1);
  if (!openSheets.length) document.documentElement.classList.remove("sheet-open");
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

function setButtonLoading(btn, loading, loadingText = "Loading…") {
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
    const err = new Error("Can't reach TeleFlix. Make sure TeleFlix is still running on your computer, then try again.");
    err.code = "server_unreachable";
    throw err;
  }
  const contentType = resp.headers.get("content-type") || "";
  const data = contentType.includes("application/json") ? await resp.json() : null;
  if (!resp.ok) {
    const detail = data?.detail;
    const message = Array.isArray(detail) ? detail.map((d) => d.msg).join("; ") : detail;
    const err = new Error(message || `Request failed (${resp.status})`);
    err.code = data?.code || null;
    err.status = resp.status;
    throw err;
  }
  return data;
}

function formatBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const idx = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  return `${(bytes / 1024 ** idx).toFixed(idx === 0 ? 0 : 2)} ${units[idx]}`;
}

function formatDuration(seconds) {
  if (!Number.isFinite(seconds) || seconds <= 0) return "";
  const total = Math.round(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  if (h > 0) return m ? `${h}h ${m}m` : `${h}h`;
  if (m > 0) return `${m}m`;
  return `${total}s`;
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
  if (!iso) return "Unknown";
  return new Date(iso).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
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
  if (!ok) throw new Error("Copy failed");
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
    setButtonLoading(btn, true, "Opening VLC…");
    try {
      await apiFetch(`/api/stream/${item.chat_id}/${item.message_id}/open-vlc${tokenParam}`, {
        method: "POST",
      });
      showToast(`Opening "${item.clean_title}" in VLC...`);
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
  showToast("Downloaded .m3u playlist for VLC.");
}

function setAlert(boxId, message = "") {
  const box = el(boxId);
  if (!message) {
    box.classList.add("hidden");
    box.textContent = "";
    return;
  }
  box.textContent = message;
  box.classList.remove("hidden");
}

function showView(viewName) {
  const changed = state.currentView !== viewName;
  const animate = changed && Boolean(state.currentView);
  state.currentView = viewName;
  el("authSection").classList.toggle("hidden", viewName !== "auth");
  el("setupSection").classList.toggle("hidden", viewName !== "setup");
  el("hubSection").classList.toggle("hidden", viewName !== "hub");
  if (animate) {
    animateIn(el(`${viewName}Section`), [
      { opacity: 0, transform: "translateY(14px) scale(0.99)" },
      { opacity: 1, transform: "none" },
    ], { duration: 420 });
  }

  const isHub = viewName === "hub";
  el("hubNavLinks").classList.toggle("hidden", !isHub);
  el("hubSearchWrap").classList.toggle("hidden", !isHub);
  el("botSearchOpenBtn").classList.toggle("hidden", !isHub);
  el("syncBtn").classList.toggle("hidden", !isHub);
  el("settingsBtn").classList.toggle("hidden", !isHub);
}

function renderAuthBar(auth) {
  const userBadge = el("userBadge");
  const logoutBtn = el("logoutBtn");
  if (auth.state === "authorized") {
    const name = auth.user?.username
      ? `@${auth.user.username}`
      : [auth.user?.first_name, auth.user?.last_name].filter(Boolean).join(" ") || "Connected";
    userBadge.textContent = name;
    userBadge.classList.remove("hidden");
    logoutBtn.classList.remove("hidden");
    const initialSource = (auth.user?.first_name || auth.user?.username || name).replace(/^@/, "");
    el("accountInitial").textContent = (Array.from(initialSource)[0] || "T").toUpperCase();
    el("accountBtn").classList.remove("hidden");
  } else {
    userBadge.classList.add("hidden");
    logoutBtn.classList.add("hidden");
    el("accountBtn").classList.add("hidden");
    setAccountMenu(false);
  }
}

function setAccountMenu(open) {
  el("accountMenu").classList.toggle("hidden", !open);
  el("accountBtn").setAttribute("aria-expanded", String(open));
  if (open) el("logoutBtn").focus({ preventScroll: true });
}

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
  keys: "keysForm",
  phone: "startAuthForm",
  code: "verifyCodeForm",
  password: "verifyPasswordForm",
};
const AUTH_FIRST_FIELD = {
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
  box.textContent = message;
  box.classList.toggle("hidden", !message);
  el(inputId)?.classList.toggle("has-error", Boolean(message));
}

const AUTH_ORDER = ["keys", "phone", "code", "password"];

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
  const activeIdx = step === "password" ? 2 : ["keys", "phone", "code"].indexOf(step);
  document.querySelectorAll("#authSteps li").forEach((li, idx) => {
    li.classList.toggle("is-active", idx === activeIdx);
    li.classList.toggle("is-done", idx < activeIdx);
    if (idx === activeIdx) li.setAttribute("aria-current", "step");
    else li.removeAttribute("aria-current");
  });
  state.authStep = step;
  setTimeout(() => el(AUTH_FIRST_FIELD[step])?.focus(), 0);
}

function renderCodeSentText(phone) {
  const box = el("codeSentText");
  box.textContent = "";
  box.append("Open Telegram on your phone or computer. You'll find a message from ");
  const sender = document.createElement("strong");
  sender.textContent = "Telegram";
  box.append(sender, " with a login code");
  if (phone) {
    box.append(" for ");
    const num = document.createElement("strong");
    num.textContent = phone;
    box.append(num);
  }
  box.append(". It's not a text message (SMS).");
}

function renderAuthForm(auth, forcedStep = null) {
  showView("auth");
  let step = forcedStep;
  if (!step) {
    if (auth.state === "awaiting_code") step = "code";
    else if (auth.state === "awaiting_password") step = "password";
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
  setAlert("authAlert", err.message);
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
    showToast("Found your API ID and API Hash.");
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
      apiId
        ? "The API ID is only numbers, like 1234567. Copy the number next to “App api_id”."
        : "Paste your API ID here.",
    );
    ok = false;
  } else {
    setFieldError("apiIdError", "apiIdInput");
  }
  if (!/^[0-9a-f]{32}$/.test(apiHash)) {
    setFieldError(
      "apiHashError",
      "apiHashInput",
      apiHash
        ? `The API Hash is 32 letters and numbers, and this has ${apiHash.length} characters. Copy everything next to “App api_hash”.`
        : "Paste your API Hash here.",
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
  if (!phone) problem = "Enter your phone number.";
  else if (!phone.startsWith("+")) problem = "Add your country code at the start, like +1 (USA), +44 (UK) or +91 (India).";
  else if (!/^\+\d{7,15}$/.test(phone)) problem = "That doesn't look like a full phone number. Check it and try again.";
  setFieldError("phoneError", "phoneInput", problem);
  return problem ? null : phone;
}

function readCode() {
  const code = el("otpInput").value.replace(/\D/g, "");
  const problem = code.length < 4 ? "Type the code from Telegram. It's usually 5 numbers." : "";
  setFieldError("otpError", "otpInput", problem);
  return problem ? null : code;
}

async function applyAuthResponse(auth) {
  state.auth = auth;
  renderAuthBar(auth);
  if (auth.state === "authorized") await bootstrap();
  else renderAuthForm(auth);
}

async function bootstrap() {
  const auth = await apiFetch("/api/auth/status");
  state.auth = auth;
  renderAuthBar(auth);

  if (auth.state !== "authorized") {
    renderAuthForm(auth);
    return;
  }

  const hubState = await apiFetch("/api/hub/state");
  state.hubState = hubState;
  if (!hubState.setup_completed) {
    await openOnboardingSetup();
  } else {
    await loadHubLibrary();
  }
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
  channel: "Channel",
  group: "Group",
  supergroup: "Group",
  private: "Private chat",
  saved: "Only you can see it",
};

function renderSourcePicker({ gridId, countId, searchText, filterType, selectedSet, submitBtnId }) {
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
    el(countId).textContent = selectedSet.size === 1 ? "1 selected" : `${selectedSet.size} selected`;
    if (submitBtnId) el(submitBtnId).disabled = selectedSet.size === 0;
  };

  if (filtered.length === 0) {
    const empty = document.createElement("p");
    empty.className = "muted small";
    empty.textContent = "No matching channels or chats found.";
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
      const kind = CHAT_KINDS[chat.chat_type] || "Chat";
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

async function openOnboardingSetup() {
  showView("setup");
  setAlert("setupAlert", "");
  state.setupSelectedIds = new Set();
  el("setupChatGrid").innerHTML = `<p class="muted small">Loading your Telegram channels & chats...</p>`;
  try {
    await fetchAllChats();
    renderSourcePicker({
      gridId: "setupChatGrid",
      countId: "setupSelectedCount",
      searchText: state.setupSearch,
      filterType: state.setupFilterType,
      selectedSet: state.setupSelectedIds,
      submitBtnId: "completeSetupBtn",
    });
  } catch (err) {
    setAlert("setupAlert", err.message);
  }
}

async function openSettingsModal() {
  setAlert("settingsAlert", "");
  openSheet("settingsModal");
  el("settingsChatGrid").innerHTML = `<p class="muted small">Loading channels & chats...</p>`;
  const currentIds = (state.library?.sources || state.hubState?.sources || []).map((s) => s.chat_id);
  state.settingsSelectedIds = new Set(currentIds);

  try {
    const [hubState] = await Promise.all([
      apiFetch("/api/hub/state"),
      fetchAllChats(),
    ]);
    state.hubState = hubState;
    const tmdbStatus = hubState.tmdb_configured ? "TMDB active" : "TMDB not set";
    const ffmpegStatus = hubState.ffmpeg_available
      ? "ffmpeg frame extraction active"
      : "ffmpeg not installed (on Windows, run the TeleFlix install command again; on a Mac, run 'brew install ffmpeg')";
    el("previewStatusNote").textContent = `Preview engines: ${tmdbStatus} • Adjacent Telegram posters active • ${ffmpegStatus}`;
    el("ratingsStatusNote").textContent = ratingsStatusText(hubState);

    // Drop any previously saved IDs that no longer exist in accessible Telegram chats
    const accessibleIds = new Set(state.allChats.map((c) => c.id));
    for (const id of Array.from(state.settingsSelectedIds)) {
      if (!accessibleIds.has(id)) {
        state.settingsSelectedIds.delete(id);
      }
    }

    renderSourcePicker({
      gridId: "settingsChatGrid",
      countId: "settingsSelectedCount",
      searchText: state.settingsSearch,
      filterType: state.settingsFilterType,
      selectedSet: state.settingsSelectedIds,
      submitBtnId: null,
    });
  } catch (err) {
    setAlert("settingsAlert", err.message);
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
function animateCards(container) {
  const key = `${state.navMode}|${state.filterChatId}|${state.searchQuery.trim()}`;
  if (state.animatedLibraryKey === key) return;
  state.animatedLibraryKey = key;
  const groups = container.classList.contains("poster-grid") ? [container] : container.querySelectorAll(".carousel-track");
  groups.forEach((group, rowIndex) => {
    Array.from(group.children).slice(0, 10).forEach((card, i) => {
      animateIn(card, FADE_UP, { duration: 460, delay: Math.min(rowIndex, 4) * 60 + i * 35 });
    });
  });
}

async function loadHubLibrary() {
  showView("hub");
  showLibrarySkeleton();
  const params = new URLSearchParams();
  if (state.filterChatId) params.set("chat_id", state.filterChatId);
  if (state.searchQuery.trim()) params.set("search", state.searchQuery.trim());
  if (state.navMode === "watchlist") params.set("watchlist_only", "true");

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
  select.innerHTML = `<option value="">All Sources (${sources.length})</option>`;
  for (const s of sources) {
    const opt = document.createElement("option");
    opt.value = String(s.chat_id);
    opt.textContent = `${s.title} (${s.item_count})`;
    select.appendChild(opt);
  }
  select.value = sources.some((s) => String(s.chat_id) === prev) ? prev : "";
  state.filterChatId = select.value;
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
  if (Number.isFinite(item.imdb_rating) && item.imdb_rating > 0) {
    const text = item.imdb_rating.toFixed(1);
    list.push({ source: "imdb", text, low: item.imdb_rating < 5, url: item.imdb_url, label: `IMDb rating ${text} out of 10` });
  }
  if (Number.isInteger(item.rt_score)) {
    list.push({ source: "rt", text: `${item.rt_score}%`, low: item.rt_score < 50, url: item.rt_url, label: `Rotten Tomatoes critics score ${item.rt_score}%` });
  }
  if (Number.isFinite(item.tmdb_rating) && item.tmdb_rating > 0) {
    const text = item.tmdb_rating.toFixed(1);
    list.push({ source: "tmdb", text, low: item.tmdb_rating < 5, url: item.tmdb_url, label: `TMDB user score ${text} out of 10` });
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
    chip.title = `Open on ${site.site}`;
    chip.setAttribute("aria-label", `${rating.label}. Opens ${site.site}.`);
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
    return s.tmdb_configured
      ? "Ratings: TMDB only. Add an OMDb key to show IMDb and Rotten Tomatoes ratings too."
      : "Ratings: off. Add the TMDB key, then an OMDb key, to show ratings.";
  }
  switch (s.ratings_status) {
    case "needs_tmdb":
      return "Ratings: add the TMDB key above too. TeleFlix needs it to find each movie on IMDb.";
    case "invalid_key":
      return "Ratings: OMDb isn't accepting your key. Click the activation link in OMDb's email, then apply the key again.";
    case "limit_reached":
      return "Ratings: today's free OMDb lookups are used up. TeleFlix will finish adding ratings by itself later.";
    default:
      return "Ratings: IMDb and Rotten Tomatoes are on.";
  }
}

function selectHero(item) {
  state.selectedHeroKey = item ? `${item.chat_id}:${item.message_id}` : null;
  renderHero(item);
}

function createMovieCard(item) {
  const card = document.createElement("article");
  card.className = "movie-card";
  card.onclick = () => {
    selectHero(item);
    openDetailModal(item, false);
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
  card.appendChild(poster);
  card.appendChild(info);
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
    !hero.browser_playable ? { text: "VLC Recommended", cls: "vlc" } : null,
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
    hero.tmdb_genres?.length ? hero.tmdb_genres.slice(0, 3).join(", ") : null,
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

  setLabel(el("heroWatchlistBtn"), hero.in_watchlist ? "check" : "plus", hero.in_watchlist ? "In My List" : "My List");
  const heroResume = canResumeItem(hero);
  setLabel(el("heroPlayBtn"), "play", heroResume ? `Resume ${formatClock(hero.watch_position_seconds)}` : "Play");
  el("heroRestartBtn").classList.toggle("hidden", !heroResume);
  el("heroPlayBtn").onclick = () => openDetailModal(hero, true, false);
  el("heroRestartBtn").onclick = () => openDetailModal(hero, true, true);
  el("heroVlcBtn").onclick = () => openInVlc(hero, el("heroVlcBtn"));
  el("heroInfoBtn").onclick = () => openDetailModal(hero, false, false);
  el("heroWatchlistBtn").onclick = () => toggleWatchlist(hero, el("heroWatchlistBtn"));
}

function renderHub(data) {
  const isFiltered = Boolean(state.filterChatId || state.searchQuery.trim() || state.navMode === "watchlist");
  const rowsContainer = el("hubRowsContainer");
  const gridSection = el("hubGridSection");
  const emptyState = el("hubEmptyState");

  rowsContainer.innerHTML = "";
  el("hubGrid").innerHTML = "";

  if (!isFiltered && data.items.length === 0) {
    el("heroSection").classList.add("hidden");
    gridSection.classList.add("hidden");
    emptyState.classList.remove("hidden");
    return;
  }
  emptyState.classList.add("hidden");

  if (isFiltered) {
    el("heroSection").classList.add("hidden");
    gridSection.classList.remove("hidden");
    el("hubGridTitle").textContent =
      state.navMode === "watchlist"
        ? `My List (${data.total})`
        : `Matching Videos (${data.total})`;
    if (data.items.length === 0) {
      el("hubGrid").innerHTML = `<p class="muted">No videos match your filter.</p>`;
    } else {
      for (const item of data.items) {
        el("hubGrid").appendChild(createMovieCard(item));
      }
      animateCards(el("hubGrid"));
    }
    return;
  }

  gridSection.classList.add("hidden");
  const selectedHero = state.selectedHeroKey
    ? data.items.find((i) => `${i.chat_id}:${i.message_id}` === state.selectedHeroKey)
    : null;
  renderHero(selectedHero || data.hero);

  for (const row of data.rows) {
    const rowEl = document.createElement("div");
    rowEl.className = "carousel-row";

    const header = document.createElement("div");
    header.className = "row-header";
    const h2 = document.createElement("h2");
    h2.className = "row-title";
    h2.textContent = row.title;
    header.appendChild(h2);

    const track = document.createElement("div");
    track.className = "carousel-track";
    for (const item of row.items) {
      track.appendChild(createMovieCard(item));
    }

    rowEl.appendChild(header);
    rowEl.appendChild(track);
    rowsContainer.appendChild(rowEl);
  }
  animateCards(rowsContainer);
}

/* ---------- Detail Modal & Browser Playback ---------- */

function setPlayerLoading(isLoading, text = "Loading stream…", previewItem = null) {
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
  setLabel(el("modalWatchlistBtn"), item.in_watchlist ? "check" : "plus", item.in_watchlist ? "In My List" : "My List");

  if (!item.browser_playable && item.streaming_note) {
    warning.textContent = item.streaming_note;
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
    ["Length", formatDuration(item.duration_seconds)],
    ["Genres", item.tmdb_genres?.length ? item.tmdb_genres.join(", ") : ""],
    ["Picture", item.width && item.height ? `${item.width} × ${item.height}` : ""],
    ["Size", item.file_size ? formatBytes(item.file_size) : ""],
    ["File type", formatName(item)],
    ["From", item.chat_name],
    ["Added", item.upload_date ? formatDate(item.upload_date) : ""],
    ["File name", item.file_name],
  ].filter(([, val]) => val);
  for (const [label, val] of entries) {
    const div = document.createElement("div");
    div.className = label === "File name" ? "detail-meta-item wide" : "detail-meta-item";
    div.innerHTML = `<span></span><strong></strong>`;
    div.querySelector("span").textContent = label;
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
  setLabel(el("modalPlayBtn"), "play", modalResume ? `Resume ${formatClock(item.watch_position_seconds)}` : "Play");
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
      showToast("Stream URL copied for VLC / MX Player");
    } catch {
      showToast("Select and copy the URL below manually.");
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
    resumeSeconds > 2 ? `Resuming at ${formatClock(resumeSeconds)}…` : "Buffering video…",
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
  el("hlsStatusText").textContent = "HLS not supported in this browser; try Open in VLC.";
}

function populateHlsSelectors(tracks, item) {
  const audioWrap = el("audioTrackWrap");
  const subWrap = el("subtitleTrackWrap");
  const audioSel = el("audioTrackSelect");
  const subSel = el("subtitleTrackSelect");

  audioSel.innerHTML = "";
  if (tracks.audio_tracks.length === 0) {
    audioSel.add(new Option("Default Audio", "0"));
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
  subSel.add(new Option("Off", "-1"));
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

function ensureTextTrack(label = "Subtitles") {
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

  setButtonLoading(playBtn, true, "Starting HLS…");
  setPlayerLoading(true, "Inspecting audio & subtitle tracks…", item);
  statusText.textContent = "Probing audio & subtitles…";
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
    statusText.textContent = "FFmpeg HLS active";
    const qAmp = tokenParam ? tokenParam.replace("?", "&") : "";
    const masterUrl = fullStreamUrl(
      `/api/hls/${item.chat_id}/${item.message_id}/master.m3u8?audio=${state.hlsAudioIdx}${qAmp}`
    );
    attachHlsStream(masterUrl, resumeSeconds);
  } catch (err) {
    setPlayerLoading(false);
    statusText.textContent = `HLS unavailable: ${err.message}`;
    warning.textContent = `Could not start HLS transcode (${err.message}). Try Open in VLC.`;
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
    resumePos > 2 ? `Resuming at ${formatClock(resumePos)}…` : "Loading stream…",
    item
  );
  el("hlsStatusText").textContent = "Direct HTML5 stream";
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
  setButtonLoading(btn, true, "Saving…");
  try {
    await apiFetch(`/api/hub/media/${item.chat_id}/${item.message_id}/watchlist`, {
      method: "POST",
      body: JSON.stringify({ in_watchlist: nextVal }),
    });
    item.in_watchlist = nextVal;
    showToast(nextVal ? `Added "${item.clean_title}" to My List` : `Removed "${item.clean_title}" from My List`);
    await loadHubLibrary();
    if (state.activeItem && state.activeItem.message_id === item.message_id && state.activeItem.chat_id === item.chat_id) {
      setLabel(el("modalWatchlistBtn"), nextVal ? "check" : "plus", nextVal ? "In My List" : "My List");
    }
  } catch (err) {
    showToast(err.message);
  } finally {
    setButtonLoading(btn, false);
  }
}

/* ---------- Event Listeners ---------- */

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
  setButtonLoading(btn, true, "Sending code…");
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
    showToast("Asked Telegram for a new code. Check your Telegram app.");
  }
});

el("verifyCodeForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  setAlert("authAlert", "");
  const code = readCode();
  if (!code) return;
  const btn = el("verifyCodeBtn");
  setButtonLoading(btn, true, "Signing in…");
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
  setFieldError("passwordError", "passwordInput", password ? "" : "Type your Telegram password.");
  if (!password) return;
  const btn = el("verifyPasswordBtn");
  setButtonLoading(btn, true, "Unlocking…");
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

el("togglePasswordBtn").addEventListener("click", () => {
  const input = el("passwordInput");
  const show = input.type === "password";
  input.type = show ? "text" : "password";
  el("togglePasswordBtn").textContent = show ? "Hide" : "Show";
});

el("restartAuthBtn").addEventListener("click", () => {
  setAlert("authAlert", "");
  el("otpInput").value = "";
  renderAuthForm({ ...state.auth, state: "disconnected" }, "phone");
});

el("logoutBtn").addEventListener("click", async () => {
  const btn = el("logoutBtn");
  setButtonLoading(btn, true, "Signing out…");
  try {
    stopPlayer();
    const auth = await apiFetch("/api/auth/logout", { method: "POST" });
    state.library = null;
    state.hubState = null;
    renderAuthBar(auth);
    renderAuthForm(auth);
  } catch (err) {
    showToast(err.message);
  } finally {
    setButtonLoading(btn, false);
  }
});

// Setup picker filters & submit
el("setupChatSearch").addEventListener("input", (e) => {
  state.setupSearch = e.target.value;
  renderSourcePicker({
    gridId: "setupChatGrid",
    countId: "setupSelectedCount",
    searchText: state.setupSearch,
    filterType: state.setupFilterType,
    selectedSet: state.setupSelectedIds,
    submitBtnId: "completeSetupBtn",
  });
});

el("setupTypeFilters").addEventListener("click", (e) => {
  const btn = e.target.closest(".pill");
  if (!btn) return;
  for (const p of el("setupTypeFilters").querySelectorAll(".pill")) p.classList.remove("active");
  btn.classList.add("active");
  state.setupFilterType = btn.dataset.type || "";
  renderSourcePicker({
    gridId: "setupChatGrid",
    countId: "setupSelectedCount",
    searchText: state.setupSearch,
    filterType: state.setupFilterType,
    selectedSet: state.setupSelectedIds,
    submitBtnId: "completeSetupBtn",
  });
});

el("completeSetupBtn").addEventListener("click", async () => {
  setAlert("setupAlert", "");
  const btn = el("completeSetupBtn");
  setButtonLoading(btn, true, "Indexing selected channels…");
  try {
    const res = await apiFetch("/api/hub/setup", {
      method: "POST",
      body: JSON.stringify({ source_ids: Array.from(state.setupSelectedIds) }),
    });
    showToast(`TeleFlix ready! Indexed ${res.total_items} video(s).`);
    await loadHubLibrary();
  } catch (err) {
    setAlert("setupAlert", err.message);
  } finally {
    setButtonLoading(btn, false);
    btn.disabled = state.setupSelectedIds.size === 0;
  }
});

// Settings modal filters & save
el("settingsBtn").addEventListener("click", openSettingsModal);
el("emptyManageChannelsBtn").addEventListener("click", openSettingsModal);
el("closeSettingsBtn").addEventListener("click", () => closeSheet("settingsModal"));
el("cancelSettingsBtn").addEventListener("click", () => closeSheet("settingsModal"));

el("settingsChatSearch").addEventListener("input", (e) => {
  state.settingsSearch = e.target.value;
  renderSourcePicker({
    gridId: "settingsChatGrid",
    countId: "settingsSelectedCount",
    searchText: state.settingsSearch,
    filterType: state.settingsFilterType,
    selectedSet: state.settingsSelectedIds,
    submitBtnId: null,
  });
});

el("settingsTypeFilters").addEventListener("click", (e) => {
  const btn = e.target.closest(".pill");
  if (!btn) return;
  for (const p of el("settingsTypeFilters").querySelectorAll(".pill")) p.classList.remove("active");
  btn.classList.add("active");
  state.settingsFilterType = btn.dataset.type || "";
  renderSourcePicker({
    gridId: "settingsChatGrid",
    countId: "settingsSelectedCount",
    searchText: state.settingsSearch,
    filterType: state.settingsFilterType,
    selectedSet: state.settingsSelectedIds,
    submitBtnId: null,
  });
});

el("saveTmdbBtn").addEventListener("click", async () => {
  const btn = el("saveTmdbBtn");
  setButtonLoading(btn, true, "Applying…");
  try {
    const key = el("tmdbKeyInput").value.trim();
    const res = await apiFetch("/api/hub/settings", {
      method: "PUT",
      body: JSON.stringify({ tmdb_api_key: key || null }),
    });
    state.hubState = res;
    el("tmdbKeyInput").value = "";
    el("ratingsStatusNote").textContent = ratingsStatusText(res);
    showToast(res.tmdb_configured ? "TMDB enrichment complete!" : "TMDB key cleared.");
    await loadHubLibrary();
  } catch (err) {
    setAlert("settingsAlert", err.message);
  } finally {
    setButtonLoading(btn, false);
  }
});

el("omdbKeyInput").addEventListener("input", () => setFieldError("omdbKeyError", "omdbKeyInput", ""));

el("saveOmdbBtn").addEventListener("click", async () => {
  const btn = el("saveOmdbBtn");
  const input = el("omdbKeyInput");
  const key = input.value.trim();
  setFieldError("omdbKeyError", "omdbKeyInput", "");
  if (!key && !state.hubState?.omdb_configured) {
    setFieldError("omdbKeyError", "omdbKeyInput", "Paste your OMDb key first.");
    input.focus();
    return;
  }
  setButtonLoading(btn, true, key ? "Checking…" : "Removing…");
  try {
    const res = await apiFetch("/api/hub/settings", {
      method: "PUT",
      body: JSON.stringify({ omdb_api_key: key || null }),
    });
    state.hubState = res;
    input.value = "";
    el("ratingsStatusNote").textContent = ratingsStatusText(res);
    showToast(res.omdb_configured ? "Ratings are on. IMDb and Rotten Tomatoes scores will appear on your movies." : "OMDb key removed.");
    await loadHubLibrary();
  } catch (err) {
    if (err.status === 400) {
      setFieldError("omdbKeyError", "omdbKeyInput", err.message);
      input.focus();
    } else {
      setAlert("settingsAlert", err.message);
    }
  } finally {
    setButtonLoading(btn, false);
  }
});

el("saveSettingsBtn").addEventListener("click", async () => {
  setAlert("settingsAlert", "");
  const btn = el("saveSettingsBtn");
  setButtonLoading(btn, true, "Updating library…");
  try {
    const res = await apiFetch("/api/hub/sources", {
      method: "PUT",
      body: JSON.stringify({ source_ids: Array.from(state.settingsSelectedIds) }),
    });
    closeSheet("settingsModal");
    showToast(`Sources updated (${res.total_items} video(s) in library)`);
    await loadHubLibrary();
  } catch (err) {
    setAlert("settingsAlert", err.message);
  } finally {
    setButtonLoading(btn, false);
  }
});

async function runSync(loadOlder = false, btn = el("syncBtn")) {
  setButtonLoading(btn, true, loadOlder ? "Scanning…" : "Syncing…");
  try {
    const res = await apiFetch(`/api/hub/sync?load_older=${loadOlder}`, { method: "POST" });
    showToast(`Synced ${res.synced_sources} source(s): ${res.new_items_indexed} new item(s)`);
    await loadHubLibrary();
  } catch (err) {
    showToast(err.message);
  } finally {
    setButtonLoading(btn, false);
  }
}

el("syncBtn").addEventListener("click", () => runSync(false, el("syncBtn")));
el("scanOlderBtn").addEventListener("click", () => runSync(true, el("scanOlderBtn")));
el("settingsScanOlderBtn").addEventListener("click", async () => {
  closeSheet("settingsModal");
  await runSync(true, el("syncBtn"));
});

// Navbar filters & search
el("logoHome").addEventListener("click", () => {
  if (state.auth?.state !== "authorized") return;
  state.navMode = "home";
  state.filterChatId = "";
  state.searchQuery = "";
  state.selectedHeroKey = null;
  el("hubSearchInput").value = "";
  for (const b of el("hubNavLinks").querySelectorAll(".nav-link")) {
    b.classList.toggle("active", b.dataset.nav === "home");
  }
  loadHubLibrary();
});

el("hubNavLinks").addEventListener("click", (e) => {
  const btn = e.target.closest(".nav-link");
  if (!btn) return;
  state.navMode = btn.dataset.nav;
  for (const b of el("hubNavLinks").querySelectorAll(".nav-link")) b.classList.remove("active");
  btn.classList.add("active");
  loadHubLibrary();
});

el("sourceFilterSelect").addEventListener("change", (e) => {
  state.filterChatId = e.target.value;
  loadHubLibrary();
});

el("hubSearchInput").addEventListener("input", (e) => {
  state.searchQuery = e.target.value;
  clearTimeout(loadHubLibrary._timer);
  loadHubLibrary._timer = setTimeout(loadHubLibrary, 220);
});

el("clearFiltersBtn").addEventListener("click", () => {
  state.navMode = "home";
  state.filterChatId = "";
  state.searchQuery = "";
  el("hubSearchInput").value = "";
  el("sourceFilterSelect").value = "";
  for (const b of el("hubNavLinks").querySelectorAll(".nav-link")) {
    b.classList.toggle("active", b.dataset.nav === "home");
  }
  loadHubLibrary();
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
  setLabel(el("fullscreenBtn"), active ? "exit-fullscreen" : "fullscreen", active ? "Exit Full Screen" : "Full Screen");
}

document.addEventListener("fullscreenchange", updateFullscreenLabel);
document.addEventListener("webkitfullscreenchange", updateFullscreenLabel);

el("closeDetailBtn").addEventListener("click", closeDetailModal);
sheetCloseHandlers.detailModal = closeDetailModal;
enableSheetDrag("settingsModal");
enableSheetDrag("botSearchModal");
el("detailModal").addEventListener("click", (e) => {
  if (e.target === el("detailModal")) closeDetailModal();
});
el("settingsModal").addEventListener("click", (e) => {
  if (e.target === el("settingsModal")) closeSheet("settingsModal");
});

/* ---------- Telegram Bot Search & Auto-Save ---------- */

function populateBotSelects(bots, sources, cfg) {
  const sel = el("botModalPickerSelect");
  sel.innerHTML = `<option value="">-- Select a Telegram bot --</option>`;
  for (const b of bots) {
    const opt = document.createElement("option");
    const val = b.username ? `@${b.username}` : String(b.id);
    opt.value = val;
    opt.textContent = b.username ? `${b.title} (@${b.username})` : `${b.title} (${b.kind})`;
    sel.appendChild(opt);
  }
  if (cfg?.bot_peer) {
    sel.value = cfg.bot_peer;
  }

  el("botModalPeerInput").value = cfg?.bot_peer || "";

  const targetSel = el("botModalTargetSelect");
  targetSel.innerHTML = "";
  if (!sources.length) {
    const emptyOpt = document.createElement("option");
    emptyOpt.value = "";
    emptyOpt.textContent = "No channels configured yet";
    targetSel.appendChild(emptyOpt);
  } else {
    for (const s of sources) {
      const opt = document.createElement("option");
      opt.value = String(s.chat_id);
      opt.textContent = s.title;
      targetSel.appendChild(opt);
    }
    if (cfg?.target_chat_id) {
      targetSel.value = String(cfg.target_chat_id);
    }
  }
}

async function loadBotSetupUI(forceRefreshBots = false) {
  const [bots, cfg] = await Promise.all([
    !state.botList || forceRefreshBots ? apiFetch("/api/hub/bots") : Promise.resolve(state.botList),
    apiFetch("/api/hub/bot-config"),
  ]);
  state.botList = bots;
  state.botConfig = cfg;
  const sources = state.library?.sources || state.hubState?.sources || [];
  populateBotSelects(bots, sources, cfg);
}

el("botModalPickerSelect").addEventListener("change", () => {
  if (el("botModalPickerSelect").value) {
    el("botModalPeerInput").value = el("botModalPickerSelect").value;
  }
});

function renderBotActionResult(res) {
  const area = el("botResultsArea");
  const replyBox = el("botReplyText");
  const buttonsGrid = el("botButtonsGrid");
  const savedList = el("botSavedList");

  area.classList.remove("hidden");
  buttonsGrid.innerHTML = "";
  savedList.innerHTML = "";
  savedList.classList.add("hidden");

  if (res.callback_notice) {
    showToast(res.callback_notice);
  }

  if (res.status === "saved" && Array.isArray(res.saved_items) && res.saved_items.length > 0) {
    replyBox.classList.add("hidden");
    savedList.classList.remove("hidden");
    const targetLabel = res.target_chat_title || "your channel";

    for (const item of res.saved_items) {
      const card = document.createElement("div");
      card.className = "bot-saved-card";
      const info = document.createElement("div");
      const titleEl = document.createElement("strong");
      titleEl.textContent = item.clean_title || item.file_name;
      const metaEl = document.createElement("div");
      metaEl.className = "muted small";
      metaEl.textContent = `Saved to ${targetLabel} • ${formatBytes(item.file_size)}`;
      info.append(titleEl, metaEl);

      const playNowBtn = document.createElement("button");
      playNowBtn.type = "button";
      playNowBtn.className = "btn btn-primary btn-sm";
      setLabel(playNowBtn, "play", "Play Now");
      playNowBtn.onclick = () => {
        closeSheet("botSearchModal");
        openDetailModal(item, true, false);
      };

      card.append(info, playNowBtn);
      savedList.appendChild(card);
    }
    showToast(`Added ${res.saved_items.length} movie(s) to ${targetLabel}!`);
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
        setButtonLoading(optBtn, true, "Waiting for bot…");
        try {
          const rawTarget = el("botModalTargetSelect").value;
          const targetId = rawTarget ? Number(rawTarget) : null;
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
              target_chat_id: targetId,
            }),
          });
          renderBotActionResult(nextRes);
        } catch (err) {
          setAlert("botSearchAlert", err.message);
        } finally {
          setButtonLoading(optBtn, false);
        }
      };
      buttonsGrid.appendChild(optBtn);
    }
    return;
  }

  replyBox.classList.add("hidden");
  setAlert("botSearchAlert", res.callback_notice || "Bot did not reply in time. Please try again.");
}

el("botSearchOpenBtn").addEventListener("click", async () => {
  setAlert("botSearchAlert", "");
  el("botResultsArea").classList.add("hidden");
  openSheet("botSearchModal");
  try {
    await loadBotSetupUI();
  } catch (err) {
    setAlert("botSearchAlert", err.message);
  }
  el("botQueryInput").focus();
});

el("closeBotSearchBtn").addEventListener("click", () => closeSheet("botSearchModal"));
el("botSearchModal").addEventListener("click", (e) => {
  if (e.target === el("botSearchModal")) closeSheet("botSearchModal");
});

el("botSearchForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  setAlert("botSearchAlert", "");
  const btn = el("botSearchSubmitBtn");
  const query = el("botQueryInput").value.trim();
  const botPeer = el("botModalPeerInput").value.trim() || null;
  const rawTarget = el("botModalTargetSelect").value;
  const targetId = rawTarget ? Number(rawTarget) : null;
  if (!query) return;

  setButtonLoading(btn, true, "Searching bot…");
  try {
    // Persist latest bot/target choice automatically for next time
    if (botPeer || targetId) {
      const savedCfg = await apiFetch("/api/hub/bot-config", {
        method: "PUT",
        body: JSON.stringify({ bot_peer: botPeer, target_chat_id: targetId }),
      });
      state.botConfig = savedCfg;
    }
    const res = await apiFetch("/api/hub/bot-search", {
      method: "POST",
      body: JSON.stringify({ query, bot_peer: botPeer, target_chat_id: targetId }),
    });
    renderBotActionResult(res);
  } catch (err) {
    setAlert("botSearchAlert", err.message);
  } finally {
    setButtonLoading(btn, false);
  }
});

el("videoPlayer").addEventListener("waiting", () => setPlayerLoading(true, "Buffering…"));
el("videoPlayer").addEventListener("seeking", () => setPlayerLoading(true, "Seeking…"));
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
  el("hlsStatusText").textContent = "Switching audio track…";
  attachHlsStream(url, resumePos);
  applySubtitleSelection({ resetCues: true });
  el("hlsStatusText").textContent = "FFmpeg HLS active";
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
    showToast("Switching to FFmpeg HLS mode for audio/codec support…");
    startHlsPlayback(state.activeItem, 0);
    return;
  }
  const warning = el("playerWarning");
  warning.textContent = "Browser could not decode this video. Click 'Open in VLC' or copy the HTTP Stream URL for MX Player.";
  warning.classList.remove("hidden");
});

bootstrap().catch((err) => {
  showToast(`Startup error: ${err.message}`);
});
