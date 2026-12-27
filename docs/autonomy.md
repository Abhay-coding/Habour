# Autonomous maintenance

Open **Activity** as the owner. The first card shows whether Harbor is on watch, what it has handled and what needs your attention. Everything here runs on your server. Learned readings, reports and decisions are never uploaded.

## Read the scores

- **Server health** is the current state of the computer, its storage and its backups.
- **Reliability** starts at 100. Harbor subtracts points for downtime, crashes, power interruptions, app failures without a verified recovery, unusual resource use, missing recovery points and a failed drill. The largest reason appears under the score. Open **Reliability reports** for the rest.
- **Autonomy** is the share of recorded actions in the last 30 days that Harbor handled without you. It appears after five recorded actions.
- **Prediction confidence** is the share of recent predictions that came true. It appears after five checked predictions.
- **Problems avoided** and **Energy saved** are estimates. A problem counts as avoided only when a preventive action was checked afterwards. Energy uses the wattage you entered for each worker.

Reports cover 7, 30 and 90 days. Time before the first reading is not counted as downtime. Missing readings are not treated as healthy ones. Harbor shows **Not enough data** instead of a guess.

Open any entry under **What Harbor handled** to see what happened, why, what Harbor did, whether it worked and where to change the rule.

## What Harbor learns

Harbor keeps one small summary per hour for up to 400 days: playback, focused work, idle time, load, memory and temperature. It never stores file names or what you watched. A weekly pattern needs three matching dates. Newer weeks count more, and an hour with too few readings is ignored. Each prediction is compared with what really happened, and two misses in a row turn a pattern off until it returns.

**What Harbor learned → Details** shows patterns, changed habits and monthly trends. You can pause learning, resume it or forget everything there. Learning can change timing or reduce retry limits. It cannot grant a permission or create a command.

## Resources

Harbor's own jobs run at low processor and disk priority and wait above your limits. Under **Resources**, tick apps that may slow down while you watch, play or work. Harbor lowers their Docker processor share, checks it, and restores the old value after ten calm minutes. An app that has a problem right after the change gets its share back at once.

Harbor also names apps that use far more than usual, and apps that did almost nothing for a week. It never limits or stops them for you. Network use is shown but not limited.

## Likely causes

When several things fail together, Harbor looks for one cause: Docker, the library drive, storage space, memory, heat, power, the network, or an app that others need. **Confirmed** means it was observed directly. **Likely** and **Possible** mean the problems only happened together. Apps that need a failed database wait for it, then get a minute to recover by themselves.

## Repairs

Harbor remembers each problem, the conditions, what was tried and whether it lasted. A repair counts as successful only after the observation time you choose, and as **Worked for a while** if the same problem returns within a week. Restarts that rarely help are tried less often. Memory never adds a restart, shortens a wait or approves an app.

### Coordinated recovery

When at least two approved containers fail together, open **Activity → Repairs** to see their check order. Harbor checks failed dependencies with the most affected downstream apps first. For equal impact, it favors a container whose latest recorded recovery in the past seven days used one verified restart. Pausing learning disables this preference and resetting learning excludes earlier incidents. The oldest due check breaks remaining ties.

The order describes checks. Each restart still needs approval, working dependencies and an available restart slot. Harbor attempts at most one recovery restart per pass. While an approved app is visibly failing or a restart has just been attempted, Harbor defers preventive app restarts and new CPU priority reductions. Verification and safety rollbacks continue.

During a group outage, Harbor holds low-priority local background jobs for up to 15 minutes from the first group failure. It leaves manually resumed jobs, high-priority tasks and running video conversions under their usual protections. To lift the hold early, every affected app still approved must be healthy with no outstanding incident or alert. Two calm checks at least a minute apart must show fresh CPU and memory readings below your limits and no active care issues. A gap over three minutes restarts that check.

If the timer expires first, normal scheduling safeguards apply and **Repairs** reports that stability is still unconfirmed. The same open incident cannot renew the timer on each check.

### Adaptive recovery

Harbor now limits a repair to one restart when the same failure returns after two consecutive verified restart repairs in seven days. After three, Harbor pauses automatic restarts for that incident and asks for review. If a running app recovered on its own twice after a previous restart, Harbor can wait up to three minutes before intervening.

**Activity → Repairs** shows the decision, typical time to recurrence and seven-day results. The 24-hour safety stop, app approvals and server restart budget remain in force. Older repair records without a container ID stay visible and cannot change a replacement app’s retry plan.

Harbor compares the same diagnosis on the same approved container. It excludes manual repairs, interrupted checks and blocked attempts from the new restart pattern. A limit already chosen for an open incident survives a server restart. Pausing learning or resetting history cannot remove the 24-hour safety stop. If Harbor requests review, inspect the app logs, check its dependencies and correct the cause. Harbor continues health checks and closes the incident after verified stability.

