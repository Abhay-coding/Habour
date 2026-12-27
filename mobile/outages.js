import * as N from "expo-notifications";
import * as Store from "expo-secure-store";
import * as Tasks from "expo-task-manager";
import * as Background from "expo-background-task";
import * as Network from "expo-network";
import { Platform } from "react-native";
import { ask } from "./background";
import { base, lost } from "./link";

const { verdict, connectionMessage } = require("./reachability");
const { AWAY } = require("./route");

async function secondCheck(url) {
  if (!url) return "unknown";
  try {
    const { ok, value } = await ask(
      url,
      { credentials: "omit", headers: { "Cache-Control": "no-cache" } },
      6000,
    );
    return ok ? verdict(value, Date.now()) : "unknown";
  } catch {
    return "unknown";
  }
}

const task = "harbor-reachability";
const running = new Set();
const profiles = async () =>
  JSON.parse((await Store.getItemAsync("hosts")) || "[]").filter(
    (p) => p.outages,
  );

export async function enableOutages() {
  if (Platform.OS === "android")
    await N.setNotificationChannelAsync("harbor-access", {
      name: "Connection alerts",
      importance: N.AndroidImportance.DEFAULT,
      lockscreenVisibility: N.AndroidNotificationVisibility.PRIVATE,
    });
  if (!(await N.requestPermissionsAsync()).granted)
    throw Error("Allow notifications in phone settings first.");
}

export async function scheduleOutages() {
  const registered = await Tasks.isTaskRegisteredAsync(task);
  if ((await profiles()).length) {
    if (!registered)
      await Background.registerTaskAsync(task, { minimumInterval: 15 });
  } else if (registered) await Background.unregisterTaskAsync(task);
}

export async function observe(p, online, now = Date.now()) {
  // A laptop that this phone put to sleep is not an outage. It counts again once it is back.
  const rest = JSON.parse((await Store.getItemAsync("nap." + p.id)) || "{}");
  if (rest.at && !online) return;
  if (rest.at && now - rest.at > 150000)
    await Store.setItemAsync("nap." + p.id, JSON.stringify({ ...rest, at: 0 }));
  if (!p.outages || running.has(p.id)) return;
  running.add(p.id);
  try {
    const key = "reach." + p.id;
    if (!online && !(await Network.getNetworkStateAsync()).isConnected) return;
    const current = (await profiles()).find(
      (x) => x.id === p.id && x.url === p.url,
    );
    if (!current) return;
    const state = JSON.parse((await Store.getItemAsync(key)) || "{}");
    if (!online && state.last && now - state.last < 10000) return;
    const hour = new Date(now).getHours();
    const quiet = current.quiet && (hour >= 22 || hour < 7);
    const failures = online ? 0 : (state.failures || 0) + 1;
    const first = online ? 0 : state.first || now;
    const down = failures >= 3 && now - first >= 30000;
    let notified = !!state.notified;
    if (!quiet && ((online && notified) || (down && !notified))) {
      const result = online ? null : await secondCheck(current.observer);
      if (!(await profiles()).some(x => x.id === p.id && x.url === p.url)) return;
      await N.scheduleNotificationAsync({
        content: {
          title: "Harbor",
          body: online
            ? "Your phone can reach the server again."
            : connectionMessage(result, Boolean(p.pin)),
          data: { profile: p.id, incident: "network" },
        },
        trigger:
          Platform.OS === "android" ? { channelId: "harbor-access" } : null,
      });
      notified = !online;
    }
    if (online) {
      if (state.last) await Store.deleteItemAsync(key);
    } else {
      await Store.setItemAsync(
        key,
        JSON.stringify({ failures, first, last: now, notified }),
      );
    }
  } finally {
    running.delete(p.id);
  }
}

Tasks.defineTask(task, async () => {
  try {
    await Promise.all(
      (await profiles()).map(async (p) => {
        let online = false;
        try {
          // Servers paired over Wi-Fi answer nobody without a key.
          const options = p.pin
            ? { headers: { Authorization: "Bearer " + (await Store.getItemAsync(p.id)) } }
            : {};
          const { ok, value } = await ask((await base(p)) + "/api/v1/status", options, 8000);
          online = ok ? typeof value.setup === "boolean" : Boolean(p.pin && value.error);
        } catch (e) {
          // Being out of the house is not an outage.
          if (e.message === AWAY) return;
          lost(p);
          // The phone may have lost its private route while still on Wi-Fi.
        }
        await observe(p, online);
      }),
    );
    return Background.BackgroundTaskResult.Success;
  } catch {
    return Background.BackgroundTaskResult.Failed;
  }
});
