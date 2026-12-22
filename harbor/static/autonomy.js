let autoState;
const autoButton = (key, text, symbol, css = "outline") =>
  btn("auto:" + key, text, symbol, css);
const autoPost = (action, values = {}) => api("autonomy", { action, ...values });
const policyNames = {
  manual: "Manual",
  scheduled: "Scheduled",
  automatic: "Automatic",
};
function autoAttention(s) {
  return [
    ...(s.recovered ? ["Settings were restored after a file was damaged or lost" +
      // Permissions never come back from an old copy.
      (s.recovered.file === "compute.json" ? ". Choose again which apps may restart by themselves" : "")] : []),
    ...(s.update.last?.outcome === "Review required" ? [s.update.last.detail] : []),
    ...s.services.map((x) => x.name + " · " + x.text),
    ...s.signals,
    ...s.gaps,
  ];
}

function scoreTile(label, value, reasons, fallback) {
  return (
    '<div class="score"><small>' +
    label +
    "</small><strong>" +
    (value == null ? "—" : value) +
    (value == null ? "" : "<span>/100</span>") +
    '</strong><meter min="0" max="100" value="' +
    (value ?? 0) +
    '" aria-label="' +
    label +
    '"></meter><small>' +
    esc(reasons[0] || fallback) +
    "</small></div>"
  );
}

function dueText(item) {
  if (!item.on) return "Off";
  if (item.due) return date(item.due) + " · " + item.status;
  return (item.soon ? "Next idle window · " : "") + item.status;
}

function updateText(u) {
  if (u.stage) return u.stage;
  if (u.blocked) return u.blocked;
  if (u.available)
    return "Harbor " + u.available.version + " is available" + (u.waiting ? " · " + u.waiting : "");
  return u.error || policyNames[u.policy] + (u.checked ? " · Up to date" : " · Not checked yet");
}

async function loadAutonomy(force = false) {
  const target = $("#autonomy");
  const busy = () => target.contains(document.activeElement) || target.querySelector("details[open]");
  if (!target || demo || (!force && busy())) return;
  try {
    const s = await api("autonomy");
    if (!target.isConnected || (!force && busy())) return;
    autoState = s;
    const attention = autoAttention(s);
    const next = s.schedule.filter((x) => x.on);
    target.innerHTML =
      '<section class="card autopilot' +
      (s.paused ? " held" : "") +
      '"><div class="between"><div><h2>' +
      (s.paused ? "Automation is paused" : "Harbor is on watch") +
      "</h2><small>" +
      (s.paused
        ? "Since " + date(s.paused) + ". Alerts still work. Nothing runs on its own."
        : attention.length
          ? attention.length + (attention.length === 1 ? " thing" : " things") + " to review"
          : "No open problems") +
      "</small></div>" +
      (s.paused
        ? autoButton("resume", "Resume", "play", "primary")
        : autoButton("pause", "Pause all", "pause")) +
      "</div>" +
      pendingCard(s.pending) +
      '<div class="scores">' +
      scoreTile("Server health", s.health.score, [s.health.findings[0]?.message || s.health.status], "") +
      scoreTile("Reliability", s.reliability.score, s.reliability.reasons, "No problems in 30 days") +
      scoreTile("Autonomy", s.autonomy.score, s.autonomy.reasons, "") +
      scoreTile("Prediction confidence", s.learned.confidence.score, [s.learned.confidence.text], "") +
      '</div><dl class="facts"><div><dt>Problems avoided</dt><dd>' +
      s.prevented +
      "</dd></div><div><dt>Fixed for you</dt><dd>" +
      s.resolved +
      "</dd></div><div><dt>Energy saved (est.)</dt><dd>" +
      s.savedWh +
      " Wh</dd></div></dl>" +
      (attention.length
        ? '<ul class="attention">' +
          attention.slice(0, 3).map((x) => "<li>" + esc(x) + "</li>").join("") +
          "</ul>"
        : "") +
      "</section>" +
      causeCard(s.causes) +
      '<div class="halves">' +
      learnedCard(s) +
      handledCard(s) +
      '</div><div class="title"><h2>Server</h2></div>' +
      detailRows(s) +
      '<div class="title"><h2>Automation</h2></div>' +
      list([
        row(
          "auto:plan",
          "calendar-clock",
          "Upcoming maintenance",
          s.paused ? "Paused" : next.length ? next[0].name + " · " + dueText(next[0]) : "Nothing scheduled",
        ),
        row(
          "auto:switches",
          "sliders-horizontal",
          "What Harbor may do",
          s.switches.filter((x) => x.on).length + " of " + s.switches.length + " on",
        ),
        row("auto:updates", "download", "Harbor updates", updateText(s.update)),
        row(
          "auto:recovery",
          "shield-check",
          "Recovery readiness",
          s.drill
            ? "Drill " + s.drill.result.toLowerCase() + " · " + date(s.drill.at)
            : "No recovery drill yet",
        ),
        row("auto:reports", "trending-up", "Reliability reports", "7, 30 and 90 days"),
      ]);
    icons();
  } catch (e) {
    target.textContent = e.message;
  }
}

