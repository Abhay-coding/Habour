let panel,
  generation = 0;
const tool = (key, label, sym, cls = "outline") =>
  btn("manage:" + key, label, sym, cls);
const words = {
  start: "Start",
  stop: "Stop",
  restart: "Restart",
  pause: "Pause",
  unpause: "Resume",
  backup: "Back up",
  restore: "Restore",
  uninstall: "Uninstall",
  reboot: "Reboot",
  poweroff: "Shut down",
};
const dockerChecks = {
  connected: ["Docker is connected.", ""],
  missing: ["Docker was not found on the server.",
    "Install Docker with the Compose plugin, then enable Docker management in Harbor with HARBOR_DOCKER=1 and restart Harbor."],
  disabled: ["Docker management is off in Harbor.", "Set HARBOR_DOCKER=1 on the server and restart Harbor."],
  unreachable: ["Harbor could not reach Docker.", "Start Docker on the server and make sure the account running Harbor can access it."],
};
function dockerCheck(status) {
  const [title, help] = dockerChecks[status];
  return '<div class="card"><b>' + title + '</b>' + (help ? '<p>' + help + '</p>' : '') + '</div>';
}
async function loadManager() {
  const id = ++generation;
  const target = $("#manager");
  try {
    const data = await api("manage");
    if (!target.isConnected || id !== generation) return;
    panel = data;
    const cards = Object.entries(data.catalog).map(([name, config]) => {
      const music = name === "navidrome",
        db = name === "database";
      return (
        '<article class="card product"><div class="between"><div class="tile">' +
        icon(music ? "music-2" : db ? "database" : "package") +
        "</div><small>" +
        (music || db ? "Built in" : "Custom") +
        "</small></div><h3>" +
        esc(music ? "Navidrome" : db ? "PostgreSQL + Adminer" : name) +
        "</h3><p>" +
        esc(
          music
            ? "Stream a personal music library."
            : db
              ? "Run a database with a web console."
              : config.match(/image: (.+)/)?.[1] || "Custom source",
        ) +
        "</p>" +
        tool("install/" + name, "Review install", "plus") +
        "</article>"
      );
    });
    const live = data.projects.map((p, i) =>
      row(
        "manage:project/" + i,
        "boxes",
        p.name,
        p.status === "Removed"
          ? "Restore from backup · " + p.backups.length + " snapshots"
          : p.status + " · " + p.containers.length + " containers",
        p.ports.length ? "<small>" + p.ports.join(", ") + "</small>" : "",
      ),
    );
    const external = data.existing.map((c, i) =>
      row("manage:existing/" + i, "box", c.name, c.image + " · " + c.status),
    );
    target.innerHTML =
      '<div class="tools">' +
      tool("refresh", "Refresh", "refresh-cw") +
      tool("import", "Import Compose", "file-up") +
      tool("source", "Add source", "library") +
      (data.power ? tool("power", "Power", "power") : "") +
      "</div>" +
      (data.online ? "" : dockerCheck(data.docker_status)) +
      (live.length ? "<h2>Managed apps</h2>" + list(live) : "") +
      '<h2>App catalog</h2><div class="grid">' +
      cards.join("") +
      "</div>" +
      (external.length ? "<h2>Other containers</h2>" + list(external) : "") +
      '<div class="title"><h2>Web shortcuts</h2>' +
      btn("add", "New shortcut", "plus") +
      "</div>";
    icons();
  } catch (e) {
    target.textContent = e.message;
  }
}
function project(i) {
  const p = panel.projects[i];
  const containers = p.containers.map((c, j) =>
    row(
      "manage:container/" + i + "/" + j,
      "box",
      c.name,
      c.status + " · " + c.ports,
    ),
  );
  const backup = p.backups.map((b) =>
    row(
      "manage:restore/" + i + "/" + b,
      "history",
      date(+b.split("-")[1]),
      b + " · Restore into fresh volumes",
    ),
  );
  const active = p.status !== "Removed";
  dialog(
    p.name,
    "<p>" +
      esc(p.status) +
      "</p>" +
      (p.updateReport
        ? '<p role="status"><b>' + esc(p.updateReport.outcome) +
          "</b> · " + date(p.updateReport.at) + "<br>" +
          esc(p.updateReport.detail) + "</p>"
        : "") +
      (active
        ? list(containers) +
          '<div class="tools">' +
          tool("update/" + i, "Edit & update", "refresh-cw") +
          tool("export/" + i, "Export", "download") +
          tool("backup/" + i, "Back up", "archive") +
          tool("uninstall/" + i, "Uninstall", "trash-2") +
          "</div>"
        : "") +
      "<h3>Local backups</h3>" +
      list(backup),
  );
}
function containerMenu(key, c) {
  const actions =
    c.state === "paused"
      ? ["unpause"]
      : c.state === "running"
        ? ["restart", "stop", "pause"]
        : ["start"];
  dialog(
    c.name,
    "<p>" +
      esc(c.image) +
      "<br>" +
      esc(c.status) +
      "<br>" +
      esc(c.ports) +
      '</p><div class="tools">' +
      actions.map((op) => tool(op + "/" + key, words[op])).join("") +
      tool("logs/" + key, "Logs", "scroll-text") +
      (panel.terminal && c.state === "running"
        ? tool("terminal/" + key, "Terminal", "terminal")
        : "") +
      "</div>",
  );
}
async function runAdmin(data, onDockerUnavailable) {
  const target = panel;
  const actionLabel =
    data.op === "restore"
      ? "Restoring into fresh volumes…"
      : "Waiting for server…";
  if ($(".error")) $(".error").textContent = actionLabel;
  try {
    const fresh = await api("manage");
    if (fresh.host !== target.host)
      throw Error("Server identity changed. Refresh before continuing.");
    if (data.op === "install" && !fresh.online) {
      target.docker_status = fresh.docker_status;
      if (onDockerUnavailable) return onDockerUnavailable(fresh.docker_status);
      throw Error(dockerChecks[fresh.docker_status].join(" ").trim());
    }
    target.ticket = fresh.ticket;
    const result = await api("manage", {
      ...data,
      host: target.host,
      ticket: target.ticket,
    });
    modal.close();
    notify(result.warning || "Request completed");
    await refresh();
    return result;
  } catch (e) {
    try {
      const fresh = await api("manage");
      if (fresh.host === target.host) target.ticket = fresh.ticket;
    } catch {}
    throw e;
  }
}
function appReview(plan, proposal, host, back, dockerStatus) {
  const updating = proposal.op === "update";
  const installAvailable = updating || dockerStatus === "connected";
  const services = plan.services.map(s =>
    '<div class="card"><b>' + esc(s.name) + '</b><p>' + esc(s.image) + '</p>' +
    '<small>Local ports · ' + esc(s.ports.join(", ") || "None") + '</small><p>Storage · ' +
    esc(s.mounts.join(", ") || "No persistent volumes") + '</p><small>CPU · ' +
    esc(s.cpu ?? "No limit") + " / Memory · " + esc(s.memory ?? "No limit") + "</small>" +
    (s.variables.length ? "<p>Environment keys · " + esc(s.variables.join(", ")) + "</p>" : "") + "</div>"
  ).join("");
  dialog("Review " + proposal.name, (updating ? "" : dockerCheck(dockerStatus)) +
    '<div class="drive-panel"><b>Server · ' + esc(m.host) +
    '</b><small>Ports are local to this server. Only use images you trust.</small>' + services +
    (plan.removed.length ? '<p role="alert">Volumes no longer attached · ' + esc(plan.removed.join(", ")) + "</p>" : "") +
    (updating ? "<p>The app will stop for a backup. Harbor checks the replacement and attempts rollback if startup fails.</p>" : "") +
    '</div><div class="tools"><button type="button" class="outline" id="edit-proposal">Edit configuration</button>' +
    (installAvailable ? "" : '<button type="button" class="outline" id="retry-docker">Check Docker again</button>') + '</div>',
    installAvailable ? (updating ? "Back up & update" : "Install app") : null, () => {
      if (host !== panel.host) throw Error("Server changed. Refresh Apps.");
      return runAdmin(proposal, status => {
        if (modal.open && edit.isConnected) appReview(plan, proposal, host, back, status);
      });
    });
  const edit = $("#edit-proposal");
  edit.onclick = back;
  const retry = $("#retry-docker");
  if (retry) retry.onclick = async () => {
    retry.disabled = true;
    try {
      const fresh = await api("manage");
      if (!modal.open || !retry.isConnected) return;
      if (panel.host !== host || fresh.host !== host) throw Error("Server changed. Refresh Apps.");
      panel.docker_status = fresh.docker_status;
      appReview(plan, proposal, host, back, fresh.docker_status);
    } catch (err) {
      if (modal.open && retry.isConnected) notify(err.message);
    } finally {
      retry.disabled = false;
    }
  };
}

