// Detail screens for the Autonomy page. Every figure comes from recorded evidence.
const statusIcons = {
  Good: "circle-check",
  Watch: "eye",
  "Act soon": "triangle-alert",
  "Not enough data": "circle-help",
};
const policyLabels = {
  switches: "Change what Harbor may do",
  resources: "Change resource rules",
  protection: "Open data protection",
  recovery: "Open recovery readiness",
  updates: "Change update policy",
  repairs: "Open repair settings",
};
const plural = (n, word) => n + " " + word + (n === 1 ? "" : "s");
const lines = (rows) => '<ul class="plain">' + rows.map((x) => "<li>" + x + "</li>").join("") + "</ul>";
const part = (name, body) => "<h3>" + esc(name) + "</h3>" + body;
const note = (text) => '<p class="muted">' + esc(text) + "</p>";

function energyText(wh) {
  if (wh == null) return "Not enough data";
  return wh >= 1000 ? (wh / 1000).toFixed(wh >= 10000 ? 0 : 1) + " kWh" : Math.round(wh) + " Wh";
}

function costText(cost, currency) {
  return cost == null ? "" : (currency || "") + cost.toFixed(2);
}

function rate(bytes) {
  return bytes == null ? "" : size(Math.round(bytes)) + "/s";
}

// One automatic action: what happened, why, what was done, how it ended, where to change it.
function story(x) {
  const good = x.ok === true || (x.ok === undefined && x.result !== "Failed");
  const outcome = x.outcome || { Done: "Done", Failed: "Failed", Info: "For your information" }[x.result] || x.result;
  const fact = (name, text) => (text ? "<div><dt>" + name + "</dt><dd>" + esc(text) + "</dd></div>" : "");
  return (
    '<details class="story"><summary>' +
    icon(x.ok === null ? "clock" : good ? "circle-check" : "triangle-alert") +
    "<b>" +
    esc(x.title) +
    "<small>" +
    esc(outcome) +
    " · " +
    date(x.at) +
    "</small></b>" +
    icon("chevron-down") +
    "</summary><dl>" +
    fact("Why", x.why) +
    fact("Action", x.action === x.title ? "" : x.action) +
    fact("Result", outcome) +
    "</dl>" +
    (x.policy ? autoButton(x.policy, policyLabels[x.policy], "sliders-horizontal") : "") +
    "</details>"
  );
}

function pendingCard(rows) {
  if (!rows.length) return "";
  return (
    '<div class="pending" role="group" aria-label="Needs your decision"><h3>Needs your decision</h3>' +
    rows
      .slice(0, 4)
      .map((x) => {
        const [key, text] = {
          guard: ["protection", "Review"],
          update: ["updates", "Review"],
          job: ["allow/" + x.id, "Allow"],
        }[x.kind];
        return (
          '<div class="row"><b>' +
          esc(x.title) +
          "<small>" +
          esc(x.text) +
          "</small></b>" +
          btn("auto:" + key, text, "", "primary", text + " · " + x.title) +
          "</div>"
        );
      })
      .join("") +
    "</div>"
  );
}

function causeCard(rows) {
  if (!rows.length) return "";
  return (
    '<section class="card causes"><h2>Likely cause</h2>' +
    rows
      .slice(0, 3)
      .map(
        (x) =>
          '<div class="cause"><div class="between"><b>' +
          esc(x.title) +
          '</b><span class="chip">' +
          esc(x.confidence) +
          "</span></div><p>" +
          esc(x.why) +
          "</p>" +
          (x.symptoms.length && !x.symptoms.every((name) => x.why.includes(name)) ? "<p><small>Also affected · " + esc(x.symptoms.join(", ")) + "</small></p>" : "") +
          "<p><b>Do this first</b><br>" +
          esc(x.action) +
          "</p></div>",
      )
      .join("") +
    "</section>"
  );
}

function learnedCard(s) {
  const l = s.learned;
  const found = [
    ...l.changes,
    ...l.adjusted,
    ...l.seasons,
    ...l.patterns.map((p) => p.text),
  ].slice(0, 4);
  return (
    '<section class="card"><div class="between"><h2>What Harbor learned</h2>' +
    autoButton("learned", "Details", "", "") +
    "</div>" +
    (l.paused ? note("Learning is paused.") : "") +
    (found.length
      ? lines(found.map(esc))
      : note("No regular pattern yet. " + plural(l.days, "day") + " observed. Weekly habits need about three weeks.")) +
    "</section>"
  );
}

