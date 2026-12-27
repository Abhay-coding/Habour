import React, { useState, useEffect } from "react";
import { Alert, AppState, Image, Platform, View } from "react-native";
import * as Store from "expo-secure-store";
import * as Auth from "expo-local-authentication";
import * as N from "expo-notifications";
import Constants from "expo-constants";
import { base, lost } from "./link";
import { Button, C, Note, Txt } from "./ui";

N.setNotificationHandler({
  handleNotification: async () => ({
    shouldShowBanner: true,
    shouldShowList: true,
    shouldPlaySound: false,
    shouldSetBadge: false,
  }),
});

// Reads each server again right before acting. Nothing is stored or retried later.
export async function pauseEverywhere(profiles) {
  const failed = [];
  await Promise.all(
    profiles.map(async (p) => {
      try {
        const fresh = await control(p);
        await control(p, {
          op: "autonomy",
          action: "pause",
          enabled: true,
          host: fresh.host,
          ticket: fresh.ticket,
        });
      } catch {
        failed.push(p.name || p.url);
      }
    }),
  );
  return failed;
}

// Choosing a file or answering Android's own question covers Harbor for a moment.
// That is not leaving the app, so it stays open for up to three minutes.
let covered = 0;
export async function outside(job) {
  covered = Date.now();
  try {
    return await job();
  } finally {
    setTimeout(() => { covered = 0; }, 1500);
  }
}
export function Lock({ children }) {
  const [open, set] = useState(false), [message, note] = useState("");
  async function unlock() {
    note("");
    try {
      const { success } = await Auth.authenticateAsync({
        promptMessage: "Unlock Harbor",
        disableDeviceFallback: false,
        fallbackLabel: "Use passcode",
      });
      if (success) set(true);
    } catch {
      note("Set a screen lock in your phone’s settings first. Harbor uses it to keep your server private.");
    }
  }
  useEffect(() => {
    (async () => {
      if ((await Auth.getEnrolledLevelAsync().catch(() => 1)) === 0)
        note("Set a screen lock in your phone’s settings first. Harbor uses it to keep your server private.");
      else unlock();
    })();
    let left = 0;
    const sub = AppState.addEventListener("change", (next) => {
      if (next === "background") {
        left = Date.now();
        if (!covered) set(false);
      } else if (next === "active" && left && Date.now() - left > 180000) set(false);
    });
    return () => sub.remove();
  }, []);
  return open ? children : (
    <View style={{ flex: 1, backgroundColor: C.bg, justifyContent: "center", alignItems: "center", gap: 18, padding: 32 }}>
      <Image source={require("./icon-foreground.png")} style={{ width: 150, height: 150 }} />
      <Txt b size={26}>Harbor is locked</Txt>
      {!!message && <Note style={{ textAlign: "center", fontSize: 15, lineHeight: 22 }}>{message}</Note>}
      <Button label="Unlock Harbor" icon="fingerprint" onPress={unlock} style={{ alignSelf: "stretch" }} />
    </View>
  );
}
export async function control(p, data) {
  const key = await Store.getItemAsync(p.id);
  if (!key) throw Error("Pair again");
  const address = await base(p);
  const cancel = new AbortController(),
    timer = setTimeout(() => cancel.abort(), 20000);
  try {
    const response = await fetch(address + "/api/v1/manage", {
      method: data ? "POST" : "GET",
      headers: {
        Authorization: "Bearer " + key,
        "Content-Type": "application/json",
        "X-Harbor": "1",
      },
      body: data ? JSON.stringify(data) : undefined,
      signal: cancel.signal,
    });
    const result = await response.json();
    if (!response.ok) throw Error(result.error || "Access denied");
    return result;
  } catch (e) {
    if (e.name === "AbortError" || e instanceof TypeError) lost(p);
    throw e;
  } finally {
    clearTimeout(timer);
  }
}
export function useAlerts(profiles, select, focus) {
  useEffect(() => {
    let mounted = true;
    async function receive(response) {
      if (!mounted || !response) return;
      const data = response.notification.request.content.data;
      const p = profiles.find((item) => item.id === data.profile);
      if (!p) return;
      if (response.actionIdentifier === "ack") {
        try {
          const meta = await control(p);
          await control(p, {
            op: "ack",
            host: meta.host,
            incident: data.incident,
          });
        } catch {
          Alert.alert("Could not acknowledge alert");
        }
      }
      select(p.id);
      focus(data.incident);
      await N.clearLastNotificationResponseAsync();
    }
    N.getLastNotificationResponseAsync().then(receive);
    const sub = N.addNotificationResponseReceivedListener(receive);
    return () => {
      mounted = false;
      sub.remove();
    };
  }, [profiles]);
}
export async function pushToken() {
  const projectId =
    Constants.expoConfig?.extra?.eas?.projectId ||
    Constants.easConfig?.projectId;
  if (!projectId)
    throw Error("This version of the app cannot receive server alerts yet. Offline alerts still work.");
  if (Platform.OS === "android")
    await N.setNotificationChannelAsync("default", {
      name: "Server alerts",
      importance: N.AndroidImportance.HIGH,
      lockscreenVisibility: N.AndroidNotificationVisibility.PRIVATE,
    });
  if (!(await outside(() => N.requestPermissionsAsync())).granted)
    throw Error("Allow notifications for Harbor in your phone’s settings first.");
  await N.setNotificationCategoryAsync("incident", [
    {
      identifier: "ack",
      buttonTitle: "Acknowledge",
      options: { opensAppToForeground: true, isAuthenticationRequired: true },
    },
  ]);
  return (await N.getExpoPushTokenAsync({ projectId })).data;
}

// Reads the server again right before each change, and proves it is still the same one.
export async function act(p, m, op, target, extra = {}) {
  const fresh = await control(p);
  if (fresh.host !== m.server_id) throw Error("This is a different server now. Pair it again.");
  return control(p, { op, id: target?.id, host: m.server_id, ticket: fresh.ticket, ...extra });
}
