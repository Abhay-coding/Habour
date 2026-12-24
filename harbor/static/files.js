let uploading;
function transferPanel() {
  if (!uploading || demo) return "";
  const {path, message, percent, busy} = uploading;
  return '<div class="transfer" id="transfer" role="status"><b>' + esc(message) +
    '</b><small>Library / ' + esc(path) + '</small>' +
    (busy ? '<progress aria-label="Upload progress" max="100" value="' + percent + '"></progress>'
      : btn("dismissTransfer", "Dismiss", "x")) + '</div>';
}

function startUpload(data) {
  if (uploading?.busy) throw Error("Wait for the current upload to finish. See Activity for progress.");
  if (data.size >= 1024 ** 3) throw Error("Choose a smaller file. Each request must fit within 1 GB.");
  const form = new FormData();
  Object.entries(data).forEach(([key,value]) => form.append(key,value));
  const request = new XMLHttpRequest();
  request.open("POST", "/api/v1/file");
  request.setRequestHeader("X-Harbor", "1");
  request.responseType = "json";
  const job = {path:data.path, percent:0, message:"Uploading…", busy:true};
  uploading = job;
  function update(message, busy) {
    if (job !== uploading) return;
    Object.assign(job, {message, busy});
    const panel = $("#transfer");
    if (!busy && !panel && !modal.open) notify(message);
    if (panel) {
      panel.outerHTML = transferPanel();
      if (!busy) icons();
    }
  }
  request.upload.onprogress = event => {
    if (!event.lengthComputable) return;
    job.percent = Math.floor(event.loaded / event.total * 100);
    update(job.percent === 100 ? "Saving on the server…" : "Uploading · " + job.percent + "%", true);
  };
  request.onerror = () => update("Connection lost. Check this folder before trying again.", false);
  request.onload = async () => {
    if (job !== uploading) return;
    if (request.status === 401) {
      uploading = undefined;
      return login("login");
    }
    if (!request.response?.ok || request.status !== 200) {
      update(request.status === 413 ? "Upload too large. Choose a smaller file." :
        request.response?.error || "Upload unconfirmed. Check this folder before trying again.", false);
      return;
    }
    update("Upload complete", false);
    if (modal.open) return;
    try {
      await refresh();
    } catch {
      notify("Saved. Refresh to see your file.");
    }
  };
  try {
    request.send(form);
  } catch {
    uploading = undefined;
    throw Error("Upload could not start. Check your connection and select the file again.");
  }
  query = "";
  modal.close();
  if (section === "Files" || section === "Activity") render();
  else notify("Uploading. Follow progress in Activity.");
}

let fileOrder = "default";
const folderOf = item => item.path.split("/").slice(0, -1).join("/");
const libraryFree = () => demo && scene === "full" ? 0 : m.free ?? Math.max(0, m.capacity - m.taken);

function capacityBar(total, free) {
  if (!total) return "<small>Capacity unavailable</small>";
  const percent = Math.max(0, Math.min(100, Math.round(100 * (1 - free / total))));
  return '<div class="capacity' + (percent >= 90 ? ' low' : '') + '">' +
    '<b>' + size(free) + ' free</b><small> of ' + size(total) + '</small>' +
    '<meter aria-label="Space in use" min="0" max="100" value="' + percent + '"></meter></div>';
}

