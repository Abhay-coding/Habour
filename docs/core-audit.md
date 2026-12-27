# Harbor core product audit

[Original acceptance criteria](https://github.com/Abhay-coding/Habour/blob/50729b0/ROADMAP.md#build-order) · [Audited commit f887762](https://github.com/Abhay-coding/Habour/tree/f887762) · 24 December 2026

**After the v0.2.35 audit**, the backup fixture was corrected and the software for 01–04a was completed within the scope below. 01, 02, 03, 03a, 04, 04a and 06 await field validation. 05 is accepted for its defined scope. 07 still needs development and testing. No new autonomy work is scheduled.

The audit compared the roadmap with the implementation, automated checks and published artifacts. A browser at phone width tests the web layout. A mobile bundle export checks packaging of JavaScript. Neither demonstrates a signed app on a physical phone. The field trials below remain deferred.

## Test evidence

**Follow-up checks on source after v0.2.35**

- Windows regression suite with FFmpeg tools and the same two live integration exclusions — 613 passed, five skipped (restic, two Linux checks and two opt-in packaged watchdog checks).
- Ubuntu on WSL — all seven [backup tests](../tests/test_backup.py) passed with restic, including the Windows skip.
- [Chrome flows](../tests/browser/check.cjs) passed with navigation and layout checks at 360, 768 and 1440 px, demo sharing, placement, camera copy, recovery, offline/full scenarios, keyboard use, reduced motion and saved widget order. [Server tests](../tests/test_server.py) include a fresh app instance reading the saved layout.
- [Phone status simulations](../tests/phone-status.cjs) and Android/iOS bundle exports passed. The Apple team ID warning remains. [App health checks](../tests/test_admin.py) cover role visibility and stale readings.

**Historical baseline before these changes**

| Check on v0.2.35 | Result | Scope |
| --- | --- | --- |
| Windows regression suite | 607 passed, 8 skipped | Ran the tests directory excluding the two opt-in Docker/live integration files. Each skipped case was retried separately below. |
| Windows optional cases | 5 passed | [Playback](../tests/test_compute.py), [HTTP and HTTPS loopback workers](../tests/test_workers.py), [packaged crash and freeze recovery](../tests/test_windows_watchdog.py) using the release EXE and local FFmpeg tools. |
| Ubuntu on WSL | 7 passed, 1 failed | [Backup and sync](../tests/test_backup.py), [Linux update helper](../tests/test_monitoring.py) and [temporary systemd user service rollback](../tests/test_systemd.py). Includes all three remaining Windows skips. Some backup tests overlap with Windows. |
| Docker integration | 3 passed | [Disposable containers](../tests/test_docker.py) for recovery, Navidrome and PostgreSQL with Adminer. The separate live autonomy suite was outside this audit. |
| Browser | Passed | [Browser flows](../tests/browser/check.cjs) and Home screenshot review at 360, 768 and 1440 pixels. |
| Mobile | Both simulations and both bundle exports passed | [Upload task](../tests/uploads.cjs), [outage task](../tests/outages.cjs) and offline Android/iOS Expo exports. The iOS export reported a missing Apple team ID. |
| Published artifacts | Windows only | [GitHub v0.2.35](https://github.com/Abhay-coding/Habour/releases/tag/v0.2.35) contains Harbor.exe and its checksum. The local EXE matched the GitHub asset digest. |

### Backup test finding

**Reproduced twice on v0.2.35.** [test_encrypted_roundtrip](https://github.com/Abhay-coding/Habour/blob/f887762/tests/test_backup.py#L31) wrote a server state containing only name, authentication and password. The [settings validator](../harbor/points.py#L54) also requires events, preferences, apps and shares. The scheduled restore reaches [startup rehearsal](../harbor/backup.py#L219) and rejects that state. The failure occurs before the later recovery wizard assertions.

**Control run passed.** A temporary copy of that test initialized an owner through the setup endpoint instead of writing the three-field fixture. The same encrypted repository, verification, older-version restore, wizard and wrong-password assertions passed with disposable data. This isolates a test fixture defect.

**Resolved in [1692526](https://github.com/Abhay-coding/Habour/commit/1692526).** The tracked fixture now uses real owner setup. A separate negative test verifies incomplete settings are still rejected. The encrypted restore passed with disposable data. Off-site credentials and external disks remain untested.

## 01 Design

**Implemented.** The [web dashboard](../harbor/static/app.js) and [actions](../harbor/static/actions.js) offer a demo, setup, navigation, search and file actions. The [phone app](../mobile/index.js) opens on one laptop and says in words whether it needs you. [Photos](../mobile/photos.js), [sharing and files](../mobile/share.js) and [controls](../mobile/manage.js) have their own tabs. The demo covers full storage and an unreachable host.

**Ready for field trials.** The [guided demo](../harbor/static/home.js) covers sample app installation, folder sharing, camera copy, recovery and local or trusted video placement. Tablet search now stays on one line. The [design inventory and comparison plan](home.md) records target profiles, priority apps and workflow routes. Actual machines, installed CasaOS versions and side-by-side results remain pending.

**Acceptance trial.** At all three widths, ask a first-time user to open an app, share a folder, recover a photo and explain a waiting job without coaching. On a phone, time whether they find the failing server and app within ten seconds. Include offline and full-disk states. Check keyboard order, focus, reduced motion, screen readers, contrast and 44-pixel targets.

## 02 Live Home

**Implemented.** [Server setup](../harbor/server.py), owner recovery, session and role checks, live charts, minimal and desktop layouts, light and dark themes, wallpaper, shortcuts, advanced details, search, Activity and last-seen status. [Windows launch and pairing](windows.md) and the [Linux installer](../deploy/install.sh) are present. The phone supports named profiles, one-use QR pairing, secure token storage, refresh, service health, metrics and backup status.

**Ready for field trials.** [Customize](home.md#make-home-yours) previews chart order and individual widths, supports hiding and resetting charts and reads legacy wide settings. Home offers a next step for storage, app or connection problems. The [phone overview](../mobile/status.js) puts confirmed problems first and distinguishes saved readings from live failures. Signed native distribution remains under 07.

**Acceptance trial.** [Server](../tests/test_server.py) and [desktop](../tests/test_desktop.py) tests cover sign-out, pairing, recovery and saved preferences. Reboot a configured host and verify the layout, links and startup. Check animated wallpaper with reduced motion. Pair physical Android and iOS phones to two private HTTPS hosts, disconnect one, verify stale labels and revoke only one phone.

## 03 Files and storage

**Implemented.** [Library](../harbor/storage.py) and [file controls](../harbor/static/actions.js) cover browsing, search, preview, upload, download, moves, ZIP creation, optional versions, a 30-day recycle bin and read-only SMB configuration. Disk and partition inventory, health reporting and missing-mount checks exist. [Recycle tests](../tests/test_recycle.py) cover retention, recovery and unsafe paths.

**Core 03 follow-up.** The [Files walkthrough](files.md) covers the new [file browser](../harbor/static/files.js), capacity display, sorting, breadcrumbs, folder picker, upload progress in Files and Activity, and recovery after a failed folder request. [Browser tests](../tests/browser/check.cjs) exercise these workflows with temporary data, including holding an upload during navigation and retrying a failed listing. [Server tests](../tests/test_server.py) cover space for versioned uploads, incomplete data, simulated mount loss before commit and denied configuration writes.

**Verification for 03.** All 25 focused server, recycle bin and cloud cases passed. The Windows regression run excluding the two live integration files had 615 passes and five environment skips. One FFmpeg transcode was still running at its deadline and passed on an isolated rerun. Chrome flows passed, including layout checks at 360, 768 and 1440 px.

**Supported scope.** The [Linux helper](../scripts/harbor-storage.py) mounts existing host entries, pools mounted branches and uses configured rclone remotes. USB, network and cloud setup still depend on the host. Partition visibility does not provide a partition editor. Samba needs an authenticated account, inclusion of the generated configuration and a reload. Ordinary uploads are single requests limited to 1 GiB including overhead. The camera upload path is separate. Upload progress lasts for the current tab. Resuming after interruption and a persistent queue for other operations remain follow-up improvements.

**Acceptance trial.** Use disposable USB and pooled disks, SMART, SMB, a network mount and a cloud remote. Interrupt a write, deny access, fill the disk and disconnect a mount. Verify content and destination after recovery, no fallback writes to the underlying folder, and loss of access after removing a share.

## 03a Data protection

**Implemented.** [Backup](../harbor/backup.py), [recovery kits](../harbor/transfer.py), the [restore wizard](../harbor/restore.py) and [bulk-change protection](../harbor/protect.py) cover encrypted restic snapshots, retention, optional Btrfs capture, integrity checks, startup rehearsal, overdue alerts and restore preview to a new location. Local role and file restoration and corrupt-kit rejection have [test coverage](../tests/test_release.py).

**Supported scope.** The [backup timer](cloud.md#protect-the-library-first) requires Linux setup, a separate repository and credentials. The wizard starts from a command. Recovery kits cover the internal Library and already-created app snapshots. They do not refresh running Docker volumes or include external mounts. A verified kit can therefore contain older app data. Open **Files → Backups** to see the internal file count, last verification and restore check, external mount warning and app snapshots missing or older than 36 hours. Older reports need a fresh backup to record coverage.

**Acceptance trial.** Restore a known older version from independent off-site storage on a clean host using a separately held secret. Compare file hashes, roles, app volumes and database records. Verify schedule and retention, missed-run alerts, mass-change pauses, corrupt data rejection and Btrfs cleanup after interruption. Document separate backup and restore procedures for external libraries.

## 04 Apps and administration

**Implemented.** [Catalog](../harbor/catalog.py), [Docker engine](../harbor/engine.py) and [app controls](../harbor/static/manage.js) support built-in templates, local custom sources, Compose import/export, existing containers, ports, volumes, environment, limits, logs, lifecycle actions, staged updates, rollback and uninstall guidance. [Phone controls](../mobile/controls.js) include notifications, acknowledgement, nicknames, device unlock, stale-command checks, job controls and emergency pauses. Both platforms have widget code.

**Scope limits.** Custom sources are pasted templates. The supported Compose subset and existing-container ownership limits are documented in [Apps](apps.md). Terminal access runs individual commands. Host power requires explicit Linux integration. Official running PostgreSQL services get SQL exports. Other databases need their own consistency checks. Docker tests passed for the two shipped examples. [Admin tests](../tests/test_admin.py) cover port conflicts, permissions and simulated power request replay.

**Review before deployment.** The owner can check installs and updates without touching Docker. Automated tests cover occupied ports, restricted phone access, draft editing and omission of environment values from the review.

**Acceptance trial.** Use two servers and prove only the selected host receives a command. Verify alerts for low space and failed apps, deep links, denial of notifications, quiet hours, lock-screen privacy, widget freshness and biometrics with passcode fallback. Drop the connection during a command, confirm no replay, and verify a deliberate test-host reboot by reconnecting and checking uptime.

## 04a Personal cloud

**Implemented.** [Photo timeline and sharing](../harbor/static/cloud.js), [cloud endpoints](../harbor/cloud.py) and [phone uploads](../mobile/uploads.js) provide folder albums, resumable checked uploads, Wi-Fi and charging policies, duplicate review, read-only password links, expiration, revocation, a phone inbox and temporary text delivery. [Cloud tests](../tests/test_cloud.py) exercise access and resume behavior.

**Supported scope.** Select a Library folder and preview [two-way sync](../harbor/sync.py) against an approved host folder. Confirmation requires a recent verified backup and unchanged inventories. Sync is manual with writers stopped. It preserves conflicts and copies missing files back. Duplicate review uses the last verified backup. [Trusted phones](../mobile/cloud.js) can exchange small files and text through the server after the recipient opts in. [Automated cases](../tests/test_personal_cloud.py) cover preview expiry and changed files, replay, changed storage, recipient scope, transfer expiry and revocation.

**Acceptance trial.** After 03a verification, interrupt a large video on both phones, resume in the background and on reopen, compare bytes and confirm one copy. Remove the phone original and verify the server copy. Test conflicting edits, bulk changes, deleted-file restore, expired links, revoked transfers, clipboard expiry and privacy under real network changes.

## 05 Adaptive compute

**Accepted for the original compute criteria.** [Playback](../harbor/playback.py), the [scheduler](../harbor/scheduler.py) and [recovery](../harbor/recovery.py) implement direct play, remux, conversion, local queues, resource limits, forecasts and bounded restarts. The [compute tests](../tests/test_compute.py) ran all three media paths with generated video. Disposable Docker recovery and automated manual-stop and retry safeguards passed.

**Activity.** Open the work queue to filter running and assigned jobs, requests for approval, paused tasks, waiting work and history. The queue shows job location and reasons. **View queue** moves keyboard focus to the compute controls.

**Remaining release coverage.** No missing feature was identified against the listed 05 pass criteria. Verify sustained playback, sensor accuracy, heat, battery and storage limits on the intended laptop under 07. A simulated pressure test cannot establish real hardware performance.

## 06 Trusted workers

**Implemented.** [Worker selection](../harbor/workers.py), [worker agent](../harbor/worker.py) and [device map](../harbor/static/workers.js) support enrollment, revocation, per-video permission, availability and power limits, estimated time and energy, expiring assignments, failover, history and opt-in wake. [Worker tests](../tests/test_workers.py) include real HTTP and HTTPS loopback video handoff, simulated disconnects and late-result rejection.

**Scope limits.** The implementation distributes eligible video jobs. Files, app databases and indexing stay local except for the approved video sent to a worker. Architecture reporting and FFmpeg availability do not implement independent GPU enrollment or per-accelerator capability matching. Wake requests support manual assignments and opt-in, rate-limited attempts for approved videos. The device map shows availability and power policy. The video picker previews time and energy from the same estimates used by the scheduler. Track the broader compute goals separately from the 06 video criteria.

**Acceptance trial.** Pair two physical computers over private HTTPS. Disconnect one mid-job, revoke it, deliver a late result and confirm exactly one published file. Verify battery, thermal and foreground yielding, wake failure, fallback and placement explanations. Compare estimated completion and energy against measurements.

## 07 Release

**Implemented.** [Household roles and recovery](release.md), [private access monitoring](../harbor/network.py), [independent heartbeat](../harbor/heartbeat.py), [updates](../harbor/updates.py) and [Windows watchdog](../harbor/watchdog.py) have local or simulated coverage. Ubuntu rollback was exercised with a temporary user service. The Windows packaged crash and freeze checks passed.

**Release preparation.** [Server checks](release.md#check-your-server) now gives the owner a prioritized view of storage, backup coverage, update history, household permissions and private access. It keeps recovery guidance accessible when the Library disappears. The [packaging guide](release.md#linux-and-mobile-packaging) covers the Linux archive, optional Windows signing and native mobile profiles.

**Still open.** The v0.2.43 packages are an unsigned EXE, a Linux archive and a signed Android app. The Android app has been paired on an emulator only. There is no native iPhone app. Checks on physical phones remain open. Signing, distribution, supported hardware and app inventories, and the five reference comparisons remain open. Full CasaOS parity has not been established.

**Acceptance trial.** Rebuild a clean machine from independent backups, verify real host startup after reboot and exercise upgrades and rollback on target systems. Test private access and independent outage alerts across Wi-Fi and cellular, including revocation and reconnect. Repeat 01 usability and accessibility checks on release builds.

## Closing a milestone

Record the build, platform, device, scenario, expected result, actual result and evidence link for each open trial. Use **pass**, **fail** or **untested**. Update the milestone summary when the evidence is complete. Smartwatch support remains outside these nine milestones.
