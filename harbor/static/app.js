const $ = (s) => document.querySelector(s),
  page = $("#page"),
  modal = $("dialog");
const esc = (s) =>
  String(s ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
const icon = (n) => '<i data-lucide="' + n + '"></i>',
  icons = () => lucide.createIcons();
const btn = (action, label = "", symbol = "", cls = "", title = label) =>
  '<button type="button" class="' +
  cls +
  '" data-action="' +
  esc(action) +
  '" aria-label="' +
  esc(title) +
  '">' +
  (symbol ? icon(symbol) : "") +
  esc(label) +
  "</button>";
const field = (name, label, type = "text", value = "") =>
  "<label>" +
  label +
  '<input required name="' +
  name +
  '" type="' +
  type +
  '" value="' +
  esc(value) +
  '"></label>';
const check = (name, label, on = false) =>
  '<label class="check"><input type="checkbox" name="' +
  name +
  '" ' +
  (on ? "checked" : "") +
  ">" +
  label +
  "</label>";
const list = (rows) =>
  '<div class="card list">' +
  (rows.join("") || '<div class="empty">Nothing here yet</div>') +
  "</div>";
const row = (cmd, sym, name, desc = "", end = "") =>
  '<button class="row" data-action="' +
  esc(cmd) +
  '">' +
  icon(sym) +
  "<b>" +
  esc(name) +
  "<small>" +
  esc(desc) +
  "</small></b>" +
  end +
  icon("chevron-right") +
  "</button>";
const size = (n) => {
  let k = Math.min(4, Math.floor(Math.log2(n || 1) / 10));
  return +(n / 1024 ** k).toFixed(1) + " " + ["B", "KB", "MB", "GB", "TB"][k];
};
const date = (n) =>
  new Date(n * 1000).toLocaleString([], {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
const nav = ["Home", "Apps", "Files", "Devices", "Activity"],
  symbols = [
    "house",
    "layout-grid",
    "folder",
    "monitor-smartphone",
    "activity",
  ];
let section = "Home",
  demo = false,
  account = {},
  m = {},
  historyData = [],
  files = [],
  path = "",
  view = "",
  query = "",
  last = 0,
  scene = "",
  timer,
  job = false;
const samples = ["Jellyfin", "Nextcloud", "Immich", "Plex", "Portainer"];
const logos = [
  '<path fill="#b798ff" d="M17 3Q20 -1 23 3L39 33Q41 39 35 39H5Q-1 39 1 33Z"/><path fill="#221f40" d="M20 8L34 34H6Z"/><path fill="#88beff" d="M20 18L27 31H13Z"/>',
  '<g fill="none" stroke="#24adf6" stroke-width="3.7"><circle cx="20" cy="20" r="9"/><circle cx="4" cy="20" r="3.4"/><circle cx="36" cy="20" r="3.4"/></g>',
  ["#ff5457", "#ffb933", "#45c98b", "#4299ff", "#bd75ed"]
    .map(
      (v, i) =>
        '<ellipse transform="rotate(' +
        i * 72 +
        ' 20 20)" cx="20" cy="10" rx="6" ry="10" fill="' +
        v +
        '"/>',
    )
    .join(""),
  '<path fill="#ffb42e" d="M9 2H21L33 20L21 38H9L21 20Z"/>',
  '<path fill="none" stroke="#25b7dd" stroke-width="2" d="M9 38V6L15 2V38M3 8H37L15 2M5 11V23M31 9V22M23 22H38V35H23ZM9 17L15 23L9 29L15 35"/>',
];
const now = () => Math.floor(Date.now() / 1000);
let demoFiles = [
  "Photos",
  "Documents",
  "Media",
  "Server notes.txt",
  "Lost photo.jpg",
].map((name, i) => ({
  name,
  path: name,
  dir: i < 3,
  at: now() - i * 3800,
  size: 4200,
  view: i === 4 ? "trash" : "",
}));
function preview() {
  demo = true;
  section = "Home";
  scene = "";
  path = view = query = "";
  account = {
    name: "Guest",
    apps: samples.map((name) => ({ name })),
    prefs: JSON.parse(localStorage.demoPrefs || "{}"),
    events: [
      { text: "Photo backup completed", at: now() - 360 },
      { text: "Media indexing queued", at: now() - 640 },
    ],
    phones: [],
    shares: [],
    recent: demoFiles.filter((f) => !f.view),
  };
  m = {
    host: "Atlas",
    system: "Ubuntu 24.04",
    cores: 8,
    cpu: 24,
    ram: 48,
    total: 32 * 1024 ** 3,
    used: 15.4 * 1024 ** 3,
    disk: 62,
    taken: 2.48 * 1024 ** 4,
    capacity: 4 * 1024 ** 4,
    uptime: 1080000,
    temp: 42,
    services: [],
  };
  historyData = Array.from({ length: 38 }, (_, i) => ({
    cpu:
      15 + Math.sin(i * 0.77) * 7 + Math.random() * 12 + (i % 9 === 0 ? 14 : 0),
    ram: 44 + Math.sin(i * 0.5) * 4 + Math.random() * 6,
    disk: 62,
  }));
  last = now();
  render();
}
async function api(url, data) {
  const form = data instanceof FormData;
  const res = await fetch(
    "/api/v1/" + url,
    data
      ? {
          method: "POST",
          headers: {
            "X-Harbor": "1",
            ...(!form && { "Content-Type": "application/json" }),
          },
          body: form ? data : JSON.stringify(data),
        }
      : url === "metrics" ? { signal: AbortSignal.timeout(8000) } : {},
  );
  const body = await res.json();
  if (!res.ok) {
    if (res.status === 401 && !demo && account.name) {
      account = {};
      modal.close();
      login("login");
    }
    throw Error(body.error || "Connection failed");
  }
  return body;
}
function notify(message) {
  clearTimeout(timer);
  const target = modal.open ? $(".error") : $("#toast");
  target.textContent = message;
  timer = setTimeout(() => (target.textContent = ""), 4800);
}
function dialog(title, body, submit, callback) {
  modal.innerHTML =
    '<div class="between"><h2 id="dialog-title">' +
    esc(title) +
    "</h2>" +
    btn("close", "", "x", "", "Close") +
    "</div>" +
    (submit
      ? "<form>" +
        body +
        '<button class="primary">' +
        submit +
        "</button></form>"
      : body) +
    '<p class="error" role="alert"></p>';
  if (!modal.open) modal.showModal();
  modal.scrollTop = 0;
  icons();
  const f = $("dialog form");
  if (f)
    f.onsubmit = async (e) => {
      e.preventDefault();
      const button = f.querySelector(".primary");
      button.disabled = true;
      try {
        await callback(Object.fromEntries(new FormData(f)));
      } catch (err) {
        notify(err.message);
      } finally {
        button.disabled = false;
      }
    };
}
function login(mode, setupCode) {
  const setup = mode === "setup",
    recover = mode === "recover";
  if (!demo) {
    uploading = undefined;
    $("aside").innerHTML = "";
    $("header").innerHTML = "";
    signedOut();
  }
  dialog(
    setup ? "Set up Harbor" : recover ? "Recover account" : "Welcome back",
    (mode === "login"
      ? '<label>Household name<input name="member" autocomplete="username" placeholder="Leave blank for owner"></label>'
      : "") +
      (setup ? "<p>Give yourself an owner account to manage files, apps and connected devices. Next, you’ll get a recovery key to keep somewhere safe.</p>" + field("name", "Owner name") : "") +
      (!setupCode && (setup || recover)
        ? field(
            "code",
            setup ? "Setup code from the server console" : "Recovery key",
          )
        : "") +
      (recover && !onDesktop
        ? "<p>Lost the key? Open Harbor on the Windows PC it runs on and choose <b>Forgot password</b>.</p>"
        : "") +
      field(
        "password",
        setup || recover ? "New password · 12+ characters" : "Password",
        "password",
      ) +
      (mode === "login"
        ? '<button type="button" data-action="recover">Use recovery key</button>'
        : "") +
      (!setup && onDesktop ? btn("forgot", "Forgot password") : ""),
    setup ? "Create owner" : recover ? "Reset password" : "Sign in",
    async (data) => {
      if (setupCode) data.code = setupCode;
      const res = await api(mode, data);
      demo = false;
      historyData = [];
      section = "Home";
      path = view = query = "";
      scene = "";
      modal.close();
      await refresh();
      if (res.recovery)
        dialog(
          "Save your recovery key",
          "<p>Store this key somewhere private. It is shown only once.</p><pre>" +
            esc(res.recovery) +
            "</pre>" +
            btn("close", "Saved", "check", "primary"),
        );
    },
  );
}
async function start() {
  if (location.hash.startsWith("#receive/")) return receiveFile();
  const launch = location.hash.match(/^#(setup|pair)\/([a-zA-Z0-9_-]{20,64})$/);
  if (launch) history.replaceState(null, "", location.pathname);
  const s = await api("status");
  onDesktop = s.desktop === true;
  if (launch?.[1] === "pair") {
    if (s.signed)
      return dialog(
        "Already signed in",
        "<p>Open the pairing link in a separate browser profile to keep this account signed in.</p>",
        "Continue",
        () => location.reload(),
      );
    page.innerHTML = btn("login", "Sign in", "lock");
    return dialog(
      "Connect to Harbor",
      "<p>" +
        esc(location.host) +
        " will share server health with this browser. Only connect to a server you recognize.</p>" +
        field("name", "Device name", "text", "My phone"),
      "Pair this device",
      async (d) => {
        await api("pair", { code: launch[2], browser: true, name: d.name });
        modal.close();
        await refresh();
        await offerApp();
      },
    );
  }
  if (await resumeApp(s.signed)) return;
  if (s.setup && launch?.[1] === "setup") return login("setup", launch[2]);
  if (s.setup) preview();
  else if (s.signed) await refresh();
  else login("login");
}
async function refresh() {
  if (demo) {
    account.recent = demoFiles.filter((f) => !f.view && !f.path.includes("/"));
    return render();
  }
  const [home, stats] = await Promise.all([api("home"), api("metrics")]);
  account = home;
  m = stats;
  last = now();
  historyData.push(m);
  if (account.role) return memberHome();
  render();
}
function uptime() {
  return (
    Math.floor(m.uptime / 86400) +
    "d " +
    Math.floor((m.uptime / 3600) % 24) +
    "h " +
    Math.floor((m.uptime / 60) % 60) +
    "m"
  );
}
function health() {
  if (scene === "offline" || now() - last > 12)
    return "Unreachable · Last seen " + date(last);
  if (scene === "full" || m.disk >= 90) return "Disk nearly full";
  const issue = m.services.find((s) => s.status !== "Online");
  if (issue) return issue.name + " · " + issue.status;
  return "All systems operational";
}
function metric(key, label, sym, tone, value, desc, width) {
  let vals = historyData.map((h) => h[key]);
  let id = "g" + key,
    line = vals
      .map((v, i) => (i * 160) / (vals.length - 1 || 1) + "," + (76 - v * 0.72))
      .join(" ");
  let chart =
    '<svg aria-hidden="true" class="chart" viewBox="0 0 160 80" preserveAspectRatio="none"><defs><linearGradient id="' +
    id +
    '" x2="0" y2="1"><stop stop-color="var(--tone)" stop-opacity=".35"/><stop offset="1" stop-color="var(--tone)" stop-opacity=".01"/></linearGradient></defs><polygon fill="url(#' +
    id +
    ')" points="0,80 ' +
    line +
    ' 160,80"/><polyline stroke="var(--tone)" stroke-width="2" stroke-linejoin="round" fill="none" points="' +
    line +
    '"/></svg>';
  if (key === "disk")
    chart =
      '<svg aria-hidden="true" class="chart" viewBox="0 0 130 82"><path d="M16 67 A49 49 0 0 1 114 67" fill="none" stroke="var(--line)" stroke-width="10" stroke-linecap="round"/><path d="M16 67 A49 49 0 0 1 114 67" fill="none" stroke="var(--tone)" stroke-width="10" stroke-linecap="round" pathLength="100" stroke-dasharray="' +
      value +
      ' 100"/></svg>';
  return (
    '<button data-action="' +
    (key === "disk" && !account.role ? "storage" : "stats") +
    '" style="--tone:var(--' +
    tone +
    ')" class="metric card ' +
    "tile-" + width +
    '"><div class="label">' +
    icon(sym) +
    label +
    "</div><strong>" +
    Math.round(value) +
    "%</strong><small>" +
    esc(desc) +
    "</small>" +
    chart +
    "</button>"
  );
}
function metrics() {
  const data = {
    cpu: ["cpu", "mint", m.cpu,
      m.cores + " cores" + (m.temp ? " · " + Math.round(m.temp) + "°C" : "")],
    ram: ["memory-stick", "purple", m.ram, size(m.used) + " / " + size(m.total)],
    disk: ["hard-drive", "blue", scene === "full" ? 99 : m.disk,
      scene === "full" ? "99% used" : size(m.taken) + " / " + size(m.capacity)],
  };
  return widgetLayout(account.prefs)
    .filter(item => item.size !== "hidden")
    .map(({key, size}) => metric(key, widgetLabels[key], ...data[key], size)).join("");
}
function apps() {
  return (
    '<div class="apps">' +
    account.apps
      .map(
        (a, i) =>
          '<button class="app card" data-action="app:' +
          i +
          '">' +
          (demo && samples.includes(a.name)
            ? '<svg viewBox="0 0 40 40">' +
              logos[samples.indexOf(a.name)] +
              "</svg>"
            : icon("app-window")) +
          esc(a.name) +
          "</button>",
      )
      .join("") +
    btn("add", "Add app", "plus", "app card add") +
    "</div>"
  );
}
function title(name, a, label) {
  return (
    '<div class="title"><h2>' +
    name +
    "</h2>" +
    btn(a, label, "arrow-up-right") +
    "</div>"
  );
}
function home() {
  const p = account.prefs;
  return (
    '<div class="hero">' +
    (p.wall ? "" : '<canvas aria-hidden="true"></canvas>') +
    '<div role="status" class="good" id="health"><span class="dot"></span> &nbsp;' +
    esc(health()) +
    "</div><h2>" +
    esc(m.host) +
    "</h2><p>" +
    icon("server") +
    esc(m.system) +
    ' &nbsp; · &nbsp; Uptime <span id="up">' +
    uptime() +
    "</span></p>" +
    '<div class="hero-actions">' +
    btn("stats", "Server details", "arrow-up-right") +
    (demo ? btn("tour", "Try the demo", "compass") :
      !account.phones.length ? btn("pair", "Pair a phone", "smartphone") : "") +
    '</div></div><div class="server-notice" id="server-notice">' + serverNotice() + '</div>' +
    (p.minimal ? "" : '<div class="grid dashboard-grid">' + metrics() + "</div>") +
    title("Pinned apps", "Apps", "View all") +
    apps() +
    title("Recent files", "Files", "All files") +
    (account.recent.length ? fileRows(account.recent, true) :
      '<div class="card first-upload"><strong>Your library is ready</strong>' +
      '<small>Start with a copy of a photo or document.</small>' +
      btn("upload", "Upload a file", "upload", "primary") + "</div>")
  );
}
function render() {
  if (!account.name) return;
  const p = account.prefs;
  document.body.className =
    (p.light ? "light " : "") + (p.motion ? "motion" : "");
  $("aside").innerHTML =
    '<div class="brand"><svg viewBox="0 0 36 36" fill="var(--accent)"><path d="M17 1L2 24H17ZM20 7V24H34Z M1 27H35L29 33H8Z"/></svg>Harbor</div>' +
    nav
      .map((n, i) => btn(n, n, symbols[i], section === n ? "active" : ""))
      .join("") +
    btn("help", "Help", "circle-help", "bottom") +
    btn("settings", "Settings", "settings-2") +
    (demo ? btn("setup", "Set up server", "circle-plus", "good") : "") +
    '<button class="owner" data-action="settings"><div class="avatar">' +
    esc(account.name[0].toUpperCase()) +
    "</div><span>" +
    esc(account.name) +
    "<small>" +
    (demo ? "Demo workspace" : "Owner") +
    "</small></span>" +
    icon("chevrons-up-down") +
    "</button>";
  $("aside .active")?.setAttribute("aria-current", "page");
  document.title = section + " · Harbor";
  $("header").innerHTML =
    "<h1>" +
    section +
    '</h1><button class="search" data-action="search" aria-label="Search">' +
    icon("search") +
    "<span>Search anything</span><kbd>Ctrl K</kbd></button>" +
    btn("Activity", "", "bell", "", "Notifications") +
    btn("settings", "", "sliders-horizontal", "", "Customize") +
    (demo ? btn("setup", "Set up", "", "mobile good") : "");
  if (section === "Home") {
    page.innerHTML = home();
    landscape();
    $("#health").classList.toggle("attention", health() !== "All systems operational");
  }
  if (section === "Apps") {
    page.innerHTML =
      (demo
        ? apps() + title("Shortcuts", "add", "New shortcut")
        : '<div id="manager">Checking Docker…</div>') +
      list(
        account.apps.map((a, i) =>
          row("edit:" + i, "pencil", a.name, a.url || "Demo app"),
        ),
      );
    if (!demo) loadManager();
  }
  if (section === "Files") showFiles().catch((err) => notify(err.message));
  if (section === "Devices")
    page.innerHTML =
      '<div class="tools">' +
      btn("pair", "Pair phone", "qr-code", "primary") +
      (demo
        ? ""
        : btn("house:list", "Household", "users", "outline") +
          btn("away", "Use away from home", "globe", "outline") +
          btn("reach", "Phone access", "wifi", "outline") +
          btn("readiness", "Server checks", "clipboard-check", "outline")) +
      btn("storage", "Storage", "hard-drive", "outline") +
      "</div>" +
      list([
        row("stats", "server", m.host, health()),
        ...account.phones.map((a, i) =>
          row("phone:" + i, "smartphone", a.name, "Paired · " + ({ own: "Your own phone", family: "Family phone" }[a.role] || a.role)),
        ),
        ...(demo
          ? [
              row(
                "worker",
                "laptop",
                "Studio laptop",
                "Offline · Last seen yesterday",
              ),
            ]
          : []),
      ]) +
      (demo ? "" : '<div id="workers"></div>');
  if (section === "Devices" && !demo) loadWorkers();
  if (section === "Activity")
    page.innerHTML =
      transferPanel() +
      (health() !== "All systems operational"
        ? row("stats", "triangle-alert", health(), "Review server status")
        : "") +
      (demo
        ? '<div class="tools">' +
          btn("queue", "Queued jobs", "timer", "outline") +
          btn("scenes", "Test scenarios", "sliders-horizontal", "outline") +
          "</div>"
        : '<div id="queue-glance"></div><div id="autonomy">Loading automation…</div><div id="compute">Loading local compute…</div>') +
      list(
        account.events.map(
          (e) =>
            '<div class="row">' +
            icon("activity") +
            "<b>" +
            esc(e.text) +
            "</b><small>" +
            date(e.at) +
            "</small></div>",
        ),
      );
  if (section === "Activity" && !demo) {
    loadAutonomy();
    loadCompute();
  }
  icons();
}
