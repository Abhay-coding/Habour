# Adaptive compute

Harbor schedules work on the local server. After owner setup, open **Activity**. New tasks require approval by default. The separate switches under **Preferences** automatically approve future indexing or conversion requests. Turning a switch off leaves previously approved jobs in the queue. Use Pause or Cancel to stop one.

## Library and playback

- **Index files** builds a searchable list of file paths and sizes in batches of 64 entries. Use **Search index** for the latest completed scan. To pick up later file changes, request another scan. After a pause or restart, Harbor checks the saved scan before continuing.
- **Files → Preview** on a supported video checks the original against browser codec and container support, display resolution and a bandwidth budget. Adjust the suggested Mbps value for the connection. The server uses the average source bitrate. This is a playback estimate, not a throughput measurement.
- An eligible source plays immediately with HTTP byte ranges. When only the container is incompatible, compatible H.264 and AAC streams can be remuxed into MP4. Other supported conversions produce H.264/AAC MP4 up to 1080p using the CPU. The first video and optional first audio stream are selected. Subtitles and extra tracks are omitted from converted copies.
- Install maintained **FFmpeg and ffprobe** binaries on the server PATH, including libx264 and AAC support. The installer does not install those tools. Supported input extensions are mp4, m4v, mov, webm, mkv, avi and ts. A conversion finishes before playback begins. Use **Activity → Play** for a completed copy. Paused conversions restart from the beginning. The original file stays unchanged.

## Scheduling and capacity

The queue runs one job at a time. Video preparation gets priority over indexing. A running conversion keeps its slot until it finishes or pauses. Active playback defers indexing. Use **Prioritize** to move a waiting job ahead. Phones granted control can pause, resume, prioritize and cancel approved jobs from the selected server's controls. Only the web owner can approve new jobs or change policies.

Use **Focus mode** for an immediate hold, or list exact process names under **Preferences** to protect work or gaming automatically. Match names as reported on the server, such as `game.exe`. Trusted workers can independently yield to their own protected processes. See [worker placement](workers.md). Quiet hours apply to indexing and, with predictions enabled, normal-priority automatic video conversions in the server’s local time. Equal start and end hours disable the schedule. Overnight intervals are supported.

The scheduler samples host conditions roughly every five seconds. It yields on battery, high CPU or memory usage, reported GPU or temperature limits, low disk space or stale readings. Missing optional sensors do not block jobs. A 15-second cooldown follows pressure. A manually paused job always requires explicit resume.

**Capacity outlook** uses up to 14 days of five-minute samples and needs at least 12 readings spanning six hours. Disk estimates extrapolate the linear trend of used bytes at the current volume capacity. CPU, memory and GPU show the share of readings at or above 80%, or a recurring hour of pressure seen on two or more dates. These are estimates and can change after a large transfer or cleanup.

Keep HARBOR_HOME private. It contains compute.json, index.sqlite and cached videos under renditions. Finished copies are pruned as newer jobs displace old history. They can take substantial disk space. Original access and file metadata are checked again before playback. These files are local working data, not independent backups.

### Short routines

Imagine you often start a video at 6:15 pm and finish before 6:30. A whole hour can look quiet even when those few minutes matter. Harbor can save room by waiting to index files or start an automatic conversion. Open **Activity → Resources → Short routines** during a reservation to see the expected activity, how often it happened and whether any work actually waited.

With server care and smart scheduling enabled, Harbor compares the next five-minute interval with the same local time on weekdays or weekends over the past two weeks. It looks for a quiet reading followed by two active readings for playback, focused work, CPU or memory use at your configured limit. CPU and memory readings taken while Harbor runs a job are excluded. Learning pauses and resets exclude those samples.

- At least three dates and 75% of comparable dates must match. Two consecutive observed misses retire the prediction. The latest comparable date must be within a week.
- The reservation starts up to five minutes early and ends five minutes after the expected start. After an actual delay, Harbor waits 30 minutes before applying another short reservation in that server session. Normal live safeguards still apply.
- Manual jobs, prioritized work and running conversions keep their usual protections. This prediction only changes local scheduling. It cannot change Docker limits or restart an app.
- Pause learning, turn off smart scheduling or reset learning to release the reservation. Stale readings and existing busy-hour reservations take precedence.

### Checking routine predictions

After Harbor actually delays work in advance, it watches the first five minutes of the expected routine. **Activity → Resources → Last routine check** shows the most recent result for up to a week. Two positive readings at least five seconds apart count as observed activity. That confirms the timing of the routine. It does not establish how much the delay helped.