**What worked before** separates repairs with seven days of no recorded recurrence from recent results still under observation. These counts describe what Harbor observed. Gaps in monitoring can hide a recurrence.

### Adaptive repair verification

In v0.2.19, open **Activity → Repairs** to see each pending check. The bar advances only with confirmed healthy readings. A missing dependency, an unhealthy reading or a gap longer than three minutes restarts the healthy interval.

Your selected time is a minimum. With learning enabled, one previous automatic recovery for the same container and diagnosis in the past seven days raises the minimum to 15 minutes. Two or more raise it to an hour. A different diagnosis or replacement container starts separately. Pausing learning prevents new extensions. An interval already in progress keeps its minimum through a server restart.

The existing safety stop still takes priority. After two recoveries for the same failure in 24 hours, Harbor pauses automatic restarts and asks for review.

### Waiting before a restart

In v0.2.20, Harbor can give a running app extra time to recover from a failed Docker health check. Open **Activity → Repairs → Before restarting** to see the usual recovery time and the earliest restart time. No dashboard needs to stay open.

Harbor checks the last three matching incidents for that container in the past seven days. All three may have cleared on their own, or the oldest may have been a verified restart followed by two verified self-recoveries. The first wait is the median time to the first healthy reading for the self-recoveries plus one minute, capped at three minutes total. For example, three recoveries in 60, 90 and 60 seconds give the app two minutes. Checking again does not move the deadline.

Manual intervention, missing readings or blocked checks break the pattern. A restart in either of the two most recent incidents rules out the extra wait. Another container with the same name starts fresh. Pausing learning prevents new extensions. Resetting learning excludes earlier samples. Existing restart permissions, safety checks and retry limits still apply. A stopped app never qualifies for this delay.

### Checking dependencies

In v0.2.21, Harbor follows the `depends_on` links in the active Compose project before restarting an app or confirming a repair. For example, a web app might rely on an API that needs a database. A healthy API can mask a database outage. Harbor checks both services and all their visible replicas. A missing service or an unhealthy replica holds the restart without spending an attempt.

Open **Activity → Repairs → Checking dependencies** to see which service is blocking recovery. After an outage, Harbor needs two healthy observations at least a minute apart before it can restart the dependent app. The time shown is the earliest recheck. A failed check, changed project membership, interrupted monitoring, a clock reversal or a gap longer than three minutes starts the check again.

If the app recovers on its own, Harbor verifies it without restarting it. Otherwise, Harbor rechecks the failure and applies the existing permissions and retry limits. A dependency can only be restarted under its own approved rule. A deliberately stopped database stays stopped. Harbor cannot infer dependencies that the project does not declare.

### Server-wide restart limit

In v0.2.22, Harbor can attempt up to three automatic app restarts in any rolling ten minutes across all projects on one server. Preventive restarts for growing memory use share the limit. They leave the final attempt available for a failing app. Each app still needs approval and keeps its own retry limit. Manual actions, Docker's own restart policies and the Harbor watchdog are separate.

Open **Activity → Repairs** to see attempts used, waiting apps and the earliest time another attempt becomes available. For example, if Harbor tries at 10:00, 10:02 and 10:04, the first attempt expires at 10:10. On the next monitor check, Harbor rechecks the app and its dependencies. An app that has recovered needs no restart. Waiting costs no retries and requires no open dashboard.

Harbor records each attempt in its local database before it calls Docker. An unanswered request still counts because Docker may have acted. Closing Harbor or changing an app's approval does not clear recent attempts. If the system clock moves backwards, Harbor conservatively keeps future-dated attempts for up to another ten minutes from the next restart request.

### Memory after a restart

In v0.2.23, Harbor checks a preventive memory restart after 24 hours. Open **Activity → Repairs → Memory after a restart** for the check time, evidence and recent results. This check runs in the background and never triggers a restart by itself.

Harbor looks for the original running container and at least three positive memory readings from the last 30 minutes. They must span ten minutes or more, and the latest must be at most ten minutes old. Harbor waits if Docker reports that the app is starting or unhealthy.

- **Verified** means both the latest reading and the median are below 70% of the earlier memory level.
- **Failed** means both are at or above that threshold. Two confirmed failures suspend this repair for 14 days.
- **Checking** means the evidence is missing or inconsistent. Harbor keeps checking for up to six more hours.
- **Unknown** means the check expired, Docker did not confirm the restart, or Harbor recorded another intervention on the same container. The outcome earns no credit and adds no failure. Existing failures still count.

These checks use the existing app readings. In v0.2.23, Docker actions outside Harbor may go unnoticed if they keep the same container ID.

### Predictive incident prevention

