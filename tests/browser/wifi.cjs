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
    await see("a free private network");
    await fits("private");
    await tap("Set it up");
    await see("Step 3 of 3");
    await see("turn on HTTPS and Serve");
    await fits("private-approve");
    mark("https");
    await see("https://harbor.tail1.ts.net");
    await fits("private-on");
    await tap("Turn off");
    await see("a free private network");
    await tap("Close");

    // The manual, by button and by key, and its search.
    await p.locator("aside").getByText("Help", { exact: true }).click();
    await see("How to use Harbor");
    await fits("manual");
    await p.fill("#manual-search", "forgot recovery");
    await see("Windows checks that it’s you");
    assert.equal(await p.locator(".manual details:visible").count(), 1);
    await fits("manual-found");
    await p.fill("#manual-search", "zebra");
    await see("Nothing found");
    await tap("Close");
    await p.keyboard.press("F1");
    await see("How to use Harbor");
    await tap("Close");

    // What used to be the small second window.
    await p.locator("aside").getByText("Settings", { exact: true }).click();
    await tap("This computer");
    await see("Its icon stays by the clock");
    await p.locator("[name=startup]").check();
    await p.getByText("Harbor will start with Windows").waitFor();
    await fits("computer");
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
    await see("Is this your own phone?");
    await fits("own");
    const reply = (path, body) => fetch("https://" + phone.address + "/api/v1/" + path, {
      method: "POST",
      headers: { "X-Harbor": "1", "Content-Type": "application/json", Authorization: "Bearer " + phone.key },
      body: JSON.stringify(body),
    });
    assert.equal((await reply("note", { text: "too early" })).status, 403);
    await tap("Yes, it’s mine");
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

    // Text from a phone waits for a free moment, then shows once.
    const said = "Gate code <b>4821</b>";
    assert.equal((await reply("note", { text: said })).status, 200);
    await see("Text from Pixel");
    assert.equal(await p.inputValue("#phone-note"), said);
    await fits("note");
    await tap("Copy");
    await p.locator("dialog").waitFor({ state: "hidden" });

    // Another phone was only allowed to look, and asks later.
    await tap("Pair phone");
    await tap("Android on this Wi-Fi");
    await p.locator('img[alt="Pairing code"]').waitFor();
    const guest = await pair("Tablet");
    await see("Is this your own phone?");
    await tap("No, only let it look");
    await see("can see server health");
    await tap("Done");
    const ask2 = () => fetch("https://" + guest.address + "/api/v1/ask", {
      method: "POST", headers: { "X-Harbor": "1", "Content-Type": "application/json", Authorization: "Bearer " + guest.key }, body: "{}",
    });
    assert.equal((await ask2()).status, 409);

    // A family phone gets a name and one shared album.
    await tap("Pair phone");
    await tap("Android on this Wi-Fi");
    await p.locator('img[alt="Pairing code"]').waitFor();
    const relative = await pair("android phone");
    await see("Is this your own phone?");
    await fits("family");
    await p.fill("#phone-name", "Mum");
    await tap("No, a family phone");
    await see("can open the family album now");
    await tap("Done");
    await p.getByText("Paired · Family phone").waitFor();
    const seen = await fetch("https://" + relative.address + "/api/v1/metrics", { headers: { "X-Harbor": "1", Authorization: "Bearer " + relative.key } });
    const role = await seen.json();
    assert.deepEqual([role.family, role.own, role.role], [true, false, "viewer"]);
    await p.locator("main").getByRole("button", { name: /^Mum/ }).click();
    assert.equal(await p.inputValue("#phone-name"), "Mum");
    assert.equal(await p.inputValue("[name=role]"), "family");
    await fits("phone");
    await p.fill("#phone-name", "Mother");
    await p.locator("dialog .primary").click();
    await p.locator("main").getByRole("button", { name: /^Mother/ }).waitFor();

    // A phone that lost its access can ask again, and the owner decides.
    await p.evaluate(async () => {
      const home = await api("home");
      await api("permissions", { id: home.phones.find((d) => d.name === "Pixel").id, role: "viewer" });
    });
    assert.equal((await reply("ask", {})).status, 200);
    await see("Is this your own phone?");
    await tap("No, only let it look");
    await p.locator("dialog").waitFor({ state: "hidden" });
    assert.equal((await ask2()).status, 409);

    await tap("Phone access");
    await see("On · Sample Home 5G");
    await fits("access");
    await tap("Turn off Wi-Fi access");
    await p.locator("dialog").getByRole("button", { name: "Turn on Wi-Fi access" }).waitFor();
    await assert.rejects(ask());
    await tap("Turn on Wi-Fi access");
    await see("On · Sample Home 5G");
    console.log("Wi-Fi pairing screens passed");

    // Signed out: a way back in without a second program.
    await p.context().clearCookies();
    await p.reload();
    await see("Welcome back");
    await tap("Close");
    await p.getByText("Sign in to see your server").waitFor();
    await p.screenshot({ path: "test-results/signed-out.png" });
    await tap("Sign in");
    await fits("signin-box");
    await p.locator("dialog").getByRole("button", { name: "Forgot password" }).click();
    await see("Look for the Windows question");
    await fits("forgot");
    await tap("Sign in with the new password");
    await see("Welcome back");
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
