// The short manual, and the controls of the Windows app itself.
// Each topic: icon, title, then one line per thing a person may want to do.
const MANUAL = [
  ["house", "Start here", [
    "Harbor turns this computer into your own server. Your files stay on its drive.",
    "<b>Home</b> shows health. <b>Files</b> holds your library. <b>Devices</b> adds phones. <b>Apps</b> runs programs. <b>Activity</b> shows what Harbor did.",
    "Closing the Harbor window does not stop it. Phones still connect. Open it again from the icon by the clock or from Harbor.exe.",
    "The computer must be on, awake and online for others to reach it.",
    "Press <b>Ctrl K</b> to search files, apps and pages. Press <b>F1</b> for this manual.",
  ]],
  ["smartphone", "Add an Android phone", [
    "Open <b>Devices → Pair phone → Android on this Wi-Fi</b>.",
    "Scan the code with the phone’s camera, install the app, then tap <b>Finish in the app</b>.",
    "Harbor asks whose phone it is. <b>Yes, it’s mine</b> allows photos, files and controls. <b>Family phone</b> sees one shared album. <b>Only let it look</b> shows health.",
    "Change or remove a phone in <b>Devices</b> by choosing its name.",
    "If it can’t connect, use the same Wi-Fi, allow Harbor in Windows Security and turn off any VPN on the phone.",
  ]],
  ["globe", "Use it away from home", [
    "Open <b>Devices → Use away from home → Set it up</b> on this computer. You do this once.",
    "Harbor installs Tailscale. You choose <b>Yes</b> in Windows, sign in with Google, Microsoft, Apple or GitHub, and allow <b>Funnel</b> on the page that opens.",
    "Open the phone app once at home so it learns the address.",
    "Only phones you paired get an answer. The dashboard stays closed to the internet.",
    "Tailscale asks you to sign in again after about six months.",
  ]],
  ["tablet-smartphone", "Add an iPhone or another PC", [
    "Open <b>Devices → Pair phone → iPhone, or through Tailscale</b> and choose <b>Set it up</b>.",
    "Install Tailscale on the iPhone or PC and sign in with the same account.",
    "Scan the code. On iPhone choose <b>Share → Add to Home Screen</b>.",
    "iPhones use Harbor in the browser. Photo backup, alerts and the widget need Android.",
  ]],
  ["image", "Photos", [
    "In the phone app open <b>Photos → Start backup</b>. It continues when the app is closed. Android decides the exact moments.",
    "<b>When to back up</b> sets Wi-Fi and charging rules.",
    "Sort photos into albums and favourites, or search by file name, album and date.",
    "On this computer, open <b>Files → Photos</b>.",
    "Deleting a photo on the phone keeps the copy here. Harbor never deletes photos from your phone.",
    "<b>Family album</b>: everyone you allow sees the same photos and can add their own.",
  ]],
  ["folder", "Files", [
    "Upload, open, move, rename and search in <b>Files</b>. Choose a file to see what you can do with it.",
    "Deleted files stay in the <b>Recycle bin</b> for 30 days. Choose one there to restore it.",
    "<b>Share file</b> makes a private link with a password, or sends the file to a paired phone.",
    "Files sent from your phone arrive in <b>From phones</b>.",
    "<b>Sync folder</b> compares a folder with another approved folder. You see the changes first.",
  ]],
  ["send", "Send things from the phone", [
    "In any Android app choose <b>Share → Harbor</b>.",
    "<b>Share → Shared clipboard</b> moves text between phone and computer.",
    "<b>Share → Receive from a phone</b> lets two trusted phones send to each other.",
    "To send text to a phone, choose it in <b>Devices</b>, then <b>Send text</b>.",
  ]],
  ["gamepad-2", "Phone as a remote", [
    "Only for a phone marked <b>Yes, it’s mine</b>.",
    "<b>Control → Films and music</b> plays, pauses, skips and changes the volume.",
    "<b>Control → Slides</b> moves a slideshow.",
    "<b>Control → Sleep, shut down or wake</b> gives you 60 seconds to cancel a shutdown. Wake appears only after a test has worked.",
    "You can also make the computer play a sound or lock its screen.",
  ]],
  ["layout-grid", "Apps", [
    "Apps need Docker, a separate free program. Without it, <b>Apps</b> can still hold shortcuts to websites.",
    "Install from the built-in list or add your own. Start, stop, restart and back up from the same page.",
    "Choose apps under <b>Activity → Recovery</b> and Harbor restarts them when they fail. It tries at most three times in ten minutes.",
  ]],
  ["film", "Films and videos", [
    "Open a video in <b>Files</b> to play it. If the browser can’t, Harbor offers to convert it. That needs FFmpeg.",
    "Heavy work waits until the computer is cool and not busy.",
    "A faster PC can do the converting. Choose <b>Devices → Pair worker</b>, then open Harbor.exe there and choose <b>Join as worker</b>.",
  ]],
  ["users", "Family sign-ins", [
    "Open <b>Devices → Household → Add member</b>. Each person gets a name and password for the web page.",
    "<b>Viewer</b> only looks. <b>Operator</b> can also control apps and answer alerts.",
    "To sign in as the owner, leave <b>Household name</b> blank.",
  ]],
  ["activity", "What Harbor does by itself", [
    "It watches heat, memory, battery, storage and apps, and lists every step in <b>Activity</b>.",
    "<b>Pause all</b> in Activity stops automatic work at once.",
    "It learns your busy hours from small summaries kept on this computer. Nothing is uploaded.",
    "If many files change or vanish suddenly, Harbor pauses cleanup and asks you to look.",
    "Old video copies and expired recycle bin files are cleaned up. Your own files are not.",
  ]],
  ["bell", "Alerts", [
    "In the phone app open <b>Settings</b> to choose alerts, including when the laptop goes offline.",
    "<b>Quiet at night</b> holds back alerts from 22:00 to 07:00. Offline alerts can take 45 minutes when the app is closed.",
    "The bell on this page opens <b>Activity</b>.",
  ]],
  ["shield-check", "Backups", [
    "Harbor is one copy. Keep anything important in a second place too.",
    "<b>Activity → Storage care</b> shows drive health, free space and the age of the last backup.",
    "Automatic encrypted backups to another disk need a Linux server.",
  ]],
  ["key-round", "Password and recovery key", [
    "On the sign-in screen choose <b>Forgot password</b>. Windows checks that it’s you, then you choose a new one. This works only on the computer that runs Harbor.",
    "If Windows itself has no password, add one in Windows Settings first.",
    "Your recovery key also resets the password. It is shown once, so keep it somewhere else.",
    "A new password signs out every device. Pair your phones again.",
  ]],
  ["settings-2", "Settings, updates and stopping", [
    "<b>Settings</b> changes the theme, wallpaper and the boxes on Home.",
    "<b>Settings → This computer</b> starts Harbor with Windows, opens the data folder and stops Harbor.",
    "Updates appear in <b>Activity</b>. Your files and settings stay.",
    "To update by hand, stop Harbor and open the new Harbor.exe.",
  ]],
  ["circle-help", "When something is wrong", [
    "<b>Phone says offline:</b> check that this computer is awake and Harbor is running.",
    "<b>Works at home but not outside:</b> open <b>Devices → Use away from home</b> and follow what it says.",
    "<b>Harbor won’t open:</b> look for its icon by the clock, behind the small arrow.",
    "<b>Server checks</b> in Devices looks for common problems.",
    "Never delete the data folder. It holds your files and account.",
  ]],
];

