// Backup and the gallery of what is safely on the laptop.
import React, { useEffect, useRef, useState } from "react";
import { Alert, FlatList, Image, Modal, Pressable, RefreshControl, View, useWindowDimensions } from "react-native";
import * as Files from "expo-file-system/legacy";
import * as Photos from "expo-media-library";
import * as Sharing from "expo-sharing";
import { base, download, place } from "./link";
import { outside } from "./controls";
import { headers, request } from "./uploads";
import { Locked } from "./welcome";
import { Bar, Button, C, Card, Icon, List, Note, Pair, Row, Screen, Section, Sheet, Toggle, Txt, size, when } from "./ui";

const original = (name) => name.replace(/^[0-9a-f]{32}-/, "");

// Pictures load through the same trusted connection as everything else.
export function useSource(p, stale) {
  const [source, set] = useState(null);
  useEffect(() => {
    let live = true;
    if (!stale) Promise.all([base(p), headers(p)]).then(([url, h]) => live && set({ url, headers: { Authorization: h.Authorization }, away: place(p) === "Away from home" })).catch(() => {});
    return () => { live = false; };
  }, [p.id, stale]);
  return source;
}

function Viewer({ x, item, source, close }) {
  const [busy, set] = useState(""), [message, tell] = useState(""), name = original(item.name);
  async function get(job) {
    const file = Files.cacheDirectory + name;
    set(job);
    tell("");
    try {
      const code = await download(x.p, "/api/v1/photo/" + encodeURIComponent(item.name), file, await headers(x.p), (n) => tell(Math.floor((100 * n) / item.size) + "%"));
      if (code !== 200) throw Error("This photo could not be opened. Try again.");
      if (job === "save") {
        const { granted } = await outside(() => Photos.requestPermissionsAsync(true));
        if (!granted) throw Error("Allow photo access in your phone’s settings first.");
        await Photos.saveToLibraryAsync(file);
        tell("Saved to this phone");
      } else {
        await outside(() => Sharing.shareAsync(file));
        tell("");
      }
    } catch (e) {
      tell(e.message);
    } finally {
      set("");
      Files.deleteAsync(file, { idempotent: true }).catch(() => {});
    }
  }
  const url = source.url + "/api/v1/photo/" + encodeURIComponent(item.name);
  return (
    <Modal onRequestClose={close} animationType="fade" statusBarTranslucent navigationBarTranslucent>
      <View style={{ flex: 1, backgroundColor: "#061012", paddingTop: x.edge.top + 8, paddingBottom: x.edge.bottom + 16 }}>
        {item.video
          ? <View style={{ flex: 1, alignItems: "center", justifyContent: "center", gap: 10 }}><Icon name="play-circle-outline" size={84} color={C.mint} /><Txt>Tap Open to watch it</Txt></View>
          : <Image accessibilityLabel={name} source={{ uri: url, headers: source.headers }} resizeMethod="resize" resizeMode="contain" style={{ flex: 1 }} />}
        <View style={{ padding: 16, gap: 12 }}>
          <Row bare icon="check-circle" title="Safe on your laptop" sub={when(item.at) + " · " + size(item.size)} />
          {!!message && <Note style={{ textAlign: "center" }}>{message}</Note>}
          <Pair><Button kind="alt" icon="download" label="Save here" busy={busy === "save"} disabled={!!busy} onPress={() => get("save")} /><Button kind="alt" icon="share-variant-outline" label={item.video ? "Open" : "Share"} busy={busy === "share"} disabled={!!busy} onPress={() => get("share")} /></Pair>
          <Button label="Close" onPress={close} />
        </View>
      </View>
    </Modal>
  );
}