With Prevent failures and smart scheduling enabled, Harbor checks the next 15-minute window for failures of the same approved container on at least three different days in the last two weeks. Matching CPU, memory or thermal pressure must also be present or approaching its threshold in a fresh reading. Harbor can delay its own lower-priority background work for up to 30 minutes, at most once an hour. The prediction never triggers an app restart. Open **Activity → Repairs → Incident prevention** for the evidence and end time.

The forecast uses the server’s local clock. A failure needs a recorded container ID, so older records without one cannot trigger a delay. A replacement starts with no matching failures. Harbor checks for a reading from the last 20 seconds within 10 percentage points of the CPU or memory pressure limit, or within 6 °C of the heat warning. A pause in learning excludes that interval from future predictions.

### Predicting failures across apps

Suppose a database failed three evenings this week. Each time, the photo app that depends on it failed a few minutes later. If memory pressure builds again near that time, Harbor can wait to start background tasks and watch both apps. **Activity → Repairs → Incident prevention** shows which apps followed that pattern and whether work actually waited.

Harbor checks direct dependencies declared in Docker Compose. Both approved containers must be running and healthy. The dependent app must have failed after the first service within ten minutes in the same quarter hour on at least three different dates. Simultaneous failures do not establish an order. Harbor ranks forecasts by the number of matching dependents, then by the number of matching days. The pattern alone never authorizes a restart.

Harbor watches every app in the group. A changed dependency or missing container leaves the result unknown. Withdrawing approval interrupts the check. If any watched app fails during the forecast window after work was delayed, that counts against the forecast for the shared service. Two such days trigger the existing seven-day pause for that service, time and pressure signal.

### Incident outcome checks

Harbor tracks whether a prediction delayed background work and samples the approved container through the end of the window. Activity → Repairs reports observed failures, interruptions and gaps in monitoring. A running container does not prove that a failure was prevented. Missing Docker data, a replaced container, a server relaunch or a gap over three minutes leaves the result unknown. Forecasts let video conversions already in progress finish.

### Adaptive prevention cooldowns

Harbor pauses a forecast for seven days when a watched app still fails on two separate days despite background delays in the same quarter hour under the same pressure. It uses observations from the last 14 days. A fully observed running window clears the earlier failure. Unknown outcomes and windows without a delay do not influence the decision. Activity → Repairs shows when the forecast can resume. Crash recovery and live host protections remain available. Resetting learning clears this history.

### Processor priority recovery

Harbor now restores an approved background app’s processor priority before spending a restart attempt when the app fails. It verifies the Docker setting, allows two minutes for recovery and uses the existing stability checks before reporting success. If you changed the priority yourself, Harbor leaves it alone and stops managing that priority. Two harmful adjustments suspend further reductions for two weeks. Open Activity → Repairs for the outcome.

### Shared pressure recovery

When several apps fail during high memory use or overheating, Harbor now checks that the server has recovered before retrying affected apps. Two fresh readings at least a minute apart must show relief, even if only one app is still failing. With Prevent failures on, Harbor also delays lower-priority background work for up to ten minutes while checking. Existing host safeguards still apply. Activity → Repairs shows the affected apps and progress. Critical heat warnings remain enabled.

### Dependency recovery

Harbor now gives failed dependencies the first available restart while respecting existing approvals, backoff and restart limits. Activity → Repairs tracks stability across the affected services. A grouped notification can wait up to five minutes while all affected apps have approved recovery in progress. Unapproved services, manual intervention and existing recovery alerts bypass that delay. Critical host alerts stay active. Harbor also rechecks background app approval and the automation pause after inspecting Docker priority.

### Before a preventive restart

In v0.2.25, Harbor checks the approved container against the active deployment. It checks the app and its direct and indirect dependencies, the library drive and the app's expected Docker volumes. For services without Docker health checks, Harbor can confirm only that the container is running.

If a check fails or Docker cannot confirm the deployment, **Activity → Repairs → Memory and restarts** shows **Deferred** and the reason. Harbor leaves the app running and spends no restart attempt. It checks again during an eligible idle period while growth persists. A replacement container needs its own approval.

Harbor rechecks the app approval, prevention setting, automation pause and Focus Mode after probing Docker. The existing restart limits and follow-up memory checks still apply.

### Restarts outside Harbor

In v0.2.24, open **Activity → Repairs → Memory and restarts**. Docker can restart an app without changing its container ID. Harbor now checks the start time before spending an automatic restart attempt. It requires at least a day of sustained memory growth during the current run. Older readings stay available for charts. If Docker cannot supply a valid start time, or the current run lacks sufficient evidence, Harbor defers the restart and checks again during an eligible idle period.

