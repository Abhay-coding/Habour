# Release and recovery

## Check your server

Open **Devices → Server checks** as the owner. Start with the items at the top, then select a row for details.

- **Library** shows free space or a missing drive. Reconnect the original mount before writing.
- **Backups** reports the last verified copy and any failed restore check. **Recovery readiness** opens the drill results.
- **Harbor** opens update settings and the last result. Check your backup before installing.
- **Household** lets you review members and permissions. Review paired phones separately in Devices.
- **Private access** distinguishes a configured address from a successful connection check. Verify access on your own phone before leaving home.

Use **Check again** after changing the setup. Local checks cannot confirm a complete restore on a second computer.

## Access for your household

In **Devices → Household** create a separate web sign-in for each person. Leave the household name blank for owner sign-in. A role change or removal ends that member's web sessions immediately. Phone grants are independent. Review each paired phone in Devices and revoke it separately. Owner recovery removes members, sessions, phone grants and workers.

| Access | Health | Managed app controls, approved jobs and alerts | Logs and password-confirmed reboot | Files, settings and enrollment |
|---|---|---|---|---|
| Viewer | Yes | No | No | No |
| Operator | Yes | Yes | No | No |
| Trusted phone | Yes | Yes | Yes | No |
| Owner | Yes | Yes | Yes | Yes |

New phones start as viewers. Existing phones with controls retain trusted access. An operator can interrupt services. Assign this role only to people you trust. No household account needs the owner password.

## Private HTTPS

The server listens on loopback. **Devices → Server checks** reports the configured HTTPS origin, detected hardware, free space, sensors, Docker connectivity and media tools. An address alone cannot confirm remote reachability.

