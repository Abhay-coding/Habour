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
  try {
    if (!(await Photos.getPermissionsAsync(false, ["photo", "video"])).granted)
      throw Error("Allow photo access to continue");
    let after = background
        ? (await Store.getItemAsync(cursor)) || undefined
        : undefined,
      count = 0,
      skipped = 0;
    do {
      await allowed();
      const page = await Photos.getAssetsAsync({
        mediaType: ["photo", "video"],
        first: background ? 1 : 30,
        after,
      });
      if (!page.assets.length && after) await Store.deleteItemAsync(cursor);
      for (const asset of page.assets) {
        await allowed();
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
        let state = await request(p, "camera", file, limit);
        while (!state.complete) {
          await allowed();
          const chunk = await Files.readAsStringAsync(uri, {
            encoding: Files.EncodingType.Base64,
            position: state.offset,
            length: Math.min(524288, file.size - state.offset),
          });
          await allowed();
          state = await request(p, "camera", {
            ...file,
            chunk,
            offset: state.offset,
          }, limit);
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
      if (background) {
        if (after) await Store.setItemAsync(cursor, String(after));
        else await Store.deleteItemAsync(cursor);
      }
    } while (after);
    show(count + " uploads verified · " + skipped + " skipped");
  } catch (e) {
    if (background) throw e;
    if (active()) show(e.message);
  } finally {
    running.delete(p.id);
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
