function driveDetails(d) {
  const blocks = (items, depth = 0) =>
    items
      .map(
        (item) =>
          '<p style="padding-left:' +
          depth * 12 +
          'px">' +
          esc(item.name) +
          " · " +
          esc(item.size) +
          "<br><small>" +
          esc(
            [
              item.type,
              item.tran,
              item.fstype,
              item.mountpoint || "Not mounted",
            ]
              .filter(Boolean)
              .join(" · "),
          ) +
          "</small></p>" +
          blocks(item.children || [], depth + 1),
      )
      .join("");
  const health = d.health?.disks
    ? Object.entries(d.health.disks)
        .map(
          ([disk, reading]) =>
            "<p>" +
            esc(disk) +
            " · " +
            (reading.passed == null
              ? "Unknown"
              : reading.passed
                ? "Passed"
                : "Failed") +
            (reading.temperature == null ? "" : " · " + esc(reading.temperature) + "°C") +
            "</p>",
        )
        .join("") +
      "<small>Checked " +
      date(d.health.at) +
      "</small>"
    : "<p>Disk health readings unavailable</p>";
  return (
    "<h3>Disk health</h3>" +
    health +
    (d.blocks.length ? "<h3>Disks and partitions</h3>" + blocks(d.blocks) : "")
  );
}
function fileRows(rows, recent = false) {
  return list(
    rows.map((f, i) =>
      row(
        (recent ? "recent:" : "file:") + i,
        f.dir ? "folder" : /jpg|png/i.test(f.name) ? "image" : "file-text",
        f.name,
        f.expiresAt
          ? (f.path.includes("/")
              ? f.path.slice(0, f.path.lastIndexOf("/")) + " · "
              : "") +
              "Deletes " +
              date(f.expiresAt)
          : f.view
            ? f.path
            : !recent && query ? folderOf(f) || "Library"
            : f.dir && account.shares.includes(f.path) ? "SMB configured" : "",
        "<time>" +
          date(f.deletedAt ?? f.at) +
          "</time><small>" +
          (f.dir ? "Folder" : size(f.size)) +
          "</small>",
      ),
    ),
  );
}
const join = (name) => [path, name].filter(Boolean).join("/");
async function browse() {
  return demo
    ? demoFiles.filter(
        (f) =>
          f.view === view &&
          f.path.startsWith(join("") + (path ? "/" : "")) &&
          (query
            ? f.name.toLowerCase().includes(query.toLowerCase())
            : f.path.split("/").slice(0, -1).join("/") === path),
      )
    : api("files?" + new URLSearchParams({ path, q: query, view }));
}
let version = 0;
async function mutate(op, f, more = {}) {
  const data = { op, path: f.path, ...more };
  if (!demo) {
    if (op === "upload") return startUpload(data);
    await api("file", data);
  } else {
    const dest = data.to || f.path;
    if (op === "move" && !f.view && f.dir && account.shares.includes(f.path))
      throw Error("Remove the SMB share first.");
    if (scene === "offline") throw Error("Atlas is offline. Switch to Healthy to try again.");
    if (scene === "full" && ["upload", "mkdir", "archive"].includes(op))
      throw Error("Disk full. Change the scenario in Activity.");
    if (
      ["move", "restore", "upload", "mkdir"].includes(op) &&
      demoFiles.some((a) => !a.view && a.path === dest)
    )
      throw Error("Name already in use.");
    if (op === "share")
      account.shares = account.shares.includes(f.path)
        ? account.shares.filter((s) => s !== f.path)
        : [...account.shares, f.path];
    if (op === "trash")
      Object.assign(f, {
        view: "trash",
        deletedAt: now(),
        expiresAt: now() + 30 * 86400,
      });
    if (op === "restore") {
      f.view = "";
      delete f.deletedAt;
      delete f.expiresAt;
    }
    if (op === "move" || op === "restore") {
      if (f.dir) {
        for (const child of demoFiles.filter(x => !x.view && x.path.startsWith(f.path + "/")))
          child.path = dest + child.path.slice(f.path.length);
      }
      f.path = dest;
      f.name = dest.split("/").pop();
    }
    if (["archive", "mkdir", "upload"].includes(op)) {
      const name = dest + (op === "archive" ? ".zip" : "");
      demoFiles.push({
        name: name.split("/").pop(),
        path: name,
        view: "",
        at: now(),
        dir: op === "mkdir",
        size: more.size || 100,
      });
    }
    account.events.unshift({ text: op + " · " + f.name, at: now() });
  }
  if (op === "mkdir" || op === "upload") query = "";
  modal.close();
  await refresh();
  notify(
    (demo ? "Demo · " : "") +
      (op === "share" && !demo
        ? "SMB configuration saved. Reload Samba on the host."
        : ({ mkdir:"Folder created", upload:"File uploaded", move:"Moved to Library / " + more.to,
             restore:"Restored to Library / " + more.to, archive:"ZIP created", trash:"Moved to recycle bin",
             share:"Sharing updated" })[op]),
  );
}
function fileMenu(f) {
  activeFile = f;
  if (f.view) return chooseDestination(f);

  const url = "/api/v1/download?path=" + encodeURIComponent(f.path);
  dialog(
    f.name,
    '<div class="tools">' +
      (f.dir
        ? btn("enter", "Open folder", "folder", "primary")
        : demo
          ? btn("preview", "Preview", "eye")
          : btn("preview", "Preview", "eye") +
            '<a class="outline" href="' +
            url +
            '">Download</a>') +
      (f.dir && !f.path.includes("/")
        ? btn(
            "share",
            account.shares.includes(f.path)
              ? "Remove SMB share"
              : "Share via SMB",
            "share-2",
          )
        : "") +
      (!demo && f.dir ? btn("syncFolder", "Sync folder", "refresh-cw") : "") +
      (!demo && !f.dir ? btn("sendFile", "Share file", "send") : "") +
      btn("move", "Move or rename", "move") +
      btn("archive", "Create ZIP", "archive") +
      btn("delete", "Move to recycle bin", "trash") +
      "</div>",
  );
  activeFile = f;
}
let activeFile, blob;
modal.addEventListener("close", () => {
  if (blob) URL.revokeObjectURL(blob);
});
async function openPreview(f) {
  if (demo) return dialog(f.name, "<p>Sample file · " + esc(f.name) + "</p>");
  if (/\.(webm|mkv|mp4|m4v|mov|avi|ts)$/i.test(f.name)) return videoPlan(f);
  if (f.size > 25 * 1024 ** 2)
    throw Error("Download files over 25 MB to preview.");
  const r = await fetch("/api/v1/download?path=" + encodeURIComponent(f.path));
  if (!r.ok) throw Error("File unavailable.");
  const b = await r.blob();
  blob = URL.createObjectURL(b);
  if (/^image\/(png|jpeg|gif|webp)$/.test(b.type))
    dialog(f.name, '<img alt="Preview" src="' + blob + '">');
  else if (b.type.startsWith("text/") || b.type === "application/json")
    dialog(f.name, "<pre>" + esc(await b.slice(0, 100000).text()) + "</pre>");
  else dialog(f.name, "<p>No preview available for this format.</p>");
}
async function action(command) {
  const [cmd, arg] = command.split(":"),
    f = activeFile,
    a = account.apps?.[+arg];
  if (cmd === "manage" && !demo) return manage(arg);
  if (cmd === "compute" && !demo) return computeAction(arg);
  if (cmd === "auto" && !demo) return autoAction(arg);
  if (cmd === "pool" && !demo) return poolAction(arg);
  if (cmd === "duplicates") return duplicates();
  if (cmd === "gallery") return gallery();
  if (cmd === "syncFolder") return syncFolder(f);
  if (cmd === "sendFile") return shareFile(f);
  if (cmd === "links") return sharedFiles();
  if (cmd === "withdraw") {
    await api("links", { revoke: arg });
    return sharedFiles();
  }
  if (cmd === "house") return household(arg);
  if (cmd === "readiness") return readiness();
  if (cmd === "reload") return refresh();
  if (["operate", "work", "acknowledge"].includes(cmd))
    return operate(cmd, arg);
  if (nav.includes(cmd)) {
    section = cmd;
    modal.close();
    path = query = view = "";
    return render();
  }
  if (cmd === "close") return modal.close();
  if (["setup", "login", "recover"].includes(cmd)) return login(cmd);
  if (cmd === "settings") return customizeHome();
  if (cmd === "retryHome") return refresh();
  if (demo && cmd.startsWith("tour")) return demoTask(cmd);
  if (cmd === "logout") {
    await api("logout", {});
    account = {};
    return location.reload();
  }
  if (cmd === "stats")
    return dialog(
      m.host,
      "<p>" +
        esc(health()) +
        "</p><p>" +
        esc(m.system) +
        " · Uptime " +
        uptime() +
        "</p><p>CPU " +
        m.cpu +
        "% · RAM " +
        size(m.used) +
        " · Disk " +
        (scene === "full" ? 99 : m.disk) +
        "%</p>" +
        (account.prefs.advanced
          ? "<p>" +
            m.cores +
            " logical cores · Peak sensor " +
            (m.temp ? m.temp + " °C" : "unavailable") +
            (m.gpu == null ? "" : " · GPU " + m.gpu + "%" +
              (m.gpu_status === "stale" ? " (last reading)" : "")) +
            "</p>"
          : "") +
        list(
          m.services.map(
            (s) => "<p>" + esc(s.name) + " · " + esc(s.status) + "</p>",
          ),
        ) +
        '<div class="tools">' +
        (account.role
          ? ""
          : btn("Devices", "Devices", "monitor") +
            btn("storage", "Storage", "hard-drive")) +
        (demo ? btn("queue", "Queued job", "timer") : "") +
        "</div>",
    );
  if (cmd === "protection") return protectionPanel();
  if (cmd === "storage") {
    const d = demo
      ? {
          rows: [
            {
              name: "Atlas SSD",
              path: "/data",
              type: "ext4",
              total: m.capacity,
              used: m.taken,
              free: libraryFree(),
            },
          ],
          blocks: [],
          library: "/data/Library",
        }
      : await api("drives");
    return drivePanel(d);
  }
  if (cmd === "dismissTransfer") {
    uploading = undefined;
    $("#transfer")?.remove();
    return;
  }
  if (cmd === "retryFiles") return showFiles();
  if (cmd === "crumb") {
    path = path.split("/").slice(0, Number(arg)).join("/");
    query = "";
    return showFiles();
  }
  if (cmd === "search") {
    dialog(
      "Search Harbor",
      '<input id="term" placeholder="Apps, files and commands" aria-label="Search terms"><div id="hits"></div>',
    );
    const input = $("#term");
    input.oninput = async () => {
      const q = input.value.toLowerCase();
      const items = [...nav, "Settings", "New folder", "Upload"]
        .map((s, i) =>
          row(
            [...nav, "settings", "mkdir", "upload"][i],
            symbols[i] || "command",
            s,
          ),
        )
        .filter((_, i) =>
          [...nav, "Settings", "New folder", "Upload"][i]
            .toLowerCase()
            .includes(q),
        );
      account.apps.forEach((app, i) => {
        if (app.name.toLowerCase().includes(q))
          items.push(row("app:" + i, "app-window", app.name));
      });
      if (q) {
        let results = demo
          ? demoFiles.filter((x) => !x.view && x.name.toLowerCase().includes(q))
          : await api("files?q=" + encodeURIComponent(q));
        if (q !== input.value.toLowerCase() || !$("#hits")) return;
        window.hitsList = results;
        items.push(
          ...results
            .slice(0, 15)
            .map((x, i) => row("hit:" + i, "file", x.path)),
        );
      }
      $("#hits").innerHTML = list(items);
      icons();
    };
    input.focus();
    return input.oninput();
  }
  if (cmd === "hit") return fileMenu(window.hitsList[arg]);
  if (cmd === "app") {
    if (a.url) return window.open(a.url, "_blank", "noopener,noreferrer");
    return dialog(
      a.name,
      "<p>Demo · " +
        esc(a.name) +
        " is running on Atlas.</p>" +
        btn("edit:" + arg, "Edit shortcut", "pencil"),
    );
  }
  async function saveApps(arr) {
    if (!demo) await api("apps", { apps: arr });
    account.apps = arr;
    modal.close();
    render();
  }
  if (cmd === "add" || cmd === "edit") {
    if (demo && cmd === "add")
      return dialog(
        "Add app",
        btn("install", "Install a sample app", "package") +
          btn("shortcut", "Add shortcut", "link"),
      );
    if (cmd === "edit" && !a) return action("Apps");
    return dialog(
      "App shortcut",
      field("name", "Name", "text", a?.name) +
        field("url", "Web address", "url", a?.url) +
        (a
          ? '<button type="button" data-action="remove:' +
            arg +
            '">Remove shortcut</button>'
          : ""),
      "Save",
      (d) => {
        if (!/^https?:\/\//i.test(d.url))
          throw Error("Use an HTTP or HTTPS address.");
        return saveApps(
          a ? account.apps.map((x) => (x === a ? d : x)) : [...account.apps, d],
        );
      },
    );
  }
  if (cmd === "remove") return saveApps(account.apps.filter((x) => x !== a));
  if (cmd === "shortcut")
    return dialog(
      "App shortcut",
      field("name", "Name") + field("url", "Web address", "url"),
      "Save",
      (d) => {
        if (!/^https?:\/\//i.test(d.url)) throw Error("Invalid address");
        return saveApps([...account.apps, d]);
      },
    );
  if (cmd === "install" && demo)
    return dialog(
      "Install Syncthing",
      "<p>Demo installation · Atlas · /data/Sync · Port 8384</p>",
      "Install",
      () =>
        saveApps([
          ...account.apps.filter((x) => x.name !== "Syncthing"),
          { name: "Syncthing" },
        ]),
    );
  if (/^(reach|wifi-\w+|(away|private)(-\w+)?)$/.test(cmd)) return reachAction(cmd);
  if (/^(help|forgot|desktop|data-folder|stop-harbor)$/.test(cmd)) return desktopAction(cmd);
  if (/^own-(yes|family|no)$/.test(cmd)) return ownAction(cmd);
  if (cmd === "note-copy") return noteCopy();
  if (cmd === "pair" || cmd === "pair-private") {
    if (demo)
      return dialog(
        "Pair a phone",
        "<p>Complete owner setup and configure HTTPS to generate a one-time code.</p>" +
          btn("setup", "Set up server", "server"),
      );
    const reachable = await api("pair-ready", {});
    if (cmd === "pair" && reachable.wifi) return choosePhone();
    // On Windows, Harbor can prepare private access itself.
    if (!reachable.ready && (await api("private", {}).catch(() => null))) return showAway("private");
    dialog(
      "Connect your phone",
      '<p role="status" id="private-check">Checking private access…</p>' +
        "<p>On Windows, open Harbor on the PC it runs on and choose <b>Pair phone</b> there. On Linux, configure your private HTTPS address.</p>",
    );
    const check = $("#private-check");
    async function watchAccess() {
      if (!modal.open || !check.isConnected) return;
      try {
        const result = await api("pair-ready", {});
        if (!modal.open || !check.isConnected) return;
        if (result.ready) return result.network ? networkStep(result.network) : showPairingCode("qr");
        check.textContent = "Waiting for private access… This screen updates automatically.";
      } catch {
        check.textContent = "Connection lost. Retrying…";
      }
      setTimeout(watchAccess, 2500);
    }
    return watchAccess();
  }
  if (cmd === "qr") return showPairingCode(command);
  if (/^(phone-|reload-page)/.test(cmd)) return phoneAction(cmd);
  if (cmd === "paired") {
    modal.close();
    return refresh();
  }
  if (cmd === "clip") {
    const phone = account.phones[arg];
    return dialog(
      "Send text to " + phone.name,
      '<label>Paste text<textarea name="text" required maxlength="4096" autocomplete="off"></textarea></label><p>Available once for two minutes. Tap Receive text on that phone.</p>',
      "Send text",
      async (d) => {
        await api("clipboard", { device: phone.id, text: d.text });
        modal.close();
        notify("Text ready on phone");
      },
    );
  }
  if (cmd === "phone") {
    const phone = account.phones[arg];
    return dialog(
      phone.name,
      (phone.browser ? "" : phoneName(phone.name)) +
        accessOptions(phone.role, !phone.browser) +
        (phone.browser ? "" : btn("clip:" + arg, "Send text", "clipboard")) +
        btn("disconnect:" + arg, "Revoke phone", "unlink"),
      "Save access",
      async (data) => {
        await api("permissions", { id: phone.id, ...data });
        modal.close();
        await refresh();
      },
    );
  }
  if (cmd === "disconnect")
    return dialog(
      "Revoke " + account.phones[arg].name + "?",
      "<p>This phone will need a new pairing code.</p>",
      "Revoke",
      async () => {
        await api("revoke", { id: account.phones[arg].id });
        modal.close();
        await refresh();
      },
    );
  if (cmd === "worker" || cmd === "queue")
    return dialog(
      "Media indexing",
      "<p>Queued · Atlas is streaming a video. Library indexing stays on Atlas and will resume when playback stops.</p>" +
        btn("scenes", "Test scenarios", "sliders-horizontal"),
    );
  if (cmd === "scenes")
    return dialog(
      "Demo scenarios",
      btn("scene:normal", "Healthy") +
        btn("scene:full", "Full disk") +
        btn("scene:offline", "Offline"),
    );
  if (cmd === "scene") {
    scene = arg;
    if (scene !== "offline") last = now();
    return action("Home");
  }
  if (["root", "back", "trash", "versions", "clear"].includes(cmd)) {
    if (cmd !== "clear") {
      path = cmd === "back" ? path.split("/").slice(0, -1).join("/") : "";
      view = ["trash", "versions"].includes(cmd) ? cmd : "";
    }
    query = "";
    return render();
  }
  if (cmd === "find")
    return dialog(
      "Search folder",
      field("q", "File or folder name"),
      "Find",
      (d) => {
        query = d.q;
        modal.close();
        render();
      },
    );
  if (cmd === "mkdir")
    return dialog("New folder", field("name", "Folder name"), "Create", (d) =>
      mutate("mkdir", { path: join(d.name), name: d.name }),
    );
  if (cmd === "upload" && uploading?.busy)
    return dialog("An upload is in progress", "<p>Wait for the current file to finish before starting another.</p>" +
      btn("Activity", "View activity", "activity"));
  if (cmd === "upload")
    return dialog(
      "Upload to " + (path || "Library"),
      "<p>Library / " + esc(path || "All files") + " · " + size(libraryFree()) + " free</p>" +
        field("file", "Choose one file · under 1 GB including form data", "file") +
        "<small>Keep this tab open. You can follow the transfer in Activity.</small>" +
        check("replace", "Save previous version if file exists"),
      "Upload",
      (d) =>
        mutate(
          "upload",
          { path: join(d.file.name), name: d.file.name },
          {
            file: d.file,
            size: d.file.size,
            replace: d.replace ? "yes" : "no",
          },
        ),
    );
  if (cmd === "recent" || cmd === "file") {
    const item = cmd === "file" ? files[arg] : account.recent[arg];

    return fileMenu(item);
  }
  if (cmd === "enter") {
    modal.close();
    path = f.path;
    view = query = "";
    section = "Files";
    return render();
  }
  if (cmd === "preview") return openPreview(f);
  if (cmd === "move") return chooseDestination(f);
  if (cmd === "share")
    return dialog(
      demo ? "Sample folder sharing" : "SMB configuration",
      demo ? "<p>Demo · " + (account.shares.includes(f.path) ? "Remove access to " : "Give read-only access to ") +
        esc(f.name) + ". Your network settings stay unchanged.</p>" :
        "<p>" + (account.shares.includes(f.path) ? "Remove read-only access to " : "Give the harbor account read-only access to ") +
        esc(f.name) + "?</p><p>On the server, configure the Samba account and include Harbor’s samba.conf. Check the configuration with testparm and reload Samba after every change.</p>" +
        "<small>Access may continue until reload. Verify with a second device before reusing this folder name.</small>",
      "Confirm",
      () => mutate("share", f),
    );
  if (cmd === "delete")
    return dialog(
      "Move to recycle bin?",
      "<p>" +
        esc(f.name) +
        " will be permanently deleted after 30 days. You can restore it before then.</p>",
      "Move to recycle bin",
      () => mutate("trash", f),
    );
  if (cmd === "archive")
    return dialog("Create ZIP", "<p>Save " + esc(f.path) + ".zip beside the original in Library. The original stays in place.</p>",
      "Create ZIP", () => mutate("archive", f));
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-action]");
  if (b) action(b.dataset.action).catch((err) => notify(err.message));
});
document.addEventListener("keydown", (e) => {
  if (
    (e.ctrlKey || e.metaKey) &&
    e.key.toLowerCase() === "k" &&
    !modal.open && !account.role &&
    account.name
  ) {
    e.preventDefault();
    action("search");
  }
});
let checkingMetrics = false;
setInterval(async () => {
  if (!account.name || document.hidden || checkingMetrics) return;
  checkingMetrics = true;
  const session = account;
  try {
    if (!demo) {
      const next = await api("metrics");
      if (session !== account) return;
      m = next;
    }
    else if (scene !== "offline") {
      m = {
        ...m,
        cpu: Math.round(15 + Math.random() * 20),
        ram: Math.round(46 + Math.random() * 5),
        uptime: m.uptime + 5,
      };
    }
    if (scene !== "offline") {
      last = now();
      historyData.push(m);
      historyData = historyData.slice(-40);
    }
  } catch {
    if (session !== account) return;
  } finally {
    checkingMetrics = false;
  }
  if ($("#up")) $("#up").textContent = uptime();
  if ($("#health")) {
    const status = health();
    if ($("#health").textContent.trim() !== status) {
      $("#health").innerHTML = '<span class="dot"></span> &nbsp;' + esc(status);
      $("#health").classList.toggle("attention", status !== "All systems operational");
      if ($("#server-notice")) {
        $("#server-notice").innerHTML = serverNotice();
        icons();
      }
    }
  }
  if (
    section === "Home" &&
    $(".dashboard-grid") &&
    !$(".dashboard-grid").contains(document.activeElement)
  ) {
    $(".dashboard-grid").innerHTML = metrics();
    icons();
  }
  if (
    section === "Devices" &&
    !modal.open &&
    !page.contains(document.activeElement)
  )
    render();
}, 5000);
start().catch((err) => notify(err.message));