async function manage(key, draft) {
  const [op, index, extra] = key.split("/");
  if (op === "refresh") return loadManager();
  if (op === "project") return project(index);
  if (op === "power")
    return dialog(
      "Host power · " + m.host,
      tool("reboot", "Reboot", "refresh-cw") +
        tool("poweroff", "Shut down", "power"),
    );
  if (op === "existing" || op === "container")
    return containerMenu(
      index + (extra ? "/" + extra : ""),
      extra ? panel.projects[index].containers[extra] : panel.existing[index],
    );
  const p = panel.projects[index];
  const post = (data) => api("manage", { ...data, host: panel.host });
  if (["install", "update", "export", "import", "source"].includes(op)) {
    let value = draft ? draft.compose :
      op === "install"
        ? panel.catalog[index]
        : op === "update" || op === "export"
          ? (await post({ op: "export", name: p.name })).compose
          : "";
    if (op === "export") {
      const url = URL.createObjectURL(new Blob([value], { type: "text/yaml" }));
      dialog(
        "Export " + p.name,
        '<p>Includes environment values and passwords. Keep this file private.</p><a class="primary" download="' +
          esc(p.name) +
          '.yaml" href="' +
          url +
          '">Download YAML</a>',
      );
      modal.addEventListener("close", () => URL.revokeObjectURL(url), {
        once: true,
      });
      return;
    }
    const updating = op === "update",
      source = op === "source";
    return dialog(
      source
        ? "Add catalog source"
        : updating
          ? "Update " + p.name
          : "Install on " + m.host,
      (source || updating ? "" : dockerCheck(panel.docker_status)) +
      (updating
        ? ""
        : field(
            "name",
            source ? "Catalog name" : "Project name",
            "text",
            draft?.name ?? (op === "install" ? index : ""),
          )) +
        '<label>Compose YAML<textarea rows="12" required name="compose" spellcheck="false" placeholder="services:">' +
        esc(value) +
        "</textarea></label>" +
        "<small>Review images, ports, named volumes, environment and limits (cpus, mem_limit). Ports bind to loopback. Only install trusted images.</small>" +
        (updating
          ? "<p>Harbor stops the app, backs up its data and checks the replacement for 15 seconds after startup. If checks fail, Harbor removes the replacement and attempts to restart the previous services.</p>"
          : ""),
      source ? "Save source" : "Review changes",
      async d => {
        if (source) return runAdmin({...d, op:"source"});
        const form = modal.querySelector("form"), host = panel.host;
        const proposal = {...d, name: updating ? p.name : d.name, op: updating ? "update" : "install"};
        const [plan, fresh] = await Promise.all([
          post({...proposal, op:"review", update:updating}),
          updating ? panel : api("manage"),
        ]);
        if (!modal.open || !form.isConnected) return;
        if (panel.host !== host || fresh.host !== host) throw Error("Server changed. Refresh Apps.");
        panel.docker_status = fresh.docker_status;
        appReview(plan, proposal, host, () => manage(key, proposal), fresh.docker_status);
      },
    );
  }
  if (["backup", "restore", "uninstall"].includes(op))
    return dialog(
      words[op] + " " + p.name + "?",
      "<p>" +
        esc(m.host) +
        " · " +
        (op === "restore"
          ? "Restore " +
            date(+extra.split("-")[1]) +
            " to new volumes. Preserve the current data first."
          : op === "backup"
            ? "Stop the app briefly to capture all declared volumes."
            : "Remove the containers. Retain backups and volumes on this host.") +
        "</p>",
      words[op],
      () => runAdmin({ op, name: p.name, backup: extra }),
    );
  if (["poweroff", "reboot"].includes(op))
    return dialog(
      words[op] + " " + m.host + "?",
      "<p>This interrupts all services on the host.</p>" +
        field("password", "Owner password", "password"),
      words[op],
      (d) => runAdmin({ op, ...d }),
    );
  const c = extra ? p.containers[extra] : panel.existing[index];
  if (op === "logs") {
    const result = await post({ op, id: c.id });
    return dialog(
      "Logs · " + c.name,
      '<pre class="console">' +
        esc(result.output || "No output yet.") +
        "</pre>" +
        tool(key, "Refresh", "refresh-cw"),
    );
  }
  if (op === "terminal")
    return dialog(
      "Terminal · " + c.name,
      "<p>Run one shell command inside the container. Commands can modify its data.</p>" +
        field("command", "Command") +
        field("password", "Owner password", "password"),
      "Run",
      async (d) => {
        const res = await runAdmin({ op, id: c.id, ...d });
        dialog(
          "Output",
          '<pre class="console">' +
            esc(res.output || "Command completed.") +
            "</pre>",
        );
      },
    );
  return dialog(
    words[op] + " " + c.name + "?",
    "<p>Server · " + esc(m.host) + "</p><p>" + esc(c.image) + "</p>",
    words[op],
    () => runAdmin({ op, id: c.id }),
  );
}
