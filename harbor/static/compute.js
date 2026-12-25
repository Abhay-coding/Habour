let computeState;
const computeButton = (key, text, symbol, css = "outline") =>
  btn("compute:" + key, text, symbol, css);
const computePost = (op, values = {}) => api("compute", { op, ...values });

function jobDuration(seconds) {
  return seconds < 60 ? "under a minute" : "about " + Math.ceil(seconds / 60) + " min";
}

function jobGroup(job) {
  if (["Ready", "Failed", "Cancelled"].includes(job.state)) return "finished";
  if (["Running", "Assigned", "Remote"].includes(job.state)) return "running";
  if (job.state === "Paused" || !job.approved) return "review";
  return "waiting";
}

function queueGlance(jobs, focus) {
  const target = $("#queue-glance");
  if (!target) return;
  const groups = {running:"In progress", review:"Needs input", waiting:"Waiting", finished:"History"};
  const counts = {running:0, review:0, waiting:0, finished:0};
  for (const job of jobs) counts[jobGroup(job)]++;
  const next = jobs.find(j => jobGroup(j) === "review") || jobs.find(j => jobGroup(j) === "waiting");
  const note = focus ? "Focus mode is holding background work." :
    next ? (next.kind === "index" ? "Library indexing" : next.path) + " · " + next.reason :
    counts.running ? "Processing now. Select a group for details." : "No active jobs.";
  if (target.querySelector(".queue-groups")) {
    for (const [key, value] of Object.entries(counts))
      target.querySelector('[data-action="compute:group/' + key + '"] strong').textContent = value;
    target.querySelector("p").textContent = note;
    return;
  }
  target.innerHTML = '<section class="card queue-summary"><div class="between"><h2>Work queue</h2>' +
    computeButton("jump", "View queue", "arrow-down", "") + '</div><div class="queue-groups">' +
    Object.entries(groups).map(([key, label]) => '<button data-action="compute:group/' + key +
      '"><strong>' + counts[key] + '</strong>' + label + '</button>').join("") +
    '</div><p class="muted">' + esc(note) + '</p></section>';
}