function fileHeader() {
  const parts = path ? path.split("/") : [];
  const crumb = parts.map((part, index) => icon("chevron-right") +
    btn("crumb:" + (index + 1), part, "", "crumb")).join("");
  const tab = (id, label, glyph) => btn(id, label, glyph,
    (view || "root") === id ? "current-place" : "");
  return '<div class="file-banner card"><div><small>Library storage</small><div id="file-space"></div></div>' +
    (demo ? "" : btn("protection", "Backups", "shield-check", "outline")) +
    btn("storage", "Drives", "hard-drive", "outline") + '</div>' +
    '<div class="places">' + tab("root", "Library", "folder") +
    (demo ? "" : tab("gallery", "Photos", "images") + tab("links", "Shared files", "link")) +
    tab("versions", "Versions", "history") + tab("trash", "Recycle bin", "trash-2") + '</div>' +
    transferPanel() +
    (view ? '<p class="file-hint">' + (view === "trash"
      ? "Items are permanently deleted after 30 days. Select an item to restore it."
      : "Select a saved version to restore it under a new name. Your current file stays in place.") + '</p>'
      : '<div class="file-path">' + (path ? btn("back", "", "arrow-left", "", "Back") : "") +
        btn("root", "All files", "", "crumb") + crumb + '</div>') +
    '<div id="file-tools" class="tools"></div><div id="results" aria-live="polite">Loading…</div>';
}

function drawFileList() {
  const orders = {
    name: (a,b) => a.name.localeCompare(b.name, undefined, {numeric:true}),
    recent: (a,b) => (b.deletedAt ?? b.at) - (a.deletedAt ?? a.at),
    size: (a,b) => (b.dir ? -1 : b.size) - (a.dir ? -1 : a.size),
  };
  if (orders[fileOrder]) files.sort(orders[fileOrder]);
  const empty = query ? "No matches in this folder" : view === "trash" ? "Your recycle bin is empty"
    : view ? "No previous versions yet" : "This folder is empty";
  $(".file-count").textContent = files.length + (files.length === 1 ? " item" : " items") +
    (query ? " including subfolders" : "");
  $("#results").innerHTML = files.length
    ? fileRows(files)
    : '<div class="card empty">' + icon(query ? "search" : "folder-open") + "<b>" + empty +
      "</b><small>" + (query ? "Try a shorter name or clear your search." : view === "trash"
        ? "Deleted files and folders will appear here." : view
        ? "Choose versioned replacement when uploading a file with the same name."
        : "Upload a file or create a folder to get started.") + "</small></div>";
  icons();
}

async function showFiles() {
  const id = ++version;
  page.innerHTML = '<div class="file-browser">' + fileHeader() + '</div>';
  $(".current-place").setAttribute("aria-current", "page");
  icons();
  try {
    const rows = await browse();
    if (section !== "Files" || id !== version) return;
    files = rows;
    $("#file-space").innerHTML = capacityBar(m.capacity, libraryFree());
    $("#file-tools").innerHTML = (!view ?
      btn("upload", "Upload", "upload", "primary") + btn("mkdir", "New folder", "folder-plus", "outline") +
      btn("find", "Search", "search", "", "Search this folder") + (query ? btn("clear", query, "x", "clear-search") : "") : "") +
      '<span class="file-count"></span><select id="file-sort" aria-label="Sort files"><option value="default">Default order</option>' +
      '<option value="name">Name A–Z</option><option value="recent">Newest first</option>' +
      '<option value="size">Largest first</option></select>';
    const sort = $("#file-sort");
    sort.value = fileOrder;
    sort.onchange = () => {
      fileOrder = sort.value;
      if (fileOrder === "default") return showFiles();
      drawFileList();
    };
    drawFileList();
  } catch (err) {
    if (section !== "Files" || id !== version) return;
    $("#file-space").textContent = "Reading unavailable";
    $("#results").innerHTML = '<div class="card empty">' + icon("hard-drive") +
      '<b>Cannot open this location</b><small>' + esc(err.message) +
      '</small>' + btn("retryFiles", "Try again", "refresh-cw", "outline") + '</div>';
    icons();
  }
}

