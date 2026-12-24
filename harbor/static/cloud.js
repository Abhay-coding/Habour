async function syncFolder(item) {
  const peers = await api("sync");
  if (!peers.length)
    return dialog("Sync folder", "<p>Ask the server owner to configure HARBOR_SYNC_PEERS with trusted folders on this host. A recent verified backup is required before copying.</p>" +
      btn("protection", "Check backups", "shield-check"));
  dialog("Sync " + item.name,
    "<p>Pause edits on both sides. Missing files are copied back. Conflicting edits keep both versions. Review the changes before copying.</p>" +
    '<label>Sync with<select name="peer">' + peers.map(label => "<option>" + esc(label) + "</option>").join("") + "</select></label>",
    "Preview sync", async ({peer}) => {
      const request = {folder:item.path, peer};
      const preview = await api("sync", request);
      if (!preview.count) return dialog("Folders match", "<p>No files need copying.</p>");
      dialog("Review sync", "<p>Library / " + esc(item.path) + " ↔ " + esc(peer) + "</p><p>" +
        preview.count + " changes · Send copies to the other folder. Receive copies to Harbor.</p>" +
        '<div class="drive-panel">' + preview.actions.map(([op,name]) =>
          "<p><b>" + esc(op) + "</b> · " + esc(name) + "</p>").join("") + "</div>" +
        (preview.count > 100 ? "<p>Showing the first 100. Confirmation applies all changes.</p>" : "") +
        "<small>Requires a verified backup. Keep both folders idle until finished.</small>",
        "Sync both folders", async () => {
          await api("sync", {...request, ticket:preview.ticket});
          modal.close();
          await refresh();
          notify("Folders match");
        });
    });
}

