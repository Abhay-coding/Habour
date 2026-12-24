const accessOptions = (role, phone = false) =>
  '<label>Access<select name="role">' +
  (phone ? ["viewer", "operator", "trusted"] : ["viewer", "operator"])
    .map(
      (value) =>
        '<option value="' +
        value +
        '"' +
        (value === role ? " selected" : "") +
        ">" +
        { viewer: "Viewer", operator: "Operator", trusted: "Trusted phone" }[
          value
        ] +
        "</option>",
    )
    .join("") +
  "</select></label><p>Viewers see server health. Operators can also control managed apps and approved jobs, and acknowledge alerts.</p>" +
  (phone
    ? "<p>Trusted phones also have logs and can request a reboot with the owner password.</p>"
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
    '</div><div id="services"></div>';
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

async function readiness() {
  dialog("Server checks", "<p>Checking hardware and services…</p>");
  const target = $("dialog p");
  const d = await api("readiness");
  if (!target.isConnected || !modal.open) return;
  const rows = [
    ["Processor", d.system + " · " + d.arch + " · " + d.cores + " cores"],
    ["Memory", size(d.ram)],
    [
      "Backup",
      (m.backup?.status || "Not configured") +
        (m.backup?.verified
          ? " · Last verified " + date(m.backup.verified)
          : ""),
    ],
    ["Library", size(d.free) + " free"],
    ["GPU usage", d.gpu == null ? "Unavailable" : d.gpu + "%"],
    [
      "Temperature",
      d.temperature == null ? "Unavailable" : Math.round(d.temperature) + " °C",
    ],
    ["Video tools", d.media ? "Installed" : "Install FFmpeg and ffprobe"],
    ["Docker", d.docker ? "Connected" : "Disabled or unavailable"],
    ["HTTPS address", d.origin || "Local only"],
  ];
  dialog(
    "Server checks",
    '<dl class="checks">' +
      rows
        .map(
          ([name, value]) => "<dt>" + name + "</dt><dd>" + esc(value) + "</dd>",
        )
        .join("") +
      '</dl><details><summary>Recover a backup</summary><p>On the recovery host, load your private backup settings and run this in the Harbor environment. Choose a new destination and open the terminal link on that host.</p><pre class="console">python -m harbor.restore recovered</pre></details><p>For private access, connect both devices to your private network and check the HTTPS address from your phone.</p>' +
      btn("readiness", "Check again", "refresh-cw", "outline"),
  );
}
