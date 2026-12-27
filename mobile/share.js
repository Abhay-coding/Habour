// Files and text between this phone, the laptop and other phones.
import React, { useEffect, useState } from "react";
import { FlatList, Pressable, Share, View } from "react-native";
import { requireOptionalNativeModule } from "expo";
import { File } from "expo-file-system";
import * as Files from "expo-file-system/legacy";
import * as Sharing from "expo-sharing";
import { download } from "./link";
import { outside } from "./controls";
import { headers, request, sendFile } from "./uploads";
import { Locked } from "./welcome";
import { canClip } from "./remote";
import { MOVIE, PlayerScreen, SONG, canPlay, useSource } from "./player";
import { Bar, Button, C, Card, Field, Icon, List, Note, Row, Screen, Section, Sheet, Txt, day, size } from "./ui";

const Link = requireOptionalNativeModule("HarborLink");
const kind = (name) =>
  /\.(jpe?g|png|gif|webp|heic|avif|svg)$/i.test(name) ? "file-image-outline" : /\.(mp4|mkv|mov|webm|avi|m4v)$/i.test(name) ? "file-video-outline"
    : /\.(mp3|flac|m4a|ogg|wav|opus)$/i.test(name) ? "file-music-outline" : "file-document-outline";

// Downloads to a temporary place, hands the file to Android, then cleans up.
async function openFile(x, path, name, show) {
  const folder = Files.cacheDirectory + "open/", file = folder + name.replace(/[^\p{L}\p{N}._ -]/gu, "_").slice(-90);
  try {
    await Files.makeDirectoryAsync(folder, { intermediates: true });
    const code = await download(x.p, path, file, await headers(x.p), show);
    if (code !== 200) throw Error("This file is no longer available.");
    await outside(() => Sharing.shareAsync(file));
  } finally {
    // The other app may still be copying it, so remove it a little later.
    setTimeout(() => Files.deleteAsync(file, { idempotent: true }).catch(() => {}), 60000);
  }
}
export async function pick(type) {
  try {
    const found = await outside(() => File.pickFileAsync(undefined, type)), file = Array.isArray(found) ? found[0] : found;
    if (!file) return null;
    if (Link?.copy && file.uri.startsWith("content:")) return await Link.copy(file.uri);
    return { uri: file.uri, name: file.name, size: file.size };
  } catch (e) {
    if (/cancel/i.test(e.message)) return null;
    throw e;
  }
}
const drop = (files) => { for (const f of files) if (f.uri.includes("/outgoing/")) Files.deleteAsync(f.uri, { idempotent: true }).catch(() => {}); };