function jobCard(job) {
  const done = ["Failed", "Cancelled", "Ready"].includes(job.state);
  const index = job.kind === "index";
  const controls = done
    ? job.state === "Ready" && !index
      ? computeButton("play/" + job.id, "Play", "play", "primary")
      : ""
    : (job.approved && job.state !== "Paused"
        ? computeButton("pause/" + job.id, "Pause", "pause")
        : computeButton(
            "resume/" + job.id,
            job.approved ? "Resume" : "Approve",
            "play",
            "primary",
          )) +
      computeButton(
        "prioritize/" + job.id,
        job.priority === 3 ? "Lower priority" : "Prioritize",
        "arrow-up",
      ) +
      computeButton("cancel/" + job.id, "Cancel", "x", "");
  return (
    '<article class="work"><div>' +
    icon(index ? "folder-search" : "film") +
    "<div><h3>" +
    esc(index ? (job.routine ? "Daily index refresh" : "Library indexing") : job.path) +
    "</h3><small>" +
    esc(({index:"Index files", transcode:"Convert video", remux:"Repackage video"})[job.kind] || job.kind) +
    (job.placement ? " · " + esc(job.placement) : "") + "<br>" +
    esc(job.state + " · " + job.reason) +
    (!done && job.estimate && job.placement === "Local server" ? " · " + jobDuration(job.estimate) + " total" : "") +
    (index ? " · " + job.count + " files" : "") +
    '</small></div></div><div class="tools">' +
    controls +
    (!index && ["Suggested", "Queued", "Waiting", "Paused"].includes(job.state)
      ? workerButton("choose/" + job.id, "Send to worker", "laptop")
      : "") +
    "</div></article>"
  );
}
async function loadCompute(force = false) {
  const target = $("#compute");
  if (!target || demo || (!force && target.contains(document.activeElement))) return;
  // A slower poll must not replace the result of a later queue action.
  const request = Symbol();
  target.computeRequest = request;
  try {
    const s = await api("compute");
    if (target.computeRequest !== request || !target.isConnected || (!force && target.contains(document.activeElement))) return;
    computeState = s;
    const p = s.prefs;
    queueGlance(s.jobs, p.focus);
    const waiting = s.jobs.filter(
      (j) => !["Cancelled", "Failed", "Ready"].includes(j.state),
    );
    const completed = s.jobs.filter((j) => !waiting.includes(j));
    target.innerHTML =
      row(
        "compute:health",
        "activity",
        "Server health",
        s.health.status + (s.health.findings.length ? " · " + s.health.findings.length + " to review" : ""),
        '<strong class="health-score">' + (s.health.score == null ? "—" : s.health.score + "/100") + "</strong>",
      ) +
      row(
        "compute:center",
        "shield-check",
        "Self-healing center",
        s.routines.reserved ? "Capacity reserved · until " + date(s.routines.reserved)
          : s.care.limit || s.care.status,
      ) +
      row(
        "compute:care",
        "heart-pulse",
        "Server care",
        (s.care.enabled ? "Automatic · " : "Basic · ") + s.care.status,
      ) +
      row(
        "compute:storage",
        "hard-drive",
        "Storage care",
        "Disk health · " + s.storage.health + " · " + s.forecast.disk,
      ) +
      row(
        "compute:predictive",
        "activity",
        "Predictive maintenance",
        s.predictive.status,
      ) +
      row(
        "compute:network",
        "server",
        "Private access",
        s.network.status,
      ) +
      '<div class="between"><h2 id="queue-heading" tabindex="-1">Compute</h2>' +
      computeButton("settings", "Preferences", "sliders-horizontal", "") +
      "</div>" +
      '<div class="tools">' +
      computeButton(
        "focus",
        p.focus ? "Exit focus mode" : "Focus mode",
        "moon",
        p.focus ? "primary" : "outline",
      ) +
      computeButton("index", "Index files", "folder-search") +
      (s.indexed ? computeButton("find", "Search index", "search") : "") +
      computeButton("recovery", "Recovery", "heart-pulse") +
      "</div>" +
      Object.values(s.rules)
        .filter((rule) => rule.alert || rule.status === "Retry limit reached" || rule.resume_at)
        .map(
          (rule) =>
            '<p role="alert" class="warning">' +
            esc(rule.name) +
            (rule.alert ? " · " + esc(rule.alert) : rule.resume_at
              ? " · Frequent restarts. Next eligible check " + date(rule.resume_at)
              : " · Automatic recovery stopped after three attempts.") +
            "</p>",
        )
        .join("") +
      '<div class="card queue">' +
      (p.focus
        ? '<p class="warning">Background work is on hold until you exit focus mode.</p>'
        : "") +
      (waiting.length
        ? waiting.map(jobCard).join("")
        : '<p class="muted">' +
          (p.autoIndex || p.autoMedia
            ? "Queue empty"
            : "Approval required for new jobs") +
          "</p>") +
      completed.slice(0, 3).map(jobCard).join("") +
      (completed.length > 3
        ? computeButton("history", "All completed jobs", "history", "")
        : "") +
      "</div>" +
      '<div class="title"><h2>Capacity outlook</h2><small>' +
      s.samples +
      " samples</small></div>" +
      '<div class="outlook">' +
      ["disk", "cpu", "ram", "gpu"]
        .map(
          (k, i) =>
            '<div class="card"><small>' +
            ["Storage", "CPU", "Memory", "GPU"][i] +
            "</small><h3>" +
            esc(s.forecast[k]) +
            "</h3></div>",
        )
        .join("") +
      "</div>" +
      '<p class="muted">Sampled every five minutes. Trends need six hours of data.</p>' +
      (s.events.length
        ? list(
            s.events
              .slice(0, 6)
              .map(
                (e) =>
                  '<div class="row">' +
                  icon("activity") +
                  "<b>" +
                  esc(e.text) +
                  "</b><small>" +
                  date(e.at) +
                  "</small></div>",
              ),
          )
        : "") +
      '<div class="title"><h2>Server history</h2></div>';
    icons();
  } catch (e) {
    if (target.computeRequest === request && target.isConnected) {
      target.textContent = e.message;
      $("#queue-glance").innerHTML = row("compute:retry", "refresh-cw", "Refresh queue", "Current jobs unavailable");
    }
  }
}

