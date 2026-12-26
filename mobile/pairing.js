// Reads a scanned code or a link handed over by the browser.
const ORIGIN = /^https:\/\/[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:[0-9]{1,5})?$/i;
const SECRET = /^[a-zA-Z0-9_-]{20,64}$/;
const PIN = /^[a-zA-Z0-9_-]{43}$/;
const PAGE = /^https:\/\/abhay-coding\.github\.io\/Habour\/?#pair\/(.+)$/i;

// Only addresses of a home network, so a code cannot point anywhere else.
function local(where) {
  const parts = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3}):(\d{1,5})$/.exec(where || "");
  if (!parts) return false;
  const [a, b, c, d, port] = parts.slice(1).map(Number);
  return Math.max(a, b, c, d) < 256 && port > 0 && port < 65536 &&
    (a === 10 || (a === 192 && b === 168) || (a === 172 && b > 15 && b < 32));
}

// address/code/fingerprint/name, as written by the server on the same Wi-Fi.
function wifi(text) {
  const [where, code, pin, name = "", ...rest] = text.split("/");
  if (!local(where) || !SECRET.test(code || "") || !PIN.test(pin || "") || rest.length)
    throw Error("Invalid pairing code");
  const clean = decodeURIComponent(name).replace(/[\u0000-\u001f\u007f-\u009f\u200b-\u202e\u2066-\u2069]/g, "").trim();
  return { url: "https://" + where, where, code, pin, name: clean.slice(0, 40) || "Harbor" };
}

function parse(text) {
  if (typeof text !== "string" || text.length > 2048) throw Error("Invalid pairing code");
  let found;
  const home = text.match(PAGE);
  if (home) return wifi(home[1]);
  const page = text.match(/^(https:\/\/[^/?#]+)\/?#pair\/([^/?#]+)$/i);
  if (page) found = { url: page[1], code: page[2] };
  else if (/^harbor:\/\/pair\/?\?/i.test(text)) {
    const parts = {};
    for (const part of text.slice(text.indexOf("?") + 1).split("#")[0].split("&")) {
      const at = part.indexOf("=");
      parts[part.slice(0, at)] = decodeURIComponent(part.slice(at + 1));
    }
    if (parts.wifi) return wifi(parts.wifi);
    found = { url: parts.url, ticket: parts.ticket };
  } else {
    const { url, code } = JSON.parse(text);
    found = { url, code };
  }
  if (!ORIGIN.test(found.url || "") || !SECRET.test(found.code || found.ticket || ""))
    throw Error("Invalid pairing code");
  found.url = found.url.toLowerCase();
  return found;
}

function exchange(found, name) {
  return found.ticket
    ? { path: "/api/v1/app-pair", body: { ticket: found.ticket } }
    : { path: "/api/v1/pair", body: { code: found.code, name } };
}

module.exports = { parse, exchange };