function handledCard(s) {
  return (
    '<section class="card"><div class="between"><h2>What Harbor handled</h2>' +
    autoButton("timeline", "See all", "", "") +
    "</div>" +
    (s.handled.length
      ? s.handled.slice(0, 4).map(story).join("")
      : note("Nothing needed fixing in the last 30 days.")) +
    "</section>"
  );
}

function hardwareSummary(rows) {
  const act = rows.filter((x) => x.status === "Act soon" || x.status === "Watch");
  if (act.length) return act.map((x) => x.name + " · " + x.status.toLowerCase()).join(", ");
  const known = rows.filter((x) => x.status === "Good").length;
  return known ? known + " of " + rows.length + " checks good, the rest need data" : "Not enough data yet";
}

function energySummary(e) {
  const week = e.periods[1];
  if (week.wh == null) return "Not enough data yet";
  const cost = costText(week.cost, e.settings.currency);
  return energyText(week.wh) + (cost ? " · " + cost : "") + " in 7 days, estimated";
}

function resourceSummary(r) {
  if (r.ahead) return r.ahead;
  const heavy = r.apps.filter((x) => x.excess);
  if (heavy.length) return heavy[0].name + " uses more than usual";
  return r.host.length ? r.host.slice(0, 2).map((x) => x.name + " " + x.used + "%").join(" · ") : "Waiting for readings";
}

function detailRows(s) {
  return list([
    row("auto:hardware", "laptop", "Laptop health", hardwareSummary(s.longevity)),
    row("auto:energy", "zap", "Energy and cost", energySummary(s.energy)),
    row("auto:resources", "gauge", "Resources", resourceSummary(s.resources)),
    row(
      "auto:protection",
      "shield-check",
      "Data protection",
      s.protection.guard
        ? "Paused after many file changes"
        : s.protection.readiness.ready + " of " + s.protection.readiness.total + " safeguards ready",
    ),
    row(
      "auto:repairs",
      "wrench",
      "Repairs",
      s.repairs.budget?.waiting.length
        ? plural(s.repairs.budget.waiting.length, "app") + " waiting for a restart slot"
        : s.repairs.dependencies?.length
        ? plural(s.repairs.dependencies.length, "app") + " waiting on dependencies"
        : s.repairs.waiting?.length
        ? "Giving " + plural(s.repairs.waiting.length, "app") + " time to recover"
        : s.repairs.watching?.length
        ? s.repairs.watching.length + " awaiting verification"
        : s.repairs.totals.tries
        ? s.repairs.totals.successful + " of " + s.repairs.totals.tries + " lasted in 30 days"
        : "No automatic repairs in 30 days",
    ),
  ]);
}

function learnedDialog(asking = false) {
  const l = autoState.learned;
  dialog(
    "What Harbor learned",
    '<section class="health-summary"><strong>' +
      (l.confidence.score == null ? esc(l.confidence.level) : l.confidence.score + "% · " + esc(l.confidence.level)) +
      "</strong><p>" +
      esc(l.confidence.text) +
      "</p><small>Prediction confidence. Everything stays on this server.</small></section>" +
      (l.paused ? "<p><b>Learning paused since " + date(l.paused) + "</b></p>" : "") +
      part(
        "Weekly patterns",
        l.patterns.length
          ? lines(
              l.patterns.map(
                (p) => esc(p.text) + "<small>" + esc(p.confidence + " confidence · " + p.basis) + "</small>",
              ),
            )
          : note("None yet. A pattern needs three matching days."),
      ) +
      (l.idle ? part("Usually quiet", note(l.idle)) : "") +
      part(
        "What changed",
        l.changes.length || l.seasons.length
          ? lines([...l.changes, ...l.seasons].map(esc))
          : note("No clear change. Comparisons need several weeks."),
      ) +
      part(
        "How Harbor adjusted",
        l.adjusted.length ? lines(l.adjusted.map(esc)) : note("No adjustment was needed."),
      ) +
      (l.months.length > 1
        ? part(
            "Months",
            '<div class="scroll"><table><thead><tr><th>Month</th><th>CPU</th><th>Memory</th><th>Typical °C</th><th>Active h/day</th></tr></thead><tbody>' +
              l.months
                .map(
                  (m) =>
                    "<tr><th>" +
                    esc(m.month) +
                    "</th><td>" +
                    (m.cpu ?? "—") +
                    "%</td><td>" +
                    m.ram +
                    "%</td><td>" +
                    (m.temp ?? "—") +
                    "</td><td>" +
                    m.active +
                    "</td></tr>",
                )
                .join("") +
              "</tbody></table></div>",
          )
        : "") +
      '<div class="tools">' +
      (l.paused
        ? autoButton("learn-on", "Resume learning", "play", "primary")
        : autoButton("learn-off", "Pause learning", "pause")) +
      (asking
        ? autoButton("learn-reset", "Yes, forget everything", "trash-2")
        : autoButton("learn-ask", "Forget what it learned", "trash-2")) +
      "</div>" +
      (asking ? '<p role="status">Patterns and predictions are deleted. Reports stay.</p>' : ""),
  );
}

