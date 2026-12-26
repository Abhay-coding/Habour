// node tests/phone-link.cjs
const assert = require("node:assert/strict");
const { choose, AWAY } = require("../mobile/route");

async function test() {
  const make = (saved) => {
    const t = { saved: { home: "192.168.1.5:8788", away: "", ...saved }, time: 0, up: new Set(), near: false, moved: null, log: [] };
    t.route = choose({
      now: () => t.time,
      book: async () => t.saved,
      check: async (where) => { t.log.push("check"); return t.up.has(where); },
      find: async () => { t.log.push("find"); return t.moved; },
      near: () => t.near,
      move: async (old, where) => { t.saved.home = where; },
    });
    return t;
  };
  let t = make();
  t.up.add("192.168.1.5:8788");
  assert.deepEqual(await Promise.all([t.route.url(), t.route.url()]), Array(2).fill("https://192.168.1.5:8788"));
  await t.route.url();
  assert.deepEqual(t.log, ["check"]);
  t.time = 21000;
  await t.route.url();
  assert.equal(t.log.length, 2);

  // The router gave the server another address.
  t = make();
  t.moved = "192.168.1.9:8788";
  assert.equal(await t.route.url(), "https://192.168.1.9:8788");
  assert.equal(t.saved.home, "192.168.1.9:8788");

  // Away, with and without outside access. Searching stays rare.
  t = make();
  await assert.rejects(t.route.url(), { message: AWAY });
  t.near = true;
  await assert.rejects(t.route.url(), { message: "Unreachable" });
  assert.equal(t.log.filter((x) => x === "find").length, 1);
  t = make({ away: "https://harbor.t.ts.net:8443" });
  assert.equal(await t.route.url(), "https://harbor.t.ts.net:8443");
  assert.equal(t.route.place(), "Away from home");
  // Back home, the faster way wins again.
  t.up.add("192.168.1.5:8788");
  t.time = 46000;
  assert.equal(await t.route.url(), "https://192.168.1.5:8788");
  // After a failed request it looks again at once.
  t.up.clear();
  t.route.forget();
  assert.equal(await t.route.url(), "https://harbor.t.ts.net:8443");
  console.log("Phone address choice passed");
}
test().catch((e) => { console.error(e); process.exitCode = 1; });
