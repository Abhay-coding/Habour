# Harbor

Harbor brings server health, app shortcuts and file management into one local dashboard. The Android and iOS companion app monitors multiple paired servers. Owners can grant controls to individual phones.

**Development preview.** Use test files until the disk, recovery and physical-device checks in the [roadmap](ROADMAP.md) are complete.

**Windows x64** · [Download Harbor.exe](https://github.com/Abhay-coding/Habour/releases/download/v0.2.32/Harbor.exe) · [Setup and pairing](docs/windows.md) · [Release and checksum](https://github.com/Abhay-coding/Habour/releases/tag/v0.2.32)

Open the EXE and choose **Start my server**. The browser opens setup automatically. No Python installation is needed. This preview is unsigned.

**v0.2.19** · [Adaptive repair verification](docs/autonomy.md#adaptive-repair-verification) watches recurring failures for longer. Open **Activity → Repairs** to see how long each app has stayed healthy and why Harbor is still checking it. Physical-device testing remains pending.

**v0.2.20** · Harbor [waits before restarting](docs/autonomy.md#waiting-before-a-restart) a running app that has repeatedly recovered on its own. **Activity → Repairs** shows the reason and earliest restart time.

**v0.2.21** · Harbor [checks dependencies](docs/autonomy.md#checking-dependencies) before restarting apps. If a database goes down, Harbor can wait for it to recover even when the API between the database and the app still looks healthy.

**v0.2.22** · Harbor [limits automatic app restarts across the server](docs/autonomy.md#server-wide-restart-limit) to three attempts in any ten minutes. **Activity → Repairs** shows which apps are waiting and when Harbor can try again.

**v0.2.23** · Harbor [checks whether a preventive restart helped](docs/autonomy.md#memory-after-a-restart) using several readings from the original container. Open **Activity → Repairs → Memory after a restart** to see the evidence or why Harbor is still waiting.

**v0.2.24** · Harbor [detects restarts outside Harbor](docs/autonomy.md#restarts-outside-harbor) even when the Docker container ID stays the same. **Activity → Repairs → Memory and restarts** explains why Harbor deferred a restart or could not verify its result.

**v0.2.25** · Harbor [waits for dependencies and storage](docs/autonomy.md#before-a-preventive-restart) before restarting an app for memory growth. **Activity → Repairs** shows what blocked the restart and confirms that no attempt was used. With **Prevent failures** and smart scheduling enabled, [incident prevention](docs/autonomy.md#predictive-incident-prevention) also looks for recurring failures in the next 15-minute window.

**v0.2.26** · [Incident outcome checks](docs/autonomy.md#incident-outcome-checks). Harbor tracks whether a prediction delayed background work and samples the approved container through the end of the window.

**v0.2.27** · [Adaptive prevention cooldowns](docs/autonomy.md#adaptive-prevention-cooldowns). Harbor pauses a forecast for seven days when the same app still fails on two separate days despite background delays in the same quarter hour under the same pressure.

**v0.2.28** · [Processor priority recovery](docs/autonomy.md#processor-priority-recovery). Harbor now restores an approved background app’s processor priority before spending a restart attempt when the app fails.

**v0.2.29** · [Shared pressure recovery](docs/autonomy.md#shared-pressure-recovery). When several apps fail during high memory use or overheating, Harbor now checks that the server has recovered before retrying affected apps.

**v0.2.30** · [Dependency recovery](docs/autonomy.md#dependency-recovery). Harbor now gives failed dependencies the first available restart while respecting existing approvals, backoff and restart limits.

**v0.2.31** · [Adaptive recovery](docs/autonomy.md#adaptive-recovery) limits repeated restarts when the same failure keeps returning. Open **Activity → Repairs** to see the reason and how long previous repairs lasted.

**New in v0.2.32** · [Coordinated recovery](docs/autonomy.md#coordinated-recovery) checks shared dependencies first when several apps fail. **Activity → Repairs** shows the check order and when background work can resume.

![Harbor dashboard showing simulated server metrics, pinned apps and recent files](docs/dashboard.png)

**Harbor v0.2.8** adds [predictive maintenance](docs/cloud.md#predictive-maintenance-in-v028). Open **Activity → Predictive maintenance** for expected busy hours and idle scheduling of playback cache cleanup.

**Harbor v0.2.9** adds [drive and battery warnings](docs/cloud.md#hardware-trends-in-v029) and [automatic redistribution of approved videos](docs/workers.md#scheduling-and-recovery).

**Harbor v0.2.11** staggers [Docker recovery](docs/compute.md#restart-limits-in-v0211) and limits repeated restarts. Open **Activity → Recovery** to check an opted-in service.

**Harbor v0.2.11** adds [recovery reports](docs/compute.md#recovery-reports) and [automatic rollback during app updates](docs/apps.md#update-verification). These changes require Docker management.

**v0.2.18** · Harbor [learns your weekly habits](docs/autonomy.md#what-harbor-learns), slows [approved background apps](docs/autonomy.md#resources) while you watch or work, traces related failures to [one likely cause](docs/autonomy.md#likely-causes) and remembers which repairs lasted. **Activity** also shows laptop wear, energy cost and backup readiness. The phone app starts with an overview of all servers. Learning stays on the server and can be paused or reset. See [what was checked](docs/autonomy.md#what-was-checked-for-v0218-preview) and what still needs real devices.

**Source preview · v0.2.17** · [Autonomous maintenance](docs/autonomy.md) puts reliability and autonomy scores, a pause button and an explained timeline at the top of **Activity**. Harbor can check for official releases, install approved ones and return to the previous version if a new one is unhealthy. It saves settings recovery points, rehearses recovery every week and reports on 7, 30 and 90 days.

**Source preview · v0.2.16** · [Approved Windows updates](docs/windows.md#approved-updates) retain the previous EXE and check startup before and after replacement. Linux upgrades check for a stable instance. [Recovery rehearsals](docs/release.md#reliability-checks) test the restored dashboard before a scheduled backup check passes.

**New in v0.2.15** · Turn on a [daily phone summary](docs/apps.md#quiet-operation) to review recoveries, deferred work and open alerts. See seven days of automatic care in **Activity → Self-healing center → Daily reports**.

Harbor [recognizes recurring service failures](docs/compute.md#recurring-failures) and pauses ineffective restarts. Open **Activity → Self-healing center → Service recovery** to see the failed checks and what to do next. [Maintenance plan](docs/compute.md#coordinated-maintenance) shows when background jobs can run and why they wait.

**New in v0.2.14** · Open **Activity → Self-healing center → Prediction accuracy** to see how often Harbor predicted your routine correctly. Harbor [adapts to changing habits](docs/compute.md#learning-from-outcomes), reserves capacity before busy periods and can refresh search during idle hours.

The release also includes [daily reports and energy-aware worker placement](docs/compute.md#self-healing-center), [server health scoring](docs/cloud.md#preventive-maintenance-and-server-health) and [optional scheduled restore checks](docs/cloud.md#automatic-restore-checks). See the [autonomy roadmap](ROADMAP.md#autonomy-roadmap) for the next stages.

## Server care in v0.2.7

Open **Activity → Server care** as the owner. Automatic recovery is enabled by default while Harbor is running. Check **Activity → Preferences** to adjust memory and temperature limits. The status panel reports unavailable sensors explicitly. A laptop without a temperature reading cannot trigger temperature-based protection.

- Harbor checks local conditions about every five seconds. Indexing and conversion wait on battery power, excessive heat, memory pressure, low storage or a missing library. Reconnect the original drive to resume. After a hold, Harbor waits for one minute of stable readings. Manually paused jobs stay paused.
- If local video output stops growing for ten minutes, Harbor stops its own converter and retries once after a minute. A second stall ends the job. The source stays intact.
- Low battery at 20% or below while unplugged, heat and unavailable storage can trigger existing server alerts. Push delivery requires a configured phone. Check Activity for recent actions.
- On Windows the watchdog retries a crashed server up to three times per launch. Disabling automatic recovery turns off crash restarts and removes the extra stability period and stall retry. Basic workload protections remain active. To allow limited Docker restarts, choose specific services in **Activity → Recovery**.

Server care cannot run while the laptop sleeps or Harbor is closed. It does not change Windows power settings, reboot the laptop, repair disks or delete personal files.

## Storage and laptop care in v0.2.7

Under **Activity**, open **Storage care** for disk health, capacity warnings, cache retention and verified backup status. See [storage maintenance](docs/cloud.md#storage-care) for the restore check. **Server care** now shows battery health and adjusts local work to available resources. See [laptop care](docs/windows.md#laptop-care-in-v027) for sensor requirements.

This release also adds [private connection monitoring and phone outage alerts](docs/windows.md#network-recovery-in-v027). Automatic reconnects are limited to a private session you explicitly started.

## Run from source

Install Git and Python 3.11 or 3.12. The web UI assets are bundled.

```sh
git clone https://github.com/Abhay-coding/Habour.git
cd Habour
```

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m harbor
```

**Linux**

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m harbor
```

Open [Harbor](http://127.0.0.1:8787) on the same machine. Keep the terminal open while the server runs.

Before setup, the dashboard is a simulation. Try Activity → Test scenarios, Apps → Add app, or Files → Recycle bin. Demo changes are temporary. For real monitoring, choose **Set up server** (on mobile, **Demo**) and enter the setup code printed by the server. Restarting an unconfigured server changes its code. Save the one-time recovery key outside the server. Using it rotates the key and signs out every device.

Default data directory is `.harbor`. Keep it private. HARBOR_HOME overrides it. The Library and .harbor-history directories contain files, trash and versions. History uses space on the same volume. **Files → Recycle bin** keeps deleted files and folders for 30 days from deletion. Select an item to restore it to its original location or a new free path. Cleanup runs at server startup and roughly every minute. Pre-upgrade trash gets a full 30 days from its first check. Versions and independent backups keep their own retention. Unavailable storage, links and unreadable metadata can delay physical removal. It does not provide independent backup. Versioned replacement must be enabled at upload. Files are limited to a 1 GiB request including form overhead. The app serializes writes and archive operations. Large jobs can delay other requests. Do not let untrusted local accounts or other services write directly inside these directories.

## Linux host

On a fresh Debian or Ubuntu system with Python 3.11+, python3-venv and systemd, review and run `sudo sh deploy/install.sh`. It creates a dedicated harbor service account, installs under /opt/harbor, and enables harbor.service. State lives under /var/lib/harbor. Read the first setup code with `sudo journalctl -u harbor -n 20`. Access the loopback service locally or through an SSH tunnel. Use `sudo systemctl stop harbor` to stop it.

For mobile access use a private HTTPS reverse proxy with a phone-trusted certificate, preserving the Host header and forwarding to 127.0.0.1:8787. Set `HARBOR_URL=https://your-private-name` in /etc/harbor.env and restart. Access the dashboard through that HTTPS origin for secure cookies. Keep the service off the public internet. PORT changes the listener. HARBOR_DEBUG=1 enables request method and route logging without bodies, keys or query strings.

## Photos, sharing and backups

See [Personal cloud](docs/cloud.md) for camera uploads, device transfers, two-way folder sync and the opt-in encrypted backup timer. Use `python -m harbor.restore recovered` for [guided recovery](docs/cloud.md#guided-recovery) from an existing restic repository. Verify your first restore before enabling sync.

## Household access and recovery

Open **Devices → Household** to add a viewer or operator. Use **Server checks** to review hardware and connections. The [release guide](docs/release.md) covers private HTTPS, independent outage alerts, verified offline transfers, upgrades and rollback.

## Adaptive compute

Open **Activity** to approve local indexing and video jobs, set focus or quiet hours, inspect capacity trends and opt individual containers into bounded recovery. Video playback needs FFmpeg and ffprobe on the server. The [compute guide](docs/compute.md) covers setup, controls and limitations.

To use a second machine, open **Devices → Pair worker** and follow the [trusted worker guide](docs/workers.md). Choose a single machine or let Harbor rank an approved set for each video.

## Apps and administration

Open **Apps** after owner setup. The [operations guide](docs/apps.md) covers Docker access, Compose imports, backups, updates, host power and mobile alerts. Docker, container commands and host power are individually opt-in.

## Mobile

From mobile run `npm ci` then `npm start` with an Expo development build that includes the native extensions. Use Devices → Pair phone on the web and scan the QR in the mobile app within two minutes. Pair each independent server separately. Pairing gives a phone read-only metrics access for 90 days. Revoke it under Devices. Forgetting a profile only clears the phone copy. The foreground app polls every 15 seconds and supports pull to refresh. Use Devices on the web to enable controls for a specific phone. Push delivery needs provider credentials. Widgets show the latest foreground check.

## Storage on Linux

The web service never receives root privileges. Devices → Storage shows partitions, USB transport, mounted volumes and available SMART data. Configure one library volume at a time. Before onboarding, set HARBOR_MOUNT to a real, dedicated, writable mountpoint. This selects a new Library and history location. It does not migrate files. Stop Harbor before changing volumes. Do not use a lazy unmount. Use a persistent mount and a systemd RequiresMountsFor dependency for production testing.

The optional host utility accepts empty target directories directly below /mnt or /srv. Run with appropriate host privileges and review the paths first. It does not partition or format disks.

- `python3 scripts/harbor-storage.py mount /mnt/data` mounts an existing fstab entry such as a USB partition, NFS or CIFS share. Use `unmount` after stopping Harbor.
- `python3 scripts/harbor-storage.py pool /mnt/pool /mnt/a /mnt/b` combines already mounted branches using mergerfs.
- `python3 scripts/harbor-storage.py cloud /mnt/cloud photos:` uses a preconfigured rclone remote. Check rename, permissions and offline behavior with disposable data first.
- `sudo python3 scripts/harbor-storage.py health | sudo tee /run/harbor-smart.json` collects a point-in-time smartctl report. Refresh manually or with a host timer. Unsupported devices show unknown.
- For SMB install Samba, configure an authenticated Samba account named harbor and add `include = /var/lib/harbor/samba.conf` in the Samba configuration after creating a share. Files → top-level folder → Share via SMB generates a read-only section. Review with testparm and reload Samba after every change, including removal. Do not reuse a removed share path before reload. Do not expose SMB to the internet.

## Project layout

| Directory | Contents |
|---|---|
| [harbor](harbor/) | Python service, scheduler, worker agent and bundled web dashboard |
| [mobile](mobile/) | Android and iOS companion app |
| [deploy](deploy/) | Linux installer and systemd unit |
| [scripts](scripts/) | Host storage tools and Linux test runner |
| [tests](tests/) | Python tests and browser checks |
| [docs](docs/) | Setup guides and screenshots |

## Verification

Install pytest in the Python environment. Run `python -m pytest -q tests` or `sh scripts/linux-test.sh` for a temporary Linux environment. For browser tests install Chrome, run `npm ci --prefix tests/browser` and `python -m tests.browser`. The script creates an isolated server, exercises demo and owner flows, and writes screenshots under test-results. Mobile bundle check: run `npm run bundle` in mobile. This does not install a native binary.

## Reference workflow map

| Reference area | Harbor path | Evidence |
|---|---|---|
| Owner setup and monitoring | Home → Set up server → Server details | Browser setup and session tests, API metrics |
| Launcher and widgets | Apps → Add shortcut, Settings → Wide widget | Preferences persist. Catalog installs require owner setup and Docker |
| File management | Files → folder or file → actions | Upload, archive, move, search, version and restore tests |
| Drive management | Devices → Storage, host utility | Inventory tested. Physical media, shares and pools pending |
| Notifications and mobile | Activity, Devices → Pair phone | Pair and revoke API tests. Physical phone checks pending |

Full comparison against a running CasaOS v0.4.15 reference remains open. Harbor is an original interface. Lucide and Manrope licenses are in [harbor/static](harbor/static/).