function hardwareDialog() {
  dialog(
    "Laptop health",
    list(
      autoState.longevity.map(
        (x) =>
          '<div class="row">' +
          icon(statusIcons[x.status]) +
          "<b>" +
          esc(x.name + " · " + x.status) +
          "<small>" +
          esc(x.text) +
          "</small>" +
          (x.advice ? "<small>" + esc(x.advice) + "</small>" : "") +
          (x.confidence ? "<small>" + esc(x.confidence) + " confidence</small>" : "") +
          "</b></div>",
      ),
    ) +
      "<p><small>These are observations, not a diagnosis. Harbor never changes firmware, charging limits or power settings.</small></p>",
  );
}

function energyDialog() {
  const e = autoState.energy,
    p = e.settings;
  const number = (name, label, value, hint) =>
    "<label>" +
    label +
    '<input name="' +
    name +
    '" type="number" min="0" step="any" inputmode="decimal" value="' +
    (value ?? "") +
    '" placeholder="' +
    hint +
    '"></label>';
  const hours = (name, label, value) =>
    "<label>" +
    label +
    '<input name="' +
    name +
    '" type="number" min="0" max="23" required value="' +
    value +
    '"></label>';
  const names = { 1: "Today", 7: "7 days", 30: "30 days" };
  dialog(
    "Energy and cost",
    '<div class="scroll"><table><thead><tr><th>Period</th><th>Estimated</th><th>Cost</th><th>Measured</th></tr></thead><tbody>' +
      e.periods
        .map(
          (x) =>
            "<tr><th>" +
            names[x.days] +
            "</th><td>" +
            energyText(x.wh) +
            "</td><td>" +
            (costText(x.cost, p.currency) || "—") +
            "</td><td>" +
            (x.measured ? energyText(x.measured.wh) + "<small>" + x.measured.hours + " h on battery</small>" : "—") +
            "</td></tr>",
        )
        .join("") +
      "</tbody></table></div>" +
      "<p><small>" +
      (e.configured
        ? "Estimated from processor load and the power figures you entered."
        : "Estimated with typical laptop figures. Enter your own below for a better result.") +
      " Measured values come from the battery and exist only while unplugged. The screen and disks are not included in estimates.</small></p>" +
      (e.apps.length
        ? part(
            "Apps, each month",
            lines(
              e.apps
                .slice(0, 6)
                .map(
                  (a) =>
                    esc(a.name) +
                    "<small>about " +
                    energyText(a.wh) +
                    (a.cost == null ? "" : " · " + costText(a.cost, p.currency)) +
                    " of processor energy</small>",
                ),
            ),
          )
        : "") +
      '<label>Profile<select name="profile">' +
      e.profiles
        .map(
          (x) =>
            '<option value="' + x.key + '"' + (x.key === e.profile ? " selected" : "") + ">" + esc(x.label) + "</option>",
        )
        .join("") +
      '</select></label><p class="muted">Energy Saver uses one thread for Harbor’s own work. Performance picks the fastest computer. Your apps always keep running.</p><div class="pair">' +
      number("idle", "Idle power (W)", p.idle, "12") +
      number("busy", "Full load (W)", p.busy, "45") +
      number("price", "Price per kWh", p.price, "Optional") +
      '<label>Currency<input name="currency" maxlength="4" value="' +
      esc(p.currency) +
      '" placeholder="Optional"></label>' +
      hours("cheapStart", "Cheaper from (hour)", p.cheapStart) +
      hours("cheapEnd", "Cheaper until (hour)", p.cheapEnd) +
      '</div><p class="muted">Flexible work waits up to a day for cheaper hours. Use the same hour twice to turn this off.</p>',
    "Save energy settings",
    async (d) => {
      const n = (v) => (v === "" ? null : Number(v));
      await autoPost("energy", {
        profile: d.profile,
        idle: n(d.idle),
        busy: n(d.busy),
        price: n(d.price),
        currency: d.currency,
        cheapStart: Number(d.cheapStart),
        cheapEnd: Number(d.cheapEnd),
      });
      modal.close();
      await loadAutonomy(true);
      $('[data-action="auto:energy"]')?.focus();
    },
  );
}

