const accessOptions = (role, phone = false) =>
  '<label>Access<select name="role">' +
  (phone ? ["viewer", "family", "operator", "trusted", "own"] : ["viewer", "operator"])
    .map(
      (value) =>
        '<option value="' +
        value +
        '"' +
        (value === role ? " selected" : "") +
        ">" +
        { viewer: "Viewer", family: "Family phone", operator: "Operator", trusted: "Trusted phone", own: "My own phone" }[
          value
        ] +
        "</option>",
    )
    .join("") +
  "</select></label><p>Viewers see server health. Operators can also control managed apps and approved jobs, and acknowledge alerts.</p>" +
  (phone
    ? "<p>Family phones see server health and one shared album. Its photos are in the Library folder “Family album”.</p><p>Trusted phones can also back up photos, read logs and request a reboot with the owner password.</p><p>Your own phone can also open and send Library files, use the family album and lock this computer.</p>"
    : "");

async function household(key) {
  const [op, index] = key.split("/");
  const person = account.members[index];
  if (op === "list")
    return dialog(
      "Household",
      "<p>Give each person a separate web sign-in. Manage phone access in Devices.</p>" +
        btn("house:add", "Add member", "user-plus", "primary") +
        list(
          account.members.map((member, i) =>
            row("house:edit/" + i, "user", member.name, member.role),
          ),
        ),
    );
  if (op === "remove")
    return dialog(
      "Remove " + person.name + "?",
      "<p>This signs them out of all web sessions. Revoke any paired phones separately.</p>",
      "Remove member",
      async () => {
        await api("member", { name: person.name, role: "remove" });
        await refresh();
        await household("list");
      },
    );
  dialog(
    person ? person.name : "Add member",
    (person
      ? ""
      : field("name", "Sign-in name") +
        field("password", "Password · 12+ characters", "password")) +
      accessOptions(person?.role || "viewer") +
      (person
        ? btn("house:remove/" + index, "Remove member", "user-minus")
        : ""),
    person ? "Save & sign out member" : "Create account",
    async (data) => {
      await api(
        "member",
        person ? { name: person.name, role: data.role } : data,
      );
      await refresh();
      await household("list");
    },
  );
}

async function memberHome() {
  document.body.className = "household";
  $("aside").innerHTML = "";
  $("header").innerHTML =
    "<h1>Harbor</h1>" + btn("logout", "Sign out", "log-out");
  page.innerHTML =
    "<h2>" +
    esc(m.host) +
    "</h2><p>" +
    esc(account.name) +
    " · " +
    esc(account.role) +
    '</p><p id="health">' +
    esc(health()) +
    '</p><div class="grid dashboard-grid">' +
    metrics() +
    '</div><div id="services"></div>' +
    (account.browser && !standalone && (iphone || android)
      ? btn("phone-app", "Use the app", "smartphone", "outline")
      : "");
  icons();
  if (account.role !== "operator") return;
  const target = $("#services");
  target.textContent = "Checking managed apps…";
  const status = await api("manage");
  if (!target.isConnected) return;
  panel = status;
  target.innerHTML =
    '<div class="title"><h2>Managed apps</h2>' +
    btn("reload", "Refresh", "refresh-cw") +
    "</div>" +
    list(
      status.projects.flatMap((project, i) =>
        project.containers.map((c, k) =>
          row("operate:" + i + "/" + k, "box", c.name, c.state),
        ),
      ),
    ) +
    "<h3>Approved jobs</h3>" +
    list(
      status.compute.jobs.flatMap((j, i) =>
        j.approved && !["Failed", "Cancelled", "Ready"].includes(j.state)
          ? [row("work:" + i, "timer", j.kind, j.state + " · " + j.reason)]
          : [],
      ),
    ) +
    "<h3>Alerts</h3>" +
    list(
      Object.entries(status.incidents).flatMap(([key, issue], i) =>
        issue.ack
          ? []
          : [row("acknowledge:" + i, "bell", key, "Acknowledge alert")],
      ),
    );
  icons();
}