After an approved restart, Harbor saves the new start time. If Docker reports a different start time when Harbor verifies the repair, the result is **Unknown**. This prevents a later restart from receiving credit or adding a failure to the earlier repair. A temporarily unavailable start time during verification uses the existing six-hour grace period. Checks carried over from an older version without a recorded start time are inconclusive.

The Docker drill uses a real container and memory readings with an accelerated clock and a simulated high baseline. It covers both uninterrupted operation and an external restart with the same container ID.

## Laptop health

**Laptop health** compares idle temperature, heat, battery capacity, storage growth, drive wear and workload with earlier weeks. These are observations, not a diagnosis. Harbor never changes firmware, charging limits or power settings. If the maker already exposes a charge limit on Linux, Harbor reads it and shows it.

## Energy and cost

Enter idle and busy watts and your price per kWh to see estimates for a day, a week and a month, and for each app. **Measured** is separate. It comes from the battery and exists only while unplugged.

| Profile | Effect |
|---|---|
| Balanced | Accepts slightly longer video jobs on a more efficient computer |
| Performance | Picks the fastest approved computer |
| Energy Saver | Uses one thread for Harbor's own work and accepts longer jobs |

If you set cheaper hours, heavy work that can wait uses them. Your apps always keep running. In a worker's settings you can let Harbor wake it for approved videos, at most three times a day.

## Data protection

If at least 20 files and a quarter of the library change or disappear between two scans, Harbor pauses folder sync and recycle bin cleanup until you choose **These changes are expected**. Moved files do not count. Between scans it compares the size and date of 80 random files every half hour.

**Data protection** shows whether the settings copy, independent backup, restore check and drill are current, and how fast recovery copies grow. You can name files that every restore check must contain. Only files count, so an empty folder does not pass. Checks run in a temporary folder and never write over live data.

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

If a settings file is missing, unreadable or incomplete at startup, Harbor keeps any damaged copy, restores the newest intact point and tells you. Sign in again on other devices, check sharing and choose again which apps may restart by themselves. An old copy never brings back a permission. If points exist but none is intact, or a damaged file has no point, Harbor refuses to start. It never falls back to an unprotected first-time setup.

Harbor records pauses and bulk file change alerts separately. If you resumed automation after the last recovery point, the current record takes precedence over the old pause. Harbor restores file protection before it replaces damaged settings, so an interrupted recovery keeps sync and recycle bin cleanup on hold. If Harbor cannot tell whether a hold was active, it asks you to review your files.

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

Home says what needs you and shows approvals that are waiting. **Control → All automation** has the switches, power profile and upcoming work. **What Harbor did** has scores, likely causes, hardware warnings, energy and a summary for the day, week or month. With more than one server, tap its name on Home. **Pause automation everywhere** pauses each reachable server and names any it could not confirm. Nothing is queued for later.

A trusted phone can approve waiting work, pause automation or learning, and change switches and the power profile. Energy prices, background apps and restore paths stay on the dashboard. Viewers and operators cannot change automation.

- **Morning summary** and **Weekly summary** are separate choices. The weekly one arrives on Monday after 08:00 server time and replaces that day's daily reminder.
- With either summary on, early warnings such as memory growth stay in the app. Urgent problems still notify immediately.
- A problem that disappears and returns within an hour does not notify again.
- **Except when it is urgent** covers storage, heat, low battery, failed restore checks and updates that need review.

## What was checked for v0.2.18-preview

| Check | Result |
|---|---|
| Windows and Ubuntu 24.04 (WSL) test suites | Passed |
| Real containers: failed database fixed before the app that needs it, lower and restored priority, crash, pause and resume | Passed on Docker Desktop |
| Packaged Windows server replaces itself, survives a kill midway, and undoes an update that cannot start | Passed with a disposable install |
| Linux service activation, failed start and rollback | Passed with a disposable user service |
| 30 days of continuous operation | Passed with a simulated clock and hardware, real Harbor code |
| Dashboard at 360, 768 and 1440 px, empty and with four months of data | Passed in Chrome |
| Android and iOS code | Bundles build. Not run on a device |

The long simulation repeats app crashes, a failing database, Docker outages, a missing drive, failed backups, power loss, damaged settings and recovery points, pauses and a changed routine. It fails if Harbor restarts an app too often, without approval or while paused, if a file changes, or if memory, settings or tables keep growing. It also reports time between failures, recovery time, repair success, alerts and Harbor's own processor use:

```
python -m tests.soak --days 7
```

**Still to be checked on real devices**

- Several weeks of continuous running on an old laptop
- Battery, temperature, drive wear and measured power on different laptops
- Phone notifications, approvals and controls on physical Android and iOS devices
- Waking a second computer over the network
- An update from a real published release, on Windows and through the Linux root service
- Unplugging a real library drive, and real power loss during an update or settings recovery
