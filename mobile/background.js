import { requireOptionalNativeModule } from "expo";
// React Native's own fetch answers through a timer, and those stand still when
// Android starts the app without a screen.
import { fetch } from "expo/fetch";

const clock = requireOptionalNativeModule("HarborClock");
const wait = (ms) =>
  clock ? clock.wait(ms) : new Promise((done) => setTimeout(done, ms));

// Read a JSON answer. A limit of 0 waits as long as the connection lasts.
export async function ask(url, options = {}, limit = 0) {
  const controller = new AbortController();
  const answer = (async () => {
    const response = await fetch(url, { ...options, signal: controller.signal });
    return { ok: response.ok, value: await response.json() };
  })();
  if (!limit) return answer;
  answer.catch(() => {});
  let settled = false;
  const expired = wait(limit).then(() => {
    if (!settled) controller.abort();
    throw Error("The server took too long to answer");
  });
  expired.catch(() => {});
  try {
    return await Promise.race([answer, expired]);
  } finally {
    settled = true;
  }
}