function showManual() {
  dialog(
    "How to use Harbor",
    '<label>Find a topic<input id="manual-search" type="search" autocomplete="off" placeholder="Photos, password, iPhone…"></label>' +
      '<div class="manual">' +
      MANUAL.map(
        ([symbol, name, lines]) =>
          "<details><summary>" + icon(symbol) + "<b>" + name + "</b></summary><ul>" +
          lines.map((line) => "<li>" + line + "</li>").join("") +
          "</ul></details>",
      ).join("") +
      '<p id="manual-none" role="status" hidden>Nothing found. Try another word.</p></div>',
  );
  const search = $("#manual-search");
  search.oninput = () => {
    const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
    let found = 0;
    for (const topic of modal.querySelectorAll(".manual details")) {
      const text = topic.textContent.toLowerCase();
      topic.hidden = !words.every((word) => text.includes(word));
      topic.open = Boolean(words.length) && !topic.hidden;
      found += !topic.hidden;
    }
    $("#manual-none").hidden = found > 0;
  };
}

// What people see before signing in, also after closing the sign-in box.
let onDesktop = false;
function signedOut() {
  page.innerHTML =
    '<div class="card signed-out"><h2>Welcome to Harbor</h2><p>Sign in to see your server.</p>' +
    btn("login", "Sign in", "lock", "primary") +
    (onDesktop ? btn("forgot", "Forgot password", "key-round", "outline") : "") +
    btn("help", "How to use Harbor", "circle-help", "outline") +
    "</div>";
  icons();
}

async function askWindows() {
  await api("desktop", { op: "forgot" });
  dialog(
    "Look for the Windows question",
    "<p>Windows asks who you are in a new box. Use the password or PIN you sign in to this PC with. Then choose a new Harbor password there.</p><p>Come back here when you’re done.</p>",
    "Sign in with the new password",
    async () => login("login"),
  );
}

async function showDesktop() {
  const now = await api("desktop", {});
  dialog(
    "This computer",
    "<p>Closing the Harbor window keeps your server running for your phones. Its icon stays by the clock.</p>" +
      (now.startup === null
        ? "<p>" + esc(now.note) + "</p>"
        : check("startup", "Start Harbor when I sign in to Windows", now.startup) +
          '<p class="good" id="startup-said" role="status"></p>') +
      '<div class="tools">' +
      btn("data-folder", "Open data folder", "folder-open", "outline") +
      btn("stop-harbor", "Stop Harbor", "power", "outline") +
      "</div>",
  );
  const box = modal.querySelector("[name=startup]");
  if (box)
    box.onchange = async () => {
      try {
        await api("desktop", { op: "startup", enabled: box.checked });
        $("#startup-said").textContent = box.checked ? "Harbor will start with Windows." : "Harbor won’t start with Windows.";
      } catch (err) {
        box.checked = !box.checked;
        $("#startup-said").textContent = "";
        notify(err.message);
      }
    };
}

async function desktopAction(cmd) {
  if (cmd === "help") return showManual();
  if (cmd === "forgot") return askWindows();
  if (cmd === "desktop") return showDesktop();
  if (cmd === "data-folder") return api("desktop", { op: "folder" });
  dialog(
    "Stop Harbor?",
    "<p>Your phones and other devices can’t reach it until you open Harbor again. Running jobs continue next time.</p>",
    "Stop Harbor",
    async () => {
      await api("desktop", { op: "stop" });
      account = {};
      modal.close();
      $("aside").innerHTML = $("header").innerHTML = "";
      page.innerHTML =
        '<div class="card signed-out"><h2>Harbor has stopped</h2><p>You can close this window. Open Harbor.exe to start again.</p></div>';
    },
  );
}

document.addEventListener("keydown", (e) => {
  if (e.key !== "F1") return;
  e.preventDefault();
  if (!modal.open) showManual();
});
