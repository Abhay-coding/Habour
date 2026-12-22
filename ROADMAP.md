# Home Server · Product roadmap

**Goal** — Open one screen, see whether your home services are healthy, and get straight to an app, file or task. The server handles routine scheduling and explains every decision.

**Starting assumptions** — A web dashboard and dedicated Android and iOS apps share a versioned API. Start on the local network with one always-on Linux server running Docker Compose, one backend and a persistent job queue. The phone can manage multiple independent servers before they share compute.

## Autonomy roadmap

The owner sets boundaries once. Harbor handles recurring work locally, checks the outcome and asks for help when an action would exceed those boundaries. Leaving the dashboard closed must never prevent automatic care.

| Stage | Deliverable | Evidence required |
| --- | --- | --- |
| 1 · Adaptive routines · v0.2.14 | Learn weekday and weekend playback, focus, pressure and idle hours. Reserve capacity, refresh search when approved, rank approved workers by estimated energy, and summarize the day. | Simulated habit changes, pauses, opt-outs, idle scheduling and worker limits. Check the Self-healing center at 360, 768 and 1440 pixels. |
| 2 · Learn from outcomes · v0.2.14 | Save each predicted window before it starts. Compare it with the next hour of actual foreground activity, recording misses and unnecessary holds. Suppress a pattern after two consecutive misses. Relearn after two matching dates. | Replay a changed work week and a holiday. Never treat a missing reading as a miss or count Harbor’s own job as user activity. Show prediction accuracy and a reset control. |
| 3 · Coordinate maintenance · v0.2.15 | Estimate job duration from completed runs. Fit approved indexing, backup checks and media jobs into idle windows with a safety margin. Resume interrupted work from a validated checkpoint where supported. | Test AC loss, a surprise playback session, low disk space and server restart. No overlapping heavy maintenance or indefinitely deferred task without an explanation. |
| 4 · Resolve recurring problems · v0.2.15 | Group repeated incidents by service and cause. Apply only preapproved reversible fixes, verify stability and remember ineffective fixes. | Simulate a failing dependency, missing drive and broken update. Respect manual stops and retry budgets. Escalate once with the failed checks and safest next step. |
| 5 · Quiet operation · v0.2.15 | Offer an optional phone digest with recoveries, deferred work and unresolved risks. With independent monitoring configured, distinguish server failure from an unreachable phone. | Pending field validation · seven-day pilot on an old laptop. Track manual interventions, playback interruptions, missed backups, recovery time and unnecessary alerts. Test offline delivery without duplicate notifications. |
| 6 · Production readiness and autonomous reliability · v0.2.16 preview | Install a checksum-approved Windows release into a closed installation. Revert failed checks. Verify consecutive Linux responses and rehearse startup from a restored snapshot. | Disposable Windows replacement, failed health checks, unstable Linux unit and encrypted restore drills. Extended old-laptop uptime and power-loss testing remain pending. |
| 7 · Autonomous maintenance and long-term reliability · v0.2.17 preview | Score reliability and autonomy, explain each decision and pause everything at once. Detect, verify, install and reverse official releases. Save settings recovery points, rehearse recovery weekly, spot memory growth and repeated conditions, and report on 7, 30 and 90 days. | Software checks passed on Windows, WSL and Docker Desktop. Pending weeks of continuous running on target laptops, physical phones, and an update from a published release. |
| 8 · Adaptive intelligence and self-optimization · v0.2.18 preview | Learn long-term habits with confidence levels. Give way to interactive work, trace related failures to one cause and remember which repairs lasted. Track laptop wear, energy and cost. Pause risky work after bulk file changes. Show every server on the phone. | [Software checks and a simulated 30-day run passed](docs/autonomy.md#what-was-checked-for-v0218-preview). Pending real battery and thermal readings, weeks on an old laptop, physical phones and network wake. |
| 9 · Adaptive repair verification · v0.2.19 | Extend health checks when the same container has the same failure again within a week. Show confirmed progress and the reason in Activity. Keep the owner's minimum and existing restart limits. | Simulate repeat failures, gaps, reloads, paused learning and expiry. Check the progress display at 360, 768 and 1440 pixels. Field testing remains pending alongside Stage 8. |
| 10 · Avoid unnecessary restarts · v0.2.20 preview | [Learn when an app recovers on its own](docs/autonomy.md#waiting-before-a-restart). Give a running container up to three minutes before its first restart. Explain the wait and recheck health before acting. | Test self-recovery, persistent failures, the three-minute cap, stale samples, reloads, manual repairs, learning controls and the dashboard at all three widths. Field testing remains pending. |

**Boundaries for every stage.** Live heat, battery, storage and focus protections take precedence over historical predictions. Keep personal data and raw activity on the host. Never expand worker permissions, bypass pauses, delete original files, change OS power settings or reboot the machine based on a prediction. Keep restore tests separate from live data. Use current readings alone while learning.

## The experience comes first

**Home · Apps · Files · Devices · Activity** stay in the same order on desktop and mobile. Settings live under the profile. Search spans apps, files and actions within the user's permissions.

- **Home** offers a minimal view and a desktop layout with resizable widgets, themes and optional dynamic wallpapers. Put pinned apps and recent files first. Show one quiet status line when healthy. When something needs attention, name the impact and offer a specific next action.
- **Navigation** defaults to beginner mode. Advanced mode reveals detailed controls without changing permissions. Use one searchable command palette, live resource charts, an interactive map of devices and workloads, and a unified notification center in Activity.
- **Apps and Files** show the destination, space required and permissions before changes. Long operations continue in Activity after navigation. Explain what survives an uninstall. Offer undo where possible.
- **Devices and Activity** answer “Where is this running?” and “Why?” Show live or last-seen status, a plain-language reason and controls to pause, pin or change the policy.
- **Visual standard** — Share typography, spacing, icons and light/dark colors across web and mobile. Use brief transitions to show what changed. Pair status colors with words. Support keyboard navigation, visible focus, reduced motion, static backgrounds and screen readers.

## Mobile app · Check and control

- **01 · Prototype** — Open Home to all paired servers, with problems first. Tap a server for uptime, CPU, RAM, GPU and temperature where available, free space, last verified backup and service health. Test whether someone can identify the affected server and failing app within 10 seconds.
- **02–03 · Monitor** — Pair via a short-lived, single-use QR code. Store credentials in secure device storage and allow revocation per phone. Show last successful check, pull to refresh and label unreachable servers separately from confirmed failures. Test with two server instances and one disconnected.
- **04 · Control and alerts** — Send opt-in push alerts for failed apps and low disk space. Tap through to the correct server, inspect logs, start, stop or restart an app, or reboot the host. Confirm disruptive actions by server and target, require reauthentication for reboot and verify recovery. Disable offline commands and never replay them on reconnect.
- **04 · Quick checks** — Add named server profiles, biometric unlock with device passcode fallback, home-screen widgets with freshness timestamps and interactive notifications to acknowledge or open an incident. Keep sensitive details off the lock screen. Let the owner pause background work or suspend sharing in an emergency.
- **05–07 · Away from home** — Show live upload and download progress, job controls and quiet hours. Offer private remote access and an independent heartbeat monitor for outage alerts. Test on physical Android and iOS devices over Wi-Fi and cellular, including revoked access, denied notifications and connection loss mid-command. Verify that a retry cannot trigger a second reboot.
- **After 07 · Smartwatch** — Start with health summaries and alert acknowledgement. Verify stale readings are labeled and dismissing an alert leaves the service unchanged.

## Build order

Complete each row with evidence before checking it off. [Implementation and test guide](README.md)

**01–03 implemented in part, acceptance open.** Automated checks cover 15 backend cases on Windows and Ubuntu, browser layouts at three widths, demo restore, owner setup, drive inspection, upload, preview, reload and sign-out. Android and iOS JavaScript bundles export successfully.

**04 · Implementation available, hardware checks open.** [Operations guide](docs/apps.md). Windows and Ubuntu passed 29 backend tests. Docker Desktop passed two disposable project tests with a media server, database export, failed and successful updates, verified volume restore and removal. Chrome checks cover the owner catalog. Mobile bundles and Android prebuild succeeded. Physical pairing, push delivery, widgets, biometrics and actual Linux reboot recovery still need device tests. Power dispatch was simulated. The separate 03a and 04a milestones remain open.

**06 · Software implemented, hardware checks open.** [Trusted workers](docs/workers.md) support pairing, availability windows, power limits, manual video handoff and local fallback. Loopback conversion and late-result rejection are covered. Automatic ranking, per-job permission lists, worker failover and the interactive device map are implemented. A real two-machine HTTPS trial and physical wake testing remain open.

**03 · Recycle bin.** Deleted files and folders expire 30 days after deletion. Upgrade grace, restoration, interrupted cleanup and separate version retention are covered by automated tests.

**03a and 04a · In progress.** [Personal cloud](docs/cloud.md) adds opt-in encrypted daily recovery kits with restore checks, bulk-change detection, conflict-preserving offline folder sync, resumable camera uploads, folder albums, expiring file links, a device inbox and temporary text transfers. The local recovery wizard, opt-in Btrfs capture, duplicate review, emergency controls and scheduled mobile uploads are implemented. Btrfs and mobile background operation still require physical validation.

**07 · In progress.** [Release and recovery](docs/release.md) covers household roles, private HTTPS, an independent heartbeat, hardware checks, staged upgrades and offline recovery. A clean-directory restore has been exercised with files, permissions and a disposable Docker app. Automatic and manual rollback passed in a disposable Ubuntu systemd user unit. Production service recovery, cellular access, CasaOS parity and hardware usability trials remain open.

**Current verification** — 74 Windows tests passed with Docker. Ubuntu passed 73 including encrypted wizard recovery and a temporary systemd service. Chrome exercised the dashboard and restore flow at 360, 768 and 1440 pixels. Android and iOS bundles exported. Simulated mobile checks covered Wi-Fi loss, charging, resume and duplicate suppression. Apple signing requires APPLE_TEAM_ID. The worker HTTPS test used loopback.

**Next verification** — Compare with a running CasaOS reference, inventory target hardware and apps, run the first-time usability trial, pair physical phones with two HTTPS hosts and test a disconnected host. Verify service startup after reboot, physical disks, SMART, Samba, cloud drives and pooling on disposable storage. NVIDIA utilization is optional and tested with simulated readings. Verified backup readings depend on 03a. 03a is a separate milestone.

| Done | Milestone | Deliver | Pass when |
|---|---|---|---|
| [ ] | 01 · Design prototype | Inventory hardware and priority apps. Map CasaOS workflows. Prototype setup, both Home layouts, app install, photo backup, file sharing, restore and job placement. | At 360, 768 and 1440 px, a first-time tester can open an app, share a folder, find a lost photo and explain a queued job without coaching. Test a full disk and an offline device. |
| [ ] | 02 · Live Home | Linux installer, owner setup and recovery, sessions, permission checks, metrics, shortcuts, both Home layouts, themes, live charts, command palette, experience modes and unified Activity. | Reboot preserves widget sizes and settings. Reduced motion stops wallpaper animation. A disconnected host shows stale data. Signed-out requests cannot read private data or change the host. |
| [ ] | 03 · Files and storage | Disk health, partitions, mounts, USB, pooling, network and cloud drives. Browse, search, preview, upload, download, move, archive, share via SMB, trash and version history. | Use disposable disks. Verify denied access, interrupted transfers and missing mounts. Never silently write to the underlying directory. |
| [ ] | 03a · Data protection | Schedule backups to independent storage. Add retention, snapshots where supported, one-click restore with preview, encrypted off-site copies, automatic verification, suspicious file-change alerts and a disaster recovery wizard. | Detect a corrupt copy and simulated mass changes. Restore an older version and recover files and settings on a clean host using a separately stored recovery key. Compare hashes. |
| [ ] | 04 · Apps and administration | Catalog and custom sources, one-click installs, Compose import/export, existing containers, ports, volumes, environment, limits, logs, terminal, updates, restart, uninstall and host power controls. | Install a media app and a multi-container app. Detect a port conflict, recover from a failed update and restore app data from backup. Confirm mobile controls affect only the selected server. |
| [ ] | 04a · Personal cloud | Deliver the photo library, camera backup, two-way sync, device transfers and private sharing described below. | Resume a video upload without duplicates, preserve conflicting edits, restore a deleted file and reject expired links and transfers to revoked devices. |
| [x] | 05 · Adaptive compute | [Playback, local queue, forecasts and opt-in recovery](docs/compute.md) | Direct playback, remux and transcode tested with generated videos. Simulated foreground pressure pauses and resumes indexing. A disposable Docker container verified recovery and manual stop. Simulated repeated failures verified the retry limit and incident. |
| [ ] | 06 · Trusted workers | Pair and revoke workers, set availability and power policies, distribute jobs and show placement history on the device map. | Disconnect a worker mid-job. Recover with one published result. Revoked devices receive no further work. A failed wake falls back to another eligible device or queues the job. |
| [ ] | 07 · Release | Close CasaOS gaps, validate hardware coverage, test upgrades and rollback, private remote access and household roles. | Restore apps, permissions and files to a clean machine. Pass the workflow checklist and repeat usability tests on real phones and desktop hardware. |

**First usable release** follows 04, including 03a, with web and mobile controls on the local network. **Personal cloud** follows 04a. **Full release** follows 07. Check off each milestone only after its mobile and web tests pass.

## Personal cloud and recovery

- **Photos and videos** — Offer a timeline, albums and automatic one-way camera-roll uploads. Respect Wi-Fi and charging preferences. Show pending items when background work pauses. Resume on reopen and verify the original before marking it uploaded. Deleting a phone copy must leave the server copy intact.
- **Files** — Let users select folders for two-way sync. Preserve both versions on conflicts. Flag duplicate content for review without automatic deletion. Keep version history and a recoverable trash folder. Pause propagation on suspicious bulk changes and ask the owner to review.
- **Sharing** — Offer expiring, revocable, password-protected links with read-only access by default. Show who can reach a link on the current network. Support direct file transfer and opt-in, short-lived clipboard sharing between paired devices. Exclude clipboard contents from logs and history.
- **Recovery** — Distinguish “uploaded” from “backed up” and “restore verified.” Automatically test sample restores and alert on missed backups. Include app-consistent database exports and persistent volumes in 04. Test recovery before enabling sync in 04a. Keep an independent copy beyond the sync service's write access.

## How compute decisions work

1. **Avoid work first.** For media, check client codecs, resolution and bandwidth. Prefer direct play, then remux, then transcode if needed.
2. **Filter before ranking.** Require explicit enrollment, fresh health data, compatible architecture and accelerators, authorized data access, free memory and disk, and acceptable power and temperature. Respect user limits. Queue with a reason if no device qualifies.
3. **Protect daily use.** Reserve resources for core services. Prioritize interactive work over batch jobs. Rank eligible workers by expected completion time including transfer cost, then energy use. Apply a cooldown to prevent repeated switches.
4. **Keep data predictable.** Keep databases and stateful apps pinned. Dispatch only approved, retry-safe jobs such as thumbnail generation. Use expiring assignments and reject late duplicate results. Never move private data to a worker without permission.
5. **Use idle capacity.** Enroll laptops, desktops and GPUs individually. Yield when the owner resumes work or gaming. Respect battery limits and quiet hours. Wake supported machines only with opt-in and enough queued work to justify the energy cost. Show estimates separately from measured power.
6. **Anticipate shortages.** Use historical trends to forecast disk exhaustion and recurring CPU, GPU or memory pressure. Show insufficient history when appropriate. Test forecasts against simulated growth and stable usage.
7. **Bound automatic recovery.** Check dependencies and mounts first. Restart only approved services with increasing delays and a retry limit. Verify health after each attempt, log the outcome and escalate persistent failures. Never restart an intentionally stopped service.

> Example shown in Activity — “Photo indexing paused while the TV is streaming. It will resume when CPU usage drops.” Actions include **Resume now** and **Change priority**.

## What counts as complete

- **Coverage** — Pin [CasaOS v0.4.15](https://github.com/IceWhaleTech/CasaOS/releases/tag/v0.4.15) and record its installed component versions. In 01, compare the [project](https://github.com/IceWhaleTech/CasaOS), [UI](https://github.com/IceWhaleTech/CasaOS-UI), [app manager](https://github.com/IceWhaleTech/CasaOS-AppManagement) and [storage service](https://github.com/IceWhaleTech/CasaOS-LocalStorage) with a running reference. Include settings, localization, shortcuts, hardware support and failure paths. Track third-party app compatibility separately from built-in features.
- **Evidence** — Record each workflow as `ID | reference steps and outcome | milestone | test or recording | unknown / fail / pass`. The table above is a starting scope. Full parity requires every reference workflow to pass. Review later upstream changes separately.
- **Every screen** — Check loading, empty, success, error, offline and permission-denied states where applicable. Target WCAG 2.2 AA, 44 px touch targets, no horizontal page overflow and immediate feedback for long operations.
- **Every change** — Run automated tests and review screenshots at all three widths. Require confirmation for irreversible actions. Keep verbose development logs free of secrets. Record the next unfinished task here.
