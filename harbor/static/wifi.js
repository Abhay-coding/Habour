// Android phones on home Wi-Fi, and reaching the server from elsewhere.

// Repeat a check while this dialog stays open.
async function whileOpen(selector, check, every = 1500) {
  const node = $(selector);
  while (modal.open && node.isConnected) {
    try {
      if (await check(node)) return;
    } catch (err) {
      delete node.dataset.view;
      node.textContent = err.message;
    }
    await new Promise((done) => setTimeout(done, every));
  }
}

function choosePhone() {
  dialog(
    "Which phone are you adding?",
    '<div class="choices">' +
      btn("wifi-pair", "Android on this Wi-Fi", "wifi", "primary") +
      "<p>Scan one code. No account needed.</p>" +
      btn("pair-private", "iPhone, or through Tailscale", "smartphone", "outline") +
      "<p>Needs Tailscale on both devices.</p></div>",
  );
}

async function pairWifi() {
  dialog("Connect over Wi-Fi", '<p role="status" id="wifi-check">Checking your network…</p>');
  await whileOpen("#wifi-check", async (node) => {
    const now = await api("wifi", {});
    if (!modal.open || !node.isConnected) return true;
    if (now.checking) return false;
    if (!now.network) {
      node.textContent = "Connect this computer to your home network. This screen updates automatically.";
      return false;
    }
    if (now.problem) {
      node.textContent = now.problem;
      return false;
    }
    if (now.live) {
      showWifiCode();
      return true;
    }
    if (now.on && now.approved) {
      node.textContent = "Starting…";
      return false;
    }
    askNetwork(now);
    return true;
  });
}

function askNetwork(now) {
  if (!now.admin)
    return dialog(
      "Ask an administrator",
      "<p>Windows only lets an administrator account allow phone connections. Sign in to Windows with one, start Harbor there and try again.</p>",
    );
  dialog(
    "Is this your home network?",
    '<p class="network-name">' + icon("wifi") + "<b>" + esc(now.network.name) + "</b></p>" +
      "<p>Harbor will answer paired phones here. It stays off on every other network. Say no in a café, hotel or office.</p>" +
      "<p>Windows may ask about Harbor next. Choose <b>Allow</b>.</p>",
    "Yes, this is home",
    async () => {
      await api("wifi", { op: "allow", id: now.network.id });
      await pairWifi();
    },
  );
}

async function showWifiCode() {
  const previous = modal.firstElementChild;
  const qr = await api("qr", { wifi: true });
  const cancel = () => api("pair-status", { id: qr.id, cancel: true }).catch(() => {});
  if (!modal.open || previous !== modal.firstElementChild) return cancel();
  dialog(
    "Scan with your Android phone",
    '<ol class="steps"><li>Open the phone’s camera and scan this code.</li><li>Tap <b>Get the app</b> and install it.</li><li>Tap <b>Finish in the app</b>, then <b>Connect</b>.</li></ol>' +
      '<img alt="Pairing code" src="' + qr.image + '">' +
      '<p role="status" id="pair-state">Waiting for your phone…</p>' +
      '<p>Read-only access · <span id="pair-time">15:00</span></p>' +
      '<details class="help"><summary>Phone can’t connect?</summary><ul><li>Use the same Wi-Fi as this computer, not a guest network.</li><li id="wifi-blocked">If Windows asked about Harbor, choose <b>Allow</b>.</li><li>Turn off any VPN on the phone and try again.</li><li>Some routers keep devices apart. Look for “AP isolation” in the router’s settings.</li></ul></details>' +
      btn("wifi-code", "New code", "refresh-cw") +
      btn("paired", "Cancel", "x"),
  );
  watchPairing(
    "wifi-code",
    async () => {
      const result = await api("pair-status", { id: qr.id });
      const line = $("#wifi-blocked");
      if (result.blocked && line && !line.dataset.blocked) {
        line.dataset.blocked = "yes";
        line.innerHTML =
          "<b>Windows is blocking Harbor.</b> Open Windows Security → Firewall &amp; network protection → Allow an app through firewall → Change settings, then tick Harbor.";
        line.closest("details").open = true;
      }
      return result;
    },
    cancel,
    (name, id) => askOwn({ id, name }, (role, name) =>
      dialog(
        "Phone paired",
        "<p><b>" + esc(name) +
          ({
            own: "</b> is ready. Go back to the Harbor app to finish.",
            family: "</b> can open the family album now.",
          }[role] || "</b> can see server health.") + " Change this any time in Devices.</p>" +
          "<p>It connects while it is on your home Wi-Fi. Harbor can also open a private way in from anywhere.</p>" +
          btn("paired", "Done", "check", "primary") +
          btn("away", "Use it away from home", "globe", "outline"),
      )),
  );
}