For a dedicated host already connected to a restricted tailnet, [Tailscale Serve](https://tailscale.com/docs/reference/tailscale-cli/serve) is one optional proxy. Finish setup locally first. Check existing routes with `sh deploy/private-access.sh status`. Reserve port 443 for Harbor and limit network access to intended devices. Set `HARBOR_URL=https://your-node.your-tailnet.ts.net` in `/etc/harbor.env` with your actual node name and restart Harbor. Run the following with permission to administer Serve.

```sh
HARBOR_URL=https://your-node.your-tailnet.ts.net sh deploy/private-access.sh start
```

Pass the same PORT if using a custom listener. Sign in through HTTPS and pair your phone there. Verify the address from a permitted device over cellular, then disconnect its private network and confirm access fails. To disable this dedicated HTTPS endpoint use `sh deploy/private-access.sh stop`. Keep public forwarding disabled.

On a separate always-on machine, set `HARBOR_ALERT_WEBHOOK` to a private HTTPS receiver and run `python -m harbor.heartbeat https://your-node.your-tailnet.ts.net`. Every 30 seconds it checks for an initialized API. Three consecutive failures trigger a JSON POST containing the server origin and status `unreachable`. The first successful check after a delivered alert sends `recovered`. Failed delivery retries on the next matching check. Alert state is in memory. This measures connectivity from the observer. Loss of the observer or receiver can prevent alerts.

For a graphical restore from an encrypted repository, follow [Guided recovery](cloud.md#guided-recovery).

## Offline recovery kit

Kits contain private files, password hashes and app secrets in **plaintext**. Use an encrypted, independently stored drive and a trusted kit. SHA-256 detects accidental damage. It cannot authenticate a replacement kit. Use a new path outside both the data directory and the repository. Only the internal library is supported. External mounts, live Docker volumes, device credentials, queued work, system configuration and host permissions are excluded.

1. Use **Apps → Back up** on every installed app. Keep the desired snapshot ID. Changes after the snapshot will be absent. Stop Harbor and all library writers.
2. As the service account, run the commands below in the project environment. Adjust paths for your installation. The destination parent must already be writable. Keep the source intact.
3. On the clean host, review the printed app snapshots, then restore into a **new** data directory. Point HARBOR_HOME there before starting Harbor. Set up private HTTPS and Docker separately. Sign in with the original owner password, check household roles and files, then use **Apps → selected app → Local backups** to restore the desired snapshot into fresh volumes. Pair devices again. Review SMB access before enabling shares.

```sh
python -m harbor.transfer backup /backup/home.harbor-kit --home /var/lib/harbor
python -m harbor.transfer verify /backup/home.harbor-kit
python -m harbor.transfer restore /backup/home.harbor-kit --home /srv/harbor/restored
```

## Upgrade and rollback

After a verified backup, run `sudo sh deploy/install.sh` on Debian or Ubuntu. Each build uses a separate directory and Python environment. The installer saves the old service definition, activates the new unit and checks the API. If startup fails it tries the previous service. Use `sudo sh deploy/install.sh rollback` to switch back manually. Pass `sudo PORT=your-port` before `sh` for a custom port. Keep previous release directories. Code rollback leaves data and app volumes unchanged. A data migration may require a separate restore.

## Reliability checks

The v0.2.16 source preview adds a startup rehearsal to scheduled and manual verification of the latest recorded encrypted backup. After comparing the restored inventory, Harbor starts the application against the temporary internal library. It checks for an owner configuration, a working dashboard and an anonymous request denied access to files. The temporary app has no listening socket or background monitor. The repository check must still pass. See **Activity → Storage care** for the result. This drill does not sign in as the owner, start app containers or recover an external drive.

On Linux, the installer records the previous loopback instance when reachable. Activation allows ten startup retries, then requires seven consecutive responses two seconds apart from one new instance. The local host monitor must also advance during the check. Returning to first-time setup after an initialized server, an interrupted response sequence, a process change or a stalled monitor fails activation and triggers the previous service when available. A restored release predating the monitor signal is checked through its loopback API. Docker, media tools and private access are optional.

For an extended check from the source directory, run the following on an initialized server. Adjust the port if necessary.

```sh
python -m harbor.probe --port 8787 --checks 1441 --interval 60
```

This samples the local status endpoint over approximately 24 hours. It exits nonzero on the first missed check, invalid response, restart or setup transition. It does not restart anything. Record service logs alongside the result. A short test cannot establish long-term reliability. Before relying on a host, complete the seven-day pilot and a restore to separate hardware.

For a closed Windows installation, see [Approved updates](windows.md#approved-updates).

## Acceptance record

| ID | Reference steps and outcome | Milestone | Evidence | Status |
|---|---|---|---|---|
| HW | Inspect sensors, media support and mounts on target hosts | 07 | Server checks and physical inventory pending | Unknown |
| ACL | Switch between owner, operator and viewer, then revoke | 07 | tests/test_release.py and tests/test_admin.py | Pass locally |
| RESTORE | Recover an older app volume, a file and household permissions | 07 | Disposable Navidrome and clean data directories in tests/test_docker.py and tests/test_release.py | Pass locally |
| UPDATE | Activate a bad build and roll back manually | 07 | tests/test_systemd.py with a disposable Ubuntu user unit | Pass on WSL, production host pending |
| WAN | Test restricted access, phone revocation, outages and recovery | 07 | tests/test_release.py covers heartbeat transitions | Network and phones pending |
| CASA | Compare settings, localization, apps, storage, shortcuts and failure paths with running CasaOS v0.4.15 | 01, 07 | Component inventory and user trials outstanding | Unknown |

The separate scheduled backup, personal cloud and physical hardware requirements in the [core audit](core-audit.md) remain release gates.


## Release checks still needed

Run `HARBOR_TEST_SYSTEMD=1 sh scripts/linux-test.sh` with a working Linux user session to exercise activation, failed startup, a stalled monitor, automatic recovery and manual rollback. The test uses disposable copies of the checkout and its own loopback port. It leaves the installed system service alone.

The pinned [CasaOS v0.4.15 release](https://github.com/IceWhaleTech/CasaOS/releases/tag/v0.4.15) identifies commit `ba285cb`. Its cloud storage, storage type and user information changes are specific reference checks. Record actual installed component versions on a disposable reference machine before accepting parity. A source review alone leaves those results unknown.

| ID | Reference action | Harbor check | Still required |
|---|---|---|---|
| CASA-1 | Connect a cloud drive, disconnect and reconnect | Check an externally mounted library and deny writes on mount loss | Compare native provider setup, recovery and errors |
| CASA-2 | Inspect the storage type for removable and pooled drives | Devices → Storage | Compare filesystem, transport, SMART and pool status on actual disks |
| CASA-3 | Sign in, change user settings and revoke access | Devices → Household | Compare profile fields, session expiry, language and permission states |
| CASA-4 | Install, update, back up and remove an app | Apps and disposable Docker tests | Record catalog and third-party compatibility differences |
| CASA-5 | Change layout, theme, shortcuts and language | Home and Settings | Review persistence, localization gaps and first-time users at all widths |

## Linux and mobile packaging

Run `sh deploy/package-linux.sh` from a committed revision. The script checks the installer, server and web entry point in the archive and verifies its checksum. The Linux updater expects both `harbor-linux.tar.gz` and `harbor-linux.tar.gz.sha256` in the corresponding versioned release.

### Page for new phones

The Wi-Fi pairing code opens `https://abhay-coding.github.io/Habour/`. Its files are in [`site`](../site). To publish them, push that folder to the `gh-pages` branch and select that branch once under **Settings → Pages**:

```sh
git subtree push --prefix site origin gh-pages
```

The page links to `Harbor.apk` in the latest release, so publish the page and a release with the app before announcing Wi-Fi pairing. Check it with `node tests/browser/site.cjs`.

### Android app

Phones download `Harbor.apk` straight from the release that matches the server's version. Harbor looks for it only while someone is pairing.

Build it in PowerShell with Node.js, JDK 17 and the Android command line tools (`platforms;android-36` and `build-tools;36.0.0`):

```powershell
$env:JAVA_HOME = "C:\path\to\jdk-17"
$env:ANDROID_HOME = "C:\path\to\android-sdk"
$env:HARBOR_ANDROID_KEY = "C:\path\outside\the\project\key.properties"
$env:HARBOR_ANDROID_WORK = "C:\harbor-build"
./deploy/android.ps1
```

`key.properties` holds `storeFile`, `storePassword`, `keyAlias` and `keyPassword`. The script stops without a signing key and refuses a test key. **Back up the key and its password somewhere safe.** Android accepts updates only from the same key, so losing it means everyone has to remove the app and pair again. The app ID `io.github.abhaycoding.harbor` is permanent for the same reason.

The script writes `dist/Harbor.apk` and `dist/Harbor.apk.sha256`. Publish both with the Windows and Linux files.

[Mobile build profiles](../mobile/eas.json) define internal preview builds and store builds. Configure the [platform credentials](apps.md) in the signing environment first. From `mobile`, select the preview profile for an internal Android APK or an iOS build for registered devices. Reserve the production profile for distribution with final identifiers, version numbers and signing. JavaScript bundle exports alone cannot be installed on phones.

## Windows release

For a signed build, set `HARBOR_SIGNING_THUMBPRINT` to the code-signing certificate in the current user's personal certificate store. The script stops on an invalid signature. With no thumbprint the output is an unsigned preview. Set `HARBOR_BUILD_DIR` to keep a test build separate from the release directory.

Run `./deploy/windows.ps1` in PowerShell on Windows x64 with Python 3.11 or 3.12 and Tk installed. The script builds in a separate environment, launches the packaged self-test and writes `dist/Harbor.exe` and its SHA-256 file. Publish both assets from the same commit. Verify the public download against the local hash. See [Windows setup](windows.md) for the first-run and pairing checks.

### Linux release package

Run `sh deploy/package-linux.sh` after committing. It writes `dist/harbor-linux.tar.gz` and its checksum from committed files only. Publish both with the Windows files. Without them, Linux servers report that the release has no package for their system.

### Update drills

These use a disposable copy of the EXE and disposable containers. Set `HARBOR_EXE` to test a build outside `dist`.

```powershell
$env:HARBOR_TEST_EXE = "1"
$env:HARBOR_TEST_DOCKER = "1"
python -m pytest -q tests/test_live_autonomy.py
Remove-Item Env:HARBOR_TEST_EXE, Env:HARBOR_TEST_DOCKER
```

### Windows watchdog drill

After building the EXE, run the following in PowerShell from the project root with the test environment active. This starts a temporary owner account on loopback and terminates or suspends only the server processes launched for the drill. The freeze test takes at least 90 seconds. It exercises the sign-in command with a disposable profile when port 8787 is free and falls back to an ephemeral server port otherwise. No real login registration is changed. It checks recovery, file and session continuity, and the recovery opt-out.

```powershell
$env:HARBOR_TEST_EXE = "1"
python -m pytest -q tests/test_windows_watchdog.py
Remove-Item Env:HARBOR_TEST_EXE
```
