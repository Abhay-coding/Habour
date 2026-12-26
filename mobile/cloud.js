import React, { useEffect, useRef, useState } from "react";
import { Alert, AppState, Pressable, Text, TextInput, View, Share, PermissionsAndroid, Platform } from "react-native";
import * as Store from "expo-secure-store";
import { File } from "expo-file-system";
import * as Files from "expo-file-system/legacy";
import * as Photos from "expo-media-library";
import { headers, request, upload, schedule } from "./uploads";
import { download } from "./link";
import * as Sharing from "expo-sharing";

// Backups turned on in an older version still need the photo location permission.
// The question itself locks the app, so ask once and only when it is missing.
// Android counts photo access as complete without it, so check it by name.
let asked = false;
async function allowPhotos() {
  if (asked || Platform.OS !== "android" || Platform.Version < 29) return;
  const kind = PermissionsAndroid.PERMISSIONS.ACCESS_MEDIA_LOCATION;
  if (await PermissionsAndroid.check(kind)) return;
  asked = true;
  await PermissionsAndroid.request(kind);
}

export function Cloud({ profile: p, metric, offline, button, text }) {
  const [inbox, setInbox] = useState([]),
    [message, show] = useState(""),
    [policy, setPolicy] = useState(null);
  const [peers, setPeers] = useState([]), [note, setNote] = useState("");
  async function peerAction(data) {
    try {
      const response = await request(p, "transfers", data);
      if (!data) {
        setPeers(response);
        show(response.length ? "Choose a receiving phone." : "Ask the other phone to allow transfers first.");
      } else if ("receive" in data) {
        show(data.receive ? "Receiving for five minutes. Use Check inbox or Receive text." : "New transfers disabled.");
      } else {
        setPeers([]);
        if (data.text) setNote("");
        show(data.text ? "Text available for two minutes." : "File available in the other inbox for ten minutes.");
      }
    } catch (e) { show(e.message); }
  }
  async function sendTo(peer) {
    try {
      const data = { device: peer.id };
      if (note.trim()) data.text = note;
      else {
        const picked = await File.pickFileAsync();
        const file = Array.isArray(picked) ? picked[0] : picked;
        if (!file) return;
        if (!file.size || file.size > 8 * 1024 * 1024) throw Error("Select a nonempty file up to 8 MB.");
        data.name = file.name;
        data.file = await file.base64();
      }
      Alert.alert("Send to " + peer.name + " · " + peer.id.slice(-6) + "?",
        (data.name || "Typed text") + " will pass through " + (p.name || p.url) + ".",
        [{text:"Cancel", style:"cancel"}, {text:"Send", onPress:() => peerAction(data)}]);
    } catch (e) { show(e.message); }
  }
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
      const status = await download(
        p,
        "/api/v1/inbox/" + item.id,
        file,
        await headers(p),
        (bytes) => show("Received " + Math.floor(bytes / 1048576) + " MB"),
      );
      if (status !== 200)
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
    allowPhotos()
      .catch(() => {})
      .then(() => id === generation.current && resume());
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
      {trusted && <View>
        <Text style={text}>Trusted phones · Files pass through this server for ten minutes. Text expires in two minutes.</Text>
        {button("Allow transfers for 5 minutes", () => peerAction({receive:true}))}
        {button("Stop receiving", () => peerAction({receive:false}))}
        {button("Find receiving phones", () => peerAction())}
        {peers.length > 0 && <TextInput
          style={[text, {borderWidth:1, borderColor:"#82928f", padding:12}]}
          accessibilityLabel="Text to send" placeholder="Type text or leave blank for a file"
          placeholderTextColor="#879995" maxLength={4096} value={note} onChangeText={setNote}
          autoCorrect={false} autoCapitalize="none" />}
        {peers.map(peer => <View key={peer.id}>
          {button((note.trim() ? "Send text to " : "Choose file for ") + peer.name + " · " + peer.id.slice(-6), () => sendTo(peer))}
        </View>)}
      </View>}
      {!!message && <Text accessibilityLiveRegion="polite" style={text}>{message}</Text>}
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
    </View>
  );
}
