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
    healthy = false;
  const notices = [];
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
  };
  const context = vm.createContext({
    require: name => {
      assert.equal(name, "./reachability");
      return require("../mobile/reachability");
    },
    setTimeout,
    clearTimeout,
    AbortController,
    fetch: async (url, opts) => {
      if (url === "https://monitor.invalid/home.json") {
        assert.equal(opts.credentials, "omit");
        assert(!opts.headers.Authorization);
        return {ok:true, json:() => ({at: Math.floor(Date.now()/1000), misses:0})};
      }
      assert.equal(url, profile.url + "/api/v1/status");
      assert(!opts.headers);
      return { ok: healthy, json: () => ({ setup: false }) };
    },
  });
  const code = fs.readFileSync(
    require("node:path").join(__dirname, "../mobile/outages.js"),
    "utf8",
  );
  const mod = new vm.SourceTextModule(code, { context });
  await mod.link(
    (name) =>
      new vm.SyntheticModule(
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
  console.log("Phone outage and recovery checks passed");
}
test().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
