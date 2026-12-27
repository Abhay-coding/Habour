// The saved order is also the reading and keyboard order.
const widgetLabels = { cpu: "CPU usage", ram: "Memory", disk: "Storage" };
const widgetSizes = { standard: "Standard", wide: "Wide", full: "Full row", hidden: "Hidden" };

function widgetLayout(prefs) {
  const items = prefs.widgets;
  if (Array.isArray(items) && items.length === 3 &&
      new Set(items.map(item => item?.key)).size === 3 &&
      items.every(item => item && Object.hasOwn(widgetLabels, item.key) &&
        Object.hasOwn(widgetSizes, item.size))) {
    return items.map(({key, size}) => ({key, size}));
  }
  return Object.keys(widgetLabels).map(key => ({
    key, size: prefs.wide === key ? "wide" : "standard",
  }));
}

function customizeHome() {
  const p = account.prefs;
  let items = widgetLayout(p);
  dialog(
    "Customize Harbor",
    '<div class="layout-preview" aria-hidden="true"></div>' +
    '<div class="layout-options">' + check("minimal", "Minimal layout", p.minimal) +
    btn("resetLayout", "Reset layout", "rotate-ccw") + "</div>" +
    '<fieldset id="widget-list"><legend>Home widgets</legend>' +
    '<small>Change the order and width. On phones, visible widgets stack.</small>' +
    '<div id="widget-rows"></div></fieldset>' +
    '<fieldset class="appearance"><legend>Appearance</legend>' +
    check("light", "Light theme", p.light) + check("wall", "Plain background", p.wall) +
    check("motion", "Animated wallpaper", p.motion) + check("advanced", "Advanced details", p.advanced) +
    "</fieldset>" +
    '<div class="tools">' + (demo
      ? btn("setup", "Set up server", "server") + btn("scenes", "Scenarios", "flask-conical")
      : (onDesktop ? btn("desktop", "This computer", "laptop") : "") +
        btn("logout", "Sign out", "log-out")) + btn("help", "Help", "circle-help") + "</div>" +
    '<span class="sr-only" id="move-result" role="status"></span>',
    "Save changes",
    async data => {
      data.widgets = items;
      if (demo) localStorage.demoPrefs = JSON.stringify(data);
      else await api("prefs", data);
      account.prefs = data;
      modal.close();
      render();
      $("header [data-action=settings]").focus({preventScroll:true});
      notify("Dashboard saved");
    },
  );
  const form = modal.querySelector("form");
  const rows = $("#widget-rows");
  function previewLayout() {
    const minimal = form.elements.minimal.checked;
    $("#widget-list").disabled = minimal;
    form.elements.motion.disabled = form.elements.wall.checked;
    const visible = items.filter(item => item.size !== "hidden");
    $(".layout-preview").innerHTML = minimal || !visible.length
      ? "Apps and recent files only"
      : visible.map(item => '<span class="tile-' + item.size + '">' +
          widgetLabels[item.key] + "</span>").join("");
  }
  function drawRows() {
    rows.innerHTML = items.map(({key, size}, i) =>
      '<div class="widget-edit"><label for="widget-' + key + '">' + widgetLabels[key] +
      '</label><select id="widget-' + key + '" data-position="' + i + '">' +
      Object.entries(widgetSizes).map(([value, label]) =>
        '<option value="' + value + '"' + (value === size ? " selected" : "") + ">" + label + "</option>"
      ).join("") + "</select>" +
      [-1, 1].map(step => {
        const direction = step === -1 ? "up" : "down";
        return '<button type="button" data-step="' + step + '" data-position="' + i +
          '" aria-label="Move ' + widgetLabels[key] + " " + direction + '"' +
          (items[i + step] ? "" : " disabled") + ">" + icon("arrow-" + direction) + "</button>";
      }).join("") + "</div>"
    ).join("");
    icons();
    previewLayout();
  }
  form.onchange = event => {
    if (event.target.matches("select")) items[event.target.dataset.position].size = event.target.value;
    previewLayout();
  };
  form.onclick = event => {
    const move = event.target.closest("[data-step]");
    if (event.target.closest("[data-action=resetLayout]")) {
      event.stopPropagation();
      items = widgetLayout({});
      form.elements.minimal.checked = false;
      drawRows();
    } else if (move) {
      const at = Number(move.dataset.position), to = at + Number(move.dataset.step);
      [items[at], items[to]] = [items[to], items[at]];
      drawRows();
      const controls = rows.children[to];
      const same = controls.querySelector('[data-step="' + move.dataset.step + '"]');
      (same.disabled ? controls.querySelector("button:enabled") : same).focus();
      $("#move-result").textContent = widgetLabels[items[to].key] + " moved to position " + (to + 1);
    }
  };
  drawRows();
}