function switchDialog() {
  dialog(
    "What Harbor may do",
    autoState.switches
      .map(
        (x) =>
          '<label class="choice"><input type="checkbox" name="' +
          x.key +
          '" ' +
          (x.on ? "checked" : "") +
          "><span><b>" +
          esc(x.label) +
          "</b><small>" +
          esc(x.text) +
          "</small></span></label>",
      )
      .join(""),
    "Save choices",
    async (data) => {
      for (const x of autoState.switches)
        if (x.on !== (x.key in data))
          await autoPost("switch", { key: x.key, enabled: x.key in data });
      modal.close();
      await loadAutonomy(true);
      $('[data-action="auto:switches"]')?.focus();
    },
  );
}

function updateDialog() {
  const u = autoState.update;
  const ready = u.available && !u.blocked && !u.support;
  dialog(
    "Harbor updates",
    '<section class="health-summary"><strong>v' +
      esc(u.version) +
      '</strong><p role="status">' +
      esc(updateText(u)) +
      "</p><small>" +
      (u.checked ? "Checked " + date(u.checked) : "Checking contacts GitHub only") +
      "</small></section>" +
      (u.support ? "<p>" + esc(u.support) + ".</p>" : "") +
      (u.last
        ? "<p><b>Last update · " +
          esc(u.last.outcome) +
          "</b><br>" +
          esc(u.last.version + " · " + u.last.detail) +
          "</p>"
        : "") +
      '<label>Update policy<select name="policy">' +
      [
        ["manual", "Manual · check only when I ask"],
        ["scheduled", "Scheduled · install after I approve"],
        ["automatic", "Automatic · install while idle"],
      ]
        .map(
          ([key, text]) =>
            '<option value="' + key + '" ' + (key === u.policy ? "selected" : "") + ">" + text + "</option>",
        )
        .join("") +
      "</select></label>" +
      "<p>Harbor checks two published checksums, saves your settings and returns to the previous version if the new one is unhealthy. A failed version is never installed again.</p>" +
      '<div class="tools">' +
      autoButton("check", "Check now", "refresh-cw") +
      (ready && u.policy === "scheduled" && !u.approved
        ? autoButton("approve", "Install when idle", "calendar-clock")
        : "") +
      (ready ? autoButton("install", "Install now", "download") : "") +
      "</div>",
    "Save policy",
    async (data) => {
      await autoPost("policy", { value: data.policy });
      modal.close();
      await loadAutonomy(true);
      $('[data-action="auto:updates"]')?.focus();
    },
  );
}

function recoveryDialog() {
  const s = autoState;
  dialog(
    "Recovery readiness",
    '<section class="health-summary"><strong>' +
      (s.drill ? "Drill " + s.drill.result.toLowerCase() : "Not rehearsed yet") +
      "</strong><p>" +
      (s.drill ? date(s.drill.at) : "Harbor runs a drill in the next idle window.") +
      "</p><small>Drills use a temporary folder. Your files are only read.</small></section>" +
      (s.drill
        ? list(
            s.drill.steps.map(
              (x) =>
                '<div class="row">' +
                icon(x.ok === false ? "triangle-alert" : x.ok ? "circle-check" : "clock") +
                "<b>" +
                esc(x.name) +
                "<small>" +
                esc(x.text) +
                "</small></b></div>",
            ),
          )
        : "") +
      "<p><b>Settings recovery point</b><br>" +
      (s.point ? date(s.point.at) + " · " + s.point.count + " kept" : "Saved after five healthy minutes") +
      "</p>" +
      (s.gaps.length
        ? "<p><b>Missing or old</b><br>" + s.gaps.map(esc).join("<br>") + "</p>"
        : "") +
      (s.recovered
        ? "<p><b>Settings restored " +
          date(s.recovered.at) +
          "</b><br>" +
          (s.recovered.kept
            ? "The damaged file is kept as " + esc(s.recovered.kept)
            : "The settings file was missing") +
          ". Check sharing and apps, then sign in again on other devices.</p>"
        : "") +
      '<div class="tools">' +
      autoButton("drill", "Run a drill now", "play", "primary") +
      (s.recovered ? autoButton("reviewed", "Mark reviewed", "check") : "") +
      "</div>",
  );
}

