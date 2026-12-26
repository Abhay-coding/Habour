const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const base = "http://127.0.0.1:" + process.env.PORT;
const mark = (name) => fs.writeFileSync(process.env.FOLDER + "/" + name, "");

(async () => {
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  try {
    fs.mkdirSync("test-results", { recursive: true });
    const p = await (await browser.newContext({ viewport: { width: 1200, height: 950 } })).newPage();
    p.setDefaultTimeout(9000);
    p.on("pageerror", (e) => { console.error(e); process.exitCode = 1; });
    const tap = (name) => p.getByRole("button", { name, exact: true }).first().click();
    const see = (text) => p.locator("dialog").getByText(text).first().waitFor();
    const fits = async (name) => {
      for (const width of [1200, 360]) {
        await p.setViewportSize({ width, height: 950 });
        await p.screenshot({ path: `test-results/wifi-${name}-${width}.png` });
        assert.equal(await p.evaluate(() => {
          const d = document.querySelector("dialog");
          return d.scrollWidth > d.clientWidth;
        }), false, name + " overflows at " + width);
      }
      await p.setViewportSize({ width: 1200, height: 950 });
    };
    const pair = async (name) => {
      const [address, code] = fs.readFileSync(process.env.LINK, "utf8").split("#pair/")[1].split("/");
      const reply = await fetch("https://" + address + "/api/v1/pair", {
        method: "POST",
        headers: { "X-Harbor": "1", "Content-Type": "application/json" },
        body: JSON.stringify({ code, name }),
      });
      assert.equal(reply.status, 200);
      return { address, key: (await reply.json()).token };
    };
    await p.goto(base + "/#setup/" + process.env.TEST_SETUP_CODE);
    await p.fill("[name=name]", "Tester");
    await p.fill("[name=password]", "test-only-password");
    await p.locator("dialog .primary").click();
    await tap("Saved");
    await p.locator("aside").getByText("Devices", { exact: true }).click();

    await tap("Pair phone");
    await see("Which phone are you adding?");
    await fits("choice");
    await tap("iPhone, or through Tailscale");
    await see("Connect your phone");
    await tap("Close");
    await tap("Pair phone");
    await tap("Android on this Wi-Fi");
    await see("Sample Home 5G");
    await fits("network");
    await p.locator("dialog .primary").click();
    await p.locator('img[alt="Pairing code"]').waitFor();
    await fits("code");
    const first = fs.readFileSync(process.env.LINK, "utf8");
    await tap("New code");
    await see("Windows is blocking Harbor.");
    await fits("blocked");
    assert.notEqual(fs.readFileSync(process.env.LINK, "utf8"), first);
    const phone = await pair("Pixel");
    await see("Phone paired");
    await fits("paired");

    await tap("Use it away from home");
    await see("Reach your server from any network");
    await fits("away");
    await tap("Set it up");
    await see("about 170 MB");
    await fits("install");
    await tap("Install Tailscale");
    await see("Sign in on the Tailscale page");
    await fits("signin");
    const again = p.getByRole("link", { name: "Open the page again" });
    assert.equal(await again.getAttribute("href"), "https://login.tailscale.com/a/abc123");
    mark("signed");
    await see("One last approval");
    await fits("approve");
    mark("agreed");
    await see("harbor.tail1.ts.net:8443");
    await fits("on");
    const ask = () => fetch("https://" + phone.address + "/api/v1/metrics", {
      headers: { Authorization: "Bearer " + phone.key },
    }).then((r) => r.json());
    assert.equal((await ask()).away, "https://harbor.tail1.ts.net:8443");
    await tap("Turn off");
    await see("Reach your server from any network");
    assert.equal((await ask()).away, "");
    await tap("Close");

    await tap("Phone access");
    await see("On · Sample Home 5G");
    await fits("access");
    await tap("Turn off Wi-Fi access");
    await p.locator("dialog").getByRole("button", { name: "Turn on Wi-Fi access" }).waitFor();
    await assert.rejects(ask());
    await tap("Turn on Wi-Fi access");
    await see("On · Sample Home 5G");
    console.log("Wi-Fi pairing screens passed");
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