// Home Wi-Fi and away from home in one place, each with its own switch.
async function showReach() {
  dialog("Phone access", '<div id="reach" role="status">Checking…</div>');
  await whileOpen("#reach", async (node) => {
    const [home, out, inner] = await Promise.all(
      ["wifi", "away", "private"].map((name) => api(name, {}).catch(() => null)),
    );
    if (!modal.open || !node.isConnected) return true;
    const place = !home?.on
      ? "Off"
      : home.live
        ? "On · " + home.network.name
        : home.problem || (home.checking ? "Checking the network…" : "Waiting for your home network");
    const where = { on: "On", off: "Off", failed: "Needs attention" };
    const view =
      (home
        ? "<h3>Home Wi-Fi</h3><p>" + esc(place) + "</p>" +
          (home.on
            ? btn("wifi-off", "Turn off Wi-Fi access", "wifi-off", "outline")
            : btn("wifi-on", "Turn on Wi-Fi access", "wifi", "outline"))
        : "") +
      (out
        ? "<h3>Away from home</h3><p>" + esc(where[out.step] || (out.on ? "Setting up or reconnecting" : "Off")) + "</p>" +
          btn("away", out.on ? "Open" : "Use Harbor away from home", "globe", "outline")
        : "") +
      (inner
        ? "<h3>iPhones and other PCs</h3><p>" + esc(where[inner.step] || (inner.on ? "Setting up or reconnecting" : "Off")) + "</p>" +
          btn("private", inner.on ? "Open settings" : "Connect an iPhone or PC", "smartphone", "outline")
        : "") || "<p>Not available on this server. Use private pairing instead.</p>";
    if (node.dataset.view !== view) {
      node.dataset.view = view;
      node.innerHTML = view;
      icons();
    }
    return false;
  }, 3000);
}

const step = (n) => '<p class="step-count">Step ' + n + " of 3</p>";
const AWAY = {
  off: () => [
    "<p>Reach your server from any network. Your phone needs nothing extra.</p>" +
      '<ol class="steps"><li>Harbor installs Tailscale, a free service that carries the connection.</li><li>You sign in with Google, Microsoft, Apple or GitHub.</li><li>You allow outside access on Tailscale’s page.</li></ol>' +
      "<p>Your server gets a public address. Only phones you paired get an answer there. The dashboard and sign-in stay unreachable. The address appears in a public list of certificates.</p>" +
      "<p>This computer must be on, awake and online.</p>",
    btn("away-on", "Set it up", "arrow-right", "primary"),
  ],
  checking: () => ["<p>Checking Tailscale…</p>"],
  install: () => [
    step(1) + "<p>Tailscale is not on this computer yet. Harbor downloads it from tailscale.com, about 170 MB, and checks that it is genuine.</p><p>Windows then asks for permission. Choose <b>Yes</b>.</p>",
    btn("away-install", "Install Tailscale", "download", "primary"),
  ],
  download: (s) => [
    step(1) + "<p>Downloading Tailscale · " + s.done + '%</p><progress max="100" value="' + s.done + '"></progress>',
  ],
  "approve-install": () => [step(1) + "<p>Installing Tailscale. If Windows asks for permission, choose <b>Yes</b>.</p>"],
  signin: (s) => [
    step(2) + "<p>Sign in on the Tailscale page that opened in your browser. Any of its sign-in buttons works, and a new account is created for you.</p><p>Harbor continues by itself.</p>",
    s.link ? '<a class="button outline" target="_blank" rel="noreferrer" href="' + esc(s.link) + '">Open the page again</a>' : "",
  ],
  approve: (s) => [
    step(3) + "<p>One last approval. On the Tailscale page that opened, allow <b>Funnel</b> for this computer.</p><p>Harbor continues by itself.</p>",
    s.link ? '<a class="button outline" target="_blank" rel="noreferrer" href="' + esc(s.link) + '">Open the page again</a>' : "",
  ],
  connecting: () => ["<p>Opening your address. The first time can take a few minutes.</p>"],
  on: (s) => [
    '<p><b>On</b> · <span class="address">' + esc(s.url) + "</span></p>" +
      "<p>Open the Harbor app once on your home Wi-Fi so the phone learns this address. Then turn off the phone’s Wi-Fi and open Harbor again to check. A new address can take 10 minutes to work everywhere.</p>",
    btn("paired", "Done", "check", "primary"),
  ],
  retry: (s) => ["<p>" + esc(s.text) + "</p><p>Harbor keeps trying.</p>"],
  failed: (s) => [
    "<p>" + esc(s.text) + "</p>",
    btn("away-on", "Try again", "refresh-cw", "primary"),
  ],
};

