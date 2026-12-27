import * as Store from "expo-secure-store";
import * as Files from "expo-file-system/legacy";
import * as Photos from "expo-media-library";
import * as Battery from "expo-battery";
import * as Network from "expo-network";
import { AppState } from "react-native";
import * as Tasks from "expo-task-manager";
import * as Background from "expo-background-task";
import { ask } from "./background";
import { base, lost } from "./link";

const task = "harbor-camera";
const running = new Set();
export async function headers(p) {
  const token = await Store.getItemAsync(p.id);
  if (!token) throw Error("Pair again");
  return {
    Authorization: "Bearer " + token,
    "X-Harbor": "1",
    "Content-Type": "application/json",
  };
}
export async function request(p, route, data, limit) {
  const options = {
    headers: await headers(p),
    method: data ? "POST" : "GET",
    body: data ? JSON.stringify(data) : undefined,
  };
  const { ok, value } = await ask(
    (await base(p)) + "/api/v1/" + route,
    options,
    limit,
  ).catch((e) => {
    lost(p);
    throw e;
  });
  if (!ok) throw Error(value.error || "Transfer unavailable");
  return value;
}

// Which photos were already checked on the server, so opening Harbor does not
// read the whole camera roll again. Each entry is dropped when a photo changes.
const book = (p) => Files.documentDirectory + "saved-" + p.id + ".json";
async function recall(p) {
  try {
    const known = JSON.parse(await Files.readAsStringAsync(book(p)));
    // Fewer photos there than remembered means some are gone. Check them all.
    const { total } = await request(p, "photos", undefined, 20000);
    return new Set(Object.values(known).map((x) => x[1])).size <= total ? known : {};
  } catch {
    return {};
  }
}
const note = async (p, known) =>
  Files.writeAsStringAsync(book(p), JSON.stringify(known));
export const recheck = (p) => Files.deleteAsync(book(p), { idempotent: true });

// Sends one file in pieces and continues where an earlier try stopped.
async function push(p, route, uri, file, { allowed = () => {}, show = () => {}, limit }) {
  let state = await request(p, route, file, limit);
  while (!state.complete) {
    await allowed();
    const chunk = await Files.readAsStringAsync(uri, {
      encoding: Files.EncodingType.Base64,
      position: state.offset,
      length: Math.min(524288, file.size - state.offset),
    });
    await allowed();
    state = await request(p, route, { ...file, chunk, offset: state.offset }, limit);
    show(state.offset / file.size);
  }
  return state;
}