// Sends what was picked here, or shared from another app.
export function SendSheet({ x, given, close }) {
  const [files, setFiles] = useState(given?.files || []), [part, setPart] = useState(null), [message, tell] = useState(given?.failed ? given.failed + " could not be opened." : ""), [peers, setPeers] = useState(null);
  const stop = React.useRef(false);
  const leave = () => { stop.current = true; drop(files); close(); };
  async function choose(type) {
    try { const f = await pick(type); if (f) { setFiles([f]); tell(""); } } catch (e) { tell(e.message); }
  }
  async function go() {
    let sent = 0;
    try {
      for (const f of files) {
        setPart({ name: f.name, at: 0 });
        await sendFile(x.p, f, (at) => setPart({ name: f.name, at }), () => { if (stop.current) throw Error("Stopped"); });
        x.sent(f.name, "To your laptop");
        sent++;
      }
      drop(files);
      x.say(sent === 1 ? "Sent. It is in Files, From phones" : sent + " files are on your laptop");
      close();
    } catch (e) {
      if (stop.current) return;
      setFiles(files.slice(sent));
      tell(e.message + (sent ? " · " + sent + " sent" : ""));
      setPart(null);
    }
  }
  async function toPhone(peer) {
    const f = files[0];
    try {
      if (f.size > 8 * 1048576) throw Error("Files between phones can be up to 8 MB. Send it to your laptop instead.");
      setPart({ name: f.name, at: 0.5 });
      await request(x.p, "transfers", { device: peer.id, name: f.name, file: await Files.readAsStringAsync(f.uri, { encoding: "base64" }) });
      x.sent(f.name, "To " + peer.name);
      x.say("Waiting on " + peer.name + " for ten minutes");
      drop(files);
      close();
    } catch (e) { tell(e.message); setPart(null); }
  }
  return (
    <Sheet title={files.length ? "Send " + (files.length === 1 ? files[0].name : files.length + " files") + "?" : "Send a file"} close={leave}>
      {part ? (<><Txt numberOfLines={1}>{part.name}</Txt><Bar tall part={part.at * 100} /><Button label="Stop" kind="alt" onPress={leave} /></>)
        : files.length ? (
          <>
            <Note>{size(files.reduce((n, f) => n + f.size, 0))} · {x.own ? "It lands in Files, in the folder From phones. Nothing there is replaced." : "Choose where it goes."}</Note>
            {x.own && <Button label="Send to my laptop" icon="laptop" disabled={x.stale} onPress={go} />}
            {x.trusted && files.length === 1 && !peers && <Button label="Send to another phone" kind="alt" icon="cellphone" disabled={x.stale} onPress={() => request(x.p, "transfers").then(setPeers).catch((e) => tell(e.message))} />}
            {peers && (peers.length ? <List>{peers.map((q) => <Row key={q.id} icon="cellphone" tint={C.violet} title={q.name} sub="Ready to receive" onPress={() => toPhone(q)} />)}</List> : <Note>No phone is ready. On the other phone open Share, then Receive.</Note>)}
            {!x.trusted && <Note>This phone may not send yet. Open Home and ask for access.</Note>}
          </>
        ) : (<><Button label="Choose a photo" icon="image-outline" onPress={() => choose("image/*")} /><Button label="Choose any file" kind="alt" icon="file-outline" onPress={() => choose()} /></>)}
      {!!message && <Txt color={C.sand}>{message}</Txt>}
      {x.stale && <Note>The laptop is not reachable right now.</Note>}
    </Sheet>
  );
}
export function TextSheet({ x, given = "", close }) {
  const [text, set] = useState(given), [busy, work] = useState(false), [message, tell] = useState(""), [peers, setPeers] = useState(null);
  const send = async (route, body, done) => {
    work(true);
    try { await request(x.p, route, body, 15000); x.say(done); close(); } catch (e) { tell(e.message); work(false); }
  };
  return (
    <Sheet title="Send text" close={close}>
      <Field multiline maxLength={4096} value={text} onChangeText={set} accessibilityLabel="Text to send" placeholder="Type or paste something" style={{ minHeight: 96, textAlignVertical: "top" }} />
      {x.own && <Button label="Show on my laptop" icon="laptop" busy={busy} disabled={!text.trim() || x.stale} onPress={() => send("note", { text }, "It shows on your laptop when Harbor is open there")} />}
      {x.trusted && !peers && <Button label="Send to another phone" kind="alt" icon="cellphone" disabled={!text.trim() || busy || x.stale} onPress={() => request(x.p, "transfers").then(setPeers).catch((e) => tell(e.message))} />}
      {peers && (peers.length ? <List>{peers.map((q) => <Row key={q.id} icon="cellphone" tint={C.violet} title={q.name} onPress={() => send("transfers", { device: q.id, text }, "Waiting on " + q.name + " for two minutes")} />)}</List> : <Note>No phone is ready. On the other phone open Share, then Receive.</Note>)}
      {!!message && <Txt color={C.sand}>{message}</Txt>}
      <Note>Text is never saved on the laptop.</Note>
    </Sheet>
  );
}
function Receive({ x, close, load, inbox }) {
  const [state, set] = useState("…");
  const stop = () => { request(x.p, "transfers", { receive: false }).catch(() => {}); close(); };
  useEffect(() => {
    request(x.p, "transfers", { receive: true }).then(() => set("on")).catch((e) => set(e.message));
    const timer = setInterval(load, 4000);
    return () => clearInterval(timer);
  }, []);
  return (
    <Sheet title={state === "on" ? "Ready to receive" : "Receive from another phone"} close={close}>
      <Txt color="#cfdedb">{state === "on" ? "Your other phones can send to this one for the next 5 minutes. They need Harbor too." : state === "…" ? "One moment" : state}</Txt>
      {inbox.length > 0 && <Txt color={C.mint}>{inbox.length === 1 ? "One file" : inbox.length + " files"} waiting below</Txt>}
      <Button label="Done" onPress={close} /><Button label="Stop receiving" kind="alt" onPress={stop} />
    </Sheet>
  );
}

