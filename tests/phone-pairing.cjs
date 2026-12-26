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
// Over home Wi-Fi, from the page's address or handed over by the page.
const pin = "p".repeat(43), page = "https://abhay-coding.github.io/Habour/#pair/";
const home = "192.168.1.5:8788/" + secret + "/" + pin + "/";
const expected = { url: "https://192.168.1.5:8788", where: "192.168.1.5:8788", code: secret, pin, name: "My Lap/top" };
assert.deepEqual(parse(page + home + "My%20Lap%2Ftop"), expected);
assert.deepEqual(parse("harbor://pair?wifi=" + encodeURIComponent(home + "My%20Lap%2Ftop")), expected);
assert.equal(parse(page + home).name, "Harbor");
assert.equal(parse(page + home + "a%E2%80%AEb%0Ac").name, "abc");
assert.equal(parse(page + home + "n".repeat(200)).name.length, 40);
for (const where of ["10.0.0.2:8788", "172.16.0.2:1", "172.31.9.9:65535"]) parse(page + home.replace("192.168.1.5:8788", where));
for (const where of ["8.8.8.8:8788", "172.32.0.1:8788", "127.0.0.1:8788", "192.168.1.300:8788", "192.168.1.5", "192.168.1.5:0", "evil.example:8788", "192.168.1.5:8788@evil.example"])
  assert.throws(() => parse(page + home.replace("192.168.1.5:8788", where)), undefined, where);

for (const bad of [
  page + home + "x/y",
  page + home.replace(pin, "short"),
  page + home.replace(secret, "short"),
  page + "192.168.1.5:8788/" + secret,
  page + home + "%E0%A4%A",
  "https://evil.example/Habour/#pair/" + home,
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
