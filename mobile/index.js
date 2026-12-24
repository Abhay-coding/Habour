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
} from "react-native";
import { registerRootComponent } from "expo";
import { CameraView, useCameraPermissions } from "expo-camera";
import * as Store from "expo-secure-store";
import { Lock, Controls, pauseEverywhere, useAlerts } from "./controls";
import { schedule } from "./uploads";
import { Cloud } from "./cloud";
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
          const m = await request(p.url + "/api/v1/metrics", {
            headers: { Authorization: "Bearer " + key },
          });
          if (status({ m, time: Date.now() }).rank === 4)
            healthy++;
          setResults((old) => ({ ...old, [p.id]: { m, time: Date.now() } }));
          observe(p, true).catch(() => {});
        } catch (e) {
          if (e.message !== "Pair again") observe(p, false).catch(() => {});
          setResults((old) => ({
            ...old,
            [p.id]: {
              ...old[p.id],
              error: e.message === "Pair again" ? e.message : "Unreachable",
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
  async function scanned({ data }) {
    if (lock.current) return;
    lock.current = true;
    setCamera(false);
    try {
      const { url, code } = JSON.parse(data);
      if (
        !/^https:\/\/[a-z0-9.-]+(:[0-9]+)?$/i.test(url) ||
        typeof code !== "string"
      )
        throw Error("Invalid pairing code");
      const { token } = await request(url + "/api/v1/pair", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Harbor": "1" },
        body: JSON.stringify({ code, name: Platform.OS + " phone" }),
      });
      const id = "server" + Date.now();
      await Store.setItemAsync(id, token, {
        keychainAccessible: Store.WHEN_UNLOCKED_THIS_DEVICE_ONLY,
      });
      await save([...profiles.filter((p) => p.url !== url), { url, id }]);
      for (const p of profiles.filter((p) => p.url === url)) {
        await Store.deleteItemAsync(p.id);
        await Store.deleteItemAsync("reach." + p.id);
      }
    } catch (e) {
      Alert.alert(
        "Pairing failed",
        "Check HTTPS connectivity and scan a fresh code.",
      );
    }
  }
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
                Open Devices → Pair phone on your server to connect.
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
                      <Text style={s.address} numberOfLines={1}>{p.url}</Text>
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