One miss cuts the next advance wait to one minute. Two misses pause reservations for seven days for that activity at that local time on the same type of day (weekday or weekend). Other activities remain eligible. A match restores the normal lead time. The last 14 days of results are stored locally and **Reset learning** clears them.

Harbor discards unfinished checks on restart. It also skips scoring unused or late reservations, gaps over 30 seconds and CPU or memory observations affected by its own running jobs.

### Automatic indexing speed

Harbor measures how quickly it indexes files during automatic scans. When the host is quiet, it compares five intervals at 64 entries per pass with five at 96. It keeps the larger batch only while throughput stays at least 15% higher. The comparison includes the wait between scheduler passes. **Activity → Resources** shows the measured speeds during a trial.

A pass taking at least 100 milliseconds ends the trial. Harbor checks elapsed time before processing each extra entry. A single slow disk operation can still take longer. Host protections can reduce the batch to 16. Manual scans, priority jobs and paused learning skip tuning. The measurements stay in memory for the current scan.

## Service recovery

Enable **Activity → Recovery** for an individual running Harbor-managed container. Docker management must be enabled as described in the [app guide](apps.md). A replacement container gets a different ID and needs separate approval.

Harbor checks roughly once per minute. It waits at least 1, 2 and 4 minutes before successive attempts, checking declared dependencies, named volumes and library availability first. It checks health again after a restart. Three failed attempts trigger an Activity warning and a server incident. Paired phones with alerts enabled can receive the incident. Five minutes of observed health reset the consecutive failure count.

### Restart limits in v0.2.11

Harbor tries one automatic restart per monitoring pass, starting with the eligible container that has waited longest past its retry time. A service waiting for dependencies does not consume the restart slot. A manual stop or an unverifiable container clears a pending retry.

Each enabled rule allows at most three restart attempts in a rolling hour. Harbor saves each attempt before asking Docker to restart, so a failed command counts too. The history survives a Harbor restart. This limit still applies if the app appeared healthy between failures.

- **Hourly restart limit reached** gives the earliest time another attempt can be considered. Harbor rechecks health, dependencies and storage first. Review the app logs and recent configuration changes.
- **Retry limit reached** means three attempts failed without a stable recovery. Waiting an hour alone cannot restore retries. Investigate the failure and restore the app manually.
- **Verifying stability** means the app is responding again. A Docker outage, an unavailable container or more than three minutes between health readings restarts the five-minute observation period.

These controls apply to Harbor-managed Docker recovery. The Windows launcher has its own watchdog.

Stopping a container through Harbor disables its rule. Paused containers, ambiguous exits and manual stops are held for review. Recovery considers Docker health failures and confirmed abnormal exits with retained event history and no Docker restart policy. Docker's own restart policies operate independently of Harbor's limit. A running process without a Docker health check only provides process-level status.

### Recovery reports

Open **Activity → Recovery → Recovery report** for an opted-in service. Harbor keeps the latest detailed report and a short history of resolved incidents per enabled container rule. It records the first detection time, observed Docker failure, most recent dependency or mount blocker, restart count, last attempt and verified stability time. The record survives a Harbor restart. Disabling the rule removes it.

### Recurring failures

In v0.2.15, an enabled service rule remembers up to 72 resolved incidents from the preceding 24 hours. Harbor matches the container ID and Docker diagnosis, such as a failed health check or a specific exit code. These are observed symptoms. Different underlying faults can produce the same symptom.

- If the same failure returns after two separate recoveries that required restarts, Harbor pauses further automatic restarts for that incident. Polls and retries within a single outage count once. The pause survives a server restart and stays in place until Harbor verifies a recovery or you disable the rule.
- Harbor verifies the app, declared dependencies, original library drive and expected volumes during the five-minute stability check. A missing prerequisite blocks a restart without using an attempt. Harbor tries again when prerequisites return and the retry limits allow it.
- A blocker lasting five minutes, repeated failure or exhausted retry budget raises an incident. Review **Activity → Self-healing center → Service recovery**. Check the named dependency, reconnect the original drive or review the service logs before a manual start. Acknowledging the incident silences it while verification continues.
- An approval permits restarting that container only. Harbor never grants the approval to a replacement after an update. Review the current app version and enable the new container separately. An unavailable original can be removed from monitoring with **Disable**.


Docker health failures, unexpected exits and reported out-of-memory kills provide diagnostic clues. An ambiguous stop stays under manual control. Harbor records a short explanation without copying Docker logs or environment variables. An incident closes only after five observed healthy minutes. A service without a health check can only be verified at the process level.

## Verification

