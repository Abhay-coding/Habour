import React, { useEffect, useRef, useState } from "react";
import { AppState, Pressable, Text, View, Share } from "react-native";
import * as Store from "expo-secure-store";
import * as Files from "expo-file-system/legacy";
import * as Photos from "expo-media-library";
import * as Battery from "expo-battery";
import * as Network from "expo-network";
import * as Sharing from "expo-sharing";

export function Cloud({ profile: p, metric, offline, button, text }) {
  const [inbox, setInbox] = useState([]),
    [message, show] = useState(""),
    [policy, setPolicy] = useState(null);
  const busy = useRef(false),
    generation = useRef(0);
  const trusted = metric?.role === "trusted";
  const key = "camera." + p.id;
  async function headers() {
    return {
      Authorization: "Bearer " + (await Store.getItemAsync(p.id)),
      "X-Harbor": "1",
      "Content-Type": "application/json",
    };
  }
  async function request(route, data) {
    const response = await fetch(p.url + "/api/v1/" + route, {
      headers: await headers(),
      method: data ? "POST" : "GET",
      body: data ? JSON.stringify(data) : undefined,
    });
    const value = await response.json();
    if (!response.ok) throw Error(value.error || "Transfer unavailable");
    return value;
  }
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
        { headers: await headers() },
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
  async function allowed(id) {
    if (id !== generation.current || AppState.currentState !== "active")
      throw Error("Uploads paused");
    if (
      policy.wifi &&
      (await Network.getNetworkStateAsync()).type !==
        Network.NetworkStateType.WIFI
    )
      throw Error("Waiting for Wi-Fi");
    if (
      policy.charging &&
      ![Battery.BatteryState.CHARGING, Battery.BatteryState.FULL].includes(
        await Battery.getBatteryStateAsync(),
      )
    )
      throw Error("Waiting for charging");
  }
  async function upload(id) {
    if (busy.current) return;
    busy.current = true;
    try {
      if (
        !(await Photos.getPermissionsAsync(false, ["photo", "video"])).granted
      )
        throw Error("Allow photo access to continue");
      let after,
        count = 0,
        skipped = 0;
      do {
        await allowed(id);
        const page = await Photos.getAssetsAsync({
          mediaType: ["photo", "video"],
          first: 30,
          after,
        });
        for (const asset of page.assets) {
          await allowed(id);
          if (
            !/\.(jpe?g|png|gif|webp|heic|heif|mov|mp4|m4v|webm|3gp|dng|avif)$/i.test(
              asset.filename,
            )
          ) {
            skipped++;
            continue;
          }
          const details = await Photos.getAssetInfoAsync(asset, {
            shouldDownloadFromNetwork: false,
          });
          const uri = details.localUri || asset.uri;
          if (!uri.startsWith("file://")) {
            skipped++;
            continue;
          }
          const info = await Files.getInfoAsync(uri, { md5: true });
          if (
            !info.exists ||
            !info.md5 ||
            !info.size ||
            info.size > 16 * 1024 ** 3
          ) {
            skipped++;
            continue;
          }
          const file = {
            name: asset.filename.replace(/[^a-z0-9._-]/gi, "_"),
            size: info.size,
            md5: info.md5,
          };
          let state = await request("camera", file);
          while (!state.complete) {
            await allowed(id);
            const chunk = await Files.readAsStringAsync(uri, {
              encoding: Files.EncodingType.Base64,
              position: state.offset,
              length: Math.min(524288, file.size - state.offset),
            });
            if (id !== generation.current) return;
            state = await request("camera", {
              ...file,
              chunk,
              offset: state.offset,
            });
            show(
              "Uploading · " +
                Math.floor((100 * state.offset) / file.size) +
                "% · " +
                count +
                " verified",
            );
          }
          count++;
        }
        after = page.hasNextPage ? page.endCursor : null;
      } while (after);
      show(count + " uploads verified · " + skipped + " skipped");
    } catch (e) {
      if (id === generation.current) show(e.message);
    } finally {
      busy.current = false;
    }
  }
  useEffect(() => {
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
    const resume = () => upload(id);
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
          const result = await request("clipboard", {});
          if (result.text) await Share.share({ message: result.text });
          else show("No text waiting");
        } catch (e) {
          show(e.message);
        }
      })}
      {button("Check inbox", async () => {
        try {
          const items = await request("links");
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
            while this screen is open. Originals stay on your phone.
          </Text>
          {button(
            policy.enabled ? "Pause camera uploads" : "Enable camera uploads",
            () => toggle("enabled"),
          )}
          {button("Wi-Fi only · " + (policy.wifi ? "On" : "Off"), () =>
            toggle("wifi"),
          )}
          {button("Charging only · " + (policy.charging ? "On" : "Off"), () =>
            toggle("charging"),
          )}
          {policy.enabled &&
            button("Check camera roll", () => upload(generation.current))}
        </>
      )}
      {!!message && <Text style={text}>{message}</Text>}
    </View>
  );
}