function serverNotice() {
  const offline = scene === "offline" || now() - last > 12;
  const full = scene === "full" || m.disk >= 90;
  const issue = m.services.find(service => service.status !== "Online");
  if (!offline && !full && !issue) return "";
  const apps = !full && issue && issue.name !== "Library";
  const help = offline ? "Readings are from the last connection. Check that Harbor is running."
    : full ? "Uploads may fail. Review storage before adding files."
    : apps ? "Review the app list and service status before taking action."
    : "Check the library drive before saving files.";
  return icon(offline ? "wifi-off" : "triangle-alert") + "<span>" + help + "</span>" +
    (demo ? btn("scenes", "Change scenario", "sliders-horizontal")
      : offline ? btn("retryHome", "Retry", "refresh-cw") : apps ? btn("Apps", "Review apps", "layout-grid")
      : btn("storage", "Review storage", "hard-drive"));
}

function demoGuide() {
  dialog("Try Harbor", "<p>Explore Atlas with sample data. Your computer and files stay untouched.</p>" +
    list([
      row("app:0", "play", "Open an app", "Launch a pinned shortcut"),
      row("add", "package", "Install a sample app", "Review its folder and port"),
      row("tourShare", "folder", "Share a folder", "Try read-only access to Photos"),
      row("tourPhoto", "camera", "Try camera uploads", "Copy a sample photo over Wi-Fi"),
      row("tourRestore", "rotate-ccw", "Recover a photo", "Find Lost photo.jpg in the recycle bin"),
      row("tourPlace", "monitor", "Choose a computer", "Decide where to process a video"),
      row("queue", "timer", "Why is my job waiting?", "See why indexing waits for playback"),
      row("scenes", "flask-conical", "Test a problem", "Full disk or disconnected server"),
    ]) + btn("setup", "Set up my server", "arrow-right", "primary"));
}

function demoTask(cmd) {
  if (cmd === "tour") return demoGuide();
  if (cmd === "tourPlace") {
    if (scene === "offline" || scene === "full") return notify("Return to Healthy in Test scenarios first.");
    return dialog("Prepare a smaller video", "<p>Demo · Atlas is streaming. Choose where to process the sample video.</p>" +
      list([
        row("tourLocal", "server", "Keep it on Atlas", "Wait for playback to finish. The video stays here."),
        row("tourWorker", "monitor", "Use Cedar", "Send a copy to this trusted, idle computer now."),
      ]));
  }
  if (cmd === "tourLocal" || cmd === "tourWorker") {
    const result = cmd === "tourLocal" ? "Video queued on Atlas until playback ends." : "Video assigned to Cedar because it is idle.";
    account.events.unshift({ text: "Demo · " + result, at: now() });
    return dialog("Demo decision", "<p>" + result + " No files were sent.</p>" + btn("Activity", "View activity", "activity"));
  }
  if (cmd === "tourShare") {
    const folder = demoFiles.find(f => f.dir && !f.view && !f.path.includes("/"));
    if (folder) return fileMenu(folder);
    return notify("Create a folder in Files first.");
  }
  if (cmd === "tourRestore") {
    if (!demoFiles.some(file => file.view === "trash")) return notify("Already restored. Find the photo in Files.");
    modal.close();
    section = "Files";
    query = path = "";
    view = "trash";
    return render();
  }
  if (cmd === "tourPhoto") {
    const name = "Morning light.jpg";
    return dialog("Camera uploads", "<p>Demo · Copy a sample photo to Atlas. The phone keeps its original.</p>" +
      check("wifi", "Only on Wi-Fi", true) + check("charging", "Only while charging") +
      "<small>The sample phone is on Wi-Fi and unplugged.</small>", "Try upload", data => {
        if (scene === "full" || scene === "offline") return notify("Switch back to Healthy in Test scenarios to upload.");
        if (data.charging) return notify("Waiting for power. Turn off charging only to try again.");
        if (!demoFiles.some(file => file.name === name)) {
          demoFiles.unshift({ name, path: name, dir:false, size:2400000, at:now(), view:"" });
        }
        modal.close();
        refresh();
        notify("Photo copied to Atlas. An independent backup is still needed.");
      });
  }
}