function shareFile(file) {
  dialog(
    "Share " + file.name,
    "<p>Read-only access to this version. Anyone with the private link and password can download it while connected to your server.</p>" +
      '<label>Send to<select name="device"><option value="">Private link</option>' +
      account.phones
        .filter((p) => !p.browser)
        .map(
          (p) =>
            '<option value="' + esc(p.id) + '">' + esc(p.name) + "</option>",
        )
        .join("") +
      '</select></label><label>Password for private link<input autocomplete="new-password" type="password" name="password" minlength="12" placeholder="12 or more characters"></label>' +
      field("hours", "Expires in hours · 1–168", "number", 24),
    "Share file",
    async (d) => {
      const result = await api("links", {
        ...d,
        path: file.path,
        hours: Number(d.hours),
      });
      dialog(
        result.url ? "Private link" : "Sent to phone",
        (result.url
          ? '<p>Send the password separately. This link is shown once.</p><input aria-label="Private link" readonly value="' +
            esc(result.url) +
            '">'
          : "<p>Open the server inbox on the paired phone to download.</p>") +
          btn("links", "Manage access", "link"),
      );
    },
  );
}
async function sharedFiles() {
  const rows = await api("links");
  const status = await api("manage");
  const paused = status.sharingPaused;
  const label = paused ? "Resume sharing" : "Pause sharing";
  dialog(
    "Shared files",
    "<p>Pausing stops new downloads through Harbor links and phone inboxes, camera uploads and text transfers. Existing links keep their expiry dates. SMB is separate.</p>" +
      list(
        rows.map(
          (item) =>
            '<div class="row"><b>' +
            esc(item.name) +
            "<small>" +
            esc(
              (account.phones.find((p) => p.id === item.device)?.name ||
                "Private link") +
                " · Expires " +
                date(item.until),
            ) +
            "</small></b>" +
            btn("withdraw:" + item.id, "Revoke", "unlink") +
            "</div>",
        ),
      ),
    label,
    async () => {
      await api("manage", {
        op: "hold",
        scope: "sharing",
        enabled: !paused,
        host: status.host,
        ticket: status.ticket,
      });
      modal.close();
      notify(paused ? "Sharing resumed" : "Sharing paused");
    },
  );
}
function receiveFile() {
  const [, id, secret] = location.hash.split("/");
  history.replaceState(null, "", location.pathname);
  page.innerHTML = btn("openLink", "Open shared file", "download");
  const open = () =>
    dialog(
      "Shared file",
      field("password", "File password", "password"),
      "Download",
      async (d) => {
        const response = await fetch("/api/v1/receive", {
          method: "POST",
          headers: { "X-Harbor": "1", "Content-Type": "application/json" },
          body: JSON.stringify({ ...d, id, secret }),
        });
        if (!response.ok) throw Error((await response.json()).error);
        const a = document.createElement("a");
        a.href = URL.createObjectURL(await response.blob());
        a.download =
          response.headers
            .get("content-disposition")
            ?.match(/filename="?([^";]+)/)?.[1] || "download";
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 60000);
        modal.close();
      },
    );
  page.querySelector("button").onclick = open;
  open();
}
async function gallery() {
  const id = ++version;
  page.innerHTML = "<p>Finding photos and videos…</p>";
  const media = (await api("files?q=" + encodeURIComponent(".")))
    .filter(
      (f) =>
        !f.dir &&
        /\.(jpe?g|png|webp|gif|mov|mp4|webm|heic|heif|avif)$/i.test(f.name),
    )
    .sort((a, b) => b.at - a.at);
  if (id !== version || section !== "Files") return;
  files = media;
  const album = (f) => f.path.split("/").slice(0, -1).join("/") || "Library";
  page.innerHTML =
    '<div class="tools">' +
    btn("root", "Library", "arrow-left") +
    btn("duplicates", "Review duplicates", "copy") +
    '<h2>Photos & videos</h2></div><label>Album<select id="album"><option value="">All folders</option>' +
    [...new Set(files.map(album))]
      .map((name) => "<option>" + esc(name) + "</option>")
      .join("") +
    '</select></label><div id="timeline"></div>';
  function show() {
    let month = "";
    $("#timeline").innerHTML =
      files
        .map((f, i) => {
          if ($("#album").value && $("#album").value !== album(f)) return "";
          const period = new Date(f.at * 1000).toLocaleDateString(undefined, {
            month: "long",
            year: "numeric",
          });
          const heading =
            month !== period ? "<h3>" + esc(period) + "</h3>" : "";
          month = period;
          return (
            heading +
            '<button class="photo" data-action="file:' +
            i +
            '">' +
            (/\.(jpe?g|png|gif|webp|avif)$/i.test(f.name) && f.size < 25000000
              ? '<img loading="lazy" alt="" src="/api/v1/download?path=' +
                encodeURIComponent(f.path) +
                '">'
              : icon("film")) +
            "<span>" +
            esc(f.name) +
            "</span></button>"
          );
        })
        .join("") || "<p>No photos or videos here yet.</p>";
    icons();
  }
  $("#album").onchange = show;
  show();
}

async function duplicates() {
  dialog("Duplicate files", "<p>Reading the last verified backup…</p>");
  const current = $("dialog p");
  const { groups, backup } = await api("duplicates");
  if (!current.isConnected || !modal.open) return;
  const summary = backup.verified
    ? "Matching content in the backup verified " +
      date(backup.verified) +
      ". Files may have changed since then. Compare current copies before removing anything."
    : "Run an encrypted backup first. Harbor compares its verified checksums without modifying your files.";
  dialog(
    "Duplicate files",
    "<p>" +
      esc(summary) +
      "</p>" +
      groups
        .map(
          (group) =>
            "<h3>" +
            group.length +
            " matching files</h3>" +
            list(
              group.map(
                (file) =>
                  '<a class="row" href="/api/v1/download?path=' +
                  encodeURIComponent(file.path) +
                  '"><b>' +
                  esc(file.path) +
                  "</b><small>" +
                  size(file.size) +
                  "</small>" +
                  icon("download") +
                  "</a>",
              ),
            ),
        )
        .join("") +
      (backup.verified && !groups.length
        ? '<p class="muted">No duplicate groups to review.</p>'
        : ""),
  );
}