function reportDialog() {
  const s = autoState;
  dialog(
    "Reliability reports",
    s.reports
      .map(
        (r) =>
          '<section class="daily-report"><div class="between"><h3>' +
          r.days +
          " days</h3><b>" +
          (r.online == null ? "Not enough data" : r.online + "% online") +
          "</b></div><p>" +
          (r.recorded < r.days ? r.recorded + " days recorded so far<br>" : "") +
          "Harbor crashes · " +
          r.crashes +
          "<br>Power or sleep interruptions · " +
          r.interruptions +
          "<br>App failures · " +
          r.failures +
          "<br>Verified recoveries · " +
          r.recovered +
          (r.recoveryMinutes == null ? "" : " · " + r.recoveryMinutes + " min average") +
          "</p><small>" +
          (r.cpu == null
            ? "No resource readings"
            : "Typical CPU " +
              Math.round(r.cpu) +
              "% · Memory " +
              Math.round(r.ram) +
              "%" +
              (r.temp == null ? "" : " · Highest " + Math.round(r.temp) + "°C")) +
          "</small></section>",
      )
      .join("") +
      [
        ["What lowers the score", s.reliability.reasons],
        ["Apps to watch", s.services.map((x) => x.name + " · " + x.text)],
        ["Patterns", s.patterns],
        ["Fixes Harbor stopped trying", s.gaveUp],
      ]
        .filter(([, rows]) => rows.length)
        .map(([name, rows]) => "<p><b>" + name + "</b><br>" + rows.map(esc).join("<br>") + "</p>")
        .join("") +
      "<p><small>Problems avoided and energy saved are estimates. Time before the first reading is not counted as downtime.</small></p>",
  );
}

async function autoAction(op) {
  if (op === "pause" || op === "resume") {
    await autoPost("pause", { enabled: op === "pause" });
    await loadAutonomy(true);
    await loadCompute(true);
    $('[data-action="auto:' + (op === "pause" ? "resume" : "pause") + '"]')?.focus();
    return;
  }
  if (["check", "drill", "approve", "install"].includes(op)) {
    const info = autoState.update.available;
    if (op === "install" && !confirm("Install Harbor " + info.version + " now? The dashboard will restart."))
      return;
    const before = op === "drill" ? autoState.drill?.at : null;
    await autoPost(op, info ? { sha256: info.sha256 } : {});
    notify(
      {
        check: "Checking GitHub…",
        drill: "Drill started…",
        approve: "Approved. Harbor will install it while idle.",
        install: "Preparing the update…",
      }[op],
    );
    for (let tries = 0; tries < 20 && (op === "check" || op === "drill"); tries++) {
      await new Promise((done) => setTimeout(done, 1000));
      autoState = await api("autonomy");
      if (op === "check" ? tries && !autoState.update.busy : autoState.drill?.at !== before) break;
    }
    if (!modal.open) return;
    autoState = await api("autonomy");
    return op === "drill" ? recoveryDialog() : updateDialog();
  }
  if (await insightAction(op)) return;
  if (op === "reviewed") {
    await autoPost("recovered");
    modal.close();
    return loadAutonomy(true);
  }
  autoState = await api("autonomy");
  if (op === "switches") return switchDialog();
  if (op === "updates") return updateDialog();
  if (op === "recovery") return recoveryDialog();
  if (op === "reports") return reportDialog();
  if (op === "plan")
    return dialog(
      "Upcoming maintenance",
      list(
        autoState.schedule.map(
          (x) =>
            '<div class="row">' +
            icon(x.on ? "clock" : "pause") +
            "<b>" +
            esc(x.name) +
            "<small>" +
            esc(dueText(x)) +
            "</small></b></div>",
        ),
      ) + "<p>Heavy work waits for idle time, AC power and a safe temperature. Interrupted work resumes in the next window.</p>",
    );
  if (op === "timeline")
    return dialog(
      "Automatic decisions",
      (autoState.timeline.length
        ? autoState.timeline.map(story).join("")
        : '<p class="muted">Nothing recorded yet.</p>') +
        "<p><small>Kept on this server for 90 days.</small></p>",
    );
}

setInterval(() => {
  if (!document.hidden && !modal.open && section === "Activity") loadAutonomy();
}, 15000);