export function ShareTab({ x, start, started }) {
  const [sheet, open] = useState(start || ""), [inbox, setInbox] = useState([]), [text, setText] = useState(null), [busy, work] = useState("");
  const load = () => x.stale || request(x.p, "links", undefined, 15000).then(setInbox).catch(() => {});
  useEffect(() => { if (start) { open(start); started(); } }, [start]);
  useEffect(() => { load(); const timer = setInterval(load, 15000); return () => clearInterval(timer); }, [x.p.id, x.stale]);
  async function clip() {
    try {
      const got = await request(x.p, "clipboard", {}, 15000);
      if (got.text) setText(got.text); else x.say("No text is waiting");
      x.refresh();
    } catch (e) { x.say(e.message); }
  }
  async function save(item) {
    work(item.id);
    try { await openFile(x, "/api/v1/inbox/" + item.id, item.name, () => {}); } catch (e) { x.say(e.message); }
    work("");
    load();
  }
  const tile = (label, icon, tint, name, off) => (
    <Card label={label} onPress={() => name === "files" ? x.open("files") : open(name)} style={{ width: "47%", flexGrow: 1, minHeight: 122, backgroundColor: tint, justifyContent: "space-between", opacity: off ? 0.6 : 1 }}>
      <Icon name={icon} size={34} color="#fff" /><Txt b color="#fff">{label}</Txt>
    </Card>
  );
  const row = !x.m || x.m.text === undefined || x.m.text;
  return (
    <Screen title="Share" edge={x.edge}>
      {x.trusted ? (
        <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 10 }}>
          {tile("Send a file", "upload", C.sea, "send")}{tile("Send text", "message-text-outline", C.blue, "text")}
          {tile("Open laptop files", "folder-outline", C.coral, "files")}{tile("Receive from a phone", "cellphone", C.violet, "receive")}
        </View>
      ) : <Locked x={x} what="Sending files needs a yes on the laptop first." />}
      {x.own && canClip && x.m?.tools?.includes("clipboard") && <List><Row icon="clipboard-text-outline" tint={C.sea} title="Shared clipboard" sub="Copy here and paste there, or the other way" onPress={x.openClip} /></List>}
      <Section>Waiting for you</Section>
      {inbox.length || row ? (
        <List>
          {inbox.map((i) => <Row key={i.id} icon={kind(i.name)} tint={C.coral} title={i.name} sub={busy === i.id ? "Downloading…" : "Tap to open or save"} onPress={() => !busy && save(i)} />)}
          {row && <Row icon="clipboard-text-outline" tint={C.blue} title={x.m?.text ? "Text from your laptop" : "Check for text"} sub={x.m?.text ? "Gone in 2 minutes" : "From the laptop or another phone"} onPress={clip} />}
        </List>
      ) : <Note>Nothing right now. On the laptop, open Shared files to send something here.</Note>}
      {x.log.length > 0 && (<><Section>Sent just now</Section><List>{x.log.map((l, i) => <Row key={i} bare icon="check" title={l.name} sub={l.to} />)}</List></>)}
      <Note>Tip: in any app, tap Share and choose Harbor.</Note>
      {sheet === "send" && <SendSheet x={x} close={() => open("")} />}
      {sheet === "text" && <TextSheet x={x} close={() => open("")} />}
      {sheet === "receive" && <Receive x={x} inbox={inbox} load={load} close={() => open("")} />}
      {text !== null && (
        <Sheet title="Text for you" close={() => setText(null)}>
          <Card style={{ backgroundColor: C.bar }}><Txt selectable>{text}</Txt></Card>
          {Link?.clip && <Button label="Copy" icon="clipboard-text-outline" onPress={() => { Link.clip(text); setText(null); x.say("Copied"); }} />}
          <Button label="Share" kind="alt" icon="share-variant-outline" onPress={() => outside(() => Share.share({ message: text }))} />
        </Sheet>
      )}
    </Screen>
  );
}