export async function sendFile(p, { uri, name }, show, allowed, route = "send") {
  const info = await Files.getInfoAsync(uri, { md5: true });
  if (!info.exists || !info.size) throw Error("This file is empty.");
  const clean = name.replace(/[\\/:*?"<>|\u0000-\u001f]/g, "_").replace(/^\.harbor-/i, "harbor-").replace(/[. ]+$/, "") || "file";
  const dot = clean.lastIndexOf("."), ending = dot > 0 ? clean.slice(dot).slice(0, 20) : "";
  const short = clean.length > 100 ? clean.slice(0, 100 - ending.length) + ending : clean;
  return push(p, route, uri, { name: short, size: info.size, md5: info.md5 }, { show, allowed });
}

const FORMATS = /\.(jpe?g|png|gif|webp|heic|heif|mov|mp4|m4v|webm|3gp|dng|avif)$/i;
export async function upload(p, policy, show, active, deadline = 0) {
  const background = deadline > 0;
  // A lost connection must not hold the job, or later uploads, forever.
  const limit = background ? 120000 : 0;
  const cursor = "cursor." + p.id;
  async function allowed() {
    if (background) {
      if (Date.now() >= deadline) throw Error("More uploads pending");
      const current = JSON.parse(
        (await Store.getItemAsync("camera." + p.id)) || "{}",
      );
      if (
        !current.enabled ||
        !current.background ||
        current.wifi !== policy.wifi ||
        current.charging !== policy.charging
      )
        throw Error("Uploads paused");
    } else if (!active() || AppState.currentState !== "active")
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
  if (running.has(p.id)) return;
  running.add(p.id);
  let known = {}, fresh = 0;
  try {
    if (!(await Photos.getPermissionsAsync(false, ["photo", "video"])).granted)
      throw Error("Allow photo access to continue");
    await allowed();
    known = await recall(p);
    let after = background
        ? (await Store.getItemAsync(cursor)) || undefined
        : undefined,
      count = 0,
      skipped = 0,
      total = 0;
    const tell = (part = 0, name = "") =>
      show(
        "Uploading · " + Math.floor(100 * part) + "% · " + count + " verified",
        { count, skipped, total, part, name },
      );
    do {
      await allowed();
      const page = await Photos.getAssetsAsync({
        mediaType: ["photo", "video"],
        first: background ? 20 : 100,
        after,
        sortBy: "creationTime",
      });
      total = page.totalCount || total;
      if (!page.assets.length && after) await Store.deleteItemAsync(cursor);
      for (const asset of page.assets) {
        if (known[asset.id] && known[asset.id][0] === asset.modificationTime) {
          count++;
          continue;
        }
        tell(0, asset.filename);
        await allowed();
        if (!FORMATS.test(asset.filename)) {
          skipped++;
          continue;
        }
        const details = await Photos.getAssetInfoAsync(asset, {
          shouldDownloadFromNetwork: false,
        }).catch((e) => {
          if (/ACCESS_MEDIA_LOCATION/.test(e.message))
            throw Error("Allow photo access to continue");
          return null;
        });
        // One unreadable photo must not stop the rest.
        if (!details) {
          skipped++;
          continue;
        }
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
        const taken = Math.floor((asset.creationTime || 0) / 1000);
        if (taken > 0) file.taken = taken;
        await push(p, "camera", uri, file, { allowed, limit, show: (part) => tell(part, asset.filename) });
        count++;
        known[asset.id] = [asset.modificationTime, info.md5 + file.name.slice(-48)];
        if (++fresh % 20 === 0) await note(p, known).catch(() => {});
      }
      after = page.hasNextPage ? page.endCursor : null;
      if (background) {
        if (after) await Store.setItemAsync(cursor, String(after));
        else await Store.deleteItemAsync(cursor);
      }
    } while (after);
    show(count + " uploads verified · " + skipped + " skipped", { count, skipped, total, done: true });
  } catch (e) {
    if (background) throw e;
    if (active()) show(e.message, { problem: e.message });
  } finally {
    try {
      if (fresh) await note(p, known);
    } catch {
      // The next run only has to check these photos again.
    } finally {
      running.delete(p.id);
    }
  }
}

async function profiles() {
  const hosts = JSON.parse((await Store.getItemAsync("hosts")) || "[]");
  const enabled = [];
  for (const p of hosts) {
    const policy = JSON.parse(
      (await Store.getItemAsync("camera." + p.id)) || "{}",
    );
    if (policy.enabled && policy.background) enabled.push({ p, policy });
  }
  return enabled;
}

export async function schedule() {
  const registered = await Tasks.isTaskRegisteredAsync(task);
  if ((await profiles()).length) {
    if (!registered)
      await Background.registerTaskAsync(task, { minimumInterval: 30 });
  } else if (registered) await Background.unregisterTaskAsync(task);
}

Tasks.defineTask(task, async () => {
  const deadline = Date.now() + 22000;
  let failed = false;
  try {
    const enabled = await profiles();
    for (const [i, { p, policy }] of enabled.entries()) {
      let result = "Waiting for a background check";
      try {
        const until =
          Date.now() +
          Math.floor((deadline - Date.now()) / (enabled.length - i));
        await upload(
          p,
          policy,
          (message) => {
            result = message;
          },
          () => true,
          until,
        );
      } catch (e) {
        result = [
          "Uploads paused",
          "Waiting for Wi-Fi",
          "Waiting for charging",
          "More uploads pending",
        ].includes(e.message)
          ? e.message
          : "Upload interrupted · reopen server";
        if (result.startsWith("Upload interrupted")) failed = true;
      }
      await Store.setItemAsync("progress." + p.id, result);
    }
  } catch {
    failed = true;
  }
  return failed
    ? Background.BackgroundTaskResult.Failed
    : Background.BackgroundTaskResult.Success;
});
