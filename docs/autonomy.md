# Autonomous maintenance

Open **Activity** as the owner. The first card shows whether Harbor is on watch, what it has handled and what needs your attention. Everything here runs on your server. Learned readings, reports and decisions are never uploaded.

## Read the scores

- **Reliability** starts at 100. Harbor subtracts points for downtime, crashes, power interruptions, app failures without a verified recovery, unusual resource use, missing recovery points and a failed drill. The largest reason appears under the score. Open **Reliability reports** for the rest.
- **Autonomy** is the share of recorded actions in the last 30 days that Harbor handled without you. It appears after five recorded actions.
- **Problems avoided** and **Energy saved** are estimates. A problem counts as avoided only when a preventive action was checked afterwards. Energy uses the wattage you entered for each worker.

Reports cover 7, 30 and 90 days. Time before the first reading is not counted as downtime. Missing readings are not treated as healthy ones.

## Pause everything

**Pause all** stops scheduled jobs, app restarts, cleanup, drills, updates, backup checks and recycle bin expiry at once. A backup check or drill that is already running finishes, because it only reads your data. Alerts continue. Protection from heat, low battery and missing storage continues, and Windows still reopens Harbor after a crash. **Resume** runs the live safety checks before any waiting work starts. A trusted phone can do the same.

## Choose what Harbor may do

| Switch | Default | Effect |
|---|---|---|
| Self-healing | On | Retry stalled work and restart Harbor after a crash |
| Smart scheduling | On | Learn quiet hours and keep heavy work out of busy ones |
| Daily search refresh | Off | Update the file index once a day while idle |
| Playback cleanup | On | Remove unused converted copies. Originals stay |
| Recovery drills | On | Rehearse a restore every week |
| Prevent failures | Off | Act before a known problem repeats |
| Energy saving | On | Prefer lower-power computers for video work |

App restarts still need your approval for each app under **Activity → Recovery**.

**Prevent failures** compares earlier app failures with memory, temperature, storage and processor readings. If the same conditions return, Harbor holds its own background work for 30 minutes. It can also restart an approved app whose memory grew steadily for a day, during idle time and at most once a week. Each action is checked afterwards. Two unsuccessful results stop that fix for 14 days.

## Recovery points and drills

Harbor saves a settings recovery point after five healthy minutes, whenever settings changed, and before an update. It keeps eight. Points contain your password hash and household accounts, so keep the data folder private. Sessions, share links, paired workers and jobs are left out.

If a settings file is missing, unreadable or incomplete at startup, Harbor keeps any damaged copy, restores the newest intact point and tells you. Sign in again on other devices and check sharing. If points exist but none is intact, or a damaged file has no point, Harbor refuses to start. It never falls back to an unprotected first-time setup.

A weekly drill starts a temporary Harbor from the saved settings, opens a small random sample of your files and checks app backup checksums. Your files are only read. **Recovery readiness** shows each step along with missing or old recovery points. A drill does not sign in, start app containers or restore an external drive. A server using `HARBOR_MOUNT` skips the startup step. Settings points do not replace an [independent backup](cloud.md#protect-the-library-first).

## Harbor updates

Harbor never contacts GitHub until you choose **Check now** or a policy other than Manual.

| Policy | Behavior |
|---|---|
| Manual | Checks only when you ask |
| Scheduled | Checks daily. Installs in an idle window after you approve that version |
| Automatic | Checks daily and installs in an idle window |

Before installing, Harbor compares the checksum from the GitHub API with the published checksum file, downloads only from the project's GitHub release, runs the packaged startup check on Windows and saves a recovery point. It waits for AC power, safe temperature and memory, the end of playback, Focus Mode, protected applications and jobs on other computers. These are checked again after the download, just before the restart. An active private access session on Windows also holds an unattended update, because a restart would end it. **Install now** may end that session, for that one attempt only. Switching to Manual stops an update that is still downloading. New background jobs wait for an update for at most 15 minutes, then run for at least an hour. Updates never overlap a recovery drill, a backup check or an app operation such as an install or restore.

- **Windows** · The launcher keeps the old EXE, starts the new one and watches it for one healthy minute. If that fails, the old EXE returns. The replacement is a single step, so a power cut leaves either the old or the new EXE, and the next start finishes or undoes the update. Drives without hard links, such as exFAT, cannot do that, so Harbor does not update itself there and says so. Move Harbor.exe to an NTFS drive, or replace it by hand while Harbor is closed. Harbor deletes only old builds it saved itself, and only while the installed EXE is a build it recognizes. Your own copies stay. A new version that uses up its crash restarts within a day is also reversed.
- **Linux** · Install Harbor with `deploy/install.sh`, then allow updates with `sudo systemctl enable --now harbor-update.path`. A separate root service fetches the release again and trusts only the official checksum. The normal installer checks the new service and restores the old one after a failure. Harbor then checks for itself that the previous service is running and answering. If it cannot confirm that, it reports **Review required** with the commands to use. Turn it off with `sudo systemctl disable --now harbor-update.path`.
- **Source checkouts** are not updated. Use git.

A version that failed its startup check is blocked on that server. Harbor waits for a newer one. An interrupted download or a temporary file problem is retried later, with a limit. Without internet, checks retry later and everything else keeps working. The checksums show that a file came from the project's release page. They are not a code signature, and the EXE is still unsigned. Harbor does not update paired worker computers.

v0.2.15 and earlier cannot update themselves. Install the first version with this feature by hand using [approved updates](windows.md#approved-updates).

## Phone

The companion shows both scores, the next maintenance job and recent decisions. A trusted phone can pause automation, change switches and approve an update. Viewers and operators cannot.

- **Daily summary** and **Weekly summary** are separate choices. The weekly one arrives on Monday after 08:00 server time and replaces that day's daily reminder.
- With either summary on, early warnings such as memory growth stay in the app. Urgent problems still notify immediately.
- A problem that disappears and returns within an hour does not notify again.
- **Allow critical alerts in quiet hours** covers storage, heat, low battery, failed restore checks and updates that need review.

## What was checked for v0.2.17-preview

| Check | Result |
|---|---|
| Windows and Ubuntu 24.04 (WSL) test suites | Passed |
| Real containers: crash, unhealthy app, pause, resume, bounded restart, live memory readings | Passed on Docker Desktop |
| Packaged Windows server replaces itself with another build and stays healthy | Passed with a disposable install |
| Packaged Windows update that cannot start is undone | Passed with a disposable install |
| Packaged Windows server crash and freeze recovery | Passed |
| Linux service activation, failed start and rollback | Passed with a disposable user service |
| Forced kill, clean stop and damaged settings on Linux | Passed |
| Encrypted backup and restore checks with restic | Passed on Linux |
| Low storage, missing network, changed package, repeated failure | Simulated |
| 120 days of readings and reports | Simulated |
| Dashboard at 360, 768 and 1440 px | Passed in Chrome |
| Android and iOS code | Bundles build. Not run on a device |

**Still to be checked on real devices**

- Several weeks of continuous running on an old laptop
- Phone notifications, summaries and controls on physical Android and iOS devices
- An update from a real published release, on Windows and through the Linux root service
- Unplugging a real library drive, and battery and temperature protection under load
- Real power loss during an update or settings recovery. Interruptions at each step are simulated in tests
