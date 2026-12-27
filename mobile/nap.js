// What this phone knows about a laptop it put to sleep, and how to wake it.
import { useEffect, useState } from "react";
import * as Store from "expo-secure-store";
import { base, lost, rouse as call } from "./link";
import { request } from "./uploads";

const { rouse, trial } = require("./steer");
const key = (p) => "nap." + p.id;
const read = async (p) => JSON.parse((await Store.getItemAsync(key(p)).catch(() => null)) || "{}");
async function write(p, change) {
  const next = { ...(await read(p)), ...change };
  await Store.setItemAsync(key(p), JSON.stringify(next));
  return next;
}

// cards: who to call. ok: whether waking was proven here. at and how: when this phone turned it off.
export function useNap(p, m) {
  const [nap, set] = useState({});
  useEffect(() => {
    let live = true;
    if (p) read(p).then((n) => live && set({ ...n, id: p.id }));
    return () => { live = false; };
  }, [p?.id, m]);
  // What was read for one laptop never shows on another.
  return [nap.id === p?.id ? nap : {}, async (change) => set({ ...(await write(p, change)), id: p.id })];
}

const wait = (ms) => new Promise((done) => setTimeout(done, ms));
function kit(p, cards, live) {
  return {
    wait, live,
    call: async () => {
      if (!(await call(p, cards))) throw Error("Connect this phone to your home Wi-Fi first.");
    },
    reach: async () => {
      lost(p);
      try { await base(p); await request(p, "laptop", undefined, 4000); return true; } catch { return false; }
    },
  };
}
export const wake = (p, cards, live) => rouse(kit(p, cards, live));
export const tryWaking = (p, cards, live, step) =>
  trial({ ...kit(p, cards, live), step, sleep: () => request(p, "laptop", { op: "sleep" }, 8000) });