async function showPairingCode(command) {
  const previous = modal.firstElementChild;
  const qr = await api("qr", { browser: true });
  const cancel = () => api("pair-status", { id: qr.id, cancel: true }).catch(() => {});
  if (!modal.open || previous !== modal.firstElementChild) return cancel();
  dialog(
    "Scan to pair",
    "<p>Open your phone’s camera, scan the code, then tap <b>Pair this device</b>. Your phone will offer the app next." +
      '</p><img alt="Pairing code" src="' + qr.image +
      '"><p role="status" id="pair-state">Waiting for your phone…</p>' +
      '<p>Read-only access · <span id="pair-time">2:00</span></p>' +
      btn(command, "New code", "refresh-cw") +
      btn("paired", "Cancel", "x"),
  );
  watchPairing(command, () => api("pair-status", { id: qr.id }), cancel, (name) =>
    dialog(
      "Phone paired",
      "<p><b>" + esc(name) +
        "</b> can now view server health. Manage access in Devices.</p>" +
        btn("paired", "Done", "check", "primary"),
    ),
  );
}

function watchPairing(command, check, cancel, paired) {
  const status = $("#pair-state"), clock = $("#pair-time");
  const waiting = status.textContent;
  let deadline = Date.now() + 120000;
  const active = () => modal.open && status.isConnected;
  function stop() {
    clearInterval(timer);
    modal.removeEventListener("close", close);
  }
  function close() {
    stop();
    cancel();
  }
  function expired() {
    close();
    dialog("Code expired", "<p>This code is no longer active.</p>" +
      btn(command, "New code", "refresh-cw", "primary"));
  }
  const timer = setInterval(() => {
    if (!active()) return close();
    const left = Math.ceil((deadline - Date.now()) / 1000);
    if (left <= 0) return expired();
    clock.textContent = Math.floor(left / 60) + ":" + String(left % 60).padStart(2, "0");
  }, 1000);
  modal.addEventListener("close", close);
  async function poll() {
    if (!active()) return;
    try {
      const result = await check();
      if (!active()) return;
      if (result.status === "paired") {
        stop();
        paired(result.name, result.phone);
        return;
      }
      if (result.status === "inactive") return expired();
      deadline = Date.now() + result.remaining * 1000;
      status.textContent = waiting;
    } catch {
      status.textContent = "Connection lost. Retrying…";
    }
    setTimeout(poll, 1500);
  }
  poll();
}