// The laptop's files. The hardware Back button goes up one folder first.
export function FilesScreen({ x, back, onBack }) {
  const [path, move] = useState(""), [query, find] = useState(""), [data, set] = useState(null), [error, fail] = useState(""), [busy, work] = useState(""), [playing, play] = useState(null), source = useSource(x.p, x.stale);
  const up = () => (path ? move(path.includes("/") ? path.slice(0, path.lastIndexOf("/")) : "") : back());
  onBack.current = up;
  useEffect(() => {
    let live = true;
    if (!x.own) return;
    set(null);
    fail("");
    const timer = setTimeout(() => request(x.p, "library?path=" + encodeURIComponent(path) + "&q=" + encodeURIComponent(query.trim()), undefined, 20000)
      .then((d) => live && set(d)).catch((e) => live && fail(e.message)), query ? 350 : 0);
    return () => { live = false; clearTimeout(timer); };
  }, [path, query, x.own, x.p.id]);
  if (!x.own) return <Screen title="Laptop files" edge={x.edge} back={back}>{x.m ? <Locked x={x} what="Opening files needs a yes on the laptop first." /> : <Note>The laptop is not reachable right now.</Note>}</Screen>;
  async function get(row) {
    if (busy) return;
    work(row.path + "|0%");
    try { await openFile(x, "/api/v1/library/file?path=" + encodeURIComponent(row.path), row.name, (n) => work(row.path + "|" + (row.size ? Math.floor((100 * n) / row.size) : 0) + "%")); } catch (e) { x.say(e.message); }
    work("");
  }
  const rows = data ? [...data.rows].sort((a, b) => Number(b.dir) - Number(a.dir) || a.name.localeCompare(b.name)) : [];
  // Films and songs start at once. Everything else is copied to the phone and opened there.
  const kindOf = (r) => (r.dir ? null : MOVIE.test(r.name) ? MOVIE : SONG.test(r.name) ? SONG : null);
  function use(r) {
    const same = canPlay && source && x.m?.gallery && kindOf(r);
    if (!same) return get(r);
    const files = rows.filter((f) => kindOf(f) === same);
    play({ files, first: files.indexOf(r) });
  }
  return (
    <>
    <FlatList style={{ flex: 1 }} data={rows} keyExtractor={(r) => r.path} keyboardShouldPersistTaps="handled" contentContainerStyle={{ paddingHorizontal: 16, paddingTop: x.edge.top + 18, paddingBottom: x.edge.bottom + 28 }}
      ListHeaderComponent={
        <View style={{ gap: 14, paddingBottom: 10 }}>
          <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
            <Pressable accessibilityRole="button" accessibilityLabel={path ? "Up one folder" : "Back"} onPress={up} style={{ width: 44, height: 44, marginLeft: -10, alignItems: "center", justifyContent: "center" }}><Icon name="arrow-left" size={26} /></Pressable>
            <Txt b size={24} numberOfLines={1} accessibilityRole="header" style={{ flex: 1 }}>{path ? path.split("/").pop() : "Laptop files"}</Txt>
          </View>
          <Field value={query} onChangeText={find} placeholder={path ? "Search in this folder" : "Search all files"} accessibilityLabel="Search files" autoCapitalize="none" autoCorrect={false} />
          {!!error && <Txt color={C.sand}>{error}</Txt>}
          {!data && !error && <Note>Loading…</Note>}
          {data && !rows.length && <Note>{query ? "Nothing found." : path ? "This folder is empty." : "No files yet. Files you add to Harbor on the laptop, or send from here, show up here."}</Note>}
          {data?.total > rows.length && <Note>Showing the first {rows.length} of {data.total}. Search to find the rest.</Note>}
        </View>}
      renderItem={({ item: r }) => {
        const now = busy.startsWith(r.path + "|") && busy.slice(r.path.length + 1);
        return <Row icon={r.dir ? "folder" : kind(r.name)} tint={r.dir ? C.sea : C.blue} title={r.name} sub={now ? "Downloading " + now : r.dir ? "Folder" : size(r.size) + " · " + day(r.at)} onPress={() => (r.dir ? (find(""), move(r.path)) : use(r))} />;
      }} />
    {playing && <PlayerScreen x={x} source={source} {...playing} open={get} close={() => play(null)} />}
    </>
  );
}
