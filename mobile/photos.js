// The gallery: everything backed up, albums, favourites and the album a family shares.
import React, { memo, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { Alert, BackHandler, FlatList, Image, Modal, Pressable, RefreshControl, ScrollView, View, useWindowDimensions } from "react-native";
import * as Files from "expo-file-system/legacy";
import * as Photos from "expo-media-library";
import * as Sharing from "expo-sharing";
import { download } from "./link";
import { outside } from "./controls";
import { headers, request, sendFile } from "./uploads";
import { Locked } from "./welcome";
import { PhotoCard } from "./home";
import { pick } from "./share";
import { Controls, Link, Picture, canPlay, usePlayer, useSource } from "./player";
import { Bar, Button, C, Field, Icon, List, Note, Row, Said, Sheet, Toast, Txt, size, when } from "./ui";

const { clock, lines, merge, title } = require("./shelf");
const original = (name) => name.replace(/^[0-9a-f]{32}-/, "");
const address = (item) => "/api/v1/" + (item.by ? "family/photo/" : "photo/") + encodeURIComponent(item.name);

// One list of photos from the laptop, read page by page.
function useShelf(x, route, on = true) {
  const [state, set] = useState({ photos: [], total: null, memory: null, failed: "" }), busy = useRef(false), now = useRef(state), asked = useRef(route);
  now.current = state;
  asked.current = route;
  async function more(fresh) {
    const { photos, total } = now.current;
    if (!on || x.stale || (!fresh && (busy.current || (total !== null && photos.length >= total)))) return;
    busy.current = true;
    try {
      const page = await request(x.p, route + (route.includes("?") ? "&" : "?") + "from=" + (fresh ? 0 : photos.length), undefined, 20000);
      if (asked.current !== route) return;
      set((old) => ({
        total: page.total, failed: "", memory: fresh ? page.memory : old.memory,
        photos: fresh === "all" ? page.photos : fresh ? merge(old.photos, page.photos) : [...old.photos, ...page.photos.filter((r) => !old.photos.some((o) => o.name === r.name))],
      }));
    } catch (e) {
      if (asked.current === route) set((old) => ({ ...old, failed: e.message }));
    } finally {
      busy.current = false;
    }
  }
  // A short break in the connection keeps what is on the screen and catches up afterwards.
  const shown = useRef(""), what = x.p.id + on + route;
  useEffect(() => {
    if (shown.current !== what) { now.current = { photos: [], total: null, memory: null, failed: "" }; set(now.current); }
    shown.current = what;
    more(now.current.photos.length ? true : "all");
  }, [what, x.stale]);
  return {
    ...state, more,
    patch: (names, part) => set((old) => ({ ...old, photos: old.photos.map((r) => (names.includes(r.name) ? { ...r, ...part } : r)) })),
    without: (names) => set((old) => ({ ...old, total: old.total - names.length, photos: old.photos.filter((r) => !names.includes(r.name)) })),
  };
}

const frames = new Map();
function Thumb({ source, item, cell }) {
  const path = address(item), key = path.replace(/[^A-Za-z0-9._-]/g, "_").slice(-120), [frame, set] = useState(frames.get(key));
  useEffect(() => {
    if (!item.video || frame || !canPlay) return;
    let live = true;
    // Making a picture reads part of the video, so it waits for home Wi-Fi.
    Link.frame(source.url + path, source.headers, key, !source.away).then((f) => { if (f) { frames.set(key, f); if (live) set(f); } }).catch(() => {});
    return () => { live = false; };
  }, [key, source]);
  const fit = { width: cell, height: cell };
  if (item.video && !frame) return <Icon name="play-circle-outline" size={38} color={C.mint} />;
  if (item.video)
    return (
      <>
        <Image source={{ uri: frame.uri }} onError={() => { frames.delete(key); set(null); }} style={fit} />
        <Badge style={{ left: 5 }}><Icon name="play" size={13} color="#fff" />{frame.length > 0 && <Txt b size={12} color="#fff" maxFontSizeMultiplier={1.2}>{clock(frame.length)}</Txt>}</Badge>
      </>
    );
  return <Image source={{ uri: source.url + path + (source.away || item.size > 262144 ? "?small=1" : ""), headers: source.headers }} resizeMethod="resize" style={fit} />;
}
const Badge = ({ children, style }) => <View style={[{ position: "absolute", bottom: 5, flexDirection: "row", alignItems: "center", gap: 2, backgroundColor: "#04161ab8", borderRadius: 8, paddingHorizontal: 5 }, style]}>{children}</View>;

const Cell = memo(function Cell({ item, source, cell, picked, choosing, tap, hold }) {
  return (
    <Pressable accessibilityRole={choosing ? "checkbox" : "imagebutton"} accessibilityState={choosing ? { checked: picked } : undefined} accessibilityHint={choosing ? undefined : "Hold to choose several"}
      accessibilityLabel={(item.video ? "Video, " : "Photo, ") + when(item.at) + (item.fav ? ", favourite" : "")} disabled={!source} onPress={() => tap(item)} onLongPress={() => hold(item)}
      style={{ width: cell, height: cell, borderRadius: 12, overflow: "hidden", backgroundColor: C.card, alignItems: "center", justifyContent: "center" }}>
      {source && <Thumb source={source} item={item} cell={cell} />}
      {item.fav && <Badge style={{ right: 5 }}><Icon name="heart" size={14} color="#ff9c8a" /></Badge>}
      {choosing && <View style={{ position: "absolute", left: 0, right: 0, top: 0, bottom: 0, backgroundColor: picked ? "#0c2a2699" : "transparent", padding: 6 }}><Icon name={picked ? "check-circle" : "circle-outline"} size={26} color={picked ? C.mint : "#fff"} /></View>}
    </Pressable>
  );
}, (a, b) => a.item === b.item && a.source === b.source && a.cell === b.cell && a.picked === b.picked && a.choosing === b.choosing);

// Changes on the laptop, one place for every screen that offers them.
function useActions(x) {
  const [busy, work] = useState("");
  const run = async (job, done) => {
    try { const answer = await job(); if (done) x.say(done); return answer || true; } catch (e) { x.say(e.message); return null; } finally { work(""); }
  };
  return {
    busy,
    favourite: (names, on) => run(() => request(x.p, "albums", { op: "favourite", photos: names, on }, 20000), names.length > 1 && on ? names.length + " favourites added" : on ? "Added to Favourites" : "Removed from Favourites"),
    album: (data, done) => run(() => request(x.p, "albums", data, 20000), done),
    family: (names) => run(async () => {
      for (const [i, name] of names.entries()) {
        if (names.length > 1) work("Adding " + (i + 1) + " of " + names.length);
        // The laptop copies it by itself, and a long video takes a while.
        await request(x.p, "family", { op: "add", name }, 0);
      }
    }, names.length > 1 ? names.length + " are in the family album" : "Added to the family album"),
    unshare: (name) => run(() => request(x.p, "family", { op: "remove", name }, 20000), "Moved to the trash on your laptop"),
  };
}

function AlbumSheet({ x, names, act, close, done }) {
  const [albums, set] = useState(null), [name, type] = useState(""), [busy, work] = useState(false);
  useEffect(() => { request(x.p, "albums", undefined, 20000).then((d) => set(d.albums)).catch((e) => { x.say(e.message); set([]); }); }, []);
  async function save(data, where) {
    work(true);
    if (await act.album({ ...data, photos: names }, "Added to " + where)) { close(); done?.(); } else work(false);
  }
  return (
    <Sheet title={names.length > 1 ? "Add " + names.length + " to an album" : "Add to an album"} close={close}>
      {albums?.length > 0 && <List style={{ backgroundColor: C.bar }}>{albums.map((a) => <Row key={a.id} icon="image-album" title={a.name} sub={count(a.total)} onPress={() => !busy && save({ op: "add", id: a.id }, a.name)} />)}</List>}
      {!albums && <Note>Loading…</Note>}
      <Field value={name} onChangeText={type} maxLength={48} placeholder="New album name" accessibilityLabel="New album name" />
      <Button label="Make album" icon="plus" kind="alt" busy={busy} disabled={!name.trim()} onPress={() => save({ op: "create", name }, name.trim())} />
      <Note>An album only remembers which photos belong together. Nothing is moved or copied.</Note>
    </Sheet>
  );
}
const whom = (r, x) => (r.mine && !x.own ? "Added by you" : r.by === "Laptop" ? "Added on the laptop" : "Added by " + r.by);
const count = (n) => (n === 1 ? "1 item" : n.toLocaleString() + " items");

function Viewer({ x, shelf, first, source, close, act }) {
  const { width } = useWindowDimensions(), [at, go] = useState(first), [busy, set] = useState(""), [message, tell] = useState(""), [album, openAlbum] = useState(false);
  const item = shelf.photos[Math.min(at, shelf.photos.length - 1)], player = usePlayer(), rich = x.m?.gallery, said = useContext(Said);
  useEffect(() => { if (!item) close(); }, [!item]);
  useEffect(() => { tell(""); if (at > shelf.photos.length - 8) shelf.more(); }, [at]);
  if (!item) return null;
  const name = original(item.name);
  async function get(job) {
    const file = Files.cacheDirectory + name.replace(/[^\p{L}\p{N}._ -]/gu, "_");
    set(job);
    tell("");
    try {
      const code = await download(x.p, address(item), file, await headers(x.p), (n) => tell(Math.floor((100 * n) / item.size) + "%"));
      if (code !== 200) throw Error("This photo could not be opened. Try again.");
      if (job === "save") {
        // Newer phones let an app add a photo without seeing the others, and refuse a question about it.
        try {
          await Photos.saveToLibraryAsync(file);
        } catch {
          const { granted } = await outside(() => Photos.requestPermissionsAsync(true));
          if (!granted) throw Error("Allow photo access in your phone’s settings first.");
          await Photos.saveToLibraryAsync(file);
        }
        tell("Saved to this phone");
      } else {
        await outside(() => Sharing.shareAsync(file));
        tell("");
      }
    } catch (e) {
      tell(e.message);
    } finally {
      set("");
      // The other app may still be copying it, so remove it a little later.
      setTimeout(() => Files.deleteAsync(file, { idempotent: true }).catch(() => {}), job === "save" ? 0 : 60000);
    }
  }
  const drop = () => Alert.alert("Remove from the family album?", "Nobody in the family sees it any more. It stays in the trash on the laptop for 30 days.", [{ text: "Cancel", style: "cancel" }, { text: "Remove", style: "destructive", onPress: async () => { if (await act.unshare(item.name)) shelf.without([item.name]); } }]);
  const tool = (icon, label, press, color) => (
    <Pressable key={label} accessibilityRole="button" accessibilityLabel={label} accessibilityState={{ disabled: !!busy }} disabled={!!busy} onPress={press} style={({ pressed }) => ({ flex: 1, minHeight: 58, alignItems: "center", justifyContent: "center", gap: 2, opacity: busy || pressed ? 0.5 : 1 })}>
      <Icon name={icon} size={26} color={color} /><Txt b size={12.5} maxFontSizeMultiplier={1.2} numberOfLines={1}>{label}</Txt>
    </Pressable>
  );
  return (
    <Modal onRequestClose={close} animationType="fade" statusBarTranslucent navigationBarTranslucent>
      <View style={{ flex: 1, backgroundColor: "#061012", paddingTop: x.edge.top + 6, paddingBottom: x.edge.bottom + 8 }}>
        <View style={{ flexDirection: "row", alignItems: "center", gap: 4, paddingHorizontal: 8 }}>
          <Pressable accessibilityRole="button" accessibilityLabel="Close" onPress={close} style={{ width: 48, height: 48, alignItems: "center", justifyContent: "center" }}><Icon name="arrow-left" size={26} /></Pressable>
          <View style={{ flex: 1 }}><Txt b size={16}>{when(item.at)}</Txt><Note style={{ fontSize: 12.5 }}>{item.by ? whom(item, x) + " · " : "Safe on your laptop · "}{size(item.size)}</Note></View>
        </View>
        <FlatList horizontal pagingEnabled style={{ flex: 1 }} data={shelf.photos} keyExtractor={(r) => r.name} initialScrollIndex={first} initialNumToRender={1} maxToRenderPerBatch={1} windowSize={source.away ? 1 : 3}
          getItemLayout={(_, i) => ({ length: width, offset: width * i, index: i })} showsHorizontalScrollIndicator={false} extraData={at}
          onMomentumScrollEnd={(e) => go(Math.max(0, Math.round(e.nativeEvent.contentOffset.x / width)))}
          renderItem={({ item: r, index }) => (
            <View style={{ width, flex: 1, alignItems: "center", justifyContent: "center" }}>
              {r.video ? (canPlay && rich ? index === at && <Picture player={player} url={source.url + address(r)} headers={source.headers} style={{ position: "absolute", left: 0, right: 0, top: 0, bottom: 0 }} /> : <><Icon name="play-circle-outline" size={84} color={C.mint} /><Txt>Tap Open to watch it</Txt></>)
                : <Image accessibilityLabel={original(r.name)} source={{ uri: source.url + address(r), headers: source.headers }} resizeMethod="resize" resizeMode="contain" style={{ width, height: "100%" }} />}
            </View>
          )} />
        <View style={{ paddingHorizontal: 14, paddingTop: 8, gap: 6 }}>
          {item.video && canPlay && rich && <Controls player={player} />}
          {!!message && <Note style={{ textAlign: "center" }}>{message}</Note>}
          <View style={{ flexDirection: "row" }}>
            {!item.by && rich && tool(item.fav ? "heart" : "heart-outline", "Favourite", async () => { if (await act.favourite([item.name], !item.fav)) shelf.patch([item.name], { fav: !item.fav }); }, item.fav ? "#ff9c8a" : C.ink)}
            {!item.by && rich && tool("image-album", "Album", () => openAlbum(true))}
            {!item.by && x.family && tool("account-group-outline", "Family", async () => { set("family"); await act.family([item.name]); set(""); })}
            {tool("download", "Save", () => get("save"))}
            {tool("share-variant-outline", item.video ? "Open" : "Share", () => get("share"))}
            {item.by && item.mine && tool("delete-outline", "Remove", drop)}
          </View>
        </View>
        {album && <AlbumSheet x={x} names={[item.name]} act={act} close={() => openAlbum(false)} />}
        <Toast text={album ? "" : said} bottom={x.edge.bottom + 84} />
      </View>
    </Modal>
  );
}

// The grid itself. Hold a photo to choose several, or start by choosing with `choose`.
function Grid({ x, shelf, source, head, name, album, choose, bottom = 28 }) {
  const { width } = useWindowDimensions(), cell = (width - 42) / 3, act = useActions(x);
  const [seen, view] = useState(null), [picked, pickAll] = useState(choose ? [] : null), [sheet, open] = useState(false), [loading, load] = useState(false);
  const rows = useMemo(() => lines(shelf.photos, name), [shelf.photos]), able = x.m?.gallery && !shelf.photos[0]?.by;
  const flip = (item) => pickAll((all) => { const next = all.includes(item.name) ? all.filter((n) => n !== item.name) : [...all, item.name]; return next.length || choose ? next : null; });
  const tap = (item) => (picked ? flip(item) : view(item.index)), hold = (item) => (picked ? flip(item) : able && pickAll([item.name]));
  const several = !choose && !!picked;
  useEffect(() => {
    if (!several) return;
    const sub = BackHandler.addEventListener("hardwareBackPress", () => { pickAll(null); return true; });
    return () => sub.remove();
  }, [several]);
  const liked = picked?.length && picked.every((n) => shelf.photos.find((r) => r.name === n)?.fav);
  const action = (icon, label, press) => (
    <Pressable key={label} accessibilityRole="button" accessibilityLabel={label} accessibilityState={{ disabled: !!act.busy }} disabled={!!act.busy} onPress={press} style={({ pressed }) => ({ flex: 1, minHeight: 54, alignItems: "center", justifyContent: "center", opacity: pressed || act.busy ? 0.5 : 1 })}><Icon name={icon} color={C.mint} /><Txt b size={12.5} maxFontSizeMultiplier={1.2}>{label}</Txt></Pressable>
  );
  return (
    <>
      <FlatList style={{ flex: 1 }} data={rows} keyExtractor={(r) => r.key} ListHeaderComponent={head} extraData={[picked, source]} keyboardShouldPersistTaps="handled"
        contentContainerStyle={{ paddingHorizontal: 16, paddingBottom: bottom + (picked ? 90 : 0) }} onEndReached={() => shelf.photos.length && shelf.more()} onEndReachedThreshold={1.5} initialNumToRender={8} removeClippedSubviews
        refreshControl={<RefreshControl refreshing={loading} tintColor={C.mint} progressViewOffset={x.edge.top} onRefresh={async () => { load(true); await shelf.more("all"); load(false); }} />}
        renderItem={({ item: r }) => r.head
          ? <Txt b size={17} accessibilityRole="header" style={{ marginTop: 14, marginBottom: 9 }}>{r.head}</Txt>
          : <View style={{ flexDirection: "row", gap: 5, marginBottom: 5 }}>{r.cells.map((item) => <Cell key={item.name} item={item} source={source} cell={cell} choosing={!!picked} picked={!!picked?.includes(item.name)} tap={tap} hold={hold} />)}</View>} />
      {picked && (picked.length > 0 || choose) && (
        <View style={{ position: "absolute", left: 10, right: 10, bottom: choose ? bottom - 14 : 10, backgroundColor: "#19343a", borderRadius: 22, padding: 8, elevation: 8 }}>
          {choose ? <Button label={act.busy || (picked.length ? choose.label + " " + picked.length : "Tap the photos you want")} busy={false} disabled={!picked.length || !!act.busy} onPress={() => choose.done(picked, act)} /> : (
            <View style={{ flexDirection: "row", alignItems: "center" }}>
              <Pressable accessibilityRole="button" accessibilityLabel="Stop choosing" onPress={() => pickAll(null)} style={{ flexDirection: "row", alignItems: "center", gap: 4, minHeight: 54, paddingHorizontal: 8 }}><Icon name="close" /><Txt b>{picked.length}</Txt></Pressable>
              {action(liked ? "heart-off-outline" : "heart-outline", liked ? "Unlike" : "Favourite", async () => { if (await act.favourite(picked, !liked)) { shelf.patch(picked, { fav: !liked }); pickAll(null); } })}
              {action("image-album", "Album", () => open(true))}
              {x.family && action("account-group-outline", act.busy ? act.busy.replace("Adding ", "") : "Family", async () => { if (await act.family(picked)) pickAll(null); })}
              {album && action("minus-circle-outline", "Take out", async () => { if (await act.album({ op: "remove", id: album, photos: picked }, "Taken out of this album. The photos stay.")) { shelf.without(picked); pickAll(null); } })}
            </View>
          )}
        </View>
      )}
      {seen !== null && source && <Viewer x={x} shelf={shelf} first={seen} source={source} act={act} close={() => view(null)} />}
      {sheet && picked && <AlbumSheet x={x} names={picked} act={act} close={() => open(false)} done={() => pickAll(null)} />}
    </>
  );
}

const Head = ({ x, title: text, back, children, right }) => (
  <View style={{ gap: 14, paddingTop: x.edge.top + 18, paddingBottom: 4 }}>
    <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
      {back && <Pressable accessibilityRole="button" accessibilityLabel="Back" onPress={back} hitSlop={8} style={{ width: 44, height: 44, marginLeft: -10, alignItems: "center", justifyContent: "center" }}><Icon name="arrow-left" size={26} /></Pressable>}
      <Txt b size={back ? 24 : 28} numberOfLines={1} accessibilityRole="header" style={{ flex: 1 }}>{text}</Txt>
      {right}
    </View>
    {children}
  </View>
);
const Tap = ({ icon, label, onPress }) => <Pressable accessibilityRole="button" accessibilityLabel={label} onPress={onPress} style={{ width: 48, height: 48, alignItems: "center", justifyContent: "center" }}><Icon name={icon} size={26} /></Pressable>;

// One album, one memory, search results, or choosing photos for somewhere else.
export function ShelfScreen({ x, back, args }) {
  const { album, day, search, choose } = args;
  const [text, type] = useState(""), [query, ask] = useState(""), [name, rename] = useState(args.title), [menu, open] = useState(false), [draft, write] = useState(args.title);
  const source = useSource(x.p, x.stale), act = useActions(x);
  useEffect(() => { const timer = setTimeout(() => ask(text.trim()), 350); return () => clearTimeout(timer); }, [text]);
  const route = "photos" + (album ? "?album=" + album : day ? "?day=" + day : query ? "?q=" + encodeURIComponent(query) : "");
  const shelf = useShelf(x, route, !search || !!query), year = new Date().getFullYear();
  const picking = choose && {
    label: choose === "family" ? "Share" : "Add",
    done: async (names, does) => { if (await (choose === "family" ? does.family(names) : does.album({ op: "add", id: choose, photos: names }, "Added"))) back(); },
  };
  const empty = x.stale ? "The laptop is not reachable right now." : shelf.failed ? shelf.failed : shelf.total === null ? "Loading…" : album ? "This album is empty." : "Nothing found.";
  return (
    <>
      <Grid x={x} shelf={shelf} source={source} album={album} choose={picking} bottom={x.edge.bottom + 28}
        head={
          <Head x={x} title={name} back={back} right={album && <Tap icon="dots-vertical" label="Album options" onPress={() => { write(name); open(true); }} />}>
            {(search || choose) && <Field value={text} onChangeText={type} autoFocus={!!search} placeholder="Name, album, month or year" accessibilityLabel="Search photos" autoCorrect={false} />}
            {search && !text && <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>{["Videos", String(year), String(year - 1), "December", "Saturday"].map((t) => <Button key={t} kind="alt" label={t} onPress={() => type(t)} style={{ minHeight: 44 }} />)}</View>}
            {search && !text ? <Note>Search looks at dates, names and albums. It cannot recognise faces or things.</Note> : !shelf.photos.length && <Note>{empty}</Note>}
          </Head>} />
      {menu && (
        <Sheet title={name} close={() => open(false)}>
          <Button label="Add photos" icon="plus" onPress={() => { open(false); x.open("shelf", { title: "Add to " + name, choose: album }); }} />
          <Field value={draft} onChangeText={write} maxLength={48} accessibilityLabel="Album name" />
          <Button label="Save name" kind="alt" disabled={!draft.trim() || draft.trim() === name} onPress={async () => { if (await act.album({ op: "rename", id: album, name: draft }, "Name saved")) { rename(draft.trim()); open(false); } }} />
          <Button label="Delete album" kind="bad" icon="delete-outline" onPress={() => Alert.alert("Delete this album?", "The photos stay in your gallery and on the laptop.", [{ text: "Cancel", style: "cancel" }, { text: "Delete album", style: "destructive", onPress: async () => { if (await act.album({ op: "delete", id: album }, "Album deleted. The photos are still here")) back(); } }])} />
        </Sheet>
      )}
    </>
  );
}

function Albums({ x, source, top }) {
  const [albums, set] = useState(null), [making, make] = useState(false), [name, type] = useState(""), act = useActions(x);
  useEffect(() => { if (!x.stale) request(x.p, "albums", undefined, 20000).then((d) => set(d.albums)).catch((e) => { x.say(e.message); set((a) => a || []); }); }, [x.p.id, x.stale]);
  return (
    <ScrollView style={{ flex: 1 }} contentContainerStyle={{ paddingHorizontal: 16, paddingBottom: 28, gap: 14 }}>
      {top}
      {albums?.length === 0 && <Note>No albums yet. Make one, or hold a photo in All to choose several.</Note>}
      {!albums && <Note>{x.stale ? "The laptop is not reachable right now." : "Loading…"}</Note>}
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 12 }}>
        {(albums || []).map((a) => (
          <Pressable key={a.id} accessibilityRole="button" accessibilityLabel={a.name + ", " + count(a.total)} onPress={() => x.open("shelf", { title: a.name, album: a.id })} style={({ pressed }) => ({ width: "47%", flexGrow: 1, maxWidth: "48.5%", opacity: pressed ? 0.75 : 1 })}>
            <View style={{ height: 124, borderRadius: 18, overflow: "hidden", backgroundColor: C.card, alignItems: "center", justifyContent: "center" }}>
              {a.cover && source ? <Thumb source={source} item={a.cover} cell={190} /> : <Icon name="image-album" size={40} color={C.mute} />}
            </View>
            <Txt b numberOfLines={1} style={{ marginTop: 7 }}>{a.name}</Txt><Note>{count(a.total)}</Note>
          </Pressable>
        ))}
      </View>
      {albums && <Button kind="alt" icon="plus" label="New album" onPress={() => { type(""); make(true); }} />}
      {making && (
        <Sheet title="New album" close={() => make(false)}>
          <Field value={name} onChangeText={type} maxLength={48} autoFocus placeholder="For example Summer" accessibilityLabel="Album name" />
          <Button label="Make album" disabled={!name.trim()} onPress={async () => { const made = await act.album({ op: "create", name }); if (made) { make(false); set(made.albums); x.open("shelf", { title: "Add to " + name.trim(), choose: made.id }); } }} />
        </Sheet>
      )}
    </ScrollView>
  );
}