function resourcesDialog() {
  const r = autoState.resources;
  const apps = [...r.apps, ...r.other];
  const usage = (x) =>
    x.mem == null
      ? "Not running"
      : x.excess ||
        x.mem +
          " MB · " +
          x.cpu +
          "% of a core" +
          (x.net == null ? "" : " · network " + rate(x.net)) +
          (x.disk == null ? "" : " · disk " + rate(x.disk)) +
          (x.learned ? "" : " · still learning its usual needs");
  dialog(
    "Resources",
    (r.host.length
      ? '<div class="meters">' +
        r.host
          .map(
            (x) =>
              '<div><div class="between"><b>' +
              esc(x.name) +
              "</b><span>" +
              x.used +
              "%</span></div><meter min=\"0\" max=\"100\" value=\"" +
              x.used +
              '" aria-label="' +
              esc(x.name) +
              '"></meter><small>' +
              esc(x.text) +
              (x.limit ? " · limit " + x.limit + "%" : "") +
              "</small></div>",
          )
          .join("") +
        "</div>"
      : note("Waiting for fresh readings.")) +
      (r.ahead ? "<p><b>" + esc(r.ahead) + ".</b> Harbor runs its own work gently until then.</p>" : "") +
      (r.indexing ? part("Library indexing", lines([
        "<strong>" + esc(r.indexing.phase) + " · " + esc(r.indexing.batch) + " entries per pass</strong>" +
        (r.indexing.rate ? "<small>Standard speed " + esc(r.indexing.baseline) +
          " files/s · Larger batches " + esc(r.indexing.rate) + " files/s</small>" : "") +
        "<small>Harbor keeps larger batches only while indexing is at least 15% faster.</small>"
      ])) : "") +
      (r.demand ? part("Short routines", lines([
        "<strong>" + esc(r.demand.signal) + " around " +
        esc(new Date(r.demand.start * 1000).toLocaleTimeString([], {hour:"numeric", minute:"2-digit"})) +
        "</strong><small>Seen on " + esc(r.demand.hits) + " of " + esc(r.demand.days) +
        " comparable days.</small><small>" +
        (r.demand.misses ? "Shorter wait after a missed prediction. " : "") +
        (r.demand.applied ? "Background work delayed" : "No work delayed yet") +
        " · Reservation ends " + esc(date(r.demand.end)) + "</small>"
      ])) : "") +
      (r.demandResult ? part("Last routine check", lines([
        "<strong>" + esc(r.demandResult.signal) + " · " + esc(date(r.demandResult.at)) + "</strong>" +
        "<small>" + ["Activity observed during the reservation.",
          "No activity observed. Next time, Harbor will wait until one minute before this routine.",
          "Missed twice. Reservations for this routine are paused for seven days."][r.demandResult.misses] +
        "</small>"
      ])) : "") +
      part(
        "Background apps",
        apps.length
          ? '<p class="muted">Tick apps that may slow down while you watch, play or work. They keep running and return to normal afterwards.</p>' +
              apps
                .map(
                  (x) =>
                    '<label class="choice"><input type="checkbox" name="' +
                    esc(x.id) +
                    '" ' +
                    (x.background ? "checked" : "") +
                    "><span><b>" +
                    esc(x.name) +
                    (x.lowered ? ' <span class="chip">Lower priority now</span>' : "") +
                    "</b><small>" +
                    esc(usage(x)) +
                    "</small></span></label>",
                )
                .join("")
          : note("No managed app readings yet."),
      ) +
      (r.unused.length
        ? part("Rarely used", lines(r.unused.map((x) => esc(x.name) + "<small>" + esc(x.text) + " Consider stopping it.</small>")))
        : "") +
      (r.devices.length
        ? part(
            "Connected computers",
            lines(
              r.devices.map(
                (x) =>
                  esc(x.name) +
                  "<small>" +
                  esc(
                    (x.resting ? "Resting after dropped work" : x.status) +
                      (x.tasks.length ? " · " + plural(x.tasks.length, "video") : "") +
                      (x.stats ? " · CPU " + x.stats.cpu + "%" : ""),
                  ) +
                  "</small>",
              ),
            ),
          )
        : ""),
    apps.length ? "Save choices" : null,
    async (d) => {
      for (const x of apps)
        if (!!x.background !== (x.id in d)) await autoPost("background", { id: x.id, enabled: x.id in d });
      modal.close();
      await loadAutonomy(true);
      $('[data-action="auto:resources"]')?.focus();
    },
  );
}

