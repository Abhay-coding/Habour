import React, { useState, useEffect, useRef } from "react";
import {
  SafeAreaView,
  ScrollView,
  Text,
  View,
  Pressable,
  RefreshControl,
  Alert,
  Platform,
  StyleSheet,
  StatusBar,
  Linking,
} from "react-native";
import { registerRootComponent } from "expo";
import { CameraView, useCameraPermissions } from "expo-camera";
import * as Store from "expo-secure-store";
import { Lock, Controls, pauseEverywhere, useAlerts } from "./controls";
import { schedule } from "./uploads";
import { Cloud } from "./cloud";
import { base, begin, distrust, forget, learn, lost, place } from "./link";
import { publish } from "./widgets";
import { enableOutages, observe, scheduleOutages } from "./outages";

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
const { current, ordered, status } = require("./status");
const { parse, exchange } = require("./pairing");
const { AWAY } = require("./route");
// Links can arrive while the app is locked and this screen is not mounted.
let latest = null, handled = null;
Linking.addEventListener("url", ({ url }) => { latest = url; });

function Overview({ profiles, results, refresh, button }) {
  const online = profiles.filter((p) => current(results[p.id]));
  const total = (key) =>
    online.reduce((sum, p) => sum + (results[p.id].m.attention?.[key] || 0), 0);
  const free = online.reduce((sum, p) => sum + results[p.id].m.capacity - results[p.id].m.taken, 0);
  const running = online.filter((p) => {
    const a = results[p.id].m.attention;
    return a && !a.paused;
  });
  return (
    <View style={s.card}>
      <Text style={online.length === profiles.length ? s.green : s.warn}>
        {online.length} of {profiles.length} online
      </Text>
      <Text style={s.text}>
        {total("alerts")} open alerts · {total("pending")} waiting for you
        {"\n"}{Math.round(free / 1073741824)} GB free in total
      </Text>
      {running.length > 0 &&
        button("Pause automation on " + (running.length === 1 ? "this server" : running.length + " servers"), () =>
          Alert.alert(
            "Pause all automation?",
            running.map((p) => p.name || p.url).join("\n") + "\nAlerts keep working.",
            [
              { text: "Cancel", style: "cancel" },
              {
                text: "Pause",
                style: "destructive",
                onPress: async () => {
                  const failed = await pauseEverywhere(running);
                  Alert.alert(
                    failed.length ? "Not paused everywhere" : "Automation paused",
                    failed.length ? "Could not confirm:\n" + failed.join("\n") : "Resume it on each server.",
                  );
                  refresh();
                },
              },
            ],
          ),
        )}
    </View>
  );
}
function App() {
  const [profiles, setProfiles] = useState([]),
    [results, setResults] = useState({});
  const [camera, setCamera] = useState(false),
    [permission, ask] = useCameraPermissions();
  const [loading, setLoading] = useState(false),
    [selected, select] = useState(null);
  const lock = useRef(false);
  const [focus, setFocus] = useState("");
  useAlerts(profiles, select, setFocus);
  useEffect(() => {
    Store.getItemAsync("hosts")
      .then((v) => setProfiles(JSON.parse(v || "[]")))
      .catch(() => Alert.alert("Cannot read profiles"));
  }, []);
  async function save(next) {
    await Store.setItemAsync("hosts", JSON.stringify(next));
    setProfiles(next);
    scheduleOutages().catch(() => {
      if (next.some((p) => p.outages))
        Alert.alert(
          "Background checks unavailable",
          "Connection alerts still work while Harbor is open.",
        );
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
    refresh();
    const timer = setInterval(refresh, 15000);
    return () => clearInterval(timer);
  }, [profiles]);
  async function connect(found) {
    try {
      if (found.pin) await begin(found);
      const { path, body } = exchange(found, Platform.OS + " phone");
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
      for (const p of saved.filter(same)) {
        await forget(p, found.where);
        await Store.deleteItemAsync(p.id);
        await Store.deleteItemAsync("reach." + p.id);
      }
    } catch (e) {
      if (found.pin) distrust(found);
      Alert.alert(
        "Pairing failed",
        found.pin
          ? (/reach|Wi-Fi/.test(e.message) ? e.message : "Scan a new code from Devices → Pair phone on your server.")
          : "Check that Tailscale is on, then scan a new code from Devices → Pair phone on your server.",
      );
    }
  }
  function scanned({ data }) {
    if (lock.current) return;
    lock.current = true;
    setCamera(false);
    try {
      connect(parse(data));
    } catch {
      Alert.alert("Not a Harbor code", "Open Devices → Pair phone on your server and scan that code.");
    }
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
  const button = (label, fn) => (
    <Pressable onPress={fn} style={s.btn}>
      <Text style={s.green}>{label}</Text>
    </Pressable>
  );
  return (
    <SafeAreaView style={s.screen}>
      <StatusBar barStyle="light-content" />
      <ScrollView
        contentContainerStyle={{ padding: 22 }}
        refreshControl={
          <RefreshControl
            refreshing={loading}
            onRefresh={refresh}
            tintColor="#6ce2bb"
          />
        }
      >
        <Text style={s.title}>Harbor</Text>
        <Text style={s.text}>Your servers</Text>
        {camera ? (
          <>
            <CameraView
              style={{ height: 340 }}
              barcodeScannerSettings={{ barcodeTypes: ["qr"] }}
              onBarcodeScanned={scanned}
            />
            {button("Cancel", () => setCamera(false))}
          </>
        ) : (
          <>
            {profiles.length === 0 && (
              <Text style={s.text}>
                Open Devices → Pair phone on your server, then scan its code.
              </Text>
            )}
            {profiles.length > 0 && (
              <Overview profiles={profiles} results={results} refresh={refresh} button={button} />
            )}
            {ordered(profiles, results).map(({ profile: p, rank, label }) => {
                const result = results[p.id];
                const { m, time } = result || {};
                const stale = !current(result);
                return (
                  <View key={p.id} style={s.card}>
                    <Pressable
                      accessibilityRole="button"
                      accessibilityState={{ expanded: selected === p.id }}
                      accessibilityHint="Show or hide this server’s details and available actions"
                      onPress={() => select(selected === p.id ? null : p.id)}
                    >
                      <Text style={rank === 4 ? s.green : s.warn}>
                        {label}
                        {!stale && m?.attention?.paused ? " · Automation paused" : ""}
                        {!stale && m?.attention?.pending ? " · " + m.attention.pending + " waiting" : ""}
                      </Text>
                      <Text style={s.title}>{p.name || m?.host || p.url}</Text>
                      <Text style={s.address} numberOfLines={1}>{place(p)}</Text>
                      {stale && m && <Text style={s.warn}>Saved readings · Controls unavailable</Text>}
                      {m && (
                        <>
                          <Text style={s.text}>
                            CPU {m.cpu}% RAM {m.ram}% Disk {m.disk}%
                            {m.gpu == null ? "" : " GPU " + m.gpu + "%"}
                          </Text>
                          <Text style={s.text}>
                            Last seen {new Date(time).toLocaleString()}
                          </Text>
                        </>
                      )}
                    </Pressable>
                    {selected === p.id && (
                      <>
                        {m && (
                          <>
                            <Text style={s.text}>
                              {Math.floor(m.uptime / 3600)} h uptime ·{" "}
                              {Math.round((m.capacity - m.taken) / 1073741824)}{" "}
                              GB free · {m.temp ? m.temp + "°C" : "No sensor"}
                            </Text>
                            <Text style={s.text}>
                              Backup · {m.backup?.status || "Not configured"}
                              {m.backup?.verified
                                ? " · Last verified " +
                                  new Date(
                                    m.backup.verified * 1000,
                                  ).toLocaleString()
                                : ""}
                            </Text>
                            {m.services.map((x) => (
                              <Text style={s.text} key={x.name}>
                                {x.name} · {x.status}
                              </Text>
                            ))}
                          </>
                        )}
                        <Cloud
                          key={p.id}
                          profile={p}
                          metric={m}
                          button={button}
                          text={s.text}
                          offline={
                            stale
                          }
                        />
                        <Controls
                          key={"controls-" + p.id}
                          profile={p}
                          metric={m}
                          stale={stale}
                          focus={focus}
                          save={(next) =>
                            save(
                              profiles.map((item) =>
                                item.id === p.id ? next : item,
                              ),
                            )
                          }
                        />
                        {button(
                          p.outages
                            ? "Disable connection alerts"
                            : "Enable connection alerts",
                          async () => {
                            try {
                              if (!p.outages) await enableOutages();
                              await Store.deleteItemAsync("reach." + p.id);
                              await save(
                                profiles.map((x) =>
                                  x.id === p.id
                                    ? { ...x, outages: !p.outages }
                                    : x,
                                ),
                              );
                            } catch (err) {
                              Alert.alert("Connection alerts", err.message);
                            }
                          },
                        )}
                        {p.outages && (
                          <Text style={s.text}>
                            Alerts after repeated misses. Background timing
                            depends on your phone.
                            {p.quiet ? " Muted 22:00–07:00 phone time." : ""}
                          </Text>
                        )}
                        {button("Forget server", async () => {
                          await forget(p);
                          await Store.deleteItemAsync("reach." + p.id);
                          await Store.deleteItemAsync("camera." + p.id);
                          await Store.deleteItemAsync(p.id);
                          await Store.deleteItemAsync("cursor." + p.id);
                          await Store.deleteItemAsync("progress." + p.id);
                          await save(profiles.filter((a) => a.id !== p.id));
                          await schedule().catch(() => {});
                        })}
                      </>
                    )}
                  </View>
                );
              })}
            {button("Pair another server", async () => {
              if (permission?.granted || (await ask()).granted) {
                lock.current = false;
                setCamera(true);
              } else Alert.alert("Camera permission required");
            })}
          </>
        )}
      </ScrollView>
    </SafeAreaView>
  );
}
const s = StyleSheet.create({
  screen: { backgroundColor: "#101315", flex: 1, paddingTop: 32 },
  title: { fontSize: 28, fontWeight: "700", color: "#fff" },
  text: { color: "#c4cdcf", marginVertical: 8, fontSize: 16 },
  green: { color: "#6ce2bb", fontWeight: "700" },
  address: { fontSize: 14, marginVertical: 6, color: "#a3b0b7" },
  warn: { color: "#ffd595", fontWeight: "600" },
  card: {
    backgroundColor: "#191e21",
    padding: 20,
    borderRadius: 16,
    marginVertical: 10,
  },
  btn: {
    padding: 16,
    backgroundColor: "#203a34",
    borderRadius: 12,
    marginTop: 18,
  },
});
registerRootComponent(() => (
  <Lock>
    <App />
  </Lock>
));