function FamilySheet({ x, close, done }) {
  const [part, set] = useState(null), [message, tell] = useState(""), stop = useRef(false);
  async function send(type) {
    let file;
    try {
      file = await pick(type);
      if (!file) return;
      set(0);
      await sendFile(x.p, file, set, () => { if (stop.current) throw Error("Stopped"); }, "family/send");
      x.say("Added to the family album");
      done();
      close();
    } catch (e) {
      if (!stop.current) { tell(e.message); set(null); }
    } finally {
      if (file?.uri.includes("/outgoing/")) Files.deleteAsync(file.uri, { idempotent: true }).catch(() => {});
    }
  }
  const leave = () => { stop.current = true; close(); };
  return (
    <Sheet title="Add to the family album" close={leave}>
      {part !== null ? (<><Bar tall part={part * 100} /><Button label="Stop" kind="alt" onPress={leave} /></>) : (
        <>
          {x.own && <Button label="Choose from my saved photos" icon="image-multiple" onPress={() => { close(); x.open("shelf", { title: "Share with family", choose: "family" }); }} />}
          <Button label="A photo on this phone" icon="image-outline" kind={x.own ? "alt" : "main"} onPress={() => send("image/*")} />
          <Button label="A video on this phone" icon="movie-open-outline" kind="alt" onPress={() => send("video/*")} />
        </>
      )}
      {!!message && <Txt color={C.sand}>{message}</Txt>}
      <Note>Everyone with the family album can see it.</Note>
    </Sheet>
  );
}

