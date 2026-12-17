const workerButton = (op, label, symbol, style = "outline") =>
  btn("pool:" + op, label, symbol, style);
const workerPost = (op, data = {}) => api("workers", { op, ...data });
function workerLine(w) {
  const stats = w.stats;
  return row(
    "pool:settings/" + w.id,
    "laptop",
    w.name,
    [
      w.status,
      ...w.tasks,
      stats
        ? stats.cores +
          " cores · " +
          stats.arch +
          " · " +
          stats.cpu +
          "% CPU · " +
          size(stats.ram * 1024 ** 2) +
          " free memory · " +
          date(stats.seen)
        : "Waiting for first check-in",
    ].join(" · "),
  );
}
async function loadWorkers() {
  const target = $("#workers");
  if (!target) return;
  try {
    const { workers, local, history } = await api("workers");
    if (!target.isConnected) return;
    target.innerHTML =
      '<div class="title"><h2>Trusted workers</h2>' +
      workerButton("pair", "Pair worker", "plus", "") +
      "</div>" +
      (workers.length
        ? '<div class="topology" aria-label="Device map">' +
          row(
            "Activity",
            "server",
            m.host,
            "Local server · " + (local.join(", ") || "Idle"),
          ) +
          '<div class="branches">' +
          workers.map(workerLine).join("") +
          "</div></div>"
        : '<div class="card"><h3>Share video processing</h3><p class="muted">Pair a computer, then choose which video jobs it can run. Files stay here until you send a job.</p></div>') +
      (history.length
        ? "<h3>Placement history</h3>" +
          list(
            history.map((h) =>
              row(
                "Activity",
                "route",
                h.text,
                h.kind + " · " + date(h.at) + " · " + h.job.slice(0, 6),
              ),
            ),
          )
        : "");
    icons();
  } catch (error) {
    target.textContent = error.message;
  }
}
async function poolAction(command) {
  const [op, id, job] = command.split("/");
  if (op === "pair") {
    const target = (await api("home")).privateUrl || location.origin;
    const result = await workerPost("invite");
    const invite = target + "/#worker/" + result.code;
    return dialog(
      "Pair a worker",
      (target.startsWith("https://")
        ? '<p>On the other PC open Harbor.exe, choose Join as worker and paste this invitation within two minutes.</p><input aria-label="Worker invitation" readonly value="' +
          esc(invite) +
          '">' +
          btn("pool:copy", "Copy invitation", "copy")
        : "<p>For another computer, enable private pairing first. This address works on this computer only.</p>") +
        '<p>Command line setup</p><pre class="console">python -m harbor.worker --pair ' +
        esc(target) +
        '</pre><p>Enter this single-use code within two minutes.</p><pre class="console">' +
        esc(result.code) +
        "</pre><p>Use a private HTTPS address for a different machine. A loopback address works on this computer only.</p>" +
        workerButton("done", "Done", "check", "primary"),
    );
  }
  if (op === "copy") {
    const field = $("dialog input[readonly]");
    field.select();
    await navigator.clipboard.writeText(field.value);
    return notify("Invitation copied");
  }
  if (op === "done") {
    modal.close();
    return loadWorkers();
  }
  const { workers } = await api("workers");
  if (op === "choose") {
    return dialog(
      "Choose a worker",
      (workers.length
        ? workerButton("auto/" + id, "Choose automatically", "route", "primary")
        : "") +
        "<p>Or send this video to one computer.</p>" +
        (workers.length
          ? list(
              workers.map((w) =>
                row(
                  "pool:send/" + w.id + "/" + id,
                  "monitor",
                  w.name,
                  w.status +
                    (w.mac && w.status === "Offline" ? " · Wake enabled" : ""),
                ),
              ),
            )
          : btn("Devices", "Pair a worker in Devices", "laptop", "primary")),
    );
  }
  if (op === "auto") {
    const task = (await api("compute")).jobs.find((j) => j.id === id);
    if (!task) throw Error("Job is no longer available.");
    return dialog(
      "Automatic placement",
      "<p>" +
        esc(task.path) +
        "</p><p>Allow only checked computers to receive this original video. Harbor chooses the fastest available option and retries on another selection if needed. If none qualify, the server takes over.</p>" +
        workers
          .map((w) => check(w.id, esc(w.name + " · " + w.status)))
          .join(""),
      "Approve & schedule",
      async (data) => {
        const selected = workers.filter((w) => data[w.id]).map((w) => w.id);
        if (!selected.length) throw Error("Choose at least one computer.");
        await workerPost("auto", { id, workers: selected });
        modal.close();
        await action("Activity");
      },
    );
  }
  const w = workers.find((item) => item.id === id);
  if (!w) throw Error("Worker is no longer paired.");
  if (op === "send") {
    const task = (await api("compute")).jobs.find((j) => j.id === job);
    if (!task) throw Error("Job is no longer available.");
    return dialog(
      "Send to " + w.name + "?",
      "<p>" +
        esc(task.path) +
        "</p><p>This approves the job and sends the original file to " +
        esc(w.name) +
        ". If the worker disconnects, Harbor will retry locally.</p>",
      "Approve & send",
      async () => {
        await workerPost("send", { id: job, worker: id });
        modal.close();
        document.activeElement?.blur();
        await action("Activity");
      },
    );
  }
  if (op === "revoke")
    return dialog(
      "Revoke " + w.name + "?",
      "<p>Access ends immediately. Assigned jobs return to this server. Copies already downloaded cannot be recalled.</p>",
      "Revoke access",
      async () => {
        await workerPost("revoke", { worker: id });
        modal.close();
        await loadWorkers();
      },
    );
  dialog(
    w.name,
    "<p>" +
      esc(w.status) +
      " · " +
      (w.stats ? size(w.stats.free) + " disk available" : "No telemetry") +
      '</p><div class="limits">' +
      field("start", "Start hour", "number", w.start) +
      field("end", "End hour", "number", w.end) +
      "</div><small>Server time, 0–23. Equal hours allow all day.</small>" +
      '<div class="limits">' +
      field("mbps", "Link · Mbps", "number", w.mbps) +
      field("watts", "Load · watts", "number", w.watts) +
      "</div><small>Estimates used for automatic placement.</small>" +
      check("battery", "Allow jobs on battery power", w.battery) +
      '<label>Wake-on-LAN address (optional)<input name="mac" placeholder="00:11:22:33:44:55" value="' +
      esc(w.mac) +
      '"></label><small>Leave blank to disable wake requests. Wake only runs when you send a job to this offline device.</small>' +
      workerButton("revoke/" + id, "Revoke worker", "unlink", ""),
    "Save availability",
    async (d) => {
      await workerPost("policy", {
        worker: id,
        start: Number(d.start),
        end: Number(d.end),
        mbps: Number(d.mbps),
        watts: Number(d.watts),
        battery: !!d.battery,
        mac: d.mac.trim(),
      });
      modal.close();
      await loadWorkers();
    },
  );
}