export function PhotosTab({ x }) {
  const { backup: b, edge } = x, { width } = useWindowDimensions();
  const [rows, setRows] = useState([]), [total, setTotal] = useState(null), [seen, view] = useState(null), [sheet, open] = useState(false), [loading, load] = useState(false);
  const source = useSource(x.p, x.stale), busy = useRef(false), old = useRef(false);
  async function more(fresh) {
    if (busy.current || x.stale || !x.trusted || (!fresh && total !== null && rows.length >= total)) return;
    busy.current = true;
    try {
      const page = await request(x.p, "photos?from=" + (fresh ? 0 : rows.length), undefined, 20000);
      setTotal(page.total);
      setRows((now) => { const have = new Set(fresh ? [] : now.map((r) => r.name)); return [...(fresh ? [] : now), ...page.photos.filter((r) => !have.has(r.name))]; });
      old.current = false;
    } catch {
      old.current = true;
    } finally {
      busy.current = false;
    }
  }
  useEffect(() => { more(true); }, [x.p.id, x.stale, x.trusted, b.saved]);
  if (x.m && !x.trusted) return <Screen title="Photos" edge={edge}><Locked x={x} what="Photo backup needs a yes on the laptop first." /></Screen>;
  const done = b.saved ?? (b.now.count || 0), all = b.mine, complete = b.now.done || (all && done >= all);
  const cell = (width - 32 - 10) / 3;
  const head = (
    <View style={{ gap: 14, paddingTop: edge.top + 18, paddingBottom: 12 }}>
      <Txt b size={28} accessibilityRole="header">Photos</Txt>
      <Card style={{ backgroundColor: C.sea }}>
        <Txt b size={40}>{x.stale && b.saved === null ? "–" : done.toLocaleString()}</Txt>
        <Txt>{all && !complete ? "saved on your laptop · " + all.toLocaleString() + " on this phone" : "photos and videos are on your laptop"}</Txt>
        {!!all && <Bar tall back="#174a48" part={complete ? 100 : (100 * done) / all} style={{ marginTop: 14 }} />}
        {b.on && !x.stale && !!b.now.name && !complete && !b.now.problem && <Txt size={13.5} numberOfLines={1} style={{ marginTop: 10 }}>Now: {b.now.name}{b.now.part ? " · " + Math.floor(b.now.part * 100) + "%" : ""}</Txt>}
      </Card>
      {b.on && x.stale ? <Card style={{ paddingVertical: 4 }}><Row bare icon="sleep" tint={C.sand} title="Waiting for the laptop" sub="Backup continues by itself when it is back." /></Card>
        : b.on && b.waiting ? <Card style={{ paddingVertical: 4 }}><Row bare icon="clock-outline" tint={C.sand} title={b.waiting} sub="Backup continues by itself." /></Card>
          : b.on && b.problem ? <Card style={{ paddingVertical: 4 }}><Row bare icon="alert-circle-outline" tint={C.sand} title="Backup stopped for now" sub={b.problem + ". Harbor tries again in a minute."} /></Card>
            : b.on && complete ? <Card style={{ paddingVertical: 4 }}><Row bare icon="check-circle" title="Everything is saved" sub={b.now.skipped ? b.now.skipped + " files could not be read and stay only on this phone." : null} /></Card> : null}
      <Button icon={b.on ? "pause" : "play"} kind={b.on && complete ? "alt" : "main"} label={b.on ? "Pause backup" : "Start backup"} disabled={!b.ready}
        onPress={async () => { if (await b.change({ enabled: !b.on })) x.say(b.on ? "Backup paused" : "Backup started"); }} />
      <Card style={{ paddingVertical: 4 }}><Row icon="clock-outline" title="When to back up" sub={[b.policy.background ? "By itself" : "While Harbor is open", b.policy.wifi ? "on Wi-Fi" : "any network", b.policy.charging && "while charging"].filter(Boolean).join(", ")} onPress={() => open(true)} /></Card>
      <View style={{ flexDirection: "row", gap: 8 }}><Icon name="shield-check-outline" size={19} color={C.mint} /><Note style={{ flex: 1 }}>Harbor checks every copy. The originals stay on your phone, and nothing is ever deleted here.</Note></View>
      <Section>Saved on the laptop</Section>
      {rows.length === 0 && <Note>{x.stale ? "Your saved photos show here when the laptop is back." : old.current ? "Update Harbor on the laptop to see your saved photos here." : "Nothing yet. Start the backup and they show up here."}</Note>}
    </View>
  );
  return (
    <>
      <FlatList style={{ flex: 1 }} data={rows} numColumns={3} keyExtractor={(r) => r.name} ListHeaderComponent={head} columnWrapperStyle={{ gap: 5, marginBottom: 5 }}
        contentContainerStyle={{ paddingHorizontal: 16, paddingBottom: 28 }} onEndReached={() => rows.length && more()} onEndReachedThreshold={1.5} initialNumToRender={12} removeClippedSubviews
        refreshControl={<RefreshControl refreshing={loading} tintColor={C.mint} progressViewOffset={edge.top} onRefresh={async () => { load(true); await Promise.all([more(true), b.count()]); load(false); }} />}
        renderItem={({ item }) => (
          <Pressable accessibilityRole="imagebutton" accessibilityLabel={(item.video ? "Video, " : "Photo, ") + when(item.at)} disabled={!source} onPress={() => view(item)} style={{ width: cell, height: cell, borderRadius: 12, overflow: "hidden", backgroundColor: C.card, alignItems: "center", justifyContent: "center" }}>
            {item.video ? <Icon name="play-circle-outline" size={38} color={C.mint} /> : source && <Image source={{ uri: source.url + "/api/v1/photo/" + encodeURIComponent(item.name) + (source.away || item.size > 262144 ? "?small=1" : ""), headers: source.headers }} resizeMethod="resize" style={{ width: cell, height: cell }} />}
          </Pressable>
        )} />
      {seen && source && <Viewer x={x} item={seen} source={source} close={() => view(null)} />}
      {sheet && (
        <Sheet title="When to back up" close={() => open(false)}>
          <List style={{ backgroundColor: "transparent", padding: 0 }}>
            <Toggle title="Back up by itself" sub="Also when the app is closed" on={b.policy.background} onPress={() => b.change({ background: !b.policy.background })} />
            <Toggle title="Only on Wi-Fi" sub="Saves mobile data" on={b.policy.wifi} onPress={() => b.change({ wifi: !b.policy.wifi })} />
            <Toggle title="Only while charging" sub="Saves battery" on={b.policy.charging} onPress={() => b.change({ charging: !b.policy.charging })} />
            <Row bare icon="refresh" title="Check every photo again" sub="Slower. Use it if something looks missing." onPress={() => Alert.alert("Check every photo again?", "Photos already on the laptop are not copied twice.", [{ text: "Cancel", style: "cancel" }, { text: "Check", onPress: () => { b.again(); open(false); x.say("Checking every photo again"); } }])} />
          </List>
          <Button label="Done" onPress={() => open(false)} />
        </Sheet>
      )}
    </>
  );
}
