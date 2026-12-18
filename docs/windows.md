## Start Harbor on Windows x64

1. Download **Harbor.exe** from [GitHub Releases](https://github.com/Abhay-coding/Habour/releases/tag/v0.2.3). This preview is unsigned, so Windows may show an unknown-publisher warning. To verify the download, compare `Get-FileHash .\Harbor.exe` in PowerShell with **Harbor.exe.sha256**.
2. Open the EXE and choose **Start my server**. No Python installation or administrator access is needed for local use.
3. Create your owner account in the browser and save the recovery key somewhere safe. If the browser stays closed, choose **Open dashboard**.

Keep the launcher open or minimized. Closing it stops the server. The default address is `http://127.0.0.1:8787`. Data stays in `%LOCALAPPDATA%\Harbor\Data` when you replace the EXE. Existing source installations are separate. To reuse one, stop it, back up its data and set `HARBOR_HOME` to its data directory before launch.

## Pair a phone

1. Install [Tailscale](https://tailscale.com/download) on both devices and sign in to the same private network. In the Windows launcher choose **Enable private pairing**. If prompted, enable MagicDNS, HTTPS and [Serve](https://tailscale.com/docs/reference/tailscale-cli/serve) for your network. Wait for **Private access ready**.
2. In the dashboard open **Devices → Pair phone → Use phone camera**. Scan the QR code with your phone camera within two minutes. Keep the code private.
3. Open the link, name your phone and tap **Pair this device**. Bookmark the dashboard in that browser. Access starts read-only. The owner can grant controls or revoke access in **Devices**.

You can open **Pair phone** before enabling private access. Leave the dialog open and it will advance when the server verifies its private address. Check the device name on the confirmation screen. Revoke an unfamiliar device immediately. **New code** replaces the previous invitation. **Cancel** or closing the dialog asks the server to invalidate the unused code. If disconnected, the code still expires after two minutes.

Keep Tailscale connected and enable private access again after restarting Harbor. The phone browser works without a Harbor app install. Native mobile features require a separate app build.

## Connect another Windows PC

Connect it to the same private network. For video conversion, install FFmpeg and ffprobe on the worker's PATH. Choose **Devices → Pair worker → Copy invitation** on the server. Open **Harbor.exe** on the other PC, choose **Join as worker** and paste the invitation. Share it only with the intended worker.

The server shows how long the invitation remains valid and confirms the computer name when it joins. Select **New code** to replace an invitation or **Cancel** to withdraw it. The optional command-line instructions are under **Command line setup**.

## Automatic recovery

Open **Activity → Server care** to see power and temperature readings where available. Harbor waits for stable conditions before resuming approved jobs and retries a stalled conversion once. Select individual Docker services in **Activity → Recovery** to enable bounded restarts. Keep Harbor running and the computer awake.

## Windows watchdog in v0.2.3

Start Harbor normally. After the local dashboard responds, a separate process watches that server until you close it. **Activity → Server care → Automatic recovery** controls crash restarts as well as the existing workload recovery options. This is on by default.

- An unexpected nonzero exit triggers a restart after 5 seconds, then 15 seconds and finally 60 seconds on subsequent crashes. Each manual launch gets three attempts in total. Normal exit, an unsuccessful startup check or an unreadable recovery setting stops recovery. Workers and the welcome screen do not restart.
- After a restart, open the dashboard from the recovered window. If needed, recheck private access and pairing. The watchdog does not automatically enable Tailscale. During initial setup, use **Open dashboard** to get a fresh setup link.
- Check **Activity** or the last 20 watchdog entries in `watchdog.json` in the data folder. If the limit is reached, check free space, storage and port availability before opening Harbor again.
- This watches process exits. It cannot recover a frozen process, a stopped watchdog, sleep, sign-out or a powered-off laptop. It installs no startup task and makes no Windows power changes.

This is a development preview. Use test files and keep independent backups. Docker and media tools are separate downloads. Linux system services are outside the Windows package.