function chooseDestination(item) {
  const restore = Boolean(item.view);
  let folder = folderOf(item);
  dialog(restore ? "Restore " + item.name : "Move or rename",
    (item.expiresAt ? "<p>Restore before " + date(item.expiresAt) + "</p>" : "") +
    field("name", "Name", "text", item.name) +
    '<div class="picker"><small>Destination folder</small><b id="selected-folder"></b>' +
    '<div id="folder-options"></div></div><small id="destination" aria-live="polite"></small>',
    restore ? "Restore" : "Move", async data => {
      if (/[\\/]/.test(data.name)) throw Error("Choose a folder below and enter just the name.");
      const to = [folder, data.name].filter(Boolean).join("/");
      if (!restore && to === item.path) throw Error("Change the name or choose another folder.");
      await mutate(restore ? "restore" : "move", item, {to, id:item.id});
    });
  const fieldName = modal.querySelector("[name=name]");
  const options = $("#folder-options");
  const submit = modal.querySelector("form .primary");
  fieldName.oninput = () => {
    $("#destination").textContent = "Save as · Library / " + [folder, fieldName.value].filter(Boolean).join(" / ");
  };
  async function openFolder(next) {
    folder = next;
    fieldName.oninput();
    $("#selected-folder").textContent = "Library" + (folder ? " / " + folder : "");
    submit.disabled = true;
    options.replaceChildren();
    $("#selected-folder").tabIndex = -1;
    $("#selected-folder").focus({preventScroll:true});
    const add = (label, target, glyph) => {
      const button = document.createElement("button");
      button.type = "button";
      button.innerHTML = icon(glyph) + esc(label);
      button.onclick = () => openFolder(target);
      options.append(button);
    };
    if (folder) add("Up one level", folder.split("/").slice(0,-1).join("/"), "arrow-up");
    icons();
    try {
      const rows = demo ? demoFiles.filter(x => !x.view && folderOf(x) === next)
        : await api("files?" + new URLSearchParams({path:next}));
      if (next !== folder || !options.isConnected) return;
      const dirs = rows.filter(x => x.dir && (restore || x.path !== item.path));
      dirs.forEach(x => add(x.name, x.path, "folder"));
      if (!dirs.length) options.insertAdjacentHTML("beforeend", "<small>No subfolders here</small>");
      submit.disabled = false;
      icons();
    } catch (err) {
      if (next === folder && options.isConnected) options.append(err.message + " Choose another folder.");
    }
  }
  openFolder(folder);
}

function drivePanel(d) {
  const guide = (title, message) => "<details><summary>" + title + "</summary><p>" + message + "</p></details>";
  const shares = account.shares.map(name => "<p>" + esc(name) + " · Read only</p>").join("");
  dialog("Storage", '<div class="drive-panel"><small>Library location</small><b>' + esc(d.library) + '</b>' +
    (m.services.some(x => x.name === "Library" && x.status !== "Online")
      ? "<p>Library unavailable. Reconnect the original drive before trying again.</p>" : "") +
    d.rows.map(x => '<div class="card"><b>' + esc(x.name) + '</b><small>' + esc(x.path) + ' · ' +
      esc(x.type) + '</small>' + capacityBar(x.total, x.free ?? x.total - x.used) + '</div>').join("") +
    driveDetails(d) + "<h3>Network sharing</h3>" + (shares || "<p>No SMB folders configured.</p>") +
    "<small>Configuration only. Verify Samba on the server after every change.</small>" +
    "<h3>Connect storage on Linux</h3><small>These steps require host access. Changing the Library drive does not move files.</small>" +
    guide("USB or network drive", "Configure a persistent mount for the existing partition, NFS or SMB share. Verify its identity, permissions and free space after a restart.") +
    guide("Combine drives", "Mount at least two separate drives first. Use the host storage helper with mergerfs and an empty pool directory. A pool still needs a backup.") +
    guide("Cloud storage", "Configure an rclone remote on the host. Test offline behavior and renames with disposable files before using it.") +
    guide("Switch the Library drive", "Back up first. Stop Harbor, verify the mounted volume and set HARBOR_MOUNT to its mount point. Restart and check this location before uploading.") +
    '</div>' + btn("Files", "Browse files", "folder"));
}
