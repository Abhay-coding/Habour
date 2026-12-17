const key = location.hash.slice(1);
history.replaceState(null, "", "/");
const get = (id) => document.getElementById(id);
const content = get("content"),
  controls = get("controls");
let destination;

function add(parent, tag, value) {
  const node = document.createElement(tag);
  node.textContent = value;
  parent.append(node);
  return node;
}
function page(step, title, message) {
  document
    .querySelectorAll("li")
    .forEach((li, i) => li.classList.toggle("active", i < step));
  get("title").textContent = title;
  get("title").focus();
  get("message").textContent = message;
  get("message").className = "";
  content.replaceChildren();
  controls.replaceChildren();
}
function button(label, action, primary = true) {
  const b = add(controls, "button", label);
  b.className = primary ? "primary" : "outline";
  b.onclick = action;
}
async function call(op, data, done) {
  try {
    const r = await fetch("/recover/" + op, {
      method: "POST",
      headers: { "X-Recovery": key, "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
    const result = await r.json();
    if (!r.ok) throw Error(result.error);
    done(result);
  } catch (e) {
    get("message").className = "error";
    get("message").textContent = e.message;
    button("Reload snapshots", list, false);
  }
}
function list() {
  page(1, "Choose a snapshot", "Reading your backup repository…");
  call("list", {}, (r) => {
    destination = r.destination;
    if (!r.snapshots.length) {
      get("message").textContent =
        "No Harbor snapshots found. Check the repository in your terminal.";
      return button("Refresh", list);
    }
    get("message").textContent =
      "Select a date to check file integrity before restoring.";
    const label = add(content, "label", "Backup");
    const select = add(label, "select", "");
    r.snapshots
      .sort((a, b) => Date.parse(b.time) - Date.parse(a.time))
      .forEach((s) => {
        add(
          select,
          "option",
          new Date(s.time).toLocaleString() +
            " · " +
            s.hostname +
            " · " +
            s.id.slice(0, 8),
        ).value = s.id;
      });
    add(content, "p", "Destination");
    add(content, "strong", destination);
    button("Verify backup", () =>
      preview(select.value, select.selectedOptions[0].textContent),
    );
  });
}
function preview(id, label) {
  page(
    2,
    "Verifying backup",
    "Reading and checking the full snapshot. Large backups may take several minutes.",
  );
  call("preview", { id }, (r) => {
    page(2, "Review verified backup", label);
    add(
      content,
      "strong",
      r.count +
        (r.count === 1 ? " library file · " : " library files · ") +
        r.apps.length +
        (r.apps.length === 1 ? " app backup" : " app backups"),
    );
    if (r.apps.length) add(content, "p", r.apps.join(", "));
    if (r.files.length) {
      const detail = add(content, "details", "");
      add(
        detail,
        "summary",
        r.count > 100 ? "Preview first 100 files" : "Preview files",
      );
      r.files.forEach((name) => add(detail, "p", name));
    }
    add(content, "p", "Create a separate copy in");
    add(content, "strong", destination);
    add(
      content,
      "p",
      "Sessions will be cleared. Pair phones and workers again after switching servers.",
    );
    button("Restore to new directory", () => {
      page(3, "Restoring files", "Checking the copy before publishing it…");
      call("apply", { id, ticket: r.ticket }, (result) => {
        page(3, "Recovery complete", "The verified copy is ready.");
        add(content, "strong", result.destination);
        add(
          content,
          "p",
          "Review the files, then set HARBOR_HOME to this directory on the clean host. Start Harbor and sign in with the original owner password.",
        );
        if (r.apps.length)
          add(
            content,
            "p",
            "Open Apps and restore each listed app into fresh volumes.",
          );
      });
    });
    button("Choose another", list, false);
  });
}
list();