function operate(cmd, arg) {
  if (cmd === "acknowledge")
    return dialog("Acknowledge alert?", esc(m.host), "Acknowledge", () =>
      runAdmin({ op: "ack", incident: Object.keys(panel.incidents)[arg] }),
    );
  const [i, k] = arg.split("/");
  const job = cmd === "work";
  const item = job ? panel.compute.jobs[i] : panel.projects[i].containers[k];
  const choices = job
    ? [item.state === "Paused" ? "resume" : "pause", "prioritize", "cancel"]
    : item.state === "running"
      ? ["stop", "restart", "pause"]
      : item.state === "paused"
        ? ["unpause"]
        : ["start"];
  dialog(
    item.name || item.kind,
    "<p>" +
      esc(m.host) +
      " · " +
      esc(item.state) +
      '</p><label>Action<select name="action">' +
      choices.map((op) => "<option>" + op + "</option>").join("") +
      "</select></label>",
    "Confirm action",
    ({ action }) =>
      runAdmin(
        job ? { op: "job", action, id: item.id } : { op: action, id: item.id },
      ),
  );
}

async function protectionPanel() {
  const d = await api("protection");
  const warning = d.check === "Failed" || d.check === "Unavailable";
  const info = d.external ? "External Library · Set up a separate backup for this mount."
    : d.files == null ? "Library coverage unknown. Run a new encrypted backup to record coverage."
    : d.files + " Library files · Includes settings and available history at backup time.";
  dialog("Backup coverage", '<div class="drive-panel"><div class="card"><b>' +
    esc(warning ? "Restore check needs attention" : d.status) + "</b><p>" +
    (d.verified ? "Last verified copy · " + date(d.verified) : "No verified copy yet") +
    "</p><small>" + (d.check ? "Restore check · " + esc(d.check) + (d.checked ? " · " + date(d.checked) : "")
      : "No separate startup check recorded") + "</small></div><p>" + info +
    "</p><h3>App data</h3><small>Only saved snapshots are included. Running volumes can have newer changes.</small>" +
    d.apps.map(app => '<p><b>' + esc(app.name) + "</b> · " +
      (app.at ? date(app.at) : "No recorded snapshot") +
      (!app.active ? " · Previously installed" : app.stale ? " · Refresh in Apps" : "") + "</p>").join("") +
    (d.apps.length ? btn("Apps", "Review apps", "layout-grid") : "<p>No managed apps recorded</p>") +
    "<h3>Next steps</h3><p>" + (warning ? "Check the repository and repeat verification before relying on this copy."
      : d.status === "Paused for bulk changes" ? "Review changed files before approving a new backup."
      : "Back up active apps first. Configure an independent restic repository on the host and verify a test restore before enabling the backup timer.") +
    "</p><details><summary>Recover to a new folder</summary><p>Load your repository credentials on the recovery host. Run the command below and open its local link to verify a copy and preview files before restoring. Use a new destination.</p>" +
    '<pre class="console">python -m harbor.restore recovered</pre></details></div>');
}

