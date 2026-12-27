// node --experimental-vm-modules tests/outages.cjs
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

async function test() {
  const profile = {
    id: "server1",
    url: "https://private.invalid",
    outages: true,
  };
  const store = new Map([["hosts", JSON.stringify([profile])]]);
  let registered = false,
    connected = true,
    run,
    healthy = false,
    stuck = false;
  const notices = [];
  const link = { home: false, near: () => link.around, check: async () => link.home, find: async () => null, trust: () => {} };
  const native = {
    "expo-secure-store": {
      getItemAsync: (k) => store.get(k),
      setItemAsync: (k, v) => store.set(k, v),
      deleteItemAsync: (k) => store.delete(k),
    },
    "expo-network": {
      getNetworkStateAsync: () => ({ isConnected: connected }),
    },
    "expo-notifications": { scheduleNotificationAsync: (v) => notices.push(v) },
    "expo-background-task": {
      registerTaskAsync: () => {
        registered = true;
      },
      unregisterTaskAsync: () => {
        registered = false;
      },
      BackgroundTaskResult: { Success: 1, Failed: 2 },
    },
    "expo-task-manager": {
      isTaskRegisteredAsync: () => registered,
      defineTask: (_, fn) => {
        run = fn;
      },
    },
    "react-native": { Platform: { OS: "ios" } },
    expo: { requireOptionalNativeModule: (name) => name === "HarborLink" ? link
      : ({ wait: async () => { if (!stuck) await new Promise(() => {}); } }) },
    "expo-file-system/legacy": { createDownloadResumable: null },
    "expo/fetch": { fetch: (...args) => send(...args) },
  };
  const context = vm.createContext({
    require: name => {
      assert(["./reachability", "./route"].includes(name));
      return require("../mobile/" + name.slice(2));
    },
    // No timers and no global fetch: both stand still when the app has no screen.
    AbortController,
  });
  const send = async (url, opts) => {
      if (stuck)
        return new Promise((_, fail) =>
          opts.signal.addEventListener("abort", () => fail(Error("aborted"))),
        );
      if (url === "https://monitor.invalid/home.json") {
        assert.equal(opts.credentials, "omit");
        assert(!opts.headers.Authorization);
        return {ok:true, json:() => ({at: Math.floor(Date.now()/1000), misses:0})};
      }
      if (opts.headers) {
        assert.equal(opts.headers.Authorization, "Bearer test-only");
        assert.equal(url, (link.home ? "https://192.168.1.5:8788" : "https://harbor.t.ts.net:8443") + "/api/v1/status");
        return { ok: healthy, json: () => (healthy ? { setup: false, signed: true } : { error: "Pair this phone again." }) };
      }
      assert.equal(url, profile.url + "/api/v1/status");
      assert(!opts.headers);
      return { ok: healthy, json: () => ({ setup: false }) };
  };
  const code = fs.readFileSync(
    require("node:path").join(__dirname, "../mobile/outages.js"),
    "utf8",
  );
  const mod = new vm.SourceTextModule(code, { context });
  await mod.link(
    (name) =>
      name.startsWith("./") ? new vm.SourceTextModule(
        fs.readFileSync(require("node:path").join(__dirname, "../mobile/" + name.slice(2) + ".js"), "utf8"),
        { context },
      ) : new vm.SyntheticModule(
        Object.keys(native[name]),
        function () {
          for (const [key, value] of Object.entries(native[name]))
            this.setExport(key, value);
        },
        { context },
      ),
  );
  await mod.evaluate();
  const { observe, scheduleOutages } = mod.namespace;
  await scheduleOutages();
  assert(registered);
  stuck = true;
  assert.equal(await run(), 1);
  assert.equal(JSON.parse(store.get("reach.server1")).failures, 1);
  store.delete("reach.server1");
  stuck = false;
  let now = Date.now() - 90000;
  connected = false;
  await observe(profile, false, now);
  assert(!store.has("reach.server1"));
  connected = true;
  await observe(profile, false, now);
  await observe(profile, false, now + 1000);
  await observe(profile, false, now + 15000);
  assert.equal(notices.length, 0);
  assert.equal(await run(), 1);
  await observe(profile, false, Date.now() + 20000);
  assert.equal(notices.length, 1);
  assert.equal(notices[0].content.data.profile, profile.id);
  healthy = true;
  await run();
  await run();
  assert.equal(notices.length, 2);
  assert(!store.has("reach.server1"));
  store.set("hosts", JSON.stringify([{ ...profile, quiet: true }]));
  now = new Date(2026, 5, 1, 23).getTime();
  for (const offset of [0, 15000, 30000])
    await observe(profile, false, now + offset);
  assert.equal(notices.length, 2);
  store.set("hosts", "[]");
  await scheduleOutages();
  assert(!registered);
  await observe(profile, false, now + 8 * 3600000);
  assert.equal(notices.length, 2);
  const { verdict } = require("../mobile/reachability");
  assert.equal(verdict({at:100,misses:3},110000),"outage");
  assert.equal(verdict({at:100,misses:0},260000),"unknown");
  assert.equal(verdict({at:100,misses:1},110000),"unknown");
  assert.equal(verdict({at:120,misses:0},110000),"unknown");
  store.delete("reach.server1");
  store.set("hosts", JSON.stringify([{ ...profile, observer:"https://monitor.invalid/home.json" }]));
  for (const offset of [0,15000,30000,45000]) await observe(profile,false,now+offset);
  assert.equal(notices.length,3);
  assert.match(notices[2].content.body,/monitor can reach/);
  // A laptop put to sleep from this phone is not an outage, until it has been back.
  store.delete("reach.server1");
  store.set("nap.server1", JSON.stringify({ at: now, ok: true }));
  for (const offset of [0,15000,30000,45000]) await observe(profile,false,now+offset);
  assert.equal(notices.length,3);
  await observe(profile,true,now+5000);  // It still answers while it falls asleep.
  assert.equal(JSON.parse(store.get("nap.server1")).at,now);
  await observe(profile,true,now+200000);
  assert.deepEqual(JSON.parse(store.get("nap.server1")),{at:0,ok:true});
  for (const offset of [0,15000,30000,45000]) await observe(profile,false,now+300000+offset);
  assert.equal(notices.length,4);
  notices.pop();
  store.delete("reach.server1");
  // Paired over Wi-Fi: leaving home is silent, a missing server at home is not.
  const wifi = (id) => {
    store.set(id, "test-only");
    store.set("hosts", JSON.stringify([{ id, url: "https://192.168.1.5:8788", pin: "p".repeat(43), outages: true }]));
    store.delete("reach." + id);
  };
  const missed = (id) => JSON.parse(store.get("reach." + id) || "{}").failures || 0;
  wifi("a");
  assert.equal(await run(), 1);
  assert.equal(missed("a"), 0);
  link.around = true;
  await run();
  assert.equal(missed("a"), 1);
  link.home = true;
  await run();
  assert.equal(missed("a"), 0);
  wifi("b");
  link.home = link.around = false;
  store.set("link.b", JSON.stringify({ away: "https://harbor.t.ts.net:8443" }));
  await run();
  assert.equal(missed("b"), 0);
  healthy = false;
  await run();
  assert.equal(missed("b"), 0, "a revoked phone still reached the server");
  assert.match(require("../mobile/reachability").connectionMessage(null, true), /off, asleep/);
  console.log("Phone outage and recovery checks passed");
}
test().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
