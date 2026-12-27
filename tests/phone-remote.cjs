// How the phone's remote paces itself, and how it proves that a laptop can be woken.
const assert = require("node:assert/strict");
const { line, newest, rouse, trial } = require("../mobile/steer");
const soon = () => new Promise((done) => setImmediate(done));

(async () => {
  // Presses arrive in order. Extra taps on a slow connection are dropped, not saved up.
  const sent = [], open = [];
  const press = line((key) => { sent.push(key); return new Promise((done) => open.push(done)); });
  assert.deepEqual([press("a"), press("b"), press("c"), press("d")], [true, true, true, false]);
  await soon();
  assert.deepEqual(sent, ["a"]);
  while (open.length) { open.shift()(); await soon(); await soon(); }
  assert.deepEqual(sent, ["a", "b", "c"]);
  assert(press("e"));
  await soon();
  open.shift()();
  // A failed press does not stop the next one.
  let tries = 0;
  const fails = line(async () => { tries++; throw Error("no"); });
  fails(1); fails(2);
  for (let i = 0; i < 6; i++) await soon();
  assert.equal(tries, 2);

  // Only the newest volume is sent after the one on its way.
  const levels = [], release = [];
  const put = newest(async (v, last) => { await new Promise((done) => release.push(done)); levels.push([v, last()]); });
  put(10); put(20); put(30);
  release.shift()(); await soon(); await soon();
  release.shift()(); await soon(); await soon();
  assert.deepEqual(levels, [[10, false], [30, true]]);
  const broken = newest(async () => { throw Error("no"); });
  await assert.rejects(broken(1));
  await assert.rejects(broken(2));  // Still usable after a failure.

  // awake(t) says whether the laptop answers t seconds after it was told to sleep.
  async function run(awake, wakes = () => false, stopAt = Infinity) {
    let t = 0, called = null;
    const steps = [];
    const found = await trial({
      sleep: async () => {}, step: (s) => steps.push(s), wait: async (ms) => { t += ms / 1000; }, live: () => t < stopAt,
      call: async () => { called ??= t; }, reach: async () => (called === null ? awake(t) : wakes(t - called)),
    });
    return { found, called, steps, t };
  }
  assert.equal((await run((t) => t < 5, (s) => s > 9)).found, "woke");
  const silent = await run((t) => t < 5);
  assert.equal(silent.found, "silent");
  assert(silent.t < 90);
  // A laptop that never fell asleep proves nothing, and is never called.
  const up = await run(() => true, () => true);
  assert.deepEqual([up.found, up.called, up.steps], ["awake", null, ["falling"]]);
  // Neither does one that drops out for a moment and answers again.
  assert.equal((await run((t) => t % 12 < 6, () => true)).found, "awake");
  assert.equal((await run((t) => t < 5, () => false, 12)).found, null);
  await assert.rejects(trial({ sleep: async () => { throw Error("The laptop is already shutting down"); } }), /already/);
  assert.equal(await rouse({ call: async () => {}, reach: async () => false, wait: async () => {}, live: () => true }), false);
  console.log("phone remote: passed");
})();
