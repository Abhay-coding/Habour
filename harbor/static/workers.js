const workerButton = (op, label, symbol, style = "outline") =>
  btn("pool:" + op, label, symbol, style);
const workerPost = (op, data = {}) => api("workers", { op, ...data });
function workerEstimate(w) {
  const estimate = w.estimate;
  if (!estimate) return w.status;
  if (estimate.reason) return estimate.reason;
  const seconds = estimate.seconds;
  const duration = seconds < 60 ? seconds + " sec" : Math.ceil(seconds / 60) + " min";
  return "Estimated " + duration + " · " + (estimate.joules / 3600).toFixed(2) + " Wh";
}

function workerStatus(w) {
  if (w.status === "Busy" && w.stats?.hot) return "Cooling down";
  if (w.status === "Busy" && w.stats?.ram < 1024) return "Low memory";
  if (w.status !== "Available") return w.status;
  if (w.tasks.length) return "Working";
  return w.resting ? "Automatic placement paused" : "Available";
}

function workerLine(w) {
  const stats = w.stats;
  return row(
    "pool:settings/" + w.id,
    "laptop",
    w.name,
    [
      workerStatus(w),
      ...w.tasks,
      w.start === w.end ? "All day" : w.start + ":00–" + w.end + ":00 server time",
      w.battery ? "Battery allowed" : "Plugged in only",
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
    const ready = workers.filter(w => workerStatus(w) === "Available").length;
    target.innerHTML =
      '<div class="title"><h2>Trusted workers</h2>' +
      workerButton("pair", "Pair worker", "plus", "") +
      "</div>" +
      (workers.length
        ? '<div class="topology" aria-label="Device map"><div class="between worker-summary"><b>' +
          ready + " of " + workers.length + " available</b>" + workerButton("refresh", "Refresh workers", "refresh-cw", "") +
          "</div>" +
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
  if (op === "refresh") return loadWorkers();
  if (op === "pair") {
    dialog("Pair a worker", '<p id="invite-start">Creating invitation…</p>');
    const start = $("#invite-start");
    const target = (await api("home")).privateUrl || location.origin;
    if (!modal.open || !start.isConnected) return;
    const { id, code } = await workerPost("invite");
    const cancel = () => workerPost("invite-status", { id, cancel: true }).catch(() => {});
    if (!modal.open || !start.isConnected) return cancel();
    const remote = target.startsWith("https://");
    dialog(
      "Pair a worker",
      (remote
        ? '<p>On the other PC open Harbor.exe, choose <b>Join as worker</b> and paste this invitation.</p><input aria-label="Worker invitation" readonly value="' +
          esc(target + "/#worker/" + code) + '">' +
          workerButton("copy", "Copy invitation", "copy", "primary")
        : "<p>Local setup only. For another PC, first set up <b>Devices → Phone access → Connect an iPhone or PC</b>, then create a new code.</p>") +
        (remote ? "<details><summary>Command line setup</summary>" : "") +
        '<pre class="console">python -m harbor.worker --pair ' +
        esc(target) +
        '</pre><p>Enter this single-use code when prompted.</p><pre class="console">' +
        esc(code) + "</pre>" + (remote ? "</details>" : "") +
        '<p role="status" id="pair-state">Waiting for the computer…</p>' +
        '<p>Invitation expires in <span id="pair-time">2:00</span></p>' +
        workerButton("pair", "New code", "refresh-cw") +
        workerButton("done", "Cancel", "x"),
    );
    return watchPairing("pool:pair", () => workerPost("invite-status", { id }), cancel,
      (name) => dialog(
        "Worker paired",
        "<p><b>" + esc(name) + "</b> joined your server. Select it in Devices to set its working hours and power preferences.</p>" +
          workerButton("done", "Done", "check", "primary"),
      ),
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
  const video = op === "choose" || op === "auto" ? id : op === "send" ? job : null;
  const { workers } = await api("workers" + (video ? "?video=" + encodeURIComponent(video) : ""));
  if (op === "choose") {
    return dialog(
      "Choose a worker",
      (workers.length
        ? workerButton("auto/" + id, "Choose automatically", "route", "primary")
        : "") +
        (workers.length ? "<p>Or choose one computer. Estimates include transfer time and use your power settings. No video is sent until you approve.</p>" : "<p>Pair a trusted computer to process this video.</p>") +
        (workers.length
          ? list(
              workers.map((w) =>
                row(
                  "pool:send/" + w.id + "/" + id,
                  "monitor",
                  w.name,
                  workerEstimate(w) +
                    (w.mac && w.status === "Offline" ? " · Can request wake" : ""),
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
        "</p><p>Allow only checked computers to receive this original video. Harbor uses your speed and energy preferences and retries on another selection if needed. While this video waits locally, a selected computer can take it when free. Starting locally or pausing ends automatic placement.</p>" +
        workers
          .map((w) => check(w.id, esc(w.name + " · " + workerEstimate(w))))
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
        "</p><p>" + esc(workerEstimate(w)) + "</p><p>This approves the job and sends the original file to " +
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
      check("wake", "Wake it for videos I approved for it", w.wake) +
      '<label>Wake-on-LAN address (optional)<input name="mac" placeholder="00:11:22:33:44:55" value="' +
      esc(w.mac) +
      '"></label><small>Leave blank to disable wake requests. Harbor sends at most three automatic requests a day.</small>' +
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
        wake: !!d.wake,
        mac: d.mac.trim(),
      });
      modal.close();
      await loadWorkers();
    },
  );
}