function protectionDialog() {
  const p = autoState.protection;
  dialog(
    "Data protection",
    (p.guard
      ? '<section class="health-summary held"><strong>' +
        (p.guard.unknown ? "Check your files" : "Many files changed") +
        "</strong><p>" +
        esc(
          p.guard.unknown ? "Settings were damaged, so Harbor cannot tell whether this pause was active." :
          date(p.guard.at) +
            " · " +
            p.guard.changed +
            " changed and " +
            p.guard.missing +
            " missing of " +
            p.guard.total +
            (p.guard.sampled ? " checked files" : " files"),
        ) +
        "</p><small>Folder sync is paused and deleted files are kept. If you made these changes, mark them as expected. If not, check your files before anything else.</small>" +
        '<div class="tools">' +
        autoButton("expected", "These changes are expected", "check") +
        "</div></section>"
      : "") +
      list(
        p.readiness.rows.map(
          (x) =>
            '<div class="row">' +
            icon(x.ok ? "circle-check" : "circle-help") +
            "<b>" +
            esc(x.name) +
            "<small>" +
            esc(x.text) +
            "</small></b></div>",
        ),
      ) +
      "<p><small>" +
      esc(p.copies.text) +
      ". Harbor never deletes your files or independent backups.</small></p>" +
      '<label>Always check these in restore tests<textarea name="paths" rows="3" placeholder="Photos/2026&#10;Documents/taxes.pdf">' +
      esc(p.paths.join("\n")) +
      '</textarea></label><p class="muted">Up to five files or folders, one on each line. Tests use a temporary folder.</p>',
    "Save files to check",
    async (d) => {
      await autoPost("paths", {
        paths: d.paths
          .split("\n")
          .map((x) => x.trim())
          .filter(Boolean),
      });
      modal.close();
      await loadAutonomy(true);
      $('[data-action="auto:protection"]')?.focus();
    },
  );
}

function restartSummary(budget) {
  if (!budget) return "";
  const {used, limit, minutes, waiting, availableAt} = budget;
  const next = availableAt
    ? "Next slot opens at " + esc(date(availableAt)) + "."
    : used === limit - 1
      ? "The last slot is reserved for a failing app."
      : "The last slot stays available for a failing app.";
  return (
    '<section class="health-summary' + (availableAt ? " held" : "") + '">' +
    '<small>Automatic app restarts · Last ' + Number(minutes) + ' minutes</small>' +
    '<div><strong>' + Number(used) + ' of ' + Number(limit) + ' attempts used</strong></div>' +
    '<meter aria-label="Automatic restart attempts used" min="0" max="' +
    Number(limit) + '" value="' + Number(used) + '"></meter>' +
    '<p>' + next + '</p>' +
    (waiting.length
      ? '<small>Waiting for a fresh health check · ' + esc(waiting.join(", ")) +
        '. Harbor skips the restart if the app recovers.</small>'
      : '<small>Manual restarts are separate.</small>') +
    '</section>'
  );
}

