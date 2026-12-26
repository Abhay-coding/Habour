// node tests/phone-pairing.cjs
const assert = require("node:assert/strict");
const { parse, exchange } = require("../mobile/pairing");
const secret = "a".repeat(43);
const link = (url, ticket = secret) =>
  "harbor://pair?url=" + encodeURIComponent(url) + "&ticket=" + ticket;

assert.deepEqual(parse(link("https://den.tail1.ts.net")), { url: "https://den.tail1.ts.net", ticket: secret });
assert.deepEqual(parse(link("https://den.example:8443")), { url: "https://den.example:8443", ticket: secret });
assert.deepEqual(parse("https://Den.example/#pair/" + secret), { url: "https://den.example", code: secret });
assert.deepEqual(parse(JSON.stringify({ url: "https://den.example", code: secret })), { url: "https://den.example", code: secret });
assert.deepEqual(exchange(parse(link("https://den.example"))), { path: "/api/v1/app-pair", body: { ticket: secret } });
assert.deepEqual(exchange({ code: secret }, "android phone"), { path: "/api/v1/pair", body: { code: secret, name: "android phone" } });
for (const bad of [
  link("http://den.example"),
  link("https://user@den.example"),
  link("https://den.example/path"),
  link("https://den.example#x"),
  link("https://den.example", "short"),
  link("https://den.example", ""),
  "harbor://pair?ticket=" + secret,
  "harbor://pair?url=%E0%A4%A&ticket=" + secret,
  "harbor://other?url=https%3A%2F%2Fden.example&ticket=" + secret,
  "http://den.example/#pair/" + secret,
  "https://den.example/#setup/" + secret,
  "https://user:pass@den.example/#pair/" + secret,
  "null", "5", "{}", "[]", "", "hello", null, undefined, 5, "x".repeat(5000),
]) assert.throws(() => parse(bad), undefined, String(bad));
console.log("Phone pairing links passed");