// Coming back from an album shows the same section again.
let section = "all";
const SEGMENTS = [["all", "All"], ["albums", "Albums"], ["fav", "Favourites"], ["family", "Family"]];
export function PhotosTab({ x }) {
  const { backup: b, edge } = x, rich = !!x.m?.gallery, guest = !x.trusted && x.family;
  const [chosen, choose] = useState(section), [sheet, open] = useState(false), seg = guest ? "family" : chosen, allowed = x.trusted || x.family;
  const source = useSource(x.p, x.stale);
  const route = seg === "family" ? "family" : seg === "fav" ? "photos?fav=1" : "photos";
  const shelf = useShelf(x, route, allowed && seg !== "albums"), seen = useRef(b.saved);
  useEffect(() => { if (seg === "all" && seen.current !== b.saved) shelf.more(true); seen.current = b.saved; }, [b.saved]);
  const by = useCallback((r) => whom(r, x) + " · " + title(r.added), [x.own]);
  if (x.m && !allowed) return <ScrollView contentContainerStyle={{ paddingHorizontal: 16, gap: 14, paddingBottom: 28 }}><Head x={x} title="Photos" /><Locked x={x} what="Photo backup needs a yes on the laptop first." /></ScrollView>;
  const { memory } = shelf;
  const top = (
    <Head x={x} title={guest ? "Family album" : "Photos"} right={rich && !guest && <Tap icon="magnify" label="Search photos" onPress={() => x.open("shelf", { title: "Search", search: true })} />}>
      {rich && !guest && (
        <View accessibilityRole="tablist" style={{ flexDirection: "row", backgroundColor: C.bar, borderRadius: 16, padding: 4 }}>
          {SEGMENTS.filter(([key]) => key !== "family" || x.family).map(([key, label]) => (
            <Pressable key={key} accessibilityRole="tab" accessibilityState={{ selected: seg === key }} onPress={() => choose((section = key))} style={{ flexGrow: 1, minHeight: 44, borderRadius: 13, paddingHorizontal: 8, alignItems: "center", justifyContent: "center", backgroundColor: seg === key ? C.mint : "transparent" }}>
              <Txt b size={14} maxFontSizeMultiplier={1.15} color={seg === key ? C.deep : C.mute}>{label}</Txt>
            </Pressable>
          ))}
        </View>
      )}
    </Head>
  );
  if (seg === "albums") return <Albums x={x} source={source} top={top} />;
  const empty = x.stale ? "Your saved photos show here when the laptop is back." : shelf.failed ? shelf.failed : shelf.total === null ? "Loading…"
    : seg === "fav" ? "Tap the heart on a photo to keep it here." : seg === "family" ? "Nothing here yet. Add the first photo." : "Nothing yet. Start the backup and your photos show up here.";
  return (
    <>
      <Grid key={seg} x={x} shelf={shelf} source={source} name={seg === "family" ? by : undefined}
        head={
          <View style={{ gap: 14 }}>
            {top}
            {seg === "all" && <PhotoCard x={x} press={() => x.open("saving")} />}
            {seg === "all" && memory && source && (
              <Pressable accessibilityRole="button" accessibilityLabel={"Memories, " + ago(memory.years) + ", " + count(memory.total)} onPress={() => x.open("shelf", { title: ago(memory.years), day: memory.day })} style={{ height: 158, borderRadius: 22, overflow: "hidden", backgroundColor: C.sea }}>
                {!memory.cover.video && <Image source={{ uri: source.url + address(memory.cover) + (source.away ? "?small=1" : ""), headers: source.headers }} resizeMethod="resize" resizeMode="cover" style={{ width: "100%", height: 158 }} />}
                <View style={{ position: "absolute", left: 0, right: 0, bottom: 0, paddingHorizontal: 16, paddingVertical: 10, backgroundColor: "#04161ac4" }}><Txt b size={18}>{ago(memory.years)}</Txt><Txt size={13.5}>{count(memory.total)} from this day</Txt></View>
              </Pressable>
            )}
            {seg === "family" && <Button label="Add photos" icon="image-plus" disabled={x.stale} onPress={() => open(true)} />}
            {seg === "family" && <Note>{guest ? "Everyone in the family sees what you add here. Your other photos stay on this phone." : "Family phones see only this album, not your own photos. To connect one, open Devices on the laptop, then Pair phone."}</Note>}
            {!shelf.photos.length && <Note>{empty}</Note>}
          </View>} />
      {sheet && <FamilySheet x={x} close={() => open(false)} done={() => shelf.more("all")} />}
    </>
  );
}
const ago = (years) => (years === 1 ? "One year ago today" : years + " years ago today");