// The same steps for iPhones and other PCs, which see the whole dashboard.
const PRIVATE = {
  ...AWAY,
  off: () => [
    "<p>iPhones and other PCs reach Harbor through Tailscale, a free private network. Nobody outside your own Tailscale account can open it.</p>" +
      '<ol class="steps"><li>Harbor installs Tailscale here if it’s missing.</li><li>You sign in with Google, Microsoft, Apple or GitHub.</li><li>You allow HTTPS on Tailscale’s page, if it asks.</li></ol>' +
      "<p>You do this once. Harbor reconnects by itself after a restart.</p>",
    btn("private-on", "Set it up", "arrow-right", "primary"),
  ],
  install: () => [AWAY.install()[0], btn("private-install", "Install Tailscale", "download", "primary")],
  approve: (s) => [
    AWAY.approve(s)[0].replace("allow <b>Funnel</b> for this computer", "turn on <b>HTTPS</b> and <b>Serve</b>"),
    AWAY.approve(s)[1],
  ],
  on: (s) => [
    '<p><b>Ready</b> · <span class="address">' + esc(s.url) + "</span></p>" +
      "<p>Install Tailscale on the iPhone or PC and sign in with the same account. On a PC, open this address in a browser.</p>",
    btn("pair-private", "Pair an iPhone or phone", "smartphone", "primary"),
  ],
  failed: (s) => ["<p>" + esc(s.text) + "</p>", btn("private-on", "Try again", "refresh-cw", "primary")],
};

async function showAway(kind = "away") {
  const views = kind === "away" ? AWAY : PRIVATE;
  dialog(
    kind === "away" ? "Use Harbor away from home" : "Connect an iPhone or another PC",
    '<div id="' + kind + '" aria-live="polite">Checking…</div>',
  );
  await whileOpen("#" + kind, async (node) => {
    const now = await api(kind, {});
    if (!modal.open || !node.isConnected) return true;
    const [text, action = ""] = (views[now.step] || views.checking)(now);
    const view = text + action + (now.on ? btn(kind + "-off", "Turn off", "x", "outline") : "");
    if (node.dataset.view !== view) {
      node.dataset.view = view;
      node.innerHTML = view;
      icons();
    }
    return false;
  });
}

async function reachAction(cmd) {
  if (cmd === "reach") return showReach();
  if (cmd === "wifi-pair") return pairWifi();
  if (cmd === "wifi-code") return showWifiCode();
  if (cmd === "wifi-on" || cmd === "wifi-off") {
    await api("wifi", { op: cmd.slice(5) });
    return showReach();
  }
  const [kind, op] = cmd.split("-");
  if (op) await api(kind, { op: op === "off" ? "off" : "on", install: op === "install" });
  return showAway(kind);
}