async function readiness() {
  dialog("Server checks", "<p>Checking hardware and services…</p>");
  const target = $("dialog p");
  let d;
  try {
    d = await api("readiness");
  } catch (error) {
    if (target.isConnected && modal.open)
      dialog("Server checks", "<p>" + esc(error.message) + "</p>" +
        btn("readiness", "Try again", "refresh-cw", "primary"));
    return;
  }
  if (!target.isConnected || !modal.open) return;
  const b = d.protection;
  const issues = [];
  if (d.free == null) issues.push("Reconnect the original Library drive before saving files.");
  else if (d.disk >= 90) issues.push("Storage is nearly full. Review free space before uploading.");
  if (b.external) issues.push("The external Library needs a separate backup.");
  if (b.check === "Failed" || b.check === "Unavailable") issues.push("Check the backup repository before relying on it.");
  if (b.status !== "Verified") issues.push("Backup · " + b.status);
  if (b.apps.some(a => a.active && a.stale)) issues.push("Review missing or older app snapshots.");
  if (d.update.last?.outcome === "Review required") issues.push("The last update needs review.");
  const gpu = d.gpu == null
    ? (d.gpu_status === "checking" ? "First reading pending" : "Unavailable")
    : d.gpu + "%" + (d.gpu_status === "stale" ? " · Last reading " + date(d.gpu_sampled_at) : "");
  const rows = [
    ["Processor", d.system + " · " + d.arch + " · " + d.cores + " cores"],
    ["Memory", size(d.ram)],
    ["GPU usage", gpu],
    ["Temperature", d.temperature == null ? "Unavailable" : Math.round(d.temperature) + " °C"],
    ["Video tools", d.media ? "Installed" : "Install FFmpeg and ffprobe"],
    ["Docker", dockerChecks[d.docker_status].join(" ").trim()],
    ["HTTPS address", d.origin || "Local only"],
  ];
  const last = d.update.last;
  dialog("Server checks",
    '<section class="check-summary' + (issues.length ? ' review' : '') + '"><small>' +
    esc(d.host) + " · " + date(d.checked) + "</small><h3>" +
    (issues.length ? "What needs attention" : "No immediate issues found") + "</h3>" +
    (issues.length ? "<ul>" + issues.map(t => "<li>" + esc(t) + "</li>").join("") + "</ul>" : "") +
    "</section>" +
    list([
      row("storage", "hard-drive", "Library", d.free == null ? "Unavailable" : size(d.free) + " free"),
      row("protection", "shield-check", "Backups", (b.check === "Failed" ? "Restore check failed" : b.status) + (b.verified ? " · Last copy " + date(b.verified) : "")),
      row("auto:recovery", "history", "Recovery readiness", "Review restore drills and recovery points"),
      row("auto:updates", "download", "Harbor " + d.update.version,
        (d.update.support || updateText(d.update)) + (last ? " · Last update: " + last.outcome : "")),
      row("house:list", "users", "Household", "Review members and permissions"),
    ]) +
    '<h3>Phone connection</h3><div id="phone-checks"><p role="status">Checking from this server…</p></div>' +
    '<h3>Hardware and services</h3><dl class="checks">' +
    rows.map(([key,value]) => "<dt>" + key + "</dt><dd>" + esc(value) + "</dd>").join("") +
    '</dl>' + btn("readiness", "Check again", "refresh-cw", "outline"));
  let start = true;
  await whileOpen("#phone-checks", async (node) => {
    const checks = await api("phone-checks" + (start ? "?start=1" : ""));
    start = false;
    if (!modal.open || !node.isConnected) return true;
    if (checks.pending) return false;
    node.innerHTML = phoneChecksView(checks);
    return true;
  }, 400);
}

function phoneChecksView({ local, private: https, private_enabled, wifi }) {
  const localResult = local.ok ? "Harbor answered on this server." : "Harbor did not answer on its local port.";
  const privateResult = https.ok === true ? "The private address reached this Harbor server."
    : https.ok === false ? "The private address did not reach this Harbor server."
    : private_enabled ? "Waiting for a private address." : "Private HTTPS is off.";
  const timing = (check) => check.checked == null ? ""
    : "Checked " + date(check.checked) + (check.ok ? "" : check.last_ok == null
      ? " · No successful Server check yet" : " · Last worked " + date(check.last_ok));
  const wifiResult = !wifi.offered ? "Android home Wi-Fi pairing is unavailable on this server."
    : wifi.problem || (wifi.blocked && wifi.live ? "Windows Firewall is blocking Harbor on home Wi-Fi."
      : wifi.live ? "The Android home Wi-Fi listener is ready."
      : wifi.checking ? "Harbor is checking the home network."
      : wifi.on ? "The home Wi-Fi listener is waiting for an approved network."
      : "Android home Wi-Fi access is off.");
  const wifiHelp = wifi.offered && (wifi.live && wifi.blocked
    ? "In Windows Security, open Firewall & network protection and allow Harbor through the firewall."
    : wifi.live ? "Connect your phone to the same Wi-Fi as this server. Guest networks can keep devices apart."
      : "Open Devices → Pair phone → Android on this Wi-Fi to check the network and pairing setup.");
  const privateHelp = https.ok === true
    ? "To verify the private address away from home, turn off Wi-Fi on your phone, keep Tailscale connected, and open Harbor over cellular."
    : https.ok === false ? "Check Tailscale or your private HTTPS setup on the server, then try again."
    : "For iPhone or Tailscale access, review the private connection in Devices → Phone access.";
  const checkRow = (label, result, detail) => "<dt>" + label + "</dt><dd><span>" + esc(result) + "</span>" +
    (detail ? "<br><small>" + esc(detail) + "</small>" : "") + "</dd>";
  return '<p>These checks run on the server. Your phone’s connection still needs to be tested from the phone.</p><dl class="checks">' +
    checkRow("Local Harbor", localResult, timing(local)) +
    checkRow("Private HTTPS", privateResult, timing(https)) +
    checkRow("Android home Wi-Fi", wifiResult, wifiHelp) + '</dl><p>' + esc(privateHelp) + "</p>" +
    (local.ok ? "" : "<p>Open Harbor on the server itself and check that it is running on the configured port.</p>");
}
