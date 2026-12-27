// The remote's timing rules, apart from the screen so they can be tested.

// Presses go out one after another. A slow connection drops extra taps instead of saving them for later.
function line(send, room = 3) {
  let waiting = 0, last = Promise.resolve();
  return (value) => {
    if (waiting >= room) return false;
    waiting++;
    last = last.then(() => send(value)).catch(() => {}).finally(() => { waiting--; });
    return true;
  };
}

// A slider changes faster than a laptop answers. Only the newest value matters.
function newest(send) {
  let busy = false, next = null;
  return async function put(value) {
    next = { value };
    if (busy) return;
    busy = true;
    try {
      while (next) {
        const { value: now } = next;
        next = null;
        await send(now, () => !next);
      }
    } finally {
      busy = false;
    }
  };
}

// Calls the laptop every few seconds for a minute. True once it answers.
async function rouse({ call, reach, wait, live }) {
  for (let i = 0; i < 12; i++) {
    if (!live()) return null;
    await call();
    await wait(4000);
    if (await reach()) return true;
  }
  return false;
}

// Proves whether this laptop can be woken: it has to be gone for a while first,
// so one that never fell asleep does not count.
async function trial({ sleep, step, ...tools }) {
  await sleep();
  step("falling");
  let missed = 0;
  for (let i = 0; i < 25 && missed < 5; i++) {
    await tools.wait(3000);
    if (!tools.live()) return null;
    missed = (await tools.reach()) ? 0 : missed + 1;
  }
  if (missed < 5) return "awake";
  step("calling");
  const woke = await rouse(tools);
  return woke === null ? null : woke ? "woke" : "silent";
}

module.exports = { line, newest, rouse, trial };