Run `python -m pytest -q tests` followed by `python -m tests.browser`. With FFmpeg and ffprobe installed, the tests generate short disposable videos and exercise real conversion, byte ranges and browser decoding. The media integration test skips when the tools are unavailable. Use the [isolated Docker test instructions](apps.md#validation) for the container recovery check. No third-party media is required.

## Self-healing center

Scores, the pause button, reports and preventive actions are described in [Autonomous maintenance](autonomy.md).

Open **Activity → Self-healing center** on the owner dashboard. Check the current workload limits, expected idle time, backup checks, service recovery and recent daily reports. These routines run in the server monitor even when the browser is closed.

- **Learn locally.** Harbor groups its five-minute readings by hour on the server clock. It uses up to five recent comparable dates from the last 14 days. Once at least two weekdays or two weekend days have six readings for the hour, it uses that group for the matching day type. Until then it combines all qualifying dates. At least two dates and two thirds of the selected dates must agree. Three playback or focus/protected-app readings in an hour count as a session for that date. Harbor excludes its own running jobs from the high-load count.
- **Adapt.** With server care and prediction enabled, Harbor can reduce indexing batches and the thread count of new conversions from 30 minutes before a learned session through that hour. It avoids starting optional maintenance during that window. Live safeguards remain active while learning. Predictions never start a video conversion or move an unapproved file.
- **Refresh search.** Enable this once under **Maintenance routines**. It needs automatic server care and predictive maintenance. Harbor starts at most one automatic refresh per 24 hours, only during eligible idle time. Existing suggested or paused index jobs keep their approval state. Live load and playback interrupt the routine. Pausing holds it until manual action. Cancelling a scheduled refresh turns off the routine. A failed scan leaves the last completed index available.
- **Manage energy.** By default, a normal automatic placement can favor a lower estimated energy cost within 15% and 60 seconds of the fastest eligible worker. Turn off this preference for fastest placement. High-priority work always favors speed. These are estimates based on configured wattage and expected run time.
- **Read reports.** The most recent seven sampled dates in the last eight days include average CPU load, peak memory use, available temperature peaks and counts of observed workload limits and holds. Today's report is partial. Missing readings do not represent idle time. The counts describe samples, not separate incidents or measured power savings.

### Learning from outcomes

Open **Activity → Self-healing center → Prediction accuracy**. While prediction is enabled, the server records the next hour’s expected playback, focus and resource demand during the preceding half hour. It stores local summaries for 14 days. Each hour is evaluated once after it ends. A restart preserves pending forecasts.

- **Match rate** is the share of testable predicted signals that occurred. Unexpected activity is shown separately. Quiet hours without predictions do not inflate the percentage. A reservation is unused when a predicted busy hour has no observed demand and all predicted signals can be assessed.
- **Coverage** requires at least ten distinct five-minute slots. Playback or focus requires three positive slots. CPU, memory or GPU pressure requires six slots at or above the saved threshold. Resource readings during Harbor jobs are excluded. If missing readings could change the result, Harbor skips that comparison.
- **Adjustment** is specific to each signal, local hour and weekday or weekend group. Two consecutive incorrect predictions pause that signal. Two matching dates can establish it again. Live power, heat and playback protection always apply.
- **Reset learning** clears predictions and reservations and starts learning from new samples. Health readings, daily reports, owner approvals and backup history remain available.


### Coordinated maintenance

In v0.2.15, open **Activity → Self-healing center → Maintenance plan**. Library scans, local conversions and the [scheduled backup check](cloud.md) share one slot per Harbor data directory. The operating system releases the slot if the process exits. Remote workers, manual backup commands and daily backup creation run independently.

With predictions enabled, normal-priority automatic jobs wait for low load and enough time before quiet hours, the end of a learned idle period or a reservation ahead of expected demand. The scheduler adds 20% to the estimate, with a minimum cushion of two minutes. Without a forecast, it uses current conditions. After a day in the queue, a future idle prediction alone no longer delays a job. Power, storage and load checks still apply. **Prioritize** skips the forecast for queued jobs. A manual pause stays in effect until you resume.

Harbor uses the median of the last five successful local runs per job type. It scales video times by source duration and verification times by restore size. Initial estimates are five minutes for a scan, fifteen for verification, twice the video length for conversion and one tenth for remuxing. Estimates describe total runtime and can change with the workload.

A scan saves batches separately from the searchable catalog. After a restart, lost AC power, playback interruption or manual pause, Harbor walks the saved entries again in order and compares file paths, sizes and modification times. If the entries differ, the scan starts over. Search switches to the new catalog only after the full scan succeeds. Playback holds indexing and normal-priority automatic conversions when predictions are enabled. Interrupted conversions restart from the original source. A verification already underway runs to completion.
