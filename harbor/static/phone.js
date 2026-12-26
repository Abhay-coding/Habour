// Pairing a phone, then offering the app that fits it.
const iphone =
  /iPhone|iPad|iPod/.test(navigator.userAgent) ||
  (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const android = /Android/.test(navigator.userAgent);
const standalone =
  navigator.standalone === true ||
  matchMedia("(display-mode: standalone)").matches;

// iPhones ignore the page address when a manifest is present, and the address
// carries the pairing to the home screen icon. Other browsers need the manifest.
if (!iphone) {
  const link = document.createElement("link");
  link.rel = "manifest";
  link.href = "/static/manifest.json";
  document.head.append(link);
}

function networkStep(image) {
  dialog(
    "Connect your phone first",
    "<p>Your phone reaches Harbor through Tailscale, a free private network. If the phone already uses it, continue.</p>" +
      '<ol class="steps"><li>Scan this code to get Tailscale.</li><li>Sign in with the same account as this server.</li><li>Leave Tailscale switched on.</li></ol>' +
      '<img alt="Tailscale download code" src="' + image + '">' +
      btn("qr", "My phone is connected", "arrow-right", "primary"),
  );
}

async function offerApp(note = "") {
  if (standalone || !(iphone || android)) return;
  if (iphone) {
    const { ticket } = await api("app-ticket", {});
    history.replaceState(null, "", location.pathname + "#app/" + ticket);
    return dialog(
      "Keep Harbor on your home screen",
      "<p>This phone is paired. Add Harbor to your home screen to open it like an app.</p>" +
        '<ol class="steps"><li>Tap <b>Share</b> in your browser. It may be behind the <b>•••</b> button.</li><li>Choose <b>Add to Home Screen</b>, then <b>Add</b>.</li><li>Open Harbor from its new icon within 15 minutes.</li></ol>' +
        btn("close", "Keep using the browser", "globe"),
    );
  }
  const { app } = await api("app-offer", {});
  if (!app)
    return dialog(
      "Keep Harbor on your home screen",
      "<p>This phone is paired. Open your browser’s menu and choose <b>Add to Home screen</b> or <b>Install app</b> to open Harbor like an app.</p>" +
        btn("close", "Keep using the browser", "globe"),
    );
  history.replaceState(null, "", location.pathname + "#install");
  dialog(
    "Get the Harbor app",
    (note ? "<p><b>" + esc(note) + "</b></p>" : "") +
      "<p>This phone is paired. The app adds photo backup, alerts and a widget.</p>" +
      '<ol class="steps"><li><a class="button primary" href="' + esc(app) +
      '">Get the Android app</a></li><li>Open the download and tap <b>Install</b>. Android asks you to allow installs from this browser, because the app comes from Harbor and not the Play Store.</li>' +
      "<li>Come back to this page.<br>" +
      btn("phone-finish", "Finish in the app", "smartphone", "outline") +
      "</li></ol>" +
      btn("close", "Keep using the browser", "globe"),
  );
}

async function finishInApp() {
  const { ticket, url } = await api("app-ticket", {});
  // Naming the package keeps another app from answering in Harbor's place.
  location.href =
    "intent://pair?url=" + encodeURIComponent(url) + "&ticket=" + ticket +
    "#Intent;scheme=harbor;package=io.github.abhaycoding.harbor;S.browser_fallback_url=" +
    encodeURIComponent(location.origin + "/#missing") + ";end";
}

// Returns true when this page load belongs to the app or its installation.
async function resumeApp(signed) {
  const ticket = location.hash.match(/^#app\/([a-zA-Z0-9_-]{20,64})$/)?.[1];
  const waiting = /^#(install|missing)$/.exec(location.hash)?.[1];
  if (!ticket && !waiting) return false;
  if (signed) {
    await refresh();
    if (account.browser)
      await offerApp(waiting === "missing" ? "The app isn’t installed yet. Get it first." : "");
    return true;
  }
  if (ticket && standalone) {
    page.textContent = "Connecting to Harbor…";
    try {
      await api("app-pair", { ticket, browser: true });
      await refresh();
    } catch (err) {
      page.innerHTML = btn("reload-page", "Try again", "refresh-cw");
      dialog(
        "Pair this phone again",
        "<p>" + esc(err.message) + "</p><p>On your server open <b>Devices → Pair phone</b>. Delete this icon, scan the new code and add Harbor again.</p>",
      );
    }
    return true;
  }
  page.innerHTML = btn("login", "Sign in", "lock");
  dialog(
    "Harbor moved to the app",
    "<p>This phone now connects through the Harbor app. Open it from your home screen. To use this browser again, pair it with a new code.</p>",
  );
  return true;
}

function phoneAction(cmd) {
  if (cmd === "phone-app") return offerApp();
  if (cmd === "phone-finish") return finishInApp();
  if (cmd === "reload-page") return location.reload();
}