async function computeAction(key) {
  const [op, id] = key.split("/");
  if (op === "retry") return loadCompute(true);
  if (op === "jump") {
    const heading = $("#queue-heading");
    heading.focus({preventScroll:true});
    heading.scrollIntoView({block:"start"});
    return;
  }
  if (op === "group") {
    const selected = computeState.jobs.filter(job => jobGroup(job) === id);
    const labels = {running:"In progress", review:"Needs input", waiting:"Waiting", finished:"History"};
    return dialog(labels[id], selected.map(jobCard).join("") ||
      '<p class="muted">No jobs in this group.</p>');
  }
  if (op === "play") return player("id=" + id, "Adapted video");
  if (op === "recovery") {
    const s = await api("compute?services=1");
    const items = s.services.slice();
    for (const [target, rule] of Object.entries(s.rules))
      if (!items.some((c) => c.id === target))
        items.push({ name: rule.name, id: target, status: "Unavailable" });
    dialog(
      "Service recovery",
      "<p>Harbor restarts one service per check, up to three times per service in a rolling hour. Five healthy minutes reset consecutive failures. Stopping a service here disables recovery.</p>" +
        (items.length
          ? items
              .map((c) => {
                const rule = s.rules[c.id];
                const report = rule?.report;
                const warning = rule?.alert
                  ? '<p role="status"><b>Needs attention</b><br>' + esc(rule.alert) + "</p>"
                  : "";
                return (
                  '<div class="work"><div><div><b>' +
                  esc(c.name) +
                  "</b><small>" +
                  esc(
                    rule
                      ? rule.status + (rule.attempts ? " · " + rule.attempts + "/3 consecutive attempts" : "") +
                        (rule.resume_at ? " · Next eligible check " + date(rule.resume_at) : "")
                      : c.status,
                  ) +
                  "</small>" +
                  warning +
                  (report
                    ? "<details><summary>Recovery report</summary><p>" +
                      esc(report.diagnosis) + "</p>" +
                      (report.occurrences > 1
                        ? "<p><b>" + report.occurrences + " matching incidents</b><br>" +
                          report.priorRepairs + " earlier recoveries with restarts in the preceding 24 hours.</p>"
                        : "") +
                      (report.blocker ? "<p>Last blocker · " + esc(report.blocker) + "</p>" : "") +
                      "<small>Detected · " + date(report.started) +
                      "<br>Restart attempts · " + report.attempts +
                      (report.lastAttempt ? "<br>Last attempt · " + date(report.lastAttempt) : "") +
                      (report.resolved ? "<br>Stable · " + date(report.resolved)
                        : "<br>Last check · " + date(report.checked)) +
                      "</small></details>"
                    : "") +
                  "</div></div>" +
                  computeButton(
                    (rule ? "disable/" : "enable/") + c.id,
                    rule ? "Disable" : "Enable",
                    rule ? "shield-off" : "shield-check",
                  ) +
                  "</div>"
                );
              })
              .join("")
          : '<p class="muted">Install a managed app to enable recovery.</p>'),
    );
    return;
  }
  if (op === "enable" || op === "disable") {
    await computePost("recovery", { id, enabled: op === "enable" });
    return computeAction("recovery");
  }
  const s = computeState,
    p = s?.prefs;
  if (op === "network") {
    const { network, care } = await api("compute");
    return dialog(
      "Private access",
      '<p role="status"><b>' + esc(network.status) + "</b><br>" +
      (network.checked ? "Last check · " + date(network.checked) : "No private check yet") +
      "</p><p>Windows reconnect attempts · " + network.attempts +
      " of 3<br>Automatic recovery · " + (care.enabled ? "On" : "Off") +
      "</p><p>Windows can reconnect private access you enabled during this session. Use the launcher to disable it or start a new session. Manually configured HTTPS addresses are monitored only.</p>" +
      computeButton("care", "Server care", "heart-pulse", "primary")
    );
  }
  if (op === "center") {
    const { routines, predictive, care, storage, rules } = await api("compute");
    const habit = predictive.routine;
    const pattern = habit
      ? esc(habit.name) + " · " + date(habit.at) + "<br>" +
        habit.matches + " of " + habit.days + " sampled " +
        (habit.group === "all" ? "days" : esc(habit.group) + "s")
      : predictive.enabled ? "Learning from repeated playback and focus sessions." : "Predictive maintenance is off.";
    return dialog(
      "Self-healing center",
      '<section class="health-summary"><b>' + esc(care.status) +
      '</b><p>' + esc(care.limit || "Standard workload limits") +
      (routines.reserved ? "<br>Capacity reserved until " + date(routines.reserved) : "") +
      "</p><small>Next idle window · " +
      (predictive.window ? date(predictive.window) : "No prediction") + "</small></section>" +
      "<p><b>Usage pattern</b><br>" + pattern + "</p>" +
      row("compute:learning", "activity", "Prediction accuracy",
        routines.feedback.accuracy == null ? "Waiting for completed forecasts" :
          routines.feedback.accuracy + "% matched · Last 14 days") +
      row("compute:coordination", "clock", "Maintenance plan",
        routines.windowEnd ? "Finish before " + date(routines.windowEnd) : "Job estimates and waiting reasons") +
      row("compute:routines", "sliders-horizontal", "Maintenance routines",
        "Daily index " + (routines.index ? "on" : "off") + " · " +
        (routines.energy ? "Energy-aware placement" : "Fastest placement")) +
      row("compute:reports", "activity", "Daily reports",
        routines.reports.length + " days with readings") +
      row("compute:storage", "hard-drive", "Backup verification", storage.schedule.status) +
      row("compute:recovery", "heart-pulse", "Service recovery",
        Object.values(rules).some(rule => rule.alert) ? "Needs attention · Review recovery reports" :
          Object.keys(rules).length + " rules enabled") +
      row("compute:predictive", "activity", "Predictive maintenance", predictive.status) +
      row("compute:care", "server", "Server care", care.enabled ? "Automatic" : "Basic")
    );
  }
  if (op === "coordination") {
    const { routines, storage, jobs, predictive, care } = await api("compute");
    const scan = jobs.find(j => j.kind === "index" && !["Ready", "Cancelled", "Failed"].includes(j.state));
    const status = scan ? scan.state + " · " + scan.reason :
      !routines.index ? "Daily refresh off" : !care.enabled || !predictive.enabled ?
        "Daily refresh needs server care and predictions" : routines.indexStatus;
    const check = storage.schedule;
    const busy = jobs.some(j => j.state === "Running");
    const waiting = busy && check.status === "Scheduled" && check.due <= Date.now() / 1000;
    return dialog(
      "Maintenance plan",
      '<section class="health-summary"><strong>One local job at a time</strong><p>' +
        (routines.windowEnd ? "Finish before " + date(routines.windowEnd) :
          "No upcoming cutoff. Live safety checks still apply.") +
        "</p><small>Automatic starts leave 20% extra time or at least two minutes.</small></section>" +
        "<p><b>Library scan · " + jobDuration(routines.indexSeconds) + "</b><br>" + esc(status) + "</p>" +
        "<p><b>Backup verification" + (check.estimate ? " · " + jobDuration(check.estimate) : "") +
        "</b><br>" + esc(waiting ? "Waiting for local work" : check.status) + "</p>" +
        "<p>Estimates use up to five successful runs. Video estimates appear in Activity. Prioritize a job to skip the forecast wait. Safety limits still apply.</p>" +
        computeButton("center", "Back", "arrow-left")
    );
  }
  if (op === "learning") {
    const { routines, predictive } = await api("compute");
    const f = routines.feedback;
    const total = f.hits + f.misses;
    return dialog(
      "Prediction accuracy",
      '<section class="health-summary"><strong>' +
        (total ? f.accuracy + "% matched" : "Learning your routine") +
        "</strong><p>" + (total ? f.hits + " of " + total + " predictions matched observed use." :
          "No completed forecasts with enough readings yet.") +
        "</p><small>Last 14 days · " + (predictive.enabled ? "Learning on this server" : "Learning paused") +
        "</small></section>" +
        "<p>Unconfirmed predictions · " + f.misses +
        "<br>Unexpected activity · " + f.surprises +
        "<br>Unused reservations · " + f.unused +
        "<br>Incomplete hours skipped · " + f.skipped +
        "<br>Patterns paused · " + f.muted + "</p>" +
        "<p>Harbor checks playback, focus and resource demand separately. Two misses pause a pattern for that hour. Two matching days bring it back.</p>" +
        '<div class="tools">' + computeButton("center", "Back", "arrow-left") +
        computeButton("reset-learning", "Reset learning", "refresh-cw") + "</div>"
    );
  }
  if (op === "reset-learning") {
    return dialog("Reset learning?",
      "<p>Harbor will forget past predictions and learn from new readings. Daily reports, safety limits and backup history stay intact.</p>",
      "Confirm reset", async () => {
        await computePost("reset-learning", { confirm: true });
        modal.close();
        await loadCompute(true);
        await computeAction("learning");
      });
  }
  if (op === "routines") {
    const { routines, predictive, care } = await api("compute");
    return dialog(
      "Maintenance routines",
      check("index", "Refresh the search index daily", routines.index) +
      "<small>Runs at most once every 24 hours when idle. Pausing keeps it on hold. Cancelling turns off the routine.</small>" +
      (care.enabled && predictive.enabled ? "" : "<p>Turn on automatic server care and predictive maintenance to run daily refreshes.</p>") +
      (routines.lastIndex ? "<small>Last index · " + date(routines.lastIndex) + "</small>" : "") +
      check("energy", "Prefer lower energy use", routines.energy) +
      "<small>For automatic placement, choose the lowest estimated energy among approved computers that are nearly as fast as the quickest one. The energy profile sets how much slower is acceptable. High priority videos favor speed.</small>",
      "Save routines",
      async (data) => {
        await computePost("routines", { index: !!data.index, energy: !!data.energy });
        modal.close();
        await loadCompute(true);
        await computeAction("center");
      },
    );
  }
  if (op === "reports") {
    const { routines, pilot } = await api("compute");
    const sum = key => pilot.days.reduce((n, day) => n + (Number(day[key]) || 0), 0);
    const recovered = sum("recovered");
    const count = (key, singular, plural = singular + "s") =>
      sum(key) + " " + (sum(key) === 1 ? singular : plural);
    return dialog(
      "Daily reports",
      '<section class="health-summary"><strong>Automatic care</strong>' +
      '<p>' + count("observed", "day") + ' observed in the last week<br>' +
      count("recovered", "verified recovery", "verified recoveries") + ' · ' + count("manual", "manual action") +
      (recovered ? '<br>Average recovery · ' + Math.ceil(sum("seconds") / recovered / 60) + ' min' : '') +
      '</p><small>' + count("stalls", "playback stall") + '<br>' +
      count("playbackHolds", "job", "jobs") + ' paused for video<br>' +
      count("overdue", "day") + ' with overdue backups<br>' +
      count("unnecessary", "alert") + ' marked unnecessary</small></section>' +
      "<p>Server dates · up to seven days. Each reading is a snapshot taken about five minutes apart.</p>" +
      (routines.reports.map((r) =>
        '<section class="daily-report"><div class="between"><b>' + esc(r.date) +
        "</b><small>" + r.samples + " readings</small></div>" +
        "<p>Average CPU " + r.cpu + "% · Peak RAM " + r.ram + "%" +
        (r.temp == null ? "" : "<br>Peak temperature " + r.temp + " °C") +
        "</p><small>" + (r.tracked
          ? "Of " + r.tracked + " tracked readings, " + r.limits + " showed reduced load and " + r.holds + " showed holds."
          : "Workload tracking unavailable for these readings.") + "</small></section>"
      ).join("") || "<p>Waiting for the first server reading.</p>") +
      computeButton("center", "Self-healing center", "shield-check")
    );
  }
  if (op === "health") {
    const { health, care } = await api("compute");
    const score = health.score;
    return dialog(
      "Server health",
      '<section class="health-summary"><div class="between"><strong>' +
        (score == null ? "—" : score + "/100") + "</strong><b>" + esc(health.status) +
        "</b></div>" +
        (score == null ? "" : '<meter aria-label="Health score" min="0" max="100" value="' + score + '"></meter>') +
        "</section>" +
        (health.findings.length ? "<h3>What to review</h3>" + health.findings.map((f) =>
          row("compute:" + f.action, f.critical ? "alert-triangle" : "activity",
            f.area, f.message, score == null ? "" : "<bdi>−" + f.loss + "</bdi>")
        ).join("") : "") +
        (care.limit ? "<p>Reduced load · " + esc(care.limit) + "</p>" : "") +
        (health.unknown.length ? "<p>Unavailable · " + esc(health.unknown.join(", ")) + "</p>" : "") +
        "<small>Only the largest deduction in each category counts. Missing sensors are excluded. A critical warning always needs attention.</small>"
    );
  }
  if (op === "predictive") {
    const { predictive: plan } = await api("compute");
    const { risk, window, check: next } = plan;
    return dialog(
      "Predictive maintenance",
      '<p role="status"><b>' + esc(plan.status) + "</b>" +
        (next > Date.now() / 1000 ? "<br>Next check · " + date(next) : "") +
        "</p>" +
        (plan.enabled ?
          "<p><b>Expected low load</b><br>" +
          (window ? date(window) : "No eligible hour learned yet") +
          "</p><p><b>Next 24 hours</b><br>" +
          (risk ? esc(risk.resources) + " may reach your limit · " + date(risk.at)
            : "No recurring pressure detected") + "</p>" : "") +
        (plan.enabled ? ["disk", "battery"].map((key) => {
          const item = plan.trends[key];
          return "<p><b>" + (key === "disk" ? "Drive reliability" : "Battery trend") +
            (item.warning ? " · Check now" : "") + "</b><br>" + esc(item.text) + "</p>";
        }).join("") : "") +
        check("enabled", "Use predictive maintenance", plan.enabled) +
        "<p>Harbor warns about hardware trends and reserves capacity before busy hours. Turning this off pauses scheduled restore checks and returns cache cleanup to hourly checks.</p>" +
        "<p>Manage cleanup separately in Storage care.</p>",
      "Save maintenance",
      async (data) => {
        await computePost("predictive", { enabled: !!data.enabled });
        modal.close();
        await loadCompute(true);
        $('[data-action="compute:predictive"]')?.focus();
      },
    );
  }
  if (op === "storage") {
    const { storage, forecast } = await api("compute");
    const { backup, last, schedule } = storage;
    const warning = forecast.days != null && forecast.days <= 7;
    return dialog(
      "Storage care",
      '<p><b>Library space</b><br>' +
        esc(forecast.disk) +
        (warning ? ' · Review large files soon' : '') +
        '</p><p><b>Disk health</b><br>' + esc(storage.health) +
        (storage.checked ? " · " + date(storage.checked) : "") +
        '</p><p><b>Backup</b><br>' + esc(backup.status) +
        (backup.verified ? " · " + date(backup.verified) : "") +
        (backup.recheck ? "<br>Restore check · " + esc(backup.recheck) +
          (backup.startup ? " · Restored dashboard verified" : "") +
          (backup.checked ? " · " + date(backup.checked) : "") : "") +
        "</p>" +
        "<p><b>Automatic restore check</b><br>" + esc(schedule.status) +
        (schedule.due > Date.now() / 1000 ? "<br>Next eligible · " + date(schedule.due) : "") +
        "</p>" +
        check("enabled", "Clean unused playback copies", storage.cleanup) +
        "<p>Remove copies unused for seven days, or one day when the cache drive is 90% full. Harbor keeps originals and skips missing or changed sources.</p>" +
        '<small>' + (last
          ? "Last cleanup · " + size(last.bytes) + " removed · " + date(last.at)
          : "No scheduled cleanup has removed files yet.") + "</small>",
      "Save storage care",
      async (data) => {
        await computePost("storage", { enabled: !!data.enabled });
        modal.close();
        await loadCompute(true);
        $('[data-action="compute:storage"]')?.focus();
      },
    );
  }
  if (op === "care") {
    const { care, prefs, rules } = await api("compute");
    const power = care.battery === null
      ? "Power source unavailable"
      : (care.battery ? "On battery" : "Plugged in") + " · " + care.charge + "%";
    const pack = care.batteryHealth;
    const capacity = pack
      ? "Battery health · " + pack.health + "% of design capacity" +
        (pack.cycles ? " · " + pack.cycles + " cycles" : "")
      : care.checkingBattery ? "Checking battery health…" : "Battery health unavailable";
    const budget = care.limit
      ? "Reduced load · " + care.limit
      : "Standard load";
    const heat = care.temperature === null
      ? "Temperature unavailable"
      : care.temperature + " °C · Hold at " + prefs.temperature + " °C";
    return dialog(
      "Server care",
      '<p role="status"><b>' + esc(care.issues.join(" · ") || care.status) +
        '</b></p><p>' + esc(power) + "<br>" + esc(capacity) + "<br>" + esc(heat) +
        "</p><p><b>" + esc(budget) + "</b><br>" +
        esc(care.batch + " files per batch · " + care.threads +
          (care.threads === 1 ? " thread" : " threads") + " per video codec") +
        "</p><details><summary>How Harbor protects this PC</summary>" +
        "<p>Local jobs wait for power, storage and available memory. After a heat pause, the temperature must fall to " +
        esc(prefs.temperature - 5) + " °C or below. Missing readings keep the pause in place. Video limits apply to new conversions.</p></details>" +
        check("enabled", "Automatic recovery", care.enabled) +
        (care.watchdog
          ? "<p>When enabled, the Windows watchdog restarts Harbor after a crash or when both the dashboard and launcher stop responding for 90 seconds. It allows three restarts per launch. Closing Harbor stops it.</p>"
          : "") +
        "<p>Wait for one minute of stable readings before resuming. Retry a video conversion once if its output stops growing for ten minutes.</p>" +
        '<p class="muted">Basic protections stay on. App restarts are configured separately in Recovery. Monitored services · ' +
        Object.keys(rules).length + "</p>",
      "Save server care",
      async (data) => {
        await computePost("care", { enabled: !!data.enabled });
        modal.close();
        await loadCompute(true);
        $('[data-action="compute:care"]')?.focus();
      },
    );
  }
  if (op === "history")
    return dialog(
      "Recent jobs",
      s.jobs
        .filter((j) => ["Ready", "Cancelled", "Failed"].includes(j.state))
        .map(jobCard)
        .join(""),
    );
  if (op === "settings") {
    const numbers = {
      cpu: "CPU %",
      ram: "Memory %",
      gpu: "GPU %",
      temperature: "Temperature °C",
      quietStart: "Quiet from (0–23)",
      quietEnd: "Quiet until (0–23)",
    };
    return dialog(
      "Compute preferences",
      check("autoIndex", "Auto-approve new index requests", p.autoIndex) +
        check("autoMedia", "Auto-approve new video conversions", p.autoMedia) +
        '<p>Pause work at these limits. Equal quiet hours disable the schedule. Times use the server clock.</p><div class="limits">' +
        Object.entries(numbers)
          .map(([k, label]) => field(k, label, "number", p[k]))
          .join("") +
        "</div>" +
        '<label>Pause for these running processes<input name="processes" placeholder="game.exe, blender" value="' +
        esc(p.processes) +
        '"></label><small>Use exact process names separated by commas. Battery power and focus mode also pause jobs.</small>',
      "Save preferences",
      async (data) => {
        for (const k of Object.keys(numbers)) data[k] = Number(data[k]);
        await computePost("settings", {
          prefs: {
            ...p,
            ...data,
            autoMedia: !!data.autoMedia,
            autoIndex: !!data.autoIndex,
          },
        });
        modal.close();
        await loadCompute();
      },
    );
  }
  if (op === "find")
    return dialog(
      "Indexed files",
      field("q", "File name"),
      "Search",
      async (d) => {
        const data = await computePost("search", d);
        dialog(
          "Index results",
          list(
            data.results.map(
              (f) =>
                '<div class="row"><b>' +
                esc(f.path) +
                "</b>" +
                size(f.size) +
                "</div>",
            ),
          ),
        );
      },
    );
  if (op === "focus")
    await computePost("settings", { prefs: { ...p, focus: !p.focus } });
  else await computePost(op, { id });
  modal.close();
  document.activeElement?.blur();
  await loadCompute(true);
}

