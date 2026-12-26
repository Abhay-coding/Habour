const { chromium, devices } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const base = "http://localhost:" + process.env.PORT;
const published = process.env.APP;

(async () => {
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  const open = async (options = {}, script) => {
    const context = await browser.newContext(options);
    if (script) await context.addInitScript(script);
    const p = await context.newPage();
    p.setDefaultTimeout(8000);
    p.on("pageerror", (e) => {
      console.error(e);
      process.exitCode = 1;
    });
    return p;
  };
  const tap = (p, name) => p.getByRole("button", { name, exact: true }).first().click();
  const fits = async (p, name) => {
    await p.screenshot({ path: "test-results/phone-" + name + ".png" });
    assert.equal(await p.evaluate(() => {
      const d = document.querySelector("dialog");
      return d.scrollWidth > d.clientWidth || document.body.scrollWidth > innerWidth;
    }), false, name + " overflows");
  };
  try {
    fs.mkdirSync("test-results", { recursive: true });
    const owner = await open();
    if (published) {
      await owner.goto(base);
      await owner.fill("[name=password]", "test-only-password");
      await owner.locator("dialog .primary").click();
    } else {
      await owner.goto(base + "/#setup/" + process.env.TEST_SETUP_CODE);
      await owner.fill("[name=name]", "Tester");
      await owner.fill("[name=password]", "test-only-password");
      await owner.locator("dialog .primary").click();
      await tap(owner, "Saved");
    }
    // Reloading before the sign-in reply arrives would drop it.
    await owner.locator("aside").getByText("Devices", { exact: true }).waitFor();
    const scan = async () => {
      fs.rmSync(process.env.LINK, { force: true });
      await owner.goto(base);
      await owner.locator("aside").getByText("Devices", { exact: true }).click();
      await tap(owner, "Pair phone");
      await owner.locator('img[alt="Tailscale download code"]').waitFor();
      await fits(owner, "tailscale");
      await tap(owner, "My phone is connected");
      await owner.locator('img[alt="Pairing code"]').waitFor();
      await fits(owner, "code");
      return base + "/#pair/" + fs.readFileSync(process.env.LINK, "utf8").split("/").pop();
    };
    const pair = async (p, name) => {
      await p.goto(await scan());
      await p.fill("[name=name]", name);
      await tap(p, "Pair this device");
      await owner.getByText("Phone paired", { exact: true }).waitFor();
    };

    // Android
    const pixel = await open({ ...devices["Pixel 7"] });
    await pair(pixel, "Pixel");
    if (published) {
      const link = pixel.getByRole("link", { name: "Get the Android app" });
      await link.waitFor();
      assert.equal(await link.getAttribute("href"), published);
      await fits(pixel, "android");
      // The browser may drop this page while Android installs the app.
      await pixel.reload();
      await link.waitFor();
      await tap(pixel, "Keep using the browser");
      await tap(pixel, "Use the app");
      await link.waitFor();
      const [reply] = await Promise.all([
        pixel.waitForResponse((r) => r.url().endsWith("/app-ticket")),
        tap(pixel, "Finish in the app"),
      ]);
      const { ticket, url } = await reply.json();
      assert.equal(url, "https://den.tail1.ts.net");
      const moved = await browser.newContext();
      const answer = await moved.request.post(base + "/api/v1/app-pair", {
        headers: { "X-Harbor": "1" }, data: { ticket },
      });
      assert.ok((await answer.json()).token);
      await pixel.goto("about:blank");
      await pixel.goto(base + "/#install");
      await pixel.getByText("Harbor moved to the app", { exact: true }).waitFor();
      await fits(pixel, "moved");
      const other = await open({ ...devices["Pixel 7"] });
      await pair(other, "Second");
      await other.goto("about:blank");
      await other.goto(base + "/#missing");
      await other.getByText("The app isn’t installed yet. Get it first.").waitFor();
    } else {
      await pixel.getByText("Add to Home screen", { exact: true }).waitFor();
      assert.equal(await pixel.getByRole("link", { name: "Get the Android app" }).count(), 0);
      await fits(pixel, "android-no-app");
    }
    assert.equal(await pixel.locator("link[rel=manifest]").count(), 1);

    // iPhone. The icon starts with none of the browser's cookies.
    const phone = devices["iPhone 13"];
    const settings = { userAgent: phone.userAgent, viewport: phone.viewport, isMobile: true, hasTouch: true };
    const safari = await open(settings);
    await pair(safari, "iPhone");
    await safari.getByText("Add to Home Screen", { exact: true }).waitFor();
    await fits(safari, "iphone");
    assert.equal(await safari.locator("link[rel=manifest]").count(), 0);
    const address = safari.url();
    assert.match(address, /#app\/[\w-]{43}$/);
    const asIcon = () => Object.defineProperty(navigator, "standalone", { value: true });
    const icon = await open(settings, asIcon);
    await icon.goto(address);
    await icon.locator(".dashboard-grid").waitFor();
    assert.equal(await icon.locator("dialog[open]").count(), 0);
    assert.equal(await icon.getByRole("button", { name: "Use the app" }).count(), 0);
    // The icon always opens the same address. It must keep working after its first use.
    await icon.goto("about:blank");
    await icon.goto(address);
    await icon.locator(".dashboard-grid").waitFor();
    const late = await open(settings, asIcon);
    await late.goto(address);
    await late.getByText("Pair this phone again", { exact: true }).waitFor();
    await fits(late, "expired");
    await safari.goto("about:blank");
    await safari.goto(address);
    await safari.getByText("Harbor moved to the app", { exact: true }).waitFor();

    // A computer gets no app card.
    const desk = await open();
    await pair(desk, "Desk");
    await desk.locator(".dashboard-grid").waitFor();
    await desk.waitForTimeout(300);
    assert.equal(await desk.locator("dialog[open]").count(), 0);
    for (const file of ["manifest.json", "icon-180.png", "icon-192.png", "icon-512.png"])
      assert.equal((await desk.request.get(base + "/static/" + file)).status(), 200);
    console.log("Phone pairing passed " + (published ? "with" : "without") + " a published app");
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
