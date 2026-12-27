import React, { useEffect, useRef, useState } from "react";
import { Alert, BackHandler, Linking, Platform, Pressable, RefreshControl, StatusBar, View } from "react-native";
import { registerRootComponent, requireOptionalNativeModule } from "expo";
import { useCameraPermissions } from "expo-camera";
import { useFonts } from "expo-font";
import * as Store from "expo-secure-store";
import Constants from "expo-constants";
import { Lock, act, control, outside, useAlerts } from "./controls";
import { recheck, schedule } from "./uploads";
import { useBackup } from "./backup";
import { base, begin, distrust, forget, learn, lost } from "./link";
import { publish } from "./widgets";
import { observe, scheduleOutages } from "./outages";
import { C, Icon, Said, Shade, Toast, Txt, art, useInsets, useToast } from "./ui";
import { Scanner, Welcome } from "./welcome";
import { Home } from "./home";
import { PhotosTab, ShelfScreen } from "./photos";
import { SavingScreen } from "./saving";
import { FilesScreen, SendSheet, ShareTab, TextSheet } from "./share";
import { Activity, AppSheet, Automation, ControlTab } from "./manage";
import { ClipSheet, RemoteScreen, SlidesScreen } from "./remote";
import { useNap } from "./nap";
import { Servers, Settings } from "./settings";

const Native = requireOptionalNativeModule("HarborLink");
async function request(url, options) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 8000);
  try {
    const response = await fetch(url, {
      ...options,
      signal: controller.signal,
    });
    if (!response.ok)
      throw new Error(
        response.status === 401 ? "Pair again" : "Service unavailable",
      );
    return await response.json();
  } finally {
    clearTimeout(timer);
  }
}
const { current, status } = require("./status");
const { parse, exchange } = require("./pairing");
const { AWAY } = require("./route");
// Links can arrive while the app is locked and this screen is not mounted.
let latest = null, handled = null;
// Shared files are kept here until they are sent or dismissed, even if Harbor locks in between.
let handed = null;
Linking.addEventListener("url", ({ url }) => { latest = url; });

const TABS = [["home", "home-variant", "Home"], ["photos", "image-multiple", "Photos"], ["share", "send", "Share"], ["control", "tune-variant", "Control"]];

