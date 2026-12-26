// Reads a scanned code or a link handed over by the browser.
const ORIGIN = /^https:\/\/[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:[0-9]{1,5})?$/i;
const SECRET = /^[a-zA-Z0-9_-]{20,64}$/;

function parse(text) {
  if (typeof text !== "string" || text.length > 2048) throw Error("Invalid pairing code");
  let found;
  const page = text.match(/^(https:\/\/[^/?#]+)\/?#pair\/([^/?#]+)$/i);
  if (page) found = { url: page[1], code: page[2] };
  else if (/^harbor:\/\/pair\/?\?/i.test(text)) {
    const parts = {};
    for (const part of text.slice(text.indexOf("?") + 1).split("#")[0].split("&")) {
      const at = part.indexOf("=");
      parts[part.slice(0, at)] = decodeURIComponent(part.slice(at + 1));
    }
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
