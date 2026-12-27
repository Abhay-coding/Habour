// Keeps photo backup running while the app is open, whichever screen is showing.
import { useEffect, useRef, useState } from "react";
import { Alert, AppState, PermissionsAndroid, Platform } from "react-native";
import * as Store from "expo-secure-store";
import * as Photos from "expo-media-library";
import { outside } from "./controls";
import { recheck, request, schedule, upload } from "./uploads";

const FIRST = { enabled: false, background: true, wifi: true, charging: false };
const KINDS = ["photo", "video"];

// Backups turned on in an older version still need the photo location permission.
// Android counts photo access as complete without it, so check it by name.
let asked = false;
async function allowPlaces() {
  if (asked || Platform.OS !== "android" || Platform.Version < 29) return;
  const kind = PermissionsAndroid.PERMISSIONS.ACCESS_MEDIA_LOCATION;
  if (await PermissionsAndroid.check(kind)) return;
  asked = true;
  await outside(() => PermissionsAndroid.request(kind));
}

export function useBackup(p, m, stale) {
  const [policy, setPolicy] = useState(null), [now, setNow] = useState({}), [saved, setSaved] = useState(null), [mine, setMine] = useState(null);
  const run = useRef(0), key = p && "camera." + p.id, trusted = m?.role === "trusted";

  async function count() {
    if (!p || !trusted || stale) return;
    try {
      const { total } = await request(p, "photos", undefined, 15000);
      setSaved(total);
      // Shown while the laptop is off, so the count never drops to zero by mistake.
      Store.setItemAsync("count." + p.id, String(total)).catch(() => {});
    } catch {
      // Servers before 0.2.40 cannot count. Progress still shows.
    }
    try {
      const { granted } = await Photos.getPermissionsAsync(false, KINDS);
      if (granted) setMine((await Photos.getAssetsAsync({ first: 1, mediaType: KINDS })).totalCount);
    } catch {}
  }
  function begin(rules = policy) {
    const id = ++run.current;
    let last = 0;
    return upload(p, rules, (text, detail = {}) => {
      if (id !== run.current) return;
      // Many small photos would otherwise redraw the screen all the time.
      if (detail.part && detail.part < 1 && Date.now() - last < 400) return;
      last = Date.now();
      setNow({ text, ...detail });
      if (detail.done || detail.part === 1) count();
    }, () => id === run.current);
  }
  useEffect(() => {
    run.current++;
    setPolicy(null); setNow({}); setSaved(null);
    if (!p) return;
    let live = true;
    Store.getItemAsync("count." + p.id).then((v) => v && live && setSaved((n) => n ?? Number(v))).catch(() => {});
    Store.getItemAsync(key).then((v) => setPolicy(v ? JSON.parse(v) : FIRST)).catch(() => setPolicy(FIRST));
    return () => { live = false; };
  }, [p?.id]);
  useEffect(() => { count(); }, [p?.id, trusted, stale]);
  useEffect(() => {
    if (!trusted || !policy?.enabled || stale) return;
    let live = true;
    allowPlaces().catch(() => {}).then(() => live && begin());
    const sub = AppState.addEventListener("change", (state) => state === "active" && live && begin());
    // New photos, and waiting for Wi-Fi or a charger, are noticed without a restart.
    const timer = setInterval(() => live && begin(), 60000);
    return () => { live = false; run.current++; sub.remove(); clearInterval(timer); };
  }, [policy, trusted, stale, p?.id]);

  async function change(part) {
    const next = { ...policy, ...part };
    if (part.enabled) {
      const { granted, canAskAgain } = await outside(() => Photos.requestPermissionsAsync(false, KINDS));
      if (!granted) {
        Alert.alert("Harbor needs to see your photos", canAskAgain ? "Tap Start backup again and choose Allow all." : "Open your phone’s settings, choose Harbor, then allow photos and videos.");
        return false;
      }
    }
    await Store.setItemAsync(key, JSON.stringify(next));
    try {
      await schedule();
    } catch {
      if (next.enabled && next.background) {
        next.background = false;
        await Store.setItemAsync(key, JSON.stringify(next));
        Alert.alert("Backup works while Harbor is open", "Your phone does not allow it to run by itself.");
      }
    }
    if (!next.enabled) setNow({});
    setPolicy(next);
    return true;
  }
  const waiting = /^Waiting/.test(now.problem || "") ? now.problem : "";
  return {
    ready: trusted && !!policy, policy: policy || FIRST, on: !!policy?.enabled, now, saved, mine, waiting,
    problem: !waiting && now.problem !== "Uploads paused" ? now.problem : "", change, count,
    again: async () => { await recheck(p); if (policy?.enabled) begin(); },
  };
}
