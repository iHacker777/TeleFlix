/* TeleFlix's interface languages.

   Texts live in /static/locales/<language>.json: one flat object of "key": "text". Language codes are
   BCP 47 tags (en, ml, hi). A text can have blanks such as {name}; a text that depends on a number is
   an object with one entry per plural category of that language (Intl.PluralRules), e.g.
   {"one": "{count} video", "other": "{count} videos"}. Keys ending in "_html" may hold <strong>, <br>
   and links; everything else is plain text. Missing texts fall back to English.

   In the page: data-i18n="key" sets an element's text, data-i18n-html="key_html" its markup, and
   data-i18n-attr="placeholder=key;aria-label=key" its attributes. */
const I18n = (() => {
  const LANGUAGES = [
    { code: "en", name: "English" },
    { code: "ml", name: "മലയാളം" },
    { code: "hi", name: "हिन्दी" },
  ];
  const FALLBACK = "en";
  const STORAGE_KEY = "teleflix.language";
  const VERSION = "15";
  const catalogs = {};
  let locale = FALLBACK;
  let pluralRules = new Intl.PluralRules(FALLBACK);

  const isSupported = (code) => LANGUAGES.some((l) => l.code === code);

  // The first of the browser's preferred languages that TeleFlix has (RFC 4647 lookup), else English.
  function negotiate(preferred = navigator.languages?.length ? navigator.languages : [navigator.language]) {
    for (const tag of preferred) {
      const base = String(tag || "").toLowerCase().split("-")[0];
      if (isSupported(base)) return base;
    }
    return FALLBACK;
  }

  function savedLocale() {
    try {
      const code = localStorage.getItem(STORAGE_KEY);
      return isSupported(code) ? code : null;
    } catch {
      return null;
    }
  }

  async function load(code) {
    if (catalogs[code]) return catalogs[code];
    const resp = await fetch(`/static/locales/${code}.json?v=${VERSION}`);
    if (!resp.ok) throw new Error(`Couldn't load the ${code} texts (${resp.status}).`);
    catalogs[code] = await resp.json();
    return catalogs[code];
  }

  // Region formats follow the browser when its language matches (en-IN dates for English in India).
  let formatTag = null;
  function formatLocale() {
    if (formatTag?.locale === locale) return formatTag.tag;
    let tag = locale;
    for (const preferred of navigator.languages || []) {
      if (String(preferred).toLowerCase().split("-")[0] === locale) {
        tag = preferred;
        break;
      }
    }
    formatTag = { locale, tag };
    return tag;
  }
  window.addEventListener("languagechange", () => {
    formatTag = null;
  });

  // Making an Intl formatter is slow and a library page formats thousands of numbers, so each
  // formatter is made once per language and options, then reused.
  const formatters = new Map();
  function formatter(Kind, options) {
    const tag = formatLocale();
    const key = `${Kind.name}|${tag}|${JSON.stringify(options)}`;
    let made = formatters.get(key);
    if (!made) {
      made = new Kind(tag, options);
      formatters.set(key, made);
    }
    return made;
  }

  function raw(key) {
    const own = catalogs[locale]?.[key];
    return own !== undefined ? own : catalogs[FALLBACK]?.[key];
  }

  function has(key) {
    return raw(key) !== undefined;
  }

  function escapeHtml(text) {
    return String(text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatNumber(value, options) {
    return formatter(Intl.NumberFormat, options).format(value);
  }

  function fill(text, params, escape) {
    return text.replace(/\{(\w+)\}/g, (match, name) => {
      if (!(name in params)) return match;
      let value = params[name];
      if (typeof value === "number") value = formatNumber(value);
      // Blanks named *_html hold markup TeleFlix made itself (icons); everything else is escaped.
      return escape && !name.endsWith("_html") ? escapeHtml(value) : String(value);
    });
  }

  function pick(message, params) {
    if (message && typeof message === "object") {
      const count = Number(params.count);
      return message[pluralRules.select(Number.isFinite(count) ? count : 0)] ?? message.other ?? "";
    }
    return message;
  }

  // Plain text, for textContent, attributes and toasts.
  function t(key, params = {}) {
    const message = raw(key);
    if (message === undefined) {
      console.warn(`TeleFlix: no text for "${key}"`);
      return key;
    }
    return fill(pick(message, params), params, false);
  }

  // Markup from a "_html" text, with its blanks escaped.
  function html(key, params = {}) {
    const message = raw(key);
    if (message === undefined) {
      console.warn(`TeleFlix: no text for "${key}"`);
      return escapeHtml(key);
    }
    return fill(pick(message, params), params, true);
  }

  // The text if there is one, else null (for server messages that may not have a translation).
  function maybe(key, params = {}) {
    return has(key) ? t(key, params) : null;
  }

  const ICON = (name) => `<svg class="icon inline" aria-hidden="true"><use href="#i-${name}"></use></svg>`;

  function apply(root = document) {
    root.querySelectorAll("[data-i18n]").forEach((node) => {
      node.textContent = t(node.dataset.i18n);
    });
    root.querySelectorAll("[data-i18n-html]").forEach((node) => {
      const params = node.dataset.i18nIcon ? { icon_html: ICON(node.dataset.i18nIcon) } : {};
      node.innerHTML = html(node.dataset.i18nHtml, params);
    });
    root.querySelectorAll("[data-i18n-attr]").forEach((node) => {
      for (const pair of node.dataset.i18nAttr.split(";")) {
        const [attr, key] = pair.split("=").map((s) => s.trim());
        if (attr && key) node.setAttribute(attr, t(key));
      }
    });
  }

  async function setLocale(code, { persist = true } = {}) {
    const next = isSupported(code) ? code : FALLBACK;
    await Promise.all([load(FALLBACK), load(next)]);
    const changed = next !== locale;
    locale = next;
    pluralRules = new Intl.PluralRules(next);
    document.documentElement.lang = next;
    document.documentElement.dir = "ltr"; // English, Malayalam and Hindi are all written left to right.
    if (persist) {
      try {
        localStorage.setItem(STORAGE_KEY, next);
      } catch {
        // Private browsing can block storage; the server still remembers the language.
      }
    }
    apply(document);
    if (changed) window.dispatchEvent(new CustomEvent("teleflix:languagechange", { detail: { locale: next } }));
    return changed;
  }

  // Start with the language this browser used last, or the browser's own language.
  async function init() {
    try {
      await setLocale(savedLocale() || negotiate(), { persist: false });
    } catch (err) {
      console.error(err);
      await setLocale(FALLBACK, { persist: false }).catch(() => {});
    } finally {
      document.documentElement.classList.remove("i18n-pending");
    }
  }

  /* ---------- formatting in the current language ---------- */

  function formatDate(iso, options = { year: "numeric", month: "short", day: "numeric" }) {
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return "";
    return formatter(Intl.DateTimeFormat, options).format(date);
  }

  // "A, B and C" inside a sentence; type "unit" for a plain list of tags such as genres ("A, B, C").
  function formatList(items, { type = "conjunction" } = {}) {
    if (typeof Intl.ListFormat === "function") {
      return formatter(Intl.ListFormat, { style: type === "unit" ? "short" : "long", type }).format(items);
    }
    return items.join(", ");
  }

  // 1.53 GB, with the unit as the language writes it.
  function formatBytes(bytes) {
    const units = ["byte", "kilobyte", "megabyte", "gigabyte", "terabyte"];
    const safe = Number.isFinite(bytes) && bytes > 0 ? bytes : 0;
    const idx = safe ? Math.min(Math.floor(Math.log(safe) / Math.log(1024)), units.length - 1) : 0;
    return formatNumber(safe / 1024 ** idx, {
      style: "unit",
      unit: units[idx],
      unitDisplay: "short",
      maximumFractionDigits: idx === 0 ? 0 : 2,
    });
  }

  // A running time such as "2h 15m", in the language's short form. Made once per length and language.
  const durations = new Map();
  function formatDuration(totalSeconds) {
    const key = `${formatLocale()}|${totalSeconds}`;
    let text = durations.get(key);
    if (text === undefined) {
      if (durations.size > 5000) durations.clear();
      text = makeDuration(totalSeconds);
      durations.set(key, text);
    }
    return text;
  }

  function makeDuration(totalSeconds) {
    const h = Math.floor(totalSeconds / 3600);
    const m = Math.floor((totalSeconds % 3600) / 60);
    const s = totalSeconds % 60;
    const parts = h ? { hours: h, minutes: m || undefined } : m ? { minutes: m } : { seconds: s };
    if (typeof Intl.DurationFormat === "function") {
      return formatter(Intl.DurationFormat, { style: "narrow" }).format(parts);
    }
    return Object.entries(parts)
      .filter(([, v]) => v)
      .map(([unit, v]) => formatNumber(v, { style: "unit", unit: unit.slice(0, -1), unitDisplay: "narrow" }))
      .join(" ");
  }

  // The language's own name for another language ("Malayalam" in English, "मलयालम" in Hindi).
  function languageName(code) {
    try {
      if (typeof Intl.DisplayNames === "function") {
        const name = new Intl.DisplayNames([locale], { type: "language" }).of(code);
        if (name && name !== code) return name;
      }
    } catch {
      // Fall back to the language's own name.
    }
    return LANGUAGES.find((l) => l.code === code)?.name || code;
  }

  return {
    LANGUAGES,
    get locale() {
      return locale;
    },
    init,
    setLocale,
    negotiate,
    t,
    html,
    maybe,
    has,
    apply,
    escapeHtml,
    formatNumber,
    formatDate,
    formatList,
    formatBytes,
    formatDuration,
    languageName,
  };
})();

const t = I18n.t;
