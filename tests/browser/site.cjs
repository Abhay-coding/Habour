// node tests/browser/site.cjs · the page a phone opens after scanning
const { chromium, devices } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const { parse } = require("../../mobile/pairing");
const root = path.join(__dirname, "../../site");
const code = "192.168.1.5:8788/" + "c".repeat(32) + "/" + "p".repeat(43) + "/Living%20room";
const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".png": "image/png" };

(async () => {
  const seen = [];
  const server = http.createServer((q, r) => {
    seen.push(q.url);
    const file = path.join(root, q.url.split("?")[0].replace("/Habour/", "") || "index.html");
    if (!fs.existsSync(file)) return r.writeHead(404).end();
    r.writeHead(200, { "Content-Type": types[path.extname(file)] }).end(fs.readFileSync(file));
  }).listen(0, "127.0.0.1");
  await new Promise((done) => server.once("listening", done));
  const base = "http://127.0.0.1:" + server.address().port + "/Habour/";
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  try {
    const open = async (device, hash, query = "") => {
      const page = await (await browser.newContext(device ? { ...devices[device] } : {})).newPage();
      page.on("pageerror", (e) => { throw e; });
      page.on("console", (m) => { if (m.type() === "error") throw Error(m.text()); });
      page.on("request", (q) => assert(q.url().startsWith(base), q.url()));
      await page.goto(base + query + hash);
      return page;
    };
    const title = async (page) => (await page.locator("section:visible h1").innerText());
    const pixel = await open("Pixel 7", "#pair/" + code);
    assert.equal(await title(pixel), "Connect this phone");
    assert.equal(await pixel.locator("#missing").isVisible(), false);
    assert.match(await pixel.locator("#get").getAttribute("href"), /\/releases\/latest\/download\/Harbor\.apk$/);
    const link = await pixel.locator("#finish").getAttribute("href");
    const found = parse("harbor://" + link.slice("intent://".length));
    assert.deepEqual([found.where, found.name], ["192.168.1.5:8788", "Living room"]);
    const back = decodeURIComponent(link.match(/fallback_url=([^;]+)/)[1]);
    assert.equal(back, base + "?missing#pair/" + code);
    await pixel.screenshot({ path: "test-results/site-android.png" });
    assert.equal(await pixel.evaluate(() => document.body.scrollWidth > innerWidth), false);
    await pixel.reload();
    assert.equal(await title(pixel), "Connect this phone");
    assert(await (await open("Pixel 7", "#pair/" + code, "?missing")).locator("#missing").isVisible());
    assert.equal(await title(await open("iPhone 13", "#pair/" + code)), "Using an iPhone?");
    assert.equal(await title(await open(null, "#pair/" + code)), "Scan this with your phone");
    for (const bad of ["", "#pair/x", "#pair/evil.example:1/" + code.split("/").slice(1).join("/")])
      assert.equal(await title(await open("Pixel 7", bad)), "Scan a new code");
    assert(!seen.some((u) => u.includes("c".repeat(32))), "the code reached the web host");
    console.log("Scan page passed");
  } finally {
    await browser.close();
    server.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
