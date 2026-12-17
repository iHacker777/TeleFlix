/* "Watch on your phone": the Mobile button and its window.
   Uses helpers from app.js: el, apiFetch, showToast, setButtonLoading, copyToClipboard,
   openSheet, closeSheet, sheetCloseHandlers, enableSheetDrag, escapeHtml, iconSvg, animateIn. */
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

  // Replace a container's content only when its structure changes, so animations and focus survive polling.
  function patch(container, key, html) {
    if (container.dataset.key === key) return false;
    container.dataset.key = key;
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
        card.insertAdjacentHTML("beforeend", '<span class="qr-fallback">The QR code isn\'t available. Type the address instead.</span>');
      }
    };
    img.src = src;
  }

  function recentDevice(info, via) {
    return (info?.devices || []).find((d) => d.via === via && d.seconds_ago <= CONNECTED_WITHIN_SECONDS) || null;
  }

  const FRIENDLY_DEVICES = {
    iPhone: "Your iPhone",
    iPad: "Your iPad",
    "Mac or iPad": "Your iPad or Mac",
    "Android phone": "Your Android phone",
    "Android tablet": "Your Android tablet",
    TV: "Your TV",
    "Windows PC": "A Windows PC",
    Chromebook: "A Chromebook",
    Computer: "A computer",
    VLC: "VLC",
  };

  function renderLiveStatus(node, device, via) {
    const textNode = node.querySelector(".live-text");
    const connected = Boolean(device);
    const who = connected ? FRIENDLY_DEVICES[device.device] || "Your phone" : "";
    const text = connected
      ? `${who} is connected${via === "tailscale" ? " through Tailscale" : ""}`
      : "Waiting for your phone…";
    if (textNode.textContent !== text) textNode.textContent = text;
    if (connected !== node.classList.contains("is-connected")) {
      node.classList.toggle("is-connected", connected);
      if (connected && m.open && !m.connected[via]) showToast(`${text}!`);
    }
    m.connected[via] = connected;
  }

  function fixNote(phase) {
    if (phase === "waiting_for_permission") {
      return `<div class="problem-note">${iconSvg("shield")}<span><strong>Click Yes</strong> in the Windows window that just opened.<br><span class="small muted">Don't see it? Click the flashing shield icon in the taskbar at the bottom of your screen.</span></span></div>`;
    }
    if (phase === "working") {
      return '<div class="problem-note"><span class="spinner small" aria-hidden="true"></span><span>Changing the setting…</span></div>';
    }
    if (phase === "rechecking") {
      return '<div class="problem-note"><span class="spinner small" aria-hidden="true"></span><span>Done. Checking again…</span></div>';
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

  const OTHER_COMPUTER_NOTE = `<div class="problem-note">${iconSvg("info")}<span>To fix this, open TeleFlix on the computer where it's installed and click <strong>Mobile</strong>.</span></div>`;

  /* ---------- "At home" ---------- */

  function homeProblem(info) {
    const fix = info.fix || { phase: "idle" };
    const busy = FIX_BUSY.includes(fix.phase);
    const wifiName = info.lan?.network_name ? escapeHtml(info.lan.network_name) : "";
    const retryLabel = fix.phase === "cancelled" || fix.phase === "failed" ? "Try Again" : null;
    const failNote = (fix.phase === "cancelled" || fix.phase === "failed") && fix.message
      ? `<div class="problem-note">${iconSvg("info")}<span>${escapeHtml(fix.message)}</span></div>`
      : "";
    const stillBlocked = fix.phase === "done" && m.fixStartedHere;
    const others = info.firewall?.other_firewalls || [];
    const otherNote = stillBlocked
      ? `<div class="problem-note">${iconSvg("info")}<span>TeleFlix changed the setting, but your phone still can't connect.${
          others.length ? ` ${escapeHtml(others.join(", "))} may be blocking it: allow TeleFlix (Python) there.` : ""
        }</span></div>`
      : "";

    switch (info.problem) {
      case "this_computer_only":
        return {
          key: "local-only",
          html: problemCard({
            icon: "lock",
            title: "TeleFlix is set to work only on this computer",
            body: "To let your phone in: open the TeleFlix folder, open the file named <strong>.env</strong> with Notepad, change <strong>HOST=127.0.0.1</strong> to <strong>HOST=0.0.0.0</strong>, save it, then close TeleFlix and open it again.",
          }),
        };
      case "no_network":
        return {
          key: "no-network",
          html: problemCard({
            icon: "wifi",
            title: "This computer isn't connected to Wi-Fi",
            body: "Connect it to your home Wi-Fi: click the Wi-Fi icon near the clock and choose your network. This window updates by itself.",
          }),
        };
      case "blocks_all":
        return {
          key: "blocks-all",
          html: problemCard({
            icon: "shield",
            title: "Windows is blocking all incoming connections",
            body: "Open <strong>Windows Security</strong>, click <strong>Firewall &amp; network protection</strong>, then <strong>Private network</strong>, and turn off the box under <strong>Incoming connections</strong>. This window updates by itself.",
          }),
        };
      case "public_network": {
        if (m.notHome) {
          return {
            key: "not-home",
            html: problemCard({
              icon: "lock",
              title: "Phones can only connect on your home Wi-Fi",
              body: "On public Wi-Fi, strangers could reach this computer, so TeleFlix keeps it hidden. Use <strong>Anywhere</strong> instead. It works on any Wi-Fi.",
              actions: `<button class="btn btn-primary" type="button" data-action="use-anywhere">${iconSvg("globe")}<span>Use Anywhere</span></button>
                        <button class="btn btn-plain" type="button" data-action="back-to-home">Go Back</button>`,
            }),
          };
        }
        const title = wifiName ? `Is “${wifiName}” your home Wi-Fi?` : "Is this your home Wi-Fi?";
        const actions = !info.on_this_computer || !info.can_fix || busy
          ? ""
          : `<button class="btn btn-primary" type="button" data-action="allow-home">${iconSvg("check")}<span>${retryLabel ? "Yes, Try Again" : "Yes, It's My Home Wi-Fi"}</span></button>
             <button class="btn btn-gray" type="button" data-action="not-home">No</button>`;
        return {
          key: `public-${fix.phase}-${info.on_this_computer}-${Boolean(info.can_fix)}`,
          html: problemCard({
            icon: "wifi",
            title,
            body: "Windows treats this Wi-Fi as public, like a café's, so it hides this computer from your phone. If it's your home Wi-Fi, TeleFlix can fix that for you.",
            note: info.on_this_computer ? fixNote(fix.phase) + failNote + otherNote : OTHER_COMPUTER_NOTE,
            actions,
          }),
        };
      }
      case "firewall": {
        const actions = !info.on_this_computer || !info.can_fix || busy
          ? ""
          : `<button class="btn btn-primary" type="button" data-action="allow">${iconSvg("shield")}<span>${retryLabel || "Allow My Phone"}</span></button>
             <button class="btn btn-plain" type="button" data-action="show-code">Show the code anyway</button>`;
        return {
          key: `firewall-${fix.phase}-${info.on_this_computer}-${Boolean(info.can_fix)}`,
          html: problemCard({
            icon: "shield",
            title: "Windows Firewall is blocking your phone",
            body: info.on_this_computer
              ? "Click <strong>Allow My Phone</strong>. When Windows asks “Do you want to allow this app to make changes to your device?”, click <strong>Yes</strong>."
              : "Windows on the TeleFlix computer doesn't let phones connect yet.",
            note: info.on_this_computer ? fixNote(fix.phase) + failNote + otherNote : OTHER_COMPUTER_NOTE,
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
        html: problemCard({ icon: "check", title: "Done! Your phone can connect now.", body: "Follow the steps below." }),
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
      el("homeWifiText").textContent = "Your phone must use the same Wi-Fi as this computer:";
      el("homeWifiName").textContent = lan.network_name;
      chip.classList.remove("hidden");
    } else if (lan.wireless === false) {
      el("homeWifiText").textContent = "This computer is plugged in with a cable. Connect your phone to the Wi-Fi of the same router.";
      chip.classList.add("hidden");
    } else {
      el("homeWifiText").textContent = "Your phone must use the same Wi-Fi as this computer.";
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
      extra.push(`${escapeHtml(others.join(", "))} on this computer has its own firewall. If your phone can't connect, allow TeleFlix (Python) in it.`);
    }
    if (info.platform === "darwin") {
      extra.push("On a Mac, if you're asked whether Python may accept incoming network connections, click <strong>Allow</strong>.");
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
        preparing: "Getting ready…",
        downloading: `Downloading Tailscale… ${install.percent || 0}%`,
        verifying: "Checking that the download is genuine…",
        installing: "Installing… This takes about a minute.",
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
      return { key: "install-done", state: "done", html: `<span class="done-line">${iconSvg("check")}<span>Installed</span></span>` };
    }
    if (!ts.can_install) {
      return {
        key: "install-download",
        state: "current",
        html: `<p>Download it from the Tailscale website and install it, then come back here.</p>
               <a class="btn btn-primary" href="${escapeHtml(ts.links.download)}" target="_blank" rel="noopener noreferrer">${iconSvg("download")}<span>Download Tailscale</span></a>`,
      };
    }
    const failed = install.phase === "failed" || install.phase === "cancelled";
    return {
      key: `install-idle-${install.phase}`,
      state: "current",
      html: `${failed && install.message ? `<div class="problem-note">${iconSvg("info")}<span>${escapeHtml(install.message)}</span></div>` : ""}
             <p>It's free. TeleFlix downloads the official installer and checks it. When Windows asks for permission, click <strong>Yes</strong>.</p>
             <button class="btn btn-primary" type="button" data-action="install">${iconSvg("download")}<span>${failed ? "Try Again" : "Install Tailscale"}</span></button>`,
    };
  }

  function signInStep(ts) {
    if (!ts.installed) return { key: "signin-wait", state: "upcoming", html: "" };
    if (ts.state === "Running") {
      const who = ts.account ? ` as ${escapeHtml(ts.account)}` : "";
      return { key: `signin-done-${ts.account}`, state: "done", html: `<span class="done-line">${iconSvg("check")}<span>Signed in${who}</span></span>` };
    }
    const message = m.tsMessage ? `<div class="problem-note">${iconSvg("info")}<span>${escapeHtml(m.tsMessage)}</span></div>` : "";
    if (m.signInUrl) {
      return {
        key: `signin-pending-${m.signInUrl}-${m.tsMessage}`,
        state: "current",
        html: `<div class="problem-note"><span class="spinner small" aria-hidden="true"></span><span>Finish signing in on the page that opened in your browser, then come back here.</span></div>
               <a class="btn btn-plain btn-sm" href="${escapeHtml(m.signInUrl)}" target="_blank" rel="noopener noreferrer">${iconSvg("external")}<span>Open the sign-in page again</span></a>`,
      };
    }
    const turnOn = ts.state === "Stopped";
    return {
      key: `signin-${ts.state}-${m.tsMessage}`,
      state: "current",
      html: `${message}
             <p>${turnOn
               ? "Tailscale is switched off. Turn it on to continue."
               : "A sign-in page opens in your browser. Use Google, Microsoft, Apple or GitHub, any account you like. <strong>Remember which one</strong>: your phone needs the same."}</p>
             <button class="btn btn-primary" type="button" data-action="sign-in">${iconSvg(turnOn ? "check" : "person")}<span>${turnOn ? "Turn On Tailscale" : "Sign In to Tailscale"}</span></button>`,
    };
  }

  function phoneStep(ts) {
    if (ts.state !== "Running") return { key: "phone-wait", state: "upcoming", html: "" };
    const online = (ts.phones || []).find((p) => p.online);
    if (online) {
      return {
        key: `phone-done-${online.name}`,
        state: "done",
        html: `<span class="done-line">${iconSvg("check")}<span>${escapeHtml(online.name)} is on Tailscale</span></span>`,
      };
    }
    const account = ts.account ? `<strong>${escapeHtml(ts.account)}</strong>` : "the same account";
    const store = m.store === "android" ? "Google Play" : "the App Store";
    return {
      key: `phone-${m.store}-${ts.account}`,
      state: "current",
      html: `<div class="segmented store-switch" role="tablist" aria-label="Your phone" data-index="${m.store === "android" ? 1 : 0}">
               <span class="segmented-thumb" aria-hidden="true"></span>
               <button type="button" role="tab" aria-selected="${m.store === "ios"}" data-action="store-ios">iPhone</button>
               <button type="button" role="tab" aria-selected="${m.store === "android"}" data-action="store-android">Android</button>
             </div>
             <div class="store-layout">
               <div class="qr-card ts-store-card"><img class="ts-store-qr" alt="QR code for the Tailscale app in ${store}" width="150" height="150" /></div>
               <ol class="store-steps">
                 <li>Scan the code with your phone's camera to get the free <strong>Tailscale</strong> app from ${store}.</li>
                 <li>Open it and tap <strong>Get Started</strong>.</li>
                 <li>When your phone asks, allow the <strong>VPN</strong>. That's how Tailscale connects.</li>
                 <li>Sign in with ${account}.</li>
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
               <div class="qr-card ts-open-card"><img class="ts-open-qr" alt="QR code that opens TeleFlix on your phone through Tailscale" width="196" height="196" /></div>
               <div class="qr-side">
                 <p class="with-icon">${iconSvg("camera")}<span>Turn Tailscale on in its app on your phone. Then scan this code with the <strong>Camera</strong> app and tap the link. It works on any Wi-Fi, and on mobile data.</span></p>
                 <div class="address-box">
                   <span class="address-label">Or type this into Safari or Chrome on your phone:</span>
                   <div class="address-row">
                     <code class="address">${escapeHtml(ts.url)}</code>
                     <button class="btn btn-gray btn-sm" type="button" data-copy="${escapeHtml(ts.url)}">${iconSvg("copy")}<span>Copy</span></button>
                   </div>
                 </div>
                 <div class="live-status ts-live" role="status" aria-live="polite"><span class="live-dot" aria-hidden="true"></span><span class="live-text">Waiting for your phone…</span></div>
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
        title: "Set this up on the TeleFlix computer",
        body: "Open TeleFlix on the computer where it's installed, click <strong>Mobile</strong>, then <strong>Anywhere</strong>.",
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
        title: "Windows Firewall is blocking your phone",
        body: "Click <strong>Allow My Phone</strong>. When Windows asks “Do you want to allow this app to make changes to your device?”, click <strong>Yes</strong>.",
        note: fixNote(fix.phase) + ((fix.phase === "cancelled" || fix.phase === "failed") && fix.message ? `<div class="problem-note">${iconSvg("info")}<span>${escapeHtml(fix.message)}</span></div>` : ""),
        actions: busy ? "" : `<button class="btn btn-primary" type="button" data-action="allow-tailscale">${iconSvg("shield")}<span>Allow My Phone</span></button>`,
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
    setButtonLoading(btn, true, "Asking Windows…");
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
    setButtonLoading(btn, true, "Starting…");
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
        popup.document.title = "Tailscale sign-in";
        popup.document.body.style.cssText = "font: 17px -apple-system, 'Segoe UI', sans-serif; padding: 48px; color: #6e6e73;";
        popup.document.body.textContent = "Opening the Tailscale sign-in page…";
      }
    } catch {
      // Some browsers don't allow writing to the new tab; it still navigates below.
    }
    setButtonLoading(btn, true, "Opening…");
    m.tsMessage = "";
    try {
      const res = await apiFetch("/api/mobile/tailscale/connect", { method: "POST" });
      if (res.auth_url) {
        m.signInUrl = res.auth_url;
        if (popup && !popup.closed) popup.location.href = res.auth_url;
        else window.open(res.auth_url, "_blank", "noopener");
      } else {
        popup?.close();
        m.tsMessage = res.message || "";
        if (res.state === "Running") showToast("Tailscale is on.");
      }
    } catch (err) {
      popup?.close();
      m.tsMessage = err.message;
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
        showToast("Address copied");
      } catch {
        showToast("Select the address and copy it.");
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
  el("closeMobileBtn").addEventListener("click", closeMobileSheet);
  sheetCloseHandlers.mobileSheet = closeMobileSheet;
  enableSheetDrag("mobileSheet");

  // Start the network check early on computers, so the window is ready when it opens.
  if (window.matchMedia("(hover: hover) and (pointer: fine)").matches) {
    setTimeout(() => apiFetch("/api/mobile/info").catch(() => {}), 1500);
  }
})();
