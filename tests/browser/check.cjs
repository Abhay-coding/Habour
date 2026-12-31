const { chromium } = require("playwright");
(async () => {
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  try {
    const p = await browser.newPage();
    p.setDefaultTimeout(Number(process.env.HARBOR_BROWSER_TIMEOUT_MS) || 4500);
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
    const tap = name => p.getByRole("button", { name, exact:true }).first().click();
    await tap("Try the demo");
    await p.locator('[data-action="tourShare"]').click();
    await tap("Share via SMB");
    await tap("Confirm");
    await tap("Try the demo");
    await p.locator('[data-action="tourPlace"]').click();
    await p.locator('[data-action="tourWorker"]').click();
    await tap("View activity");
    await p.getByText(/Video assigned to Cedar/).first().waitFor();
    await p.locator("aside").getByText("Home", {exact:true}).click();
    await tap("Try the demo");
    await tap("Try camera uploads Copy a sample photo over Wi-Fi");
    await tap("Try upload");
    await p.getByText("Morning light.jpg", {exact:true}).waitFor();
    await tap("Try the demo");
    await p.locator('[data-action="queue"]').click();
    await p.getByText(/Atlas is streaming/).waitFor();
    await tap("Test scenarios");
    await tap("Offline");
    await p.getByText(/Unreachable/).waitFor();
    await tap("Change scenario");
    await tap("Full disk");
    await p.getByText("Disk nearly full").waitFor();
    await tap("Change scenario");
    await tap("Healthy");
    await p.locator('[data-action="Files"]').first().click();
    await p.getByText("Recycle bin", { exact: true }).click();
    await p.getByText("Lost photo.jpg", { exact: true }).first().click();
    await p.getByText("Restore", { exact: true }).click();
    await tap("Library");
    await p.getByText("Lost photo.jpg", { exact: true }).first().waitFor();
    if (process.env.TEST_SETUP_CODE) {
      const click = (name) =>
        p.getByRole("button", { name, exact: true }).first().click();
      const setupChecks = [];
      const recordSetupCheck = request => {
        if (/\/api\/v1\/(manage|readiness)$/.test(request.url())) setupChecks.push(request.url());
      };
      p.on("request", recordSetupCheck);
      await p.goto("http://127.0.0.1:" + process.env.PORT + "/#setup/" + process.env.TEST_SETUP_CODE);
      await p.reload();
      await p.fill("[name=name]", "Tester");
      if(await p.locator("[name=code]").count() || p.url().includes("#setup")) throw Error("Desktop setup still needs a code");
      await p.fill("[name=password]", "test-only-password");
      await click("Create owner");
      await click("Saved");
      await p.locator(".hero").waitFor();
      p.off("request", recordSetupCheck);
      if (setupChecks.length) throw Error("First launch checked optional setup before Home opened");
      await click("Customize");
      await click("Move Storage up");
      await click("Move Storage up");
      await p.selectOption("#widget-disk", "full");
      await p.selectOption("#widget-ram", "hidden");
      await p.getByLabel("Animated wallpaper").check();
      for (const width of [360,768,1440]) {
        await p.setViewportSize({width,height:900});
        await p.screenshot({path:"test-results/layout"+width+".png"});
        if (await p.locator("dialog").evaluate(d => d.scrollWidth > d.clientWidth))
          throw Error("Layout editor overflow");
      }
      await click("Save changes");
      await p.locator(".tile-full").waitFor();
      await p.emulateMedia({reducedMotion:"reduce"});
      await p.reload();
      await p.locator(".hero canvas").waitFor();
      const labels = await p.locator(".metric .label").allTextContents();
      if (labels.join(",") !== "Storage,CPU usage") throw Error("Lost home layout " + labels);
      if (await p.locator(".hero canvas").evaluate(c => getComputedStyle(c).animationName !== "none"))
        throw Error("Wallpaper moved under reduced motion");
      await p.keyboard.press("Control+k");
      await p.locator("#term").fill("upload");
      await p.locator('dialog [data-action="upload"]').waitFor();
      await p.keyboard.press("Escape");
      await click("Customize");
      await click("Reset layout");
      await click("Save changes");
      await p.locator(".metric").nth(2).waitFor();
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
      await p.locator("dialog").getByText("Docker was not found on the server.").waitFor();
      const originalYaml = await p.locator("textarea").inputValue();
      await p.fill("textarea", "services:\n  demo:\n    image: alpine:3.22\n    environment:\n      TOKEN: private-value");
      await click("Review changes");
      await p.getByText("Environment keys · TOKEN").waitFor();
      if ((await p.locator("dialog").innerText()).includes("private-value")) throw Error("Secret in review");
      if (await p.getByRole("button", { name: "Install app", exact: true }).count())
        throw Error("Install was offered without Docker");
      const connectedDocker = async route => {
        if (route.request().method() !== "GET") return route.continue();
        const response = await route.fetch();
        await route.fulfill({ response, json: { ...await response.json(), online: true, docker_status: "connected" } });
      };
      await p.route("**/api/v1/manage", connectedDocker);
      await click("Check Docker again");
      await p.getByRole("button", { name: "Install app", exact: true }).waitFor();
      await p.unroute("**/api/v1/manage", connectedDocker);
      await click("Install app");
      await p.locator("dialog").getByText("Docker was not found on the server.").waitFor();
      await p.getByRole("button", { name: "Check Docker again", exact: true }).waitFor();
      await click("Edit configuration");
      if (!(await p.locator("textarea").inputValue()).includes("private-value")) throw Error("Lost draft");
      await p.fill("textarea", originalYaml);
      await click("Close");
      await click("Import Compose");
      await p.locator("dialog").getByText("Docker was not found on the server.").waitFor();
      await p.fill("[name=name]", "import-offline");
      await p.fill("textarea", "services:\n  test:\n    image: alpine:3.22");
      await click("Review changes");
      await p.getByRole("heading", { name: "Review import-offline" }).waitFor();
      if (await p.getByRole("button", { name: "Install app", exact: true }).count())
        throw Error("Compose import offered installation without Docker");
      await click("Close");
      await click("Add source");
      await p.fill("[name=name]", "sample");
      await p.fill("textarea", "services:\n  test:\n    image: alpine:3.22");
      await click("Save source");
      await p.getByText("sample", { exact: true }).waitFor();
      await click("Devices");
      await click("Server checks");
      await p.getByText("HTTPS address", { exact: true }).waitFor();
      await p.getByText("Harbor answered on this server.", { exact: true }).waitFor();
      await p.getByText("The private address did not reach this Harbor server.", { exact: true }).waitFor();
      await click("Check again");
      await p.getByText("The private address reached this Harbor server.", { exact: true }).waitFor();
      await p.getByText(/turn off Wi-Fi on your phone/).waitFor();
      for (const width of [1440, 768, 360]) {
        await p.setViewportSize({width, height:900});
        const checks = p.locator("dialog");
        await checks.getByText("What needs attention").waitFor();
        if (await checks.evaluate(d => d.scrollWidth > d.clientWidth)) throw Error("Server checks overflow");
        await checks.screenshot({path:"test-results/checks"+width+".png"});
      }
      await p.locator('dialog [data-action="auto:updates"]').click();
      await p.getByRole("heading", {name:"Harbor updates"}).waitFor();
      await click("Close");
      await click("Server checks");
      await p.locator('dialog [data-action="auto:recovery"]').click();
      await p.getByRole("heading", {name:"Recovery readiness"}).waitFor();
      await click("Close");
      await click("Server checks");
      await p.locator('dialog [data-action="protection"]').click();
      await p.getByText("Backup coverage", {exact:true}).waitFor();
      await p.getByText("Recover to a new folder").click();
      await p.getByText("python -m harbor.restore recovered", {exact:true}).waitFor();
      await click("Close");
      await click("Household");
      await click("Add member");
      await p.fill("[name=name]", "Jamie");
      await p.fill("[name=password]", "test-household-password");
      await click("Create account");
      await p.getByText("viewer", { exact: true }).waitFor();
      await click("Close");
      await click("Pair phone");
      await p.locator('dialog img[alt="Pairing code"]').waitFor();
      const oldCode = await p.locator("dialog img").getAttribute("src");
      await click("New code");
      await p.waitForFunction((old) => document.querySelector("dialog img")?.src !== old, oldCode);
      const cancelled = p.waitForResponse((r) =>
        r.url().endsWith("/pair-status") && r.request().postDataJSON()?.cancel);
      await click("Cancel");
      await cancelled;
      await click("Pair phone");
      await p.route("**/api/v1/pair-status", (route) =>
        route.fulfill({ json: { status: "paired", name: "Office <phone>" } }));
      await p.getByText("Office <phone>", { exact: true }).waitFor();
      await p.unroute("**/api/v1/pair-status");
      await click("Done");
      await click("Pair worker");
      await p.getByText("Pair a worker", { exact: true }).waitFor();
      await p.getByLabel("Worker invitation").waitFor();
      await click("New code");
      await p.getByLabel("Worker invitation").waitFor();
      const agent = await browser.newContext();
      const endpoint = new URL("/api/v1/worker/", p.url()).href;
      const pair = await agent.request.post(endpoint + "pair", {
        headers: { "X-Harbor": "1" },
        data: {
          name: "Studio PC",
          code: await p.locator("dialog pre").last().textContent(),
        },
      });
      if (!pair.ok()) throw Error("Pairing failed");
      const headers = {
        "X-Harbor": "1",
        Authorization: "Bearer " + (await pair.json()).token,
      };
      const stats = {
        cores: 8,
        cpu: 12,
        ram: 4096,
        free: 5368709120,
        arch: "x64",
        ffmpeg: true,
        hot: false,
        battery: false,
      };
      await agent.request.post(endpoint + "poll", { headers, data: stats });
      await p.getByText("Worker paired", { exact: true }).waitFor();
      await p.locator("dialog b").filter({ hasText: "Studio PC" }).waitFor();
      await click("Done");
      const studio = p
        .locator(".topology")
        .getByRole("button", { name: /Studio PC/ });
      await studio.waitFor();
      await p.getByText("1 of 1 available").waitFor();
      await click("Refresh workers");
      for (const width of [1440, 768, 360]) {
        await p.setViewportSize({ width, height: 900 });
        if (await p.evaluate(() => document.body.scrollWidth > innerWidth))
          throw Error("Worker layout overflow");
        await p
          .locator(".topology")
          .screenshot({ path: "test-results/map" + width + ".png" });
      }
      if (process.env.TEST_PLAY) {
        const planned = await p.request.post(
          new URL("/api/v1/compute", p.url()).href,
          {
            headers: { "X-Harbor": "1" },
            data: {
              op: "plan",
              path: "sample.mp4",
              client: { codecs: ["h264"], types: ["video/mp4"], width: 144 },
            },
          },
        );
        if (!planned.ok()) throw Error("Could not queue sample");
        await click("Activity");
        await click("Send to worker");
        await p.locator("dialog").getByText(/Estimated .* Wh/).waitFor();
        await click("Choose automatically");
        await p.locator("dialog input[type=checkbox]").check();
        await click("Approve & schedule");
        await p
          .locator(".work")
          .getByText(/Assigned.*estimated/)
          .waitFor();
        await click("Pause");
        await p
          .locator(".work")
          .getByText(/Paused/)
          .waitFor();
        await click("Devices");
        await p.getByText("Placement history").waitFor();
      }
      await studio.click();
      await p.fill("[name=start]", "7");
      await click("Save availability");
      await p.locator("dialog").waitFor({ state: "hidden" });
      await studio.click();
      if ((await p.inputValue("[name=start]")) !== "7")
        throw Error("Policy did not persist");
      await click("Revoke worker");
      await click("Revoke access");
      await studio.waitFor({ state: "hidden" });
      if (
        (
          await agent.request.post(endpoint + "poll", { headers, data: stats })
        ).status() !== 401
      )
        throw Error("Revoked worker still connected");
      await agent.close();
      await click("Storage");
      await p.getByRole("heading", { name: "Disk health", exact: true }).waitFor();
      await click("Close");
      await click("Files");
      await click("Photos");
      await p.getByText("Photos & videos").waitFor();
      await click("Review duplicates");
      await p.getByText(/Run an encrypted backup first/).waitFor();
      await click("Close");
      await click("Library");
      await click("Shared files");
      await p.getByText("Nothing here yet").first().waitFor();
      await click("Close");
      await p.route("**/api/v1/files?*", route => route.abort(), {times:1});
      await click("Library");
      await p.getByText("Cannot open this location").waitFor();
      if (await p.locator("#file-tools [data-action=upload]").count())
        throw Error("Unavailable folders must not offer uploads");
      await click("Try again");
      await p.locator("#file-sort").waitFor();
      await click("Drives");
      await p.getByText("Library location").waitFor();
      await p.getByText("USB or network drive").click();
      await click("Close");
      await click("New folder");
      await p.fill("[name=name]", "Docs");
      await click("Create");
      await p.getByText("Docs", { exact: true }).first().waitFor();
      let resumeUpload;
      const held = new Promise(resolve => { resumeUpload = resolve; });
      await p.route("**/api/v1/file", async route => {
        await held;
        await route.continue();
      }, {times:1});
      await click("Upload");
      await p.setInputFiles("[type=file]", {
        name: "note.txt",
        mimeType: "text/plain",
        buffer: Buffer.from("hello harbor"),
      });
      await p.locator("dialog .primary").click();
      await click("Activity");
      await p.locator("#transfer progress").waitFor();
      resumeUpload();
      await p.getByText("Upload complete").waitFor();
      await click("Files");
      await p.getByText("note.txt", { exact: true }).first().click();
      await click("Preview");
      await p.getByText("hello harbor").waitFor();
      await click("Close");
      await p.getByText("Upload complete").waitFor();
      await click("Dismiss");
      for (const width of [1440,768,360]) {
        await p.setViewportSize({width,height:900});
        await p.screenshot({path:"test-results/files"+width+".png"});
        if (await p.evaluate(() => document.body.scrollWidth > innerWidth))
          throw Error("Files overflow " + width);
      }
      await p.selectOption("#file-sort", "size");
      await p.locator("#results .row").filter({hasText:"note.txt"}).click();
      await click("Move or rename");
      await p.locator("#folder-options button").filter({hasText:"Docs"}).click();
      await p.getByText("Save as · Library / Docs / note.txt").waitFor();
      await click("Move");
      await p.locator("#results .row").filter({hasText:"Docs"}).click();
      await click("Open folder");
      await p.locator("#results .row").filter({hasText:"note.txt"}).click();
      await click("Move or rename");
      await click("Up one level");
      await click("Move");
      await p.getByText("This folder is empty").waitFor();
      await click("All files");
      await click("Search this folder");
      await p.fill("[name=q]", "note");
      await click("Find");
      await p.getByText("1 item including subfolders").waitFor();
      await click("note");
      await p.getByText("Docs", {exact:true}).first().click();
      await click("Sync folder");
      await click("Preview sync");
      await p.getByText("Folders match").waitFor();
      await click("Close");
      await p.getByText("Docs", {exact:true}).first().click();
      await click("Create ZIP");
      await p.locator("dialog .primary").click();
      await p.getByText("Docs.zip",{exact:true}).waitFor();
      await click("Versions");
      await p.getByText("No previous versions yet").waitFor();
      await click("Library");
      await p.getByText("Docs",{exact:true}).first().click();
      await click("Close");
      await p.getByText("note.txt", { exact: true }).first().click();
      await click("Move to recycle bin");
      await click("Move to recycle bin");
      await click("Recycle bin");
      await p.getByText(/^Deletes /).waitFor();
      for (const width of [1440, 768, 360]) {
        await p.setViewportSize({ width, height: 900 });
        await p
          .locator("#page")
          .screenshot({ path: "test-results/bin" + width + ".png" });
        if (await p.evaluate(() => document.body.scrollWidth > innerWidth))
          throw Error("Recycle bin overflow");
      }
      await p.getByRole("button", { name: /note.txt.*Deletes/ }).click();
      await click("Restore");
      await p.getByText("Your recycle bin is empty").waitFor();
      await click("Library");
      await p.getByText("note.txt", { exact: true }).first().waitFor();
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
      await p.getByText("Harbor is on watch").waitFor();
      for (const width of [1440, 768, 360]) {
        await p.setViewportSize({width, height:900});
        await p.locator("#autonomy").screenshot({path:"test-results/autonomy" + width + ".png"});
        if (await p.evaluate(() => document.body.scrollWidth > innerWidth))
          throw Error("Autonomy overflow");
      }
      await click("Pause all");
      await p.getByText("Automation is paused").waitFor();
      await p.locator("#autonomy").screenshot({path:"test-results/autonomy-paused.png"});
      await click("Resume");
      await p.getByText("Harbor is on watch").waitFor();
      for (const name of ["learned", "hardware", "energy", "resources", "protection", "repairs", "plan", "switches", "updates", "recovery", "reports", "timeline"]) {
        await p.locator('#autonomy [data-action="auto:' + name + '"]:visible').first().click();
        await p.locator("dialog[open]").waitFor();
        for (const width of [1440, 768, 360]) {
          await p.setViewportSize({width, height:900});
          await p.locator("dialog").screenshot({path:"test-results/auto-" + name + width + ".png"});
          if (await p.locator("dialog").evaluate((d) => d.scrollWidth > d.clientWidth))
            throw Error("Autonomy dialog overflow " + name);
        }
        if (name === "recovery") {
          await click("Run a drill now");
          await p.getByRole("heading", {name:"Recovery readiness"}).waitFor();
          await p.getByText("Dashboard started from the saved settings").waitFor({timeout:30000});
          await p.locator("dialog").screenshot({path:"test-results/auto-drill.png"});
        }
        await click("Close");
      }
      await p.locator('[data-action="auto:switches"]').click();
      await p.getByLabel(/Recovery drills/).uncheck();
      await click("Save choices");
      await p.getByText("4 of 7 on").waitFor();
      await p.locator('[data-action="auto:switches"]').click();
      await p.getByLabel(/Recovery drills/).check();
      await click("Save choices");
      await p.getByText("5 of 7 on").waitFor();
      // Learning can be paused, resumed and forgotten. Energy settings survive a reload.
      await p.locator('#autonomy [data-action="auto:learned"]').click();
      await click("Pause learning");
      await p.getByText(/Learning paused since/).waitFor();
      await click("Resume learning");
      await p.locator("dialog").getByRole("button", {name:"Pause learning"}).waitFor();
      await click("Forget what it learned");
      await click("Yes, forget everything");
      await p.locator('dialog').getByRole("button", {name:"Pause learning"}).waitFor();
      await click("Close");
      await p.locator('#autonomy [data-action="auto:energy"]').click();
      await p.locator("[name=profile]").selectOption("saver");
      await p.fill("[name=idle]", "8");
      await p.fill("[name=busy]", "30");
      await p.fill("[name=price]", "7.5");
      await click("Save energy settings");
      await p.locator("dialog").waitFor({state:"hidden"});
      await p.locator('#autonomy [data-action="auto:energy"]').click();
      if (await p.locator("[name=profile]").inputValue() !== "saver" || await p.locator("[name=price]").inputValue() !== "7.5")
        throw Error("Energy settings were not kept");
      await click("Close");
      if (process.env.AUTONOMY_SAMPLE) {
        const body = require("fs").readFileSync(process.env.AUTONOMY_SAMPLE, "utf8");
        await p.route("**/api/v1/autonomy", (route) => route.fulfill({contentType:"application/json", body}));
        await click("Home");
        await click("Activity");
        await p.getByText("postgres is failing").waitFor();
        await p.getByText("Needs your decision").waitFor();
        for (const width of [1440, 768, 360]) {
          await p.setViewportSize({width, height:900});
          await p.locator("#autonomy").screenshot({path:"test-results/full" + width + ".png"});
          if (await p.evaluate(() => document.body.scrollWidth > innerWidth))
            throw Error("Filled autonomy overflow " + width);
        }
        const first = p.locator("#autonomy details.story").first();
        await first.locator("summary").focus();
        await p.keyboard.press("Enter");
        await first.getByText("Why", {exact:true}).waitFor();
        await p.locator("#autonomy .halves").screenshot({path:"test-results/story360.png"});
        for (const name of ["learned", "hardware", "energy", "resources", "protection", "repairs", "timeline"]) {
          await p.locator('#autonomy [data-action="auto:' + name + '"]:visible').first().click();
          await p.locator("dialog[open]").waitFor();
          if (name === "resources") {
            await p.locator("dialog").getByText("Seen on 4 of 5 comparable days.").waitFor();
            await p.locator("dialog").getByText("Missed twice.", {exact:false}).waitFor();
          }
          if (name === "repairs") {
            await p.locator("dialog").getByText("Coordinated recovery").waitFor();
            await p.locator("dialog").getByText("Check order · Postgres → Music").waitFor();
            await p.locator("dialog").getByText("3 observations · Work delayed", {exact:false}).waitFor();
            await p.locator("dialog").getByText("Two failures despite delays", {exact:false}).waitFor();
            await p.locator("dialog").getByText("First clear reading.", {exact:false}).waitFor();
            await p.locator("dialog").getByText("1 of 3 services stable").waitFor();
            await p.locator("dialog").getByText("Music · One restart at most", {exact:false}).waitFor();
            await p.locator("dialog").getByText("Typical time to return · 1.5 h", {exact:false}).waitFor();
            await p.locator("dialog").getByText("Processor priority restored").waitFor();
            await p.locator("dialog").getByText("Incident prevention").waitFor();
            await p.locator("dialog").getByText("three days each: Music", {exact:false}).waitFor();
            await p.locator("dialog").getByText("Memory and restarts").waitFor();
            await p.locator("dialog").getByText("Dependency postgres is missing or unhealthy. No restart attempt used.", {exact:false}).waitFor();
            await p.locator("dialog").getByText("Waiting for a day of sustained growth", {exact:false}).waitFor();
            await p.locator("dialog").getByText("Waiting for three fresh readings", {exact:false}).waitFor();
            await p.locator("dialog").getByText("3 of 3 attempts used").waitFor();
            await p.locator("dialog").getByText("Next slot opens", {exact:false}).waitFor();
            await p.locator("dialog").getByText("Navidrome", {exact:false}).waitFor();
            await p.locator("dialog").getByText("Needs postgres", {exact:false}).waitFor();
            await p.locator("dialog").getByText("First check passed", {exact:false}).waitFor();
            await p.locator("dialog").getByText("typically in 60 seconds", {exact:false}).waitFor();
            await p.locator("dialog").getByText("6 of 15 healthy minutes", {exact:false}).waitFor();
          }
          for (const width of [1440, 768, 360]) {
            await p.setViewportSize({width, height:900});
            await p.locator("dialog").screenshot({path:"test-results/full-" + name + width + ".png"});
            if (await p.locator("dialog").evaluate((d) => d.scrollWidth > d.clientWidth))
              throw Error("Filled dialog overflow " + name + width);
          }
          await click("Close");
        }
        await p.unroute("**/api/v1/autonomy");
        await click("Home");
        await click("Activity");
        await p.getByText("Harbor is on watch").waitFor();
      }
      await p.locator('[data-action="compute:center"]').click();
      await p.getByText("Usage pattern", {exact:true}).waitFor();
      for (const width of [1440, 768, 360]) {
        await p.setViewportSize({width, height:900});
        await p.locator("dialog").screenshot({path:"test-results/center" + width + ".png"});
        if (await p.locator("dialog").evaluate((d) => d.scrollWidth > d.clientWidth))
          throw Error("Self-healing center overflow");
      }
      await p.locator('dialog [data-action="compute:coordination"]').click();
      await p.getByText("One local job at a time").waitFor();
      await p.locator("dialog").screenshot({path:"test-results/plan360.png"});
      if (await p.locator("dialog").evaluate((d) => d.scrollWidth > d.clientWidth))
        throw Error("Maintenance plan overflow");
      await click("Back");
      await p.locator('dialog [data-action="compute:learning"]').click();
      await p.getByText(/No completed forecasts/).waitFor();
      await click("Reset learning");
      await click("Confirm reset");
      await p.getByText(/Learning your routine/).waitFor();
      await p.locator("dialog").screenshot({path:"test-results/learning360.png"});
      if (await p.locator("dialog").evaluate((d) => d.scrollWidth > d.clientWidth))
        throw Error("Prediction accuracy overflow");
      await click("Back");
      await p.locator('dialog [data-action="compute:routines"]').click();
      await p.getByLabel("Refresh the search index daily").check();
      await click("Save routines");
      await p.getByText(/Daily index on/).waitFor();
      await p.locator('dialog [data-action="compute:routines"]').click();
      await p.getByLabel("Refresh the search index daily").uncheck();
      await click("Save routines");
      await p.getByText(/Daily index off/).waitFor();
      await p.route("**/api/v1/compute", async (route) => {
        const response = await route.fetch();
        const data = await response.json();
        data.pilot = {days:[{observed:true, recovered:2, seconds:840, manual:1, stalls:1}]};
        data.routines.reports = [{
          date:"2026-12-20", samples:235, cpu:19, ram:74, temp:65, tracked:225, limits:34, holds:7,
        }];
        await route.fulfill({response, json:data});
      });
      await p.locator('dialog [data-action="compute:reports"]').click();
      await p.getByText(/34 showed reduced load/).waitFor();
      await p.getByText(/Average recovery · 7 min/).waitFor();
      if (await p.locator("dialog").evaluate(d => d.scrollWidth > d.clientWidth))
        throw Error("Daily reports overflow");
      await p.unroute("**/api/v1/compute");
      await p.locator("dialog").screenshot({path:"test-results/daily-report.png"});
      await click("Close");
      await p.locator('[data-action="compute:care"]').click();
      await p.getByText(/Battery health/).first().waitFor();
      await p.getByText(/files per batch/).first().waitFor();
      await p.getByLabel("Automatic recovery").uncheck();
      await click("Save server care");
      await p.getByText(/Basic ·/).first().waitFor();
      await p.locator('[data-action="compute:care"]').click();
      await p.getByLabel("Automatic recovery").check();
      for (const width of [1440, 768, 360]) {
        await p.setViewportSize({ width, height: 900 });
        await p.locator("dialog").screenshot({ path: "test-results/care" + width + ".png" });
        if (await p.locator("dialog").evaluate((d) => d.scrollWidth > d.clientWidth))
          throw Error("Server care overflow");
      }
      await click("Save server care");
      const recoveryUrl = "**/api/v1/compute?services=1";
      await p.route(recoveryUrl, (route) => route.fulfill({ json: {
        services: [{ id: "music", name: "Music server" }],
        rules: { music: { attempts: 0, status: "Repeated failure · automatic restarts paused",
          alert: "Check the app logs and upstream services.", report: {
          occurrences: 3, priorRepairs: 2,
          diagnosis: "Docker health check failed. Check app logs and upstream services.",
          started: 1700000000, checked: 1700000060, attempts: 0,
        } } },
      } }));
      await p.locator('[data-action="compute:recovery"]').click();
      await p.getByText("Recovery report", { exact: true }).click();
      await p.getByText(/Docker health check failed/).waitFor();
      await p.getByText("3 matching incidents", {exact:true}).waitFor();
      await p.locator('dialog p[role="status"]').filter({hasText:"Check the app logs and upstream services"}).waitFor();
      await p.unroute(recoveryUrl);
      await p.locator("dialog").screenshot({ path: "test-results/recovery-report.png" });
      await p.getByText(/one service per check/).waitFor();
      if (await p.locator("dialog").evaluate((d) => d.scrollWidth > d.clientWidth))
        throw Error("Service recovery overflow");
      await click("Close");
      await p.locator('[data-action="compute:network"]').click();
      await p.getByText(/Harbor reconnects private access that you turned on/).waitFor();
      await click("Close");
      await p.locator('[data-action="compute:health"]').click();
      await p.getByText(/Only the largest deduction/).waitFor();
      await p.locator("dialog").screenshot({path:"test-results/health360.png"});
      if (await p.locator("dialog").evaluate((d) => d.scrollWidth > d.clientWidth))
        throw Error("Server health overflow");
      await p.locator('dialog [data-action="compute:storage"]').click();
      await p.getByText("Automatic restore check", {exact:true}).waitFor();
      await click("Close");
      const predictive = p.locator('[data-action="compute:predictive"]');
      await predictive.click();
      const prediction = p.getByLabel("Use predictive maintenance");
      await prediction.waitFor();
      await p.getByText("Drive reliability", { exact: true }).waitFor();
      await p.getByText("Battery trend", { exact: true }).waitFor();
      await p.locator("dialog").screenshot({ path: "test-results/predictive360.png" });
      if (await p.locator("dialog").evaluate((d) => d.scrollWidth > d.clientWidth))
        throw Error("Predictive maintenance overflow");
      await prediction.uncheck();
      await click("Save maintenance");
      await p.locator("dialog").waitFor({state:"hidden"});
      await predictive.click();
      await prediction.waitFor();
      if (await prediction.isChecked()) throw Error("Prediction preference did not persist");
      await prediction.check();
      await click("Save maintenance");
      const storage = p.locator('[data-action="compute:storage"]');
      await storage.click();
      const cleanup = p.getByLabel("Clean unused playback copies");
      await cleanup.uncheck();
      await click("Save storage care");
      await p.locator("dialog").waitFor({state:"hidden"});
      await storage.click();
      await cleanup.waitFor();
      if (await cleanup.isChecked()) throw Error("Storage preference did not persist");
      await cleanup.check();
      for (const width of [1440, 768, 360]) {
        await p.setViewportSize({ width, height: 900 });
        await p.locator("dialog").screenshot({ path: "test-results/storage" + width + ".png" });
        if (await p.locator("dialog").evaluate((d) => d.scrollWidth > d.clientWidth))
          throw Error("Storage care overflow");
      }
      await click("Save storage care");
      // Saving replaces the activity controls before returning focus.
      await p.locator('[data-action="compute:storage"]:focus').waitFor();
      const queued = p.waitForResponse((r) =>
        r.url().endsWith("/api/v1/compute") && r.request().method() === "POST" &&
        r.request().postDataJSON().op === "index");
      await click("Index files");
      if (!(await queued).ok()) throw Error("Index request failed");
      const reviewJobs = p.locator('[data-action="compute:group/review"]');
      await reviewJobs.locator("strong").filter({hasText:/^[1-9]/}).waitFor();
      await p.locator(".queue-summary").screenshot({path:"test-results/queue.png"});
      await reviewJobs.click();
      await p.locator("dialog .work").first().waitFor();
      await click("Close");
      await click("View queue");
      if (!(await p.locator("#queue-heading:focus").count())) throw Error("Lost queue focus");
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
      await click("Use recovery key");
      await p.getByText("Recover account", { exact: true }).waitFor();
      await click("Close");
      await click("Sign in");
      await p.fill("[name=member]", "Jamie");
      await p.fill("[name=password]", "test-household-password");
      await p.locator("dialog .primary").click();
      await p.getByText("Jamie · viewer").waitFor();
      for (const width of [1440, 768, 360]) {
        await p.setViewportSize({ width, height: 900 });
        await p
          .locator("main")
          .screenshot({ path: "test-results/house" + width + ".png" });
        if (await p.evaluate(() => document.body.scrollWidth > innerWidth))
          throw Error("Household overflow");
      }
      await click("Sign out");
      await p.getByText("Welcome back").waitFor();
    }
    if (process.env.WIZARD_PORT) {
      await p.goto(
        "http://127.0.0.1:" + process.env.WIZARD_PORT + "/#test-only",
      );
      await p.getByText("Verify backup", { exact: true }).click();
      await p.getByText("Preview files", { exact: true }).click();
      await p.getByText("holiday.jpg", { exact: true }).waitFor();
      for (const width of [1440, 768, 360]) {
        await p.setViewportSize({ width, height: 900 });
        if (await p.evaluate(() => document.body.scrollWidth > innerWidth))
          throw Error("Recovery wizard overflow");
        await p
          .locator("main")
          .screenshot({ path: "test-results/restore" + width + ".png" });
      }
      await p.getByText("Restore to new directory", { exact: true }).click();
      await p.getByText("Recovery complete", { exact: true }).waitFor();
    }
    console.log("Browser flows passed");
  } finally {
    await browser.close();
  }
})();
