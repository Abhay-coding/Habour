const { chromium } = require("playwright");
(async () => {
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  try {
    const p = await browser.newPage();
    p.setDefaultTimeout(4500);
    p.on("pageerror", (e) => {
      console.error(e);
      process.exitCode = 1;
    });
    p.on("response", (res) => {
      if (res.status() >= 400) {
        console.error(res.url(), res.status());
        process.exitCode = 1;
      }
    });
    await p.goto("http://127.0.0.1:" + (process.env.PORT || 8787));
    await p.waitForSelector(".hero");
    for (const width of [1440, 768, 360]) {
      await p.setViewportSize({ width, height: 900 });
      await p.screenshot({ path: "test-results/home" + width + ".png" });
      for (const label of ["Apps", "Files", "Activity", "Devices", "Home"]) {
        await p.locator("aside").getByText(label, { exact: true }).click();
        if (
          await p.evaluate(() => document.body.scrollWidth > window.innerWidth)
        )
          throw Error(label + width);
      }
    }
    await p.locator('[data-action="Files"]').first().click();
    await p.getByText("Trash", { exact: true }).click();
    await p.getByText("Lost photo.jpg", { exact: true }).first().click();
    await p.getByText("Restore", { exact: true }).click();
    await p.getByText("Library", { exact: true }).click();
    await p.getByText("Lost photo.jpg", { exact: true }).first().waitFor();
    if (process.env.TEST_SETUP_CODE) {
      const click = (name) =>
        p.getByRole("button", { name, exact: true }).first().click();
      await click("Demo");
      await p.fill("[name=name]", "Tester");
      await p.fill("[name=code]", process.env.TEST_SETUP_CODE);
      await p.fill("[name=password]", "test-only-password");
      await click("Create owner");
      await click("Saved");
      await click("Apps");
      await p.getByText("App catalog").waitFor();
      await p.waitForTimeout(5100);
      await p.getByText("Navidrome", { exact: true }).waitFor();
      for (const width of [1440, 768, 360]) {
        await p.setViewportSize({ width, height: 900 });
        await p.screenshot({ path: "test-results/apps" + width + ".png" });
        if (await p.evaluate(() => document.body.scrollWidth > innerWidth))
          throw Error("App catalog overflow");
      }
      await click("Review install");
      await p.locator("textarea").waitFor();
      await click("Close");
      await click("Add source");
      await p.fill("[name=name]", "sample");
      await p.fill("textarea", "services:\n  test:\n    image: alpine:3.22");
      await click("Save source");
      await p.getByText("sample", { exact: true }).waitFor();
      await click("Devices");
      await click("Storage");
      await p.getByText("Disk health").waitFor();
      await click("Close");
      await click("Files");
      await click("New folder");
      await p.fill("[name=name]", "Docs");
      await click("Create");
      await p.getByText("Docs", { exact: true }).first().waitFor();
      await click("Upload");
      await p.setInputFiles("[type=file]", {
        name: "note.txt",
        mimeType: "text/plain",
        buffer: Buffer.from("hello harbor"),
      });
      await p.locator("dialog .primary").click();
      await p.getByText("note.txt", { exact: true }).first().click();
      await click("Preview");
      await p.getByText("hello harbor").waitFor();
      await click("Close");
      if (process.env.TEST_PLAY) {
        await p.getByText("sample.mp4", { exact: true }).click();
        await click("Preview");
        await p.fill('[name="rate"]', "25");
        await click("Check playback");
        await p.waitForFunction(
          () => document.querySelector("video")?.readyState >= 2,
        );
        await click("Close");
      }
      await click("Activity");
      await click("Index files");
      await click("Approve");
      await click("Pause");
      await click("Focus mode");
      await p
        .getByRole("button", { name: "Exit focus mode", exact: true })
        .waitFor();
      for (const width of [1440, 768, 360]) {
        await p.setViewportSize({ width, height: 900 });
        await p.screenshot({ path: "test-results/compute" + width + ".png" });
        if (await p.evaluate(() => document.body.scrollWidth > innerWidth))
          throw Error("Compute overflow");
      }
      await click("Preferences");
      await p.fill("[name=processes]", "game.exe");
      await click("Save preferences");
      await click("Exit focus mode");
      await click("Resume");
      await click("Recovery");
      await click("Close");
      await click("Home");
      await p.reload();
      await p.waitForSelector(".hero");
      await click("Customize");
      await click("Sign out");
      await p.getByText("Welcome back").waitFor();
    }
    console.log("Browser flows passed");
  } finally {
    await browser.close();
  }
})();