function repairsDialog() {
  const r = autoState.repairs,
    t = r.totals,
    m = autoState.measures;
  const fact = (name, value) => "<dt>" + name + "</dt><dd>" + (value == null ? "Not enough data" : esc(value)) + "</dd>";
  dialog(
    "Repairs",
    restartSummary(r.budget) +
    (r.coordination ? part("Coordinated recovery", lines([
      "<strong>" + esc(r.coordination.status) + "</strong>" +
      (r.coordination.order.length
        ? "<small>Check order · " + esc(r.coordination.order.join(" → ")) + "</small>"
        : "")
    ])) : "") +
    (r.strategies?.length ? part("Adaptive recovery", lines(r.strategies.map((plan) =>
      "<strong>" + esc(plan.name) + "</strong> · " + esc(plan.status) +
      (plan.returns
        ? "<small>Same failure after " + esc(plan.returns) + " verified restarts in 7 days.</small>" +
          "<small>Typical time to return · " +
          (plan.seconds >= 3600 ? Math.round(plan.seconds / 360) / 10 + "&nbsp;h" : Math.max(1, Math.round(plan.seconds / 60)) + "&nbsp;min") +
          "</small>"
        : "<small>" + esc(plan.lesson) + "</small>")
    ))) : "") +
    (r.chains?.length ? part("Dependency recovery", lines(r.chains.map((chain) =>
      "<strong>" + esc(chain.name) + "</strong> · " + esc(chain.status) +
      "<small>" + esc(chain.stable) + " of " + esc(chain.count) + " services stable</small>"
    ))) : "") +
    (r.pressure?.length ? part("Shared server pressure", lines(r.pressure.map((hold) =>
      "<strong>" + esc(hold.name) + "</strong> · " + esc(hold.signals) +
      "<small>" + (hold.confirming ? "First clear reading. Checking again after a minute."
        : "Waiting for a fresh reading below the recovery limit.") + "</small>"
    ))) : "") +
    (r.priorityChecks?.length ? part("Processor priority restored", lines(r.priorityChecks.map((check) =>
      "<strong>" + esc(check.name) + "</strong> · " + esc(check.status) +
      "<small>Restored " + esc(date(check.at)) + "</small>"
    ))) : "") +
    (r.forecast ? part("Incident prevention", lines([
      "<strong>" + esc(r.forecast.name) + "</strong> · " + esc(r.forecast.status) +
      "<small>" + esc(r.forecast.detail) + "</small>" +
      "<small>" + esc(r.forecast.samples) + (r.forecast.samples === 1 ? " observation · " : " observations · ") +
      (r.forecast.applied ? "Work delayed" : "No delay recorded") +
      "<br>Window end · " + esc(date(r.forecast.end)) + "</small>"])) : "") +
    (r.cooldowns?.length ? part("Paused forecasts", lines(r.cooldowns.map((hold) =>
      "<strong>" + esc(hold.name) + "</strong> · " + esc(hold.time) +
      "<small>Two failures despite delays while " + esc(hold.pressure) +
      ". Forecast resumes " + esc(date(hold.until)) + ".</small>"
    ))) : "") +
    (r.memoryChecks?.length
      ? part("Memory and restarts", lines(r.memoryChecks.map((check) =>
          "<strong>" + esc(check.name) + "</strong> · " + esc(check.status) +
          "<small>" + esc(check.detail) +
          (check.status === "Scheduled" ? " Check scheduled for " + esc(date(check.due)) + "."
            : check.status === "Checking" ? " Waiting until " + esc(date(check.deadline)) + " at the latest."
            : check.status === "Deferred" ? " No restart attempt used."
            : check.status === "Unknown" ? " This does not count as a failed repair." : "") +
          "</small>"
        )))
      : "") +
    (r.dependencies?.length
      ? part("Checking dependencies", lines(r.dependencies.map((hold) =>
          "<strong>" + esc(hold.name) + "</strong> · Needs " + esc(hold.service) +
          "<small>" + (hold.recheck
            ? "First check passed. Harbor will check again at or after " + esc(date(hold.recheck)) + "."
            : esc(hold.status)) +
          " No restart attempts used while waiting.</small>"
        )))
      : "") +
    (r.waiting?.length
      ? part("Before restarting", lines(r.waiting.map((wait) =>
          "<strong>" + esc(wait.name) + "</strong> · Waiting for recovery" +
          "<small>Recovered on its own the last three times, typically in " +
          esc(wait.typical) + " seconds. Earliest restart " + esc(date(wait.until)) +
          " if still unhealthy.</small>"
        )))
      : "") +
    (r.watching?.length
      ? part("Awaiting verification", lines(r.watching.map((check) =>
          "<strong>" + esc(check.name) + "</strong> · " + esc(check.status) +
          '<meter style="display:block;width:100%" aria-label="Verified healthy time" min="0" max="' +
          Number(check.target) + '" value="' + Number(check.seconds) + '"></meter>' +
          "<small>" + Math.floor(check.seconds / 60) + " of " + check.target / 60 +
          " healthy minutes" + (check.repeats
            ? " · Same problem after " + check.repeats + (check.repeats === 1 ? " repair" : " repairs") + " this past week"
            : "") + "</small>"
        )))
      : "") +
      '<dl class="checks">' +
      [
        ["Verified with no return yet", t.successful],
        ["Worked for a while", t.temporary],
        ["Did not help", t.unsuccessful],
        ["Success rate", t.rate == null ? null : t.rate + "%"],
        ["Typical time to recover", t.minutes == null ? null : t.minutes + " min"],
        ["Time between failures", m.betweenFailures == null ? null : m.betweenFailures + " h"],
        ["Your fixes each week", m.manualWeek],
        ["Unnecessary alerts", m.falseAlerts + " of " + m.alerts],
        ["Playback interruptions", m.stalls],
        ["Missed maintenance windows", m.missed],
        ["Restore checks passed", m.backupChecks.total ? m.backupChecks.passed + " of " + m.backupChecks.total : null],
        ["Harbor’s own processor use", m.overhead == null ? null : m.overhead + "% of a core"],
      ]
        .map(([name, value]) => fact(name, value))
        .join("") +
      "</dl><p><small>Last 30 days. Only results Harbor checked are counted.</small></p>" +
      (r.lessons.length
        ? part(
            "What worked before",
            lines(
              r.lessons.map(
                (x) =>
                  esc(x.name + " · " + x.problem) +
                  "<small>" +
                  esc(
                    x.action +
                      " · " + x.mature + " of " + x.tries + " without a recorded return for 7 days" +
                      (x.lasted > x.mature ? " · " + (x.lasted - x.mature) + " still under observation" : "") +
                      (x.returns == null ? "" : " · usually came back after " + x.returns + " h"),
                  ) +
                  "</small>",
              ),
            ),
          )
        : "") +
      '<label>Minimum time to verify a repair<select name="observe">' +
      r.choices
        .map((x) => '<option value="' + x + '"' + (x === r.observe ? " selected" : "") + ">" + x / 60 + " healthy minutes</option>")
        .join("") +
      '</select></label><p class="muted">With learning on, a repeat failure within a week raises the minimum to 15 minutes, then 60. Missed checks reset progress. Repeated failures can reduce the restart limit.</p>',
    "Save",
    async (d) => {
      await autoPost("observe", { value: Number(d.observe) });
      modal.close();
      await loadAutonomy(true);
      $('[data-action="auto:repairs"]')?.focus();
    },
  );
}

const insightDialogs = {
  learned: () => learnedDialog(),
  hardware: hardwareDialog,
  energy: energyDialog,
  resources: resourcesDialog,
  protection: protectionDialog,
  repairs: repairsDialog,
};

// Returns true when the action belonged to these screens.
async function insightAction(op) {
  if (op.startsWith("allow/")) {
    await autoPost("allow", { id: op.slice(6) });
    notify("Allowed. It runs when the server has capacity.");
    await loadAutonomy(true);
    return true;
  }
  if (op === "learn-ask") {
    learnedDialog(true);
    return true;
  }
  const change = {
    "learn-on": ["learning", { enabled: true }],
    "learn-off": ["learning", { enabled: false }],
    "learn-reset": ["reset-learning", { confirm: true }],
    expected: ["reviewed", {}],
  }[op];
  if (change) {
    await autoPost(...change);
    autoState = await api("autonomy");
    // Do not reopen a dialog the owner closed while this was saving.
    if (modal.open) op === "expected" ? protectionDialog() : learnedDialog();
    loadAutonomy(true);
    return true;
  }
  if (!insightDialogs[op]) return false;
  autoState = await api("autonomy");
  insightDialogs[op]();
  return true;
}