function player(query, title) {
  dialog(
    title,
    '<video controls autoplay playsinline preload="metadata"></video><p class="muted">Playback has priority over indexing.</p>',
  );
  const v = $("dialog video");
  v.src = "/api/v1/play?" + query;
  let last = 0, playing = false;
  v.onplaying = () => { playing = true; };
  v.onseeking = v.onpause = () => { playing = false; };
  v.onwaiting = () => {
    if (playing && !v.paused && !v.seeking && v.isConnected) {
      playing = false;
      computePost("heartbeat", { stall: true }).catch(() => {});
    }
  };
  v.ontimeupdate = () => {
    if (!v.paused && Date.now() - last > 9000) {
      last = Date.now();
      computePost("heartbeat").catch(() => {});
    }
  };
  v.onerror = () => {
    if (v.isConnected && modal.open)
      notify("Playback failed. Try a lower bandwidth limit.");
  };
  modal.addEventListener(
    "close",
    () => {
      v.pause();
      v.removeAttribute("src");
      v.load();
    },
    { once: true },
  );
}
function videoPlan(f) {
  const v = document.createElement("video");
  const codecTests = {
    h264: 'video/mp4; codecs="avc1.42E01E"',
    aac: 'audio/mp4; codecs="mp4a.40.2"',
    hevc: 'video/mp4; codecs="hvc1.1.6.L93.B0"',
    vp9: 'video/webm; codecs="vp9"',
    vp8: 'video/webm; codecs="vp8"',
    opus: 'audio/webm; codecs="opus"',
    vorbis: 'audio/webm; codecs="vorbis"',
  };
  const codecs = Object.keys(codecTests).filter((k) =>
    v.canPlayType(codecTests[k]),
  );
  const types = [
    "video/mp4",
    "video/webm",
    "video/quicktime",
    "video/x-matroska",
  ].filter((t) => v.canPlayType(t));
  const rate = Math.max(1, Math.round(navigator.connection?.downlink || 12));
  dialog(
    f.name,
    field("rate", "Bandwidth budget in Mbps", "number", rate) +
      "<p>Use the original video when possible. If conversion is needed, Harbor checks your job preferences first.</p>",
    "Check playback",
    async (data) => {
      const client = {
        codecs,
        types,
        width: Math.max(320, Math.round(screen.width * devicePixelRatio)),
        height: Math.max(180, Math.round(screen.height * devicePixelRatio)),
        kbps: Number(data.rate) * 1000,
      };
      const res = await computePost("plan", { path: f.path, client });
      if (res.recipe.mode === "direct")
        return player("path=" + encodeURIComponent(f.path), "Direct play");
      if (res.status === "Ready")
        return player("id=" + res.id, "Adapted video");
      const approve = res.status === "Suggested";
      dialog(
        res.recipe.mode === "remux" ? "Repackage video" : "Convert video",
        "<p>" +
          esc(res.recipe.reason) +
          "</p><p>Open Activity to track progress and play the finished file.</p>" +
          (approve
            ? workerButton("choose/" + res.id, "Send to worker", "laptop")
            : ""),
        approve ? "Approve & view queue" : "View queue",
        async () => {
          if (approve) await computePost("resume", { id: res.id });
          await action("Activity");
        },
      );
    },
  );
}
setInterval(() => {
  if (!document.hidden && !modal.open && section === "Activity") loadCompute();
}, 4000);
