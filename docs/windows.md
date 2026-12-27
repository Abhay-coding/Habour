## Start Harbor on Windows x64

1. Download **Harbor.exe** from [GitHub Releases](https://github.com/Abhay-coding/Habour/releases/tag/v0.2.42). This preview is unsigned, so Windows may show an unknown-publisher warning. To verify the download, compare `Get-FileHash .\Harbor.exe` in PowerShell with **Harbor.exe.sha256**.
2. Open the EXE and choose **Start my server**. No Python installation or administrator access is needed for local use.
3. Harbor opens in its own window. Create your owner account there and save the recovery key somewhere safe. The window uses Chrome if that is your default browser, and Microsoft Edge otherwise. Without either, Harbor opens in a normal browser tab.

Harbor has one window. Closing it leaves the server running, with an icon by the Windows clock. Choose the icon, or open Harbor.exe again, to bring the window back. **Settings → This computer** stops Harbor, opens the data folder and starts Harbor with Windows. **Help**, or F1, opens a short manual. The first time, Harbor asks whether this PC is your server or a helper for another one. The default address is `http://127.0.0.1:8787`. Data stays in `%LOCALAPPDATA%\Harbor\Data` when you replace the EXE. Existing source installations are separate. To reuse one, stop it, back up its data and set `HARBOR_HOME` to its data directory before launch.

## Forgot your password

If you have the recovery key, choose **Use recovery key** on the sign-in screen. Without it, use the PC that runs Harbor:

1. On the sign-in screen, or from the icon by the clock, choose **Forgot password**.
2. Confirm it’s you with your Windows PIN, fingerprint or face. Without Windows Hello, Windows asks for your account password. Harbor passes it to Windows to check and doesn't save it. An account with no password is refused, so add one first in Windows Settings → Accounts → Sign-in options.
3. Choose a new password and save the new recovery key.

Files, settings and household accounts stay. Every phone and browser is signed out, and shared links and worker PCs are removed. The reset appears in the activity list. Phones and other computers can't ask for it. Anyone who can pass your Windows sign-in can use it.

## Pair a phone

### Android on your home Wi-Fi

No account and no Tailscale. The phone and this PC must be on the same network.

1. In the dashboard open **Devices → Pair phone** and choose **Android on this Wi-Fi**.
2. The first time, Harbor shows the network's name. Choose **Yes, this is home** only at home. If Windows asks about Harbor, choose **Allow**. This needs a Windows administrator account.
3. Scan the code with the phone's camera. Tap **Get the app** and install it, then return to the page and tap **Finish in the app**.
4. Check the server's name and tap **Connect**.
5. The laptop asks **Is this your own phone?** Choose **Yes, it’s mine** to allow [photos, files and controls](cloud.md#your-own-phone), **No, a family phone** for the [family album](cloud.md#family-album), or **No, only let it look**.

The code works once, for 15 minutes, while its window is open. Access starts read-only.

Harbor listens on port 8788 of that network only, and stops when the PC joins a network you haven't approved. Phones can pair and use phone actions there. The dashboard and sign-in are not reachable. The connection is encrypted with a key kept in `wifi.key` in the data folder. Phones trust that key only, so losing it means pairing them again. Backups and exports leave it out. **Devices → Phone access** turns this off.

If the phone can't connect, open **Phone can't connect?** under the code. A **Cancel** in the Windows question stays in force until you allow Harbor in Windows Security.

### Use it away from home

This is optional and off until you turn it on. Do it once, on the PC itself. The phone needs nothing extra.

1. Open **Devices → Use away from home** and choose **Set it up**.
2. If Tailscale is missing, choose **Install Tailscale**. Harbor downloads it from tailscale.com, about 170 MB, and runs it only if its checksum and signature are right. Choose **Yes** when Windows asks.
3. Sign in with Google, Microsoft, Apple or GitHub on the page that opens.
4. Allow **Funnel** on the next page. Harbor continues by itself.
5. Open the Harbor app once at home so the phone learns the address. Turn off the phone's Wi-Fi and open Harbor again to check.

Your server then has a public address. Only phones you paired get an answer. Pairing, sign-in and the dashboard are refused there. The address, such as `harbor.example.ts.net`, appears in a public list of certificates. If you already use Tailscale, your existing computer name is used, so rename it in Tailscale first if it is private.

The PC must be on, awake and online. Tailscale limits the speed. Its sign-in expires after about six months unless you turn off key expiry for this computer in the Tailscale admin console. **Turn off** closes the address but leaves Tailscale installed.

### iPhone, or through Tailscale

1. On the PC open **Devices → Pair phone → iPhone, or through Tailscale** and choose **Set it up**. Harbor installs Tailscale if it's missing, opens the page where you sign in and asks for HTTPS if your network needs it. This is once only.
2. Choose **Pair an iPhone or phone**. If the phone doesn't have Tailscale yet, scan the first code to get it. Then choose **My phone is connected** and scan the pairing code with your phone camera within two minutes. Keep the code private.
3. Open the link, name your phone and tap **Pair this device**. Access starts read-only. The owner can grant controls or revoke access in **Devices**.
4. Choose how to open Harbor from now on:
   - **Android** · Tap **Get the Android app** and install it. Android asks you to allow installs from your browser, because the app doesn't come from the Play Store. Return to the page and tap **Finish in the app**, then check the server address and tap **Connect**.
   - **iPhone** · Tap **Share → Add to Home Screen → Add**, then open Harbor from its new icon within 15 minutes.
   - **Neither** · Keep using the browser. **Use the app** on the phone's Harbor page brings these steps back.

Check the device name on the confirmation screen. Revoke an unfamiliar device immediately. **New code** replaces the previous invitation. **Cancel** or closing the dialog asks the server to invalidate the unused code. If disconnected, the code still expires after two minutes.

The Android button appears only when the release you are running includes `Harbor.apk`. Until then Harbor suggests a home screen icon instead. Moving to the app replaces the browser's access, so each phone stays one entry in **Devices**, and it starts read-only again. Access lasts 90 days.

Keep Tailscale connected. Harbor turns private access on again after a restart, until you turn it off under **Devices → Phone access**. Photo backup, phone alerts and the widget need the Android app. The home screen version opens the same pages as the browser.

## Connect another Windows PC

Connect it to the same private network. For video conversion, install FFmpeg and ffprobe on the worker's PATH. Choose **Devices → Pair worker → Copy invitation** on the server. Open **Harbor.exe** on the other PC, choose **Join as worker** and paste the invitation. Share it only with the intended worker.

The server shows how long the invitation remains valid and confirms the computer name when it joins. Select **New code** to replace an invitation or **Cancel** to withdraw it. The optional command-line instructions are under **Command line setup**.

## Automatic recovery

Open **Activity → Server care** to see power and temperature readings where available. Harbor waits for stable conditions before resuming approved jobs and retries a stalled conversion once. Select individual Docker services in **Activity → Recovery** to enable bounded restarts. Keep Harbor running and the computer awake.

## Windows watchdog in v0.2.7

Start Harbor normally. After the local dashboard responds, a separate process watches that server until you close it. **Activity → Server care → Automatic recovery** controls crash restarts as well as the existing workload recovery options. This is on by default.

- An unexpected nonzero exit triggers a restart after 5 seconds, then 15 seconds and finally 60 seconds on subsequent crashes. Each manual launch gets three attempts in total. Normal exit, an unsuccessful startup check or an unreadable recovery setting stops recovery. Workers and the welcome screen do not restart.
- After a restart, open the dashboard from the recovered window. During initial setup, use **Open dashboard** to get a fresh setup link.
- Check **Activity** or the last 20 watchdog entries in `watchdog.json` in the data folder. If the limit is reached, check free space, storage and port availability before opening Harbor again.
- A stopped watchdog, sleep, sign-out or a powered-off laptop interrupts monitoring. Harbor makes no Windows power changes.

## Sign-in and freeze recovery in v0.2.7

Keep Harbor.exe in a permanent folder. Start the server and finish creating the owner account. Turn on **Settings → This computer → Start Harbor when I sign in to Windows**. Turn it off before moving the EXE. The setting starts off and applies only to the current Windows user. It requires the default data folder, port 8787 and default network and mount settings. Harbor starts after sign-in without opening a window.

Harbor checks the local dashboard about every ten seconds and tracks a separate five-second signal from the Harbor app. A long gap between samples resets the check. After 90 seconds without a dashboard response, an active Harbor app keeps Harbor running and the watchdog records a warning. When both stop responding for at least 90 seconds, the watchdog may forcibly stop its own server child and restart it. In-progress transfers can be interrupted. Freezes and crashes share the same three attempts. Clearing **Automatic recovery** in Server care disables forced stops and restarts. These settings are independent of sign-in startup.

## Laptop care in v0.2.7

Open **Activity → Server care** as the owner. The panel shows current charge, estimated battery health, temperature when available and the resource limits for new work. Reopen it after the first battery check to see the result.

- Windows battery health is the full-charge capacity divided by design capacity, rounded to a percentage. Harbor checks a temporary battery report on startup and every six hours when a battery is present. It discards the report after reading it. A missing or zero cycle count is treated as unknown. These readings are estimates.
- On Windows, Harbor can read CPU and GPU temperatures from an already running LibreHardwareMonitor or OpenHardwareMonitor WMI provider. It checks about every 15 seconds while available and retries missing providers every ten minutes. It installs no drivers. Without a temperature reading, Harbor cannot detect overheating.
- At 10 °C below the temperature limit, 80% of the CPU limit or 85% of the memory limit, Harbor reduces indexing batches from 64 files to 16 and limits new video work to one thread per codec. The same reduction applies to laptops without a temperature reading and hosts with two or fewer logical CPUs. Existing conversions keep their thread count.
- At the temperature limit Harbor holds local work. A valid reading at least 5 °C below that limit must arrive before recovery can begin. Check airflow and sensor availability if the hold persists. The stability period applies when automatic recovery is enabled. Other applications, fans and Windows power settings are unchanged.

This is a development preview. Use test files and keep independent backups. Docker and media tools are separate downloads. Linux system services are outside the Windows package.

## Network recovery in v0.2.7

Open **Activity → Private access** to see the most recent connection check and retry count. Private access under **Devices → Phone access** stays on until you turn it off. Harbor verifies its private HTTPS address against this running instance about every 30 seconds. After three failed checks or a stopped Serve process it tries again, waiting up to ten minutes between attempts. It checks existing Tailscale routes first and leaves them unchanged. The dashboard is open only to devices in your own Tailscale network.

Turn off **Activity → Server care → Automatic recovery** to keep monitoring without restarting Serve. A manually configured HARBOR_URL is checked from the server only. For reverse proxies, preserve the X-Harbor-Instance response header on /api/v1/status. Local checks cannot measure every phone's connection.

In the phone app, open **Settings** and turn on **The laptop goes offline**. Local notifications use the phone's network and need notification permission. After three missed checks spanning at least 30 seconds, the phone sends one alert and then a recovery notice when reachable again. It skips failures while the phone reports no network. Quiet hours, when enabled, use the phone clock for these alerts. Background checks use the public status route without credentials. Their timing depends on the phone OS. Foreground checks run about every 15 seconds. Removing a profile stops its checks.

## Adaptive scheduling in v0.2.14

Open **Activity → Self-healing center** to review learned hours, check forecast accuracy or reset predictions. Keep the server running for readings to accumulate. Daily search refreshes require one-time approval under **Maintenance routines**. Scheduled restic checks need a [separate backup task](cloud.md#automatic-restore-checks).


## Automatic care in v0.2.15

Open **Activity → Self-healing center** to review maintenance windows, service recovery and seven days of care reports. Harbor checks saved library scans after a restart. Scheduled backup verification now coordinates with local scans and video jobs. Use the same version for the server and the verification task. The optional [daily phone summary](apps.md#quiet-operation) requires a matching companion app build.

## Approved updates

From v0.2.17 a running Harbor can [update itself](autonomy.md#harbor-updates) after you choose a policy. The script below remains the way to update v0.2.15 and v0.2.16, or a closed installation.

The source checkout includes `deploy/update-windows.ps1`. Use this for a Windows installation in a directory only you can write to. Keep a separate verified backup of your data. Close Harbor first. Run the script from the checkout as your normal Windows user. This example installs the published v0.2.42 release into an existing copy at the path you supply.

```powershell
.\deploy\update-windows.ps1 -Installed "$HOME\Harbor\Harbor.exe" -Version v0.2.42 -Sha256 3586ba1c85baca992f01295f7b87518aba81d4ebb19aee90dd36840449b88483
```

For another release, explicitly approve its version and SHA-256 from a trusted source. Harbor is unsigned. A matching hash checks the exact file you approved. It cannot establish the publisher’s identity. Add `-Downloaded "C:\Downloads\Harbor.exe"` to use an offline package. The supplied hash determines which bytes are allowed.

- The command can run unattended for that approved build. It skips a matching installation and defers if the launcher is running. Run it again after shutdown. It never stops the server or changes login settings.
- It checks the candidate with the packaged isolated self-test, replaces the EXE atomically and runs the check again at the installed path. A failed second check triggers automatic restoration and a check of the previous copy. If Windows prevents a swap or rollback, keep the update folder and inspect the error before proceeding.
- A successful update leaves `previous.exe` inside the printed `Harbor-update-…` folder. Retain it until you have verified your own server. To roll back manually, close Harbor and replace the installed file with that saved copy under the original name. The installer leaves server data alone. A code rollback cannot reverse a data migration.
- Launch Harbor normally and verify your library and paired devices. These checks use disposable data. The updater does not activate the live server, install unapproved future versions or recover from an interrupted power supply.
