// Deciding what a phone may do, and showing what phones send to this screen.
const OWN =
  "<p>Your own phone can back up photos, open and send files, start and stop apps, and lock this computer.</p>" +
  "<p>Choose no for a guest’s or a child’s phone. It then only sees whether the server is well.</p>";

function askOwn(phone, done) {
  dialog(
    "Is this your own phone?",
    '<p class="network-name">' + icon("smartphone") + "<b>" + esc(phone.name) + "</b></p>" + OWN +
      '<div class="tools">' + btn("own-yes", "Yes, it’s mine", "check", "primary") +
      btn("own-no", "No, only let it look", "eye", "outline") + "</div>",
  );
  askOwn.now = { phone, done };
}

async function ownAction(cmd) {
  const { phone, done } = askOwn.now || {};
  if (!phone) return;
  askOwn.now = null;
  if (cmd === "own-yes") await api("permissions", { id: phone.id, role: "own" });
  else await api("requests", { decline: phone.id });
  if (done) return done(cmd === "own-yes");
  modal.close();
  notify(cmd === "own-yes" ? phone.name + " can use your server now" : phone.name + " can only look");
  await refresh();
}

function showNote(note) {
  dialog(
    "Text from " + note.name,
    '<label>Text<textarea id="phone-note" readonly rows="5"></textarea></label><div class="tools">' +
      btn("note-copy", "Copy", "copy", "primary") + btn("close", "Close", "x", "outline") + "</div>",
  );
  $("#phone-note").value = note.text;
  api("requests", { note: note.id }).catch(() => {});
}

async function noteCopy() {
  const field = $("#phone-note");
  try {
    await navigator.clipboard.writeText(field.value);
  } catch {
    field.select();
    document.execCommand("copy");
  }
  modal.close();
  notify("Copied");
}

let askingPhones = false;
setInterval(async () => {
  // Never cover something the owner is already doing.
  if (askingPhones || demo || !account.name || account.role || modal.open || document.hidden) return;
  askingPhones = true;
  try {
    const { asks, notes } = await api("requests");
    if (modal.open) return;
    if (asks.length) askOwn(asks[0]);
    else if (notes.length) showNote(notes[0]);
  } catch {
    // The page already shows when the server cannot be reached.
  } finally {
    askingPhones = false;
  }
}, 3000);