function App() {
  const [profiles, setProfiles] = useState(null), [results, setResults] = useState({}), [chosen, setChosen] = useState("");
  const [camera, setCamera] = useState(false), [permission, askCamera] = useCameraPermissions(), [connecting, setConnecting] = useState(false);
  const [loading, setLoading] = useState(false), [tab, setTab] = useState("home"), [stack, setStack] = useState([]), [step, setStep] = useState(0);
  const [app, openApp] = useState(""), [start, setStart] = useState(""), [incoming, setIncoming] = useState(handed), [log, setLog] = useState([]);
  const [manage, setManage] = useState(null), [trouble, setTrouble] = useState(""), [busy, setBusy] = useState(false), [text, say] = useToast();
  const edge = useInsets(), lock = useRef(false), onBack = useRef(null);
  const p = profiles?.find((item) => item.id === chosen) || profiles?.[0], result = p && results[p.id], m = result?.m, stale = !current(result);
  const backup = useBackup(p, m, stale), [nap, setNap] = useNap(p, m), [clip, openClip] = useState(false);

  useEffect(() => {
    Promise.all([Store.getItemAsync("hosts"), Store.getItemAsync("chosen")])
      .then(([v, id]) => { setChosen(id || ""); setProfiles(JSON.parse(v || "[]")); })
      .catch(() => { setProfiles([]); Alert.alert("Harbor cannot read its settings", "Close the app and open it again."); });
  }, []);
  function choose(id) {
    setChosen(id);
    setManage(null);
    Store.setItemAsync("chosen", id).catch(() => {});
  }
  async function save(next) {
    await Store.setItemAsync("hosts", JSON.stringify(next));
    setProfiles(next);
    scheduleOutages().catch(() => {
      if (next.some((item) => item.outages)) Alert.alert("Background checks unavailable", "Offline alerts still work while Harbor is open.");
    });
  }
  async function refresh() {
    setLoading(true);
    let healthy = 0;
    await Promise.all(
      profiles.map(async (p) => {
        try {
          const key = await Store.getItemAsync(p.id);
          const m = await request((await base(p)) + "/api/v1/metrics", {
            headers: { Authorization: "Bearer " + key },
          });
          learn(p, m.away).catch(() => {});
          if (status({ m, time: Date.now() }).rank === 4)
            healthy++;
          setResults((old) => ({ ...old, [p.id]: { m, time: Date.now() } }));
          observe(p, true).catch(() => {});
        } catch (e) {
          // Being out of the house is not an outage.
          const known = e.message === "Pair again" || e.message === AWAY;
          if (!known) {
            lost(p);
            observe(p, false).catch(() => {});
          }
          setResults((old) => ({
            ...old,
            [p.id]: {
              ...old[p.id],
              error: known ? e.message : "Unreachable",
            },
          }));
        }
      }),
    );
    setLoading(false);
    if (profiles.length)
      publish(
        healthy +
          "/" +
          profiles.length +
          " hosts healthy · " +
          new Date().toLocaleString(),
      ).catch(() => {});
  }
  useEffect(() => {
    if (!profiles?.length) return;
    refresh();
    const timer = setInterval(refresh, 15000);
    return () => clearInterval(timer);
  }, [profiles]);

  // Details and controls come from a second, slower question to the laptop.
  async function load() {
    if (!p || !m?.control || stale) return;
    try {
      const next = await control(p);
      if (next.host !== m.server_id) throw Error("This is a different server now. Pair it again.");
      setManage({ id: p.id, data: next });
      setTrouble("");
    } catch (e) {
      setTrouble(e.message);
    }
  }
  useEffect(() => {
    load();
    const timer = setInterval(load, 60000);
    return () => clearInterval(timer);
  }, [p?.id, m?.control, m?.role, stale, m?.attention?.alerts, m?.attention?.pending]);
  async function send(op, target, extra, done) {
    if (busy) return null;
    if (stale || !m) { say("The laptop is not reachable right now"); return null; }
    setBusy(true);
    try {
      const answer = await act(p, m, op, target, extra);
      if (done) say(done);
      return answer || {};
    } catch (e) {
      say(e.name === "AbortError" ? "The laptop did not answer. Check it before trying again" : e.message);
      return null;
    } finally {
      setBusy(false);
      if (op !== "logs") { load(); refresh(); }
    }
  }
  async function connect(found) {
    setConnecting(true);
    try {
      if (found.pin) await begin(found);
      const { path, body } = exchange(found, Constants.deviceName || Platform.OS + " phone");
      const { token } = await request(found.url + path, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Harbor": "1" },
        body: JSON.stringify(body),
      });
      const id = "server" + Date.now();
      await Store.setItemAsync(id, token, {
        keychainAccessible: Store.WHEN_UNLOCKED_THIS_DEVICE_ONLY,
      });
      // A link can open the app before its saved servers are on screen.
      const saved = JSON.parse((await Store.getItemAsync("hosts")) || "[]");
      // Pairing again replaces the old entry, even after its address changed.
      const same = (p) => (found.pin ? p.pin === found.pin : p.url === found.url);
      const added = found.pin
        ? { url: found.url, id, pin: found.pin, name: found.name }
        : { url: found.url, id };
      await save([...saved.filter((p) => !same(p)), added]);
      choose(id);
      setStep(1);
      setStack([]);
      setTab("home");
      for (const p of saved.filter(same)) {
        await forget(p, found.where);
        await Store.deleteItemAsync(p.id);
        await Store.deleteItemAsync("reach." + p.id);
        const policy = await Store.getItemAsync("camera." + p.id);
        await Store.deleteItemAsync("camera." + p.id);
        await Store.deleteItemAsync("cursor." + p.id);
        await Store.deleteItemAsync("progress." + p.id);
        await Store.deleteItemAsync("count." + p.id);
        await Store.deleteItemAsync("nap." + p.id);
        // The new connection keeps the earlier backup choices.
        if (policy) await Store.setItemAsync("camera." + id, policy);
      }
    } catch (e) {
      if (found.pin) distrust(found);
      Alert.alert(
        "Could not connect",
        found.pin
          ? (/reach|Wi-Fi/.test(e.message) ? e.message : "Scan a new code from Devices → Pair phone on your server.")
          : "Check that Tailscale is on, then scan a new code from Devices → Pair phone on your server.",
      );
    } finally {
      setConnecting(false);
    }
  }
  function scanned({ data }) {
    if (lock.current) return;
    lock.current = true;
    setCamera(false);
    try {
      connect(parse(data));
    } catch {
      Alert.alert("Not a Harbor code", "Open Devices → Pair phone on your laptop and scan that code.");
    }
  }
  async function scan() {
    if (permission?.granted || (await outside(askCamera)).granted) {
      lock.current = false;
      setCamera(true);
    } else Alert.alert("Harbor needs the camera", "Allow the camera for Harbor in your phone’s settings to scan the code.");
  }
  // The browser hands its pairing over with a link. Always ask first.
  function opened(link) {
    if (!link || link === handled || !/^harbor:/i.test(link)) return;
    handled = link;
    try {
      const found = parse(link);
      Alert.alert(
        "Connect to this server?",
        (found.name || found.url) + "\n\nOnly connect to a server you recognize.",
        [
          { text: "Cancel", style: "cancel" },
          { text: "Connect", onPress: () => connect(found) },
        ],
      );
    } catch {
      Alert.alert("This link doesn’t work", "Scan a new code from Devices → Pair phone on your server.");
    }
  }
  useEffect(() => {
    if (!latest) Linking.getInitialURL().then(opened).catch(() => {});
    else opened(latest);
    const sub = Linking.addEventListener("url", ({ url }) => opened(url));
    return () => sub.remove();
  }, []);
  async function drop(item) {
    await forget(item);
    await recheck(item).catch(() => {});
    Native?.clearFrames?.().catch(() => {});
    for (const key of ["reach.", "camera.", "cursor.", "progress.", "count.", "nap.", ""]) await Store.deleteItemAsync(key + item.id);
    setStack([]);
    setTab("home");
    setStep(0);
    await save(profiles.filter((other) => other.id !== item.id));
    await schedule().catch(() => {});
  }

  const hold = (got) => { handed = got; setIncoming(got); };
  // Files and text shared from other apps wait until Harbor is unlocked.
  useEffect(() => {
    const take = () => Native?.shared?.().then((got) => got && (got.files.length || got.text || got.failed) && hold(got)).catch(() => {});
    take();
    const sub = Native?.addListener?.("shared", take);
    return () => sub?.remove();
  }, []);
  useAlerts(profiles || [], choose, () => { setStack([]); setTab("home"); });

  const view = stack[stack.length - 1];
  const back = () => { onBack.current = null; setStack((all) => all.slice(0, -1)); };
  useEffect(() => {
    const sub = BackHandler.addEventListener("hardwareBackPress", () => {
      if (camera) setCamera(false);
      else if (view && onBack.current) onBack.current();
      else if (view) back();
      else if (tab !== "home" && !step) setTab("home");
      else return false;
      return true;
    });
    return () => sub.remove();
  }, [camera, view, tab, step]);

  if (!profiles) return <View style={{ flex: 1, backgroundColor: C.bg }} />;
  if (camera) return <Scanner edge={edge} onCode={scanned} close={() => setCamera(false)} />;
  const trusted = m?.role === "trusted";
  const x = {
    p, m, result, stale, profiles, results, edge, backup, busy, loading, trouble, log, trusted, nap, setNap, openClip: () => openClip(true), own: trusted && !!m.own, family: !!m?.family, say, refresh, send, choose, scan, openApp,
    name: p?.name || m?.host || "My laptop", status: !stale && manage?.id === p?.id ? manage?.data : null,
    open: (name, args) => setStack((all) => [...all, { name, args, key: all.length + name }]), go: (name, sheet = "") => { setStack([]); setTab(name); setStart(sheet); },
    change: (part) => save(profiles.map((item) => (item.id === p.id ? { ...item, ...part } : item))), forget: drop,
    sent: (name, to) => setLog((all) => [{ name, to }, ...all].slice(0, 5)),
    pull: <RefreshControl refreshing={false} tintColor={C.mint} progressViewOffset={edge.top} onRefresh={() => { refresh(); load(); }} />,
  };
  if (!p || step)
    return (
      <View style={{ flex: 1, backgroundColor: C.bg }}>
        <Welcome x={x} step={p ? step : 0} connecting={connecting} scan={scan} next={() => setStep(2)} finish={(where) => { setStep(0); setTab(where); }} />
        <Toast text={text} bottom={edge.bottom + 20} />
      </View>
    );
  const Full = { files: FilesScreen, settings: Settings, servers: Servers, auto: Automation, activity: Activity, saving: SavingScreen, shelf: ShelfScreen, remote: RemoteScreen, slides: SlidesScreen }[view?.name];
  return (
    <Said.Provider value={text}>
    <View style={{ flex: 1, backgroundColor: C.bg }}>
      <View key={p.id + (view?.key || tab)} style={{ flex: 1 }}>
        {Full ? <Full x={x} back={back} onBack={onBack} args={view.args} /> : tab === "home" ? <Home x={x} /> : tab === "photos" ? <PhotosTab x={x} /> : tab === "share" ? <ShareTab x={x} start={start} started={() => setStart("")} /> : <ControlTab x={x} />}
      </View>
      {(Full || tab !== "home") && <Shade edge={edge} />}
      {!Full && (
        <View accessibilityRole="tablist" style={{ flexDirection: "row", backgroundColor: C.bar, borderTopWidth: 1, borderTopColor: "#1d353a", paddingTop: 8, paddingHorizontal: 8, paddingBottom: Math.max(edge.bottom, 8) }}>
          {TABS.map(([key, icon, label]) => (
            <Pressable key={key} accessibilityRole="tab" accessibilityLabel={label} accessibilityState={{ selected: tab === key }} onPress={() => { setTab(key); if (key === "control" || key === "home") load(); }} style={{ flex: 1, minHeight: 52, alignItems: "center", gap: 2 }}>
              <View key={String(tab === key)} style={{ width: 58, height: 30, borderRadius: 15, overflow: "hidden", alignItems: "center", justifyContent: "center", backgroundColor: tab === key ? C.mint : "transparent" }}><Icon name={icon} size={22} color={tab === key ? C.deep : C.mute} /></View>
              <Txt b size={12.5} maxFontSizeMultiplier={1.2} color={tab === key ? C.ink : C.mute}>{label}</Txt>
            </Pressable>
          ))}
        </View>
      )}
      {!!app && <AppSheet x={x} name={app} close={() => openApp("")} />}
      {clip && <ClipSheet x={x} close={() => openClip(false)} />}
      {incoming && (incoming.text ? <TextSheet x={x} given={incoming.text} close={() => hold(null)} /> : <SendSheet key={incoming.files[0]?.uri} x={x} given={incoming} close={() => hold(null)} />)}
      <Toast text={text} bottom={edge.bottom + (Full ? 16 : 78)} />
    </View>
    </Said.Provider>
  );
}

function Root() {
  const [ready, failed] = useFonts(art);
  if (!ready && !failed) return <View style={{ flex: 1, backgroundColor: C.bg }} />;
  return (
    <>
      <StatusBar barStyle="light-content" translucent backgroundColor="transparent" />
      <Lock><App /></Lock>
    </>
  );
}
registerRootComponent(Root);
