import { requireOptionalNativeModule } from "expo";
import * as Store from "expo-secure-store";
import * as Files from "expo-file-system/legacy";

const { choose } = require("./route");
const Link = requireOptionalNativeModule("HarborLink");

const key = (p) => "link." + p.id;
const split = (where) => {
  const at = where.lastIndexOf(":");
  return [where.slice(0, at), Number(where.slice(at + 1))];
};
const book = async (p) => ({
  home: p.url.slice(8),
  away: "",
  ...JSON.parse((await Store.getItemAsync(key(p))) || "{}"),
});
const write = async (p, change) =>
  Store.setItemAsync(key(p), JSON.stringify({ ...(await book(p)), ...change }));

const routes = new Map();
const route = (p) => {
  if (!routes.has(p.id))
    routes.set(p.id, choose({
      book: () => book(p),
      check: async (where) => {
        if (!(await Link.check(...split(where), p.pin, 2500))) return false;
        Link.trust(where, p.pin);
        return true;
      },
      find: (where) => Link.find(...split(where), p.pin),
      near: (where) => Link.near(split(where)[0]),
      // Trust the new address first. A saved address without its key is useless.
      move: async (old, where) => {
        Link.trust(where, p.pin);
        await write(p, { home: where });
        if (old !== where) Link.trust(old, null);
      },
    }));
  return routes.get(p.id);
};

// Where to reach this server now. Servers paired over Tailscale have one address.
export async function base(p) {
  if (!p.pin) return p.url;
  if (!Link) throw Error("Pair again");
  return route(p).url();
}

// Call this when a request did not get through, so the next one looks again.
export const lost = (p) => routes.get(p.id)?.forget();

export const place = (p) => (p.pin ? routes.get(p.id)?.place() || "Home Wi-Fi" : p.url);

// The server tells paired phones its address for use away from home.
export async function learn(p, away) {
  if (!p.pin || typeof away !== "string") return;
  if (away && !/^https:\/\/[a-z0-9.-]+\.ts\.net:\d{2,5}$/.test(away)) return;
  if ((await book(p)).away !== away) await write(p, { away });
}

export async function begin(found) {
  if (!Link) throw Error("This phone cannot pair over Wi-Fi. Use the other option on your server.");
  Link.trust(found.where, found.pin);
  if (!(await Link.check(...split(found.where), found.pin, 6000)))
    throw Error("Your phone cannot reach the server. Connect it to the same Wi-Fi, turn off any VPN, then try again.");
}

// A pairing that did not finish leaves nothing behind. A saved server on the
// same address is trusted again by its next check.
export const distrust = (found) => Link?.trust(found.where, null);

export async function forget(p, keep) {
  if (!p.pin) return;
  const { home } = await book(p);
  routes.delete(p.id);
  await Store.deleteItemAsync(key(p));
  if (home !== keep) Link?.trust(home, null);
}

export async function download(p, path, file, headers, show) {
  const url = (await base(p)) + path;
  if (!p.pin)
    return (await Files.createDownloadResumable(url, file, { headers }, (s) => show(s.totalBytesWritten))
      .downloadAsync())?.status;
  // Expo's own download does not know which servers this phone trusts.
  const watch = Link.addListener("progress", (s) => { if (s.url === url) show(s.bytes); });
  try {
    // Android refuses an address with a space or an accent in it.
    return await Link.download(url, encodeURI(file), headers);
  } finally {
    watch.remove();
  }
}

// Wake-up calls only travel inside the home network.
export const home = async (p) => !!p.pin && !!Link?.wake && Link.near(split((await book(p)).home)[0]);
export const rouse = async (p, cards) => (await home(p)) && Link.wake(split((await book(p)).home)[0], cards);
