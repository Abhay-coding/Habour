import React, { useEffect, useRef, useState } from "react";
import { AppState, Pressable, Text, View, Share } from "react-native";
import * as Store from "expo-secure-store";
import * as Files from "expo-file-system/legacy";
import * as Photos from "expo-media-library";
import { headers, request, upload, schedule } from "./uploads";
import * as Sharing from "expo-sharing";

export function Cloud({ profile: p, metric, offline, button, text }) {
  const [inbox, setInbox] = useState([]),
    [message, show] = useState(""),
    [policy, setPolicy] = useState(null);
  const generation = useRef(0);
  const trusted = metric?.role === "trusted";
  const key = "camera." + p.id;
  async function receive(item) {
    const file =
      Files.cacheDirectory +
      item.id +
      "-" +
      item.name.replace(/[^a-z0-9._-]/gi, "_").slice(-80);
    try {
      const transfer = Files.createDownloadResumable(
        p.url + "/api/v1/inbox/" + item.id,
        file,
        { headers: await headers(p) },
        (s) =>
          show("Received " + Math.floor(s.totalBytesWritten / 1048576) + " MB"),
      );
      const result = await transfer.downloadAsync();
      if (result?.status !== 200)
        throw Error("This transfer expired or was revoked.");
      await Sharing.shareAsync(file);
      show("");
    } catch (e) {
      show(e.message);
    } finally {
      await Files.deleteAsync(file, { idempotent: true }).catch(() => {});
    }
  }
  useEffect(() => {
    Store.getItemAsync("progress." + p.id)
      .then((msg) => {
        if (msg) show("Background · " + msg);
      })
      .catch(() => {});
    Store.getItemAsync(key)
      .then((v) =>
        setPolicy(
          JSON.parse(v || '{"wifi":true,"charging":true,"enabled":false}'),
        ),
      )
      .catch(() => show("Cannot read upload settings"));
  }, [key]);
  useEffect(() => {
    if (!trusted || !policy?.enabled || offline) return;
    const id = ++generation.current;
    const resume = () =>
      upload(p, policy, show, () => id === generation.current);
    resume();
    const listener = AppState.addEventListener("change", (state) => {
      if (state === "active") resume();
    });
    return () => {
      generation.current++;
      listener.remove();
    };
  }, [policy, trusted, offline, p.id]);
  async function toggle(field) {
    try {
      if (
        field === "enabled" &&
        !policy.enabled &&
        !(await Photos.requestPermissionsAsync(false, ["photo", "video"]))
          .granted
      )
        throw Error("Photo permission required");
      const next = { ...policy, [field]: !policy[field] };
      await Store.setItemAsync(key, JSON.stringify(next));
      try {
        await schedule();
      } catch {
        if (next.enabled && next.background) {
          next.background = false;
          await Store.setItemAsync(key, JSON.stringify(next));
          setPolicy(next);
          throw Error(
            "Background scheduling unavailable. Foreground uploads still work.",
          );
        }
      }
      setPolicy(next);
      show("");
    } catch (e) {
      show(e.message);
    }
  }
  if (offline) return null;
  return (
    <View>
      {button("Receive text", async () => {
        try {
          const result = await request(p, "clipboard", {});
          if (result.text) await Share.share({ message: result.text });
          else show("No text waiting");
        } catch (e) {
          show(e.message);
        }
      })}
      {button("Check inbox", async () => {
        try {
          const items = await request(p, "links");
          setInbox(items);
          show(items.length ? "" : "No incoming files");
        } catch (e) {
          show(e.message);
        }
      })}
      {inbox.map((item) => (
        <Pressable key={item.id} onPress={() => receive(item)}>
          <Text style={text}>Download · {item.name}</Text>
        </Pressable>
      ))}
      {trusted && policy && (
        <>
          <Text style={text}>
            Camera uploads copy accessible photos and videos to this server
            while this screen is open. You can also allow checks when the system
            schedules background work. Originals stay on your phone.
          </Text>
          {button(
            policy.enabled ? "Pause camera uploads" : "Enable camera uploads",
            () => toggle("enabled"),
          )}
          {policy.enabled &&
            button(
              "Background uploads · " + (policy.background ? "On" : "Off"),
              () => toggle("background"),
            )}
          {button("Wi-Fi only · " + (policy.wifi ? "On" : "Off"), () =>
            toggle("wifi"),
          )}
          {button("Charging only · " + (policy.charging ? "On" : "Off"), () =>
            toggle("charging"),
          )}
          {policy.enabled &&
            button("Check camera roll", () => {
              const id = generation.current;
              return upload(p, policy, show, () => id === generation.current);
            })}
        </>
      )}
      {!!message && <Text style={text}>{message}</Text>}
    </View>
  );
}
