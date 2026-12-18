/* "Watch on your phone": the Mobile button and its window.
   Uses helpers from app.js: el, apiFetch, showToast, setButtonLoading, copyToClipboard, serverText,
   openSheet, closeSheet, sheetCloseHandlers, enableSheetDrag, escapeHtml, iconSvg, animateIn;
   and t / I18n from i18n.js. Texts with markup come from the "_html" entries of the language files. */
(() => {
  const POLL_MS = 2000;
  const BUSY_POLL_MS = 1000;
  const CONNECTED_WITHIN_SECONDS = 120;
  const SEEN_KEY = "teleflix.mobileSeen";
  const INSTALL_BUSY = ["preparing", "downloading", "verifying", "waiting_for_permission", "installing"];
  const FIX_BUSY = ["waiting_for_permission", "working", "rechecking"];

  const m = {
    open: false,
    tab: "home",
    info: null,
    ts: null,
    timer: null,
    requestId: 0,
    store: "ios",
    notHome: false,
    showCodeAnyway: false,
    fixStartedHere: false,
    fixSucceeded: false,
    signInUrl: null,
    tsMessage: "",
    connected: { wifi: false, tailscale: false },
    error: "",
  };

  const mobileBtn = el("mobileBtn");
  const tabs = el("mobileTabs");

  try {
    if (localStorage.getItem(SEEN_KEY)) mobileBtn.classList.add("seen");
  } catch {
    // Private browsing can block storage; the dot just stays.
  }

  /* ---------- small helpers ---------- */

  // Replace a container's content only when its structure (or the language) changes,
  // so animations and focus survive polling.
  function patch(container, key, html) {
    const fullKey = `${I18n.locale}|${key}`;
    if (container.dataset.key === fullKey) return false;
    container.dataset.key = fullKey;
    container.innerHTML = html;
    return true;
  }

  function setStepState(step, stateName) {
    step.classList.toggle("is-done", stateName === "done");
    step.classList.toggle("is-upcoming", stateName === "upcoming");
  }

  function setQr(img, card, target, text) {
    const src = text ? `/api/mobile/qr.svg?target=${encodeURIComponent(target)}&for=${encodeURIComponent(text)}` : "";
    if (img.dataset.src === src) return;
    img.dataset.src = src;
    card.classList.remove("is-unavailable");
    card.querySelector(".qr-fallback")?.remove();
    img.hidden = false;
    if (!src) return;
    img.onerror = () => {
      img.hidden = true;
      card.classList.add("is-unavailable");
      if (!card.querySelector(".qr-fallback")) {
        card.insertAdjacentHTML("beforeend", `<span class="qr-fallback">${escapeHtml(t("mobile.qrUnavailable"))}</span>`);
      }
    };
    img.src = src;
  }

  function recentDevice(info, via) {
    return (info?.devices || []).find((d) => d.via === via && d.seconds_ago <= CONNECTED_WITHIN_SECONDS) || null;
  }

  // The kinds of device the server recognises (phone_access.device_name), as people say them.
  const FRIENDLY_DEVICES = {
    iPhone: "mobile.device.iphone",
    iPad: "mobile.device.ipad",
    "Mac or iPad": "mobile.device.macOrIpad",
    "Android phone": "mobile.device.androidPhone",
    "Android tablet": "mobile.device.androidTablet",
    TV: "mobile.device.tv",
    "Windows PC": "mobile.device.windowsPc",
    Chromebook: "mobile.device.chromebook",
    Computer: "mobile.device.computer",
    VLC: "mobile.device.vlc",
  };

  function renderLiveStatus(node, device, via) {
    const textNode = node.querySelector(".live-text");
    const connected = Boolean(device);
    const who = connected ? t(FRIENDLY_DEVICES[device.device] || "mobile.device.phone") : "";
    const text = connected
      ? t(via === "tailscale" ? "mobile.connectedTailscale" : "mobile.connected", { device: who })
      : t("mobile.waiting");
    if (textNode.textContent !== text) textNode.textContent = text;
    if (connected !== node.classList.contains("is-connected")) {
      node.classList.toggle("is-connected", connected);
      if (connected && m.open && !m.connected[via]) showToast(text);
    }
    m.connected[via] = connected;
  }

  function fixNote(phase) {
    if (phase === "waiting_for_permission") {
      return `<div class="problem-note">${iconSvg("shield")}<span>${I18n.html("mobile.fix.clickYes_html")}<br><span class="small muted">${escapeHtml(t("mobile.fix.cantSeeIt"))}</span></span></div>`;
    }
    if (phase === "working") {
      return `<div class="problem-note"><span class="spinner small" aria-hidden="true"></span><span>${escapeHtml(t("mobile.fix.working"))}</span></div>`;
    }
    if (phase === "rechecking") {
      return `<div class="problem-note"><span class="spinner small" aria-hidden="true"></span><span>${escapeHtml(t("mobile.fix.rechecking"))}</span></div>`;
    }
    return "";
  }

  function problemCard({ icon = "warning", title, body, actions = "", note = "" }) {
    return `
      <div class="problem-head">
        <span class="problem-icon" aria-hidden="true">${iconSvg(icon)}</span>
        <div class="problem-text"><h3>${title}</h3>${body ? `<p>${body}</p>` : ""}</div>
      </div>
      ${note}
      ${actions ? `<div class="problem-actions">${actions}</div>` : ""}`;
  }

  const otherComputerNote = () => `<div class="problem-note">${iconSvg("info")}<span>${I18n.html("mobile.otherComputer_html")}</span></div>`;

  // A message from the server (an install or fix result), in the page's language when possible.
  const stateMessage = (s) => serverText(s?.message_code, s?.message, s?.message_params);

  /* ---------- "At home" ---------- */

  function homeProblem(info) {
    const fix = info.fix || { phase: "idle" };
    const busy = FIX_BUSY.includes(fix.phase);
    const wifiName = info.lan?.network_name ? escapeHtml(info.lan.network_name) : "";
    const retryLabel = fix.phase === "cancelled" || fix.phase === "failed" ? t("common.tryAgain") : null;
    const failNote = (fix.phase === "cancelled" || fix.phase === "failed") && fix.message
      ? `<div class="problem-note">${iconSvg("info")}<span>${escapeHtml(stateMessage(fix))}</span></div>`
      : "";
    const stillBlocked = fix.phase === "done" && m.fixStartedHere;
    const others = info.firewall?.other_firewalls || [];
    const otherNote = stillBlocked
      ? `<div class="problem-note">${iconSvg("info")}<span>${escapeHtml(t("mobile.fix.stillBlocked"))}${
          others.length ? ` ${escapeHtml(t("mobile.fix.otherFirewall", { names: I18n.formatList(others) }))}` : ""
        }</span></div>`
      : "";

    switch (info.problem) {
      case "this_computer_only":
        return {
          key: "local-only",
          html: problemCard({
            icon: "lock",
            title: escapeHtml(t("mobile.problem.localOnlyTitle")),
            body: I18n.html("mobile.problem.localOnly_html"),
          }),
        };
      case "no_network":
        return {
          key: "no-network",
          html: problemCard({
            icon: "wifi",
            title: escapeHtml(t("mobile.problem.noNetworkTitle")),
            body: escapeHtml(t("mobile.problem.noNetwork")),
          }),
        };
      case "blocks_all":
        return {
          key: "blocks-all",
          html: problemCard({
            icon: "shield",
            title: escapeHtml(t("mobile.problem.blocksAllTitle")),
            body: I18n.html("mobile.problem.blocksAll_html"),
          }),
        };
      case "public_network": {
        if (m.notHome) {
          return {
            key: "not-home",
            html: problemCard({
              icon: "lock",
              title: escapeHtml(t("mobile.problem.notHomeTitle")),
              body: I18n.html("mobile.problem.notHome_html"),
              actions: `<button class="btn btn-primary" type="button" data-action="use-anywhere">${iconSvg("globe")}<span>${escapeHtml(t("mobile.problem.useAnywhere"))}</span></button>
                        <button class="btn btn-plain" type="button" data-action="back-to-home">${escapeHtml(t("common.goBack"))}</button>`,
            }),
          };
        }
        const title = wifiName
          ? escapeHtml(t("mobile.problem.isHomeWifiNamed", { name: info.lan.network_name }))
          : escapeHtml(t("mobile.problem.isHomeWifi"));
        const actions = !info.on_this_computer || !info.can_fix || busy
          ? ""
          : `<button class="btn btn-primary" type="button" data-action="allow-home">${iconSvg("check")}<span>${escapeHtml(t(retryLabel ? "mobile.problem.yesTryAgain" : "mobile.problem.yesHome"))}</span></button>
             <button class="btn btn-gray" type="button" data-action="not-home">${escapeHtml(t("common.no"))}</button>`;
        return {
          key: `public-${fix.phase}-${info.on_this_computer}-${Boolean(info.can_fix)}`,
          html: problemCard({
            icon: "wifi",
            title,
            body: escapeHtml(t("mobile.problem.publicNetwork")),
            note: info.on_this_computer ? fixNote(fix.phase) + failNote + otherNote : otherComputerNote(),
            actions,
          }),
        };
      }
      case "firewall": {
        const actions = !info.on_this_computer || !info.can_fix || busy
          ? ""
          : `<button class="btn btn-primary" type="button" data-action="allow">${iconSvg("shield")}<span>${escapeHtml(retryLabel || t("mobile.problem.allowPhone"))}</span></button>
             <button class="btn btn-plain" type="button" data-action="show-code">${escapeHtml(t("mobile.problem.showCodeAnyway"))}</button>`;
        return {
          key: `firewall-${fix.phase}-${info.on_this_computer}-${Boolean(info.can_fix)}`,
          html: problemCard({
            icon: "shield",
            title: escapeHtml(t("mobile.problem.firewallTitle")),
            body: info.on_this_computer
              ? I18n.html("mobile.problem.firewall_html")
              : escapeHtml(t("mobile.problem.firewallOtherComputer")),
            note: info.on_this_computer ? fixNote(fix.phase) + failNote + otherNote : otherComputerNote(),
            actions,
          }),
        };
      }
      default:
        return null;
    }
  }

  function renderHome(info) {
    el("homeChecking").classList.toggle("hidden", !info.checking);
    const box = el("homeProblem");
    const steps = el("homeSteps");
    const extras = el("homeExtras");

    if (info.checking) {
      box.classList.add("hidden");
      steps.classList.add("hidden");
      extras.classList.add("hidden");
      return;
    }

    // After "Allow My Phone" worked, say so (until this window is closed).
    if (m.fixStartedHere && !info.problem && info.fix?.phase === "done") m.fixSucceeded = true;

    let problem = homeProblem(info);
    if (!problem && m.fixSucceeded) {
      problem = {
        key: "fixed",
        success: true,
        html: problemCard({ icon: "check", title: escapeHtml(t("mobile.fix.doneTitle")), body: escapeHtml(t("mobile.fix.doneBody")) }),
      };
    }
    const blocking = problem && !problem.success && !(info.problem === "firewall" && m.showCodeAnyway);
    if (problem) {
      box.classList.remove("hidden");
      box.classList.toggle("is-success", Boolean(problem.success));
      patch(box, problem.key, problem.html);
    } else {
      box.classList.add("hidden");
      box.dataset.key = "";
    }

    const showSteps = Boolean(info.lan) && !blocking;
    steps.classList.toggle("hidden", !showSteps);
    extras.classList.toggle("hidden", !showSteps);
    if (!showSteps) return;

    const lan = info.lan;
    const chip = el("homeWifiChip");
    if (lan.network_name && lan.wireless !== false) {
      el("homeWifiText").textContent = t("mobile.home.sameWifiNamed");
      el("homeWifiName").textContent = lan.network_name;
      chip.classList.remove("hidden");
    } else if (lan.wireless === false) {
      el("homeWifiText").textContent = t("mobile.home.cable");
      chip.classList.add("hidden");
    } else {
      el("homeWifiText").textContent = t("mobile.home.sameWifi");
      chip.classList.add("hidden");
    }

    setQr(el("homeQr"), el("homeQrCard"), "lan", lan.url);
    if (el("homeUrl").textContent !== lan.url) el("homeUrl").textContent = lan.url;
    el("copyHomeUrlBtn").dataset.copy = lan.url;
    renderLiveStatus(el("homeStatus"), recentDevice(info, "wifi"), "wifi");
    renderHomeTips(info);
  }

  function renderHomeTips(info) {
    const list = el("homeTips");
    list.querySelectorAll("[data-extra]").forEach((n) => n.remove());
    const extra = [];
    const others = info.firewall?.other_firewalls || [];
    if (others.length) {
      extra.push(escapeHtml(t("mobile.home.tipOtherFirewall", { names: I18n.formatList(others) })));
    }
    if (info.platform === "darwin") {
      extra.push(I18n.html("mobile.home.tipMac_html"));
    }
    for (const html of extra) {
      const li = document.createElement("li");
      li.dataset.extra = "1";
      li.innerHTML = html;
      list.appendChild(li);
    }
  }

  /* ---------- "Anywhere" (Tailscale) ---------- */

  function installStep(ts) {
    const install = ts.install || { phase: "idle" };
    if (INSTALL_BUSY.includes(install.phase)) {
      const labels = {
        preparing: t("mobile.ts.preparing"),
        downloading: t("mobile.ts.downloading", { percent: I18n.formatNumber((install.percent || 0) / 100, { style: "percent" }) }),
        verifying: t("mobile.ts.verifying"),
        installing: t("mobile.ts.installing"),
      };
      if (install.phase === "waiting_for_permission") {
        return { key: "install-permission", state: "current", html: fixNote("waiting_for_permission") };
      }
      const determinate = install.phase === "downloading";
      return {
        key: `install-progress-${determinate}`,
        state: "current",
        html: `<div class="progress">
                 <div class="progress-label"><span class="ts-progress-text"></span></div>
                 <div class="progress-bar${determinate ? "" : " is-indeterminate"}"><span></span></div>
               </div>`,
        update(container) {
          container.querySelector(".ts-progress-text").textContent = labels[install.phase];
          if (determinate) container.querySelector(".progress-bar span").style.width = `${install.percent || 0}%`;
        },
      };
    }
    if (ts.installed) {
      return { key: "install-done", state: "done", html: `<span class="done-line">${iconSvg("check")}<span>${escapeHtml(t("mobile.ts.installed"))}</span></span>` };
    }
    if (!ts.can_install) {
      return {
        key: "install-download",
        state: "current",
        html: `<p>${escapeHtml(t("mobile.ts.downloadManually"))}</p>
               <a class="btn btn-primary" href="${escapeHtml(ts.links.download)}" target="_blank" rel="noopener noreferrer">${iconSvg("download")}<span>${escapeHtml(t("mobile.ts.download"))}</span></a>`,
      };
    }
    const failed = install.phase === "failed" || install.phase === "cancelled";
    return {
      key: `install-idle-${install.phase}`,
      state: "current",
      html: `${failed && install.message ? `<div class="problem-note">${iconSvg("info")}<span>${escapeHtml(stateMessage(install))}</span></div>` : ""}
             <p>${I18n.html("mobile.ts.installIntro_html")}</p>
             <button class="btn btn-primary" type="button" data-action="install">${iconSvg("download")}<span>${escapeHtml(t(failed ? "common.tryAgain" : "mobile.ts.install"))}</span></button>`,
    };
  }

  function signInStep(ts) {
    if (!ts.installed) return { key: "signin-wait", state: "upcoming", html: "" };
    if (ts.state === "Running") {
      const done = ts.account ? t("mobile.ts.signedInAs", { account: ts.account }) : t("mobile.ts.signedIn");
      return { key: `signin-done-${ts.account}`, state: "done", html: `<span class="done-line">${iconSvg("check")}<span>${escapeHtml(done)}</span></span>` };
    }
    const tsText = typeof m.tsMessage === "function" ? m.tsMessage() : m.tsMessage;
    const message = tsText ? `<div class="problem-note">${iconSvg("info")}<span>${escapeHtml(tsText)}</span></div>` : "";
    if (m.signInUrl) {
      return {
        key: `signin-pending-${m.signInUrl}-${tsText}`,
        state: "current",
        html: `<div class="problem-note"><span class="spinner small" aria-hidden="true"></span><span>${escapeHtml(t("mobile.ts.finishSignIn"))}</span></div>
               <a class="btn btn-plain btn-sm" href="${escapeHtml(m.signInUrl)}" target="_blank" rel="noopener noreferrer">${iconSvg("external")}<span>${escapeHtml(t("mobile.ts.openSignInAgain"))}</span></a>`,
      };
    }
    const turnOn = ts.state === "Stopped";
    return {
      key: `signin-${ts.state}-${tsText}`,
      state: "current",
      html: `${message}
             <p>${turnOn ? escapeHtml(t("mobile.ts.switchedOff")) : I18n.html("mobile.ts.signInIntro_html")}</p>
             <button class="btn btn-primary" type="button" data-action="sign-in">${iconSvg(turnOn ? "check" : "person")}<span>${escapeHtml(t(turnOn ? "mobile.ts.turnOn" : "mobile.ts.signIn"))}</span></button>`,
    };
  }

  function phoneStep(ts) {
    if (ts.state !== "Running") return { key: "phone-wait", state: "upcoming", html: "" };
    const online = (ts.phones || []).find((p) => p.online);
    if (online) {
      return {
        key: `phone-done-${online.name}`,
        state: "done",
        html: `<span class="done-line">${iconSvg("check")}<span>${escapeHtml(t("mobile.ts.phoneOnline", { name: online.name }))}</span></span>`,
      };
    }
    const android = m.store === "android";
    return {
      key: `phone-${m.store}-${ts.account}`,
      state: "current",
      html: `<div class="segmented store-switch" role="tablist" aria-label="${escapeHtml(t("mobile.ts.yourPhone"))}" data-index="${android ? 1 : 0}">
               <span class="segmented-thumb" aria-hidden="true"></span>
               <button type="button" role="tab" aria-selected="${m.store === "ios"}" data-action="store-ios" lang="en">iPhone</button>
               <button type="button" role="tab" aria-selected="${android}" data-action="store-android" lang="en">Android</button>
             </div>
             <div class="store-layout">
               <div class="qr-card ts-store-card"><img class="ts-store-qr" alt="${escapeHtml(t(android ? "mobile.ts.storeQrAltAndroid" : "mobile.ts.storeQrAltIos"))}" width="150" height="150" /></div>
               <ol class="store-steps">
                 <li>${I18n.html(android ? "mobile.ts.storeStep1Android_html" : "mobile.ts.storeStep1Ios_html")}</li>
                 <li>${I18n.html("mobile.ts.storeStep2_html")}</li>
                 <li>${I18n.html("mobile.ts.storeStep3_html")}</li>
                 <li>${ts.account ? I18n.html("mobile.ts.storeStep4Account_html", { account: ts.account }) : escapeHtml(t("mobile.ts.storeStep4"))}</li>
               </ol>
             </div>`,
      update(container) {
        const target = m.store === "android" ? "android-app" : "ios-app";
        setQr(container.querySelector(".ts-store-qr"), container.querySelector(".ts-store-card"), target, target);
      },
    };
  }

  function openStep(ts, info) {
    if (ts.state !== "Running" || !ts.url) return { key: "open-wait", state: "upcoming", html: "" };
    const device = recentDevice(info, "tailscale");
    return {
      key: `open-${ts.url}`,
      state: device ? "done" : "current",
      html: `<div class="qr-layout">
               <div class="qr-card ts-open-card"><img class="ts-open-qr" alt="${escapeHtml(t("mobile.ts.openQrAlt"))}" width="196" height="196" /></div>
               <div class="qr-side">
                 <p class="with-icon">${iconSvg("camera")}<span>${I18n.html("mobile.ts.openTip_html")}</span></p>
                 <div class="address-box">
                   <span class="address-label">${escapeHtml(t("mobile.ts.typeAddress"))}</span>
                   <div class="address-row">
                     <code class="address" dir="ltr">${escapeHtml(ts.url)}</code>
                     <button class="btn btn-gray btn-sm" type="button" data-copy="${escapeHtml(ts.url)}">${iconSvg("copy")}<span>${escapeHtml(t("common.copy"))}</span></button>
                   </div>
                 </div>
                 <div class="live-status ts-live" role="status" aria-live="polite"><span class="live-dot" aria-hidden="true"></span><span class="live-text">${escapeHtml(t("mobile.waiting"))}</span></div>
               </div>
             </div>`,
      update(container) {
        setQr(container.querySelector(".ts-open-qr"), container.querySelector(".ts-open-card"), "tailscale", ts.url);
        renderLiveStatus(container.querySelector(".ts-live"), device, "tailscale");
      },
    };
  }

  function renderStep(stepId, spec) {
    const step = el(stepId);
    setStepState(step, spec.state);
    const container = step.querySelector(".step-content");
    patch(container, spec.key, spec.html);
    spec.update?.(container);
  }

  function renderAway(info, ts) {
    const problemBox = el("awayProblem");
    const steps = el("awaySteps");
    if (!info.on_this_computer) {
      steps.classList.add("hidden");
      problemBox.classList.remove("hidden");
      patch(problemBox, "away-other", problemCard({
        icon: "info",
        title: escapeHtml(t("mobile.away.otherComputerTitle")),
        body: I18n.html("mobile.away.otherComputer_html"),
      }));
      return;
    }
    if (!ts) return;
    steps.classList.remove("hidden");

    // Tailscale's network counts as Private, so the home firewall rule covers it too.
    const fix = info.fix || { phase: "idle" };
    const blocked = info.platform === "win32" && ts.state === "Running" && ["blocked", "not_allowed"].includes(info.firewall?.private_state);
    if (blocked) {
      const busy = FIX_BUSY.includes(fix.phase);
      problemBox.classList.remove("hidden");
      patch(problemBox, `away-firewall-${fix.phase}`, problemCard({
        icon: "shield",
        title: escapeHtml(t("mobile.problem.firewallTitle")),
        body: I18n.html("mobile.problem.firewall_html"),
        note: fixNote(fix.phase) + ((fix.phase === "cancelled" || fix.phase === "failed") && fix.message ? `<div class="problem-note">${iconSvg("info")}<span>${escapeHtml(stateMessage(fix))}</span></div>` : ""),
        actions: busy ? "" : `<button class="btn btn-primary" type="button" data-action="allow-tailscale">${iconSvg("shield")}<span>${escapeHtml(t("mobile.problem.allowPhone"))}</span></button>`,
      }));
    } else {
      problemBox.classList.add("hidden");
      problemBox.dataset.key = "";
    }

    renderStep("tsStepInstall", installStep(ts));
    renderStep("tsStepSignIn", signInStep(ts));
    renderStep("tsStepPhone", phoneStep(ts));
    renderStep("tsStepOpen", openStep(ts, info));
    if (ts.state === "Running") m.signInUrl = null;
  }

  /* ---------- polling ---------- */

  function busy() {
    const install = m.ts?.install?.phase;
    return FIX_BUSY.includes(m.info?.fix?.phase) || INSTALL_BUSY.includes(install) || Boolean(m.signInUrl);
  }

  async function refresh() {
    clearTimeout(m.timer);
    if (!m.open) return;
    const id = ++m.requestId;
    try {
      const info = await apiFetch("/api/mobile/info");
      if (id !== m.requestId || !m.open) return;
      m.info = info;
      renderHome(info);
      if (m.tab === "away") {
        if (info.on_this_computer) {
          const ts = await apiFetch("/api/mobile/tailscale");
          if (id !== m.requestId || !m.open) return;
          m.ts = ts;
        }
        renderAway(info, m.ts);
      }
    } catch (err) {
      if (id !== m.requestId) return;
      showToast(err.message);
    }
    if (m.open) m.timer = setTimeout(refresh, busy() ? BUSY_POLL_MS : POLL_MS);
  }

  /* ---------- actions ---------- */

  async function allowPhones(btn, body) {
    setButtonLoading(btn, true, t("mobile.fix.askingWindows"));
    m.fixStartedHere = true;
    m.fixSucceeded = false;
    try {
      await apiFetch("/api/mobile/allow-phones", { method: "POST", body: JSON.stringify(body) });
    } catch (err) {
      showToast(err.message);
    } finally {
      setButtonLoading(btn, false);
      refresh();
    }
  }

  async function installTailscale(btn) {
    setButtonLoading(btn, true, t("common.starting"));
    try {
      const res = await apiFetch("/api/mobile/tailscale/install", { method: "POST" });
      if (m.ts) m.ts.install = res.install;
    } catch (err) {
      showToast(err.message);
    } finally {
      setButtonLoading(btn, false);
      refresh();
    }
  }

  async function signIn(btn) {
    // Open the tab now, while the click still counts, so the browser doesn't block it.
    let popup = null;
    try {
      popup = window.open("", "_blank");
      if (popup) {
        popup.opener = null;
        popup.document.title = t("mobile.ts.signInTabTitle");
        popup.document.documentElement.lang = I18n.locale;
        popup.document.body.style.cssText = "font: 17px -apple-system, 'Segoe UI', 'Nirmala UI', sans-serif; padding: 48px; color: #6e6e73;";
        popup.document.body.textContent = t("mobile.ts.openingSignIn");
      }
    } catch {
      // Some browsers don't allow writing to the new tab; it still navigates below.
    }
    setButtonLoading(btn, true, t("common.opening"));
    m.tsMessage = "";
    try {
      const res = await apiFetch("/api/mobile/tailscale/connect", { method: "POST" });
      if (res.auth_url) {
        m.signInUrl = res.auth_url;
        if (popup && !popup.closed) popup.location.href = res.auth_url;
        else window.open(res.auth_url, "_blank", "noopener");
      } else {
        popup?.close();
        m.tsMessage = res.message ? () => serverText(res.message_code, res.message) : "";
        if (res.state === "Running") showToast(t("mobile.ts.isOn"));
      }
    } catch (err) {
      popup?.close();
      m.tsMessage = errorText(err);
    } finally {
      setButtonLoading(btn, false);
      refresh();
    }
  }

  el("mobileSheet").addEventListener("click", async (e) => {
    if (e.target === el("mobileSheet")) {
      closeMobileSheet();
      return;
    }
    const copyBtn = e.target.closest("[data-copy]");
    if (copyBtn) {
      try {
        await copyToClipboard(copyBtn.dataset.copy);
        showToast(t("mobile.addressCopied"));
      } catch {
        showToast(t("mobile.copyManually"));
      }
      return;
    }
    const btn = e.target.closest("[data-action]");
    if (!btn) return;
    switch (btn.dataset.action) {
      case "allow":
        allowPhones(btn, {});
        break;
      case "allow-home":
        allowPhones(btn, { home_network: true });
        break;
      case "allow-tailscale":
        allowPhones(btn, { tailscale_only: true });
        break;
      case "not-home":
        m.notHome = true;
        if (m.info) renderHome(m.info);
        break;
      case "back-to-home":
        m.notHome = false;
        if (m.info) renderHome(m.info);
        break;
      case "use-anywhere":
        selectTab("away", false);
        break;
      case "show-code":
        m.showCodeAnyway = true;
        if (m.info) renderHome(m.info);
        break;
      case "install":
        installTailscale(btn);
        break;
      case "sign-in":
        signIn(btn);
        break;
      case "store-ios":
      case "store-android":
        m.store = btn.dataset.action === "store-android" ? "android" : "ios";
        if (m.info && m.ts) renderAway(m.info, m.ts);
        break;
      default:
        break;
    }
  });

  /* ---------- tabs ---------- */

  function selectTab(tab, focus) {
    m.tab = tab;
    const isHome = tab === "home";
    tabs.dataset.index = isHome ? "0" : "1";
    for (const btn of tabs.querySelectorAll('[role="tab"]')) {
      const selected = btn.dataset.tab === tab;
      btn.setAttribute("aria-selected", String(selected));
      btn.tabIndex = selected ? 0 : -1;
      if (selected && focus) btn.focus();
    }
    const home = el("mobilePanelHome");
    const away = el("mobilePanelAway");
    const shown = isHome ? home : away;
    home.hidden = !isHome;
    away.hidden = isHome;
    shown.classList.remove("panel-enter");
    void shown.offsetWidth;
    shown.classList.add("panel-enter");
    if (!isHome && m.info) renderAway(m.info, m.ts);
    if (m.open) refresh();
  }

  tabs.addEventListener("click", (e) => {
    const btn = e.target.closest('[role="tab"]');
    if (btn && btn.dataset.tab !== m.tab) selectTab(btn.dataset.tab, false);
  });

  tabs.addEventListener("keydown", (e) => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) return;
    e.preventDefault();
    const next = e.key === "Home" ? "home" : e.key === "End" ? "away" : m.tab === "home" ? "away" : "home";
    selectTab(next, true);
  });

  /* ---------- open and close ---------- */

  function openMobileSheet() {
    try {
      localStorage.setItem(SEEN_KEY, "1");
    } catch {
      // ignore
    }
    mobileBtn.classList.add("seen");
    m.open = true;
    m.showCodeAnyway = false;
    m.notHome = false;
    if (!FIX_BUSY.includes(m.info?.fix?.phase)) {
      m.fixStartedHere = false;
      m.fixSucceeded = false;
    }
    openSheet("mobileSheet");
    refresh();
  }

  function closeMobileSheet() {
    m.open = false;
    m.requestId += 1;
    clearTimeout(m.timer);
    closeSheet("mobileSheet");
  }

  mobileBtn.addEventListener("click", openMobileSheet);
  window.openMobileSheet = openMobileSheet; // also opened from Settings > Watch on Phone
  el("closeMobileBtn").addEventListener("click", closeMobileSheet);
  sheetCloseHandlers.mobileSheet = closeMobileSheet;
  enableSheetDrag("mobileSheet");

  // Start the network check early on computers, so the window is ready when it opens.
  if (window.matchMedia("(hover: hover) and (pointer: fine)").matches) {
    setTimeout(() => apiFetch("/api/mobile/info").catch(() => {}), 1500);
  }
})();
