# Apps and administration

## Review an app before installing

In **Apps**, select **Review install** or **Import Compose**. Choose a project name, edit the configuration and select **Review changes**. Check the server, images, ports, volume paths and CPU and memory limits. The summary shows environment keys only. Treat the editor and exported YAML as sensitive.

Harbor checks port availability without starting containers. **Edit configuration** keeps your draft. Updates flag volumes that will be detached. The final action checks ports again and can still fail if the host changed. Check the app’s update report before retrying a failed deployment.

## Enable the integrations

Update the Python dependencies with `python -m pip install -r requirements.txt`. An existing systemd deployment needs the updated files from `deploy/install.sh`. Restart Harbor after updating. The demo uses simulated installs. Sign in as the owner for the live catalog.

Harbor runs without Docker by default. Choose each integration independently in the server environment or /etc/harbor.env.

| Setting | Effect |
|---|---|
| HARBOR_DOCKER=1 | Use the local Docker CLI and Compose plugin. The service account needs access to the selected Docker daemon. Use a dedicated, trusted engine. |
| HARBOR_TERMINAL=1 | Allow a signed-in owner to run individual noninteractive shell commands inside containers with password confirmation. Requires Docker management and a container with sh. |
| HARBOR_POWER=1 | Expose reboot and shutdown on a Linux host with systemd. The service account needs host authorization for the requested action. Harbor does not change host privileges. |

Treat daemon access as administrative access. Keep Harbor private. Do not enable container commands for a shared or untrusted engine. Power and terminal requests require the owner password. Power commands can interrupt other work. Check for active backups before using them. Verify a reboot by reconnecting and checking uptime.

## Install and control apps

1. Under **Apps**, review Navidrome or PostgreSQL with Adminer. Select **Review install**, check ports, images and storage, then **Install app**. App ports are available on the server loopback interface. Use a private proxy or tunnel for other devices.
2. For custom apps, paste a Compose document into **Import Compose** for a single installation or **Add source** to save a reusable local catalog entry. Catalog entries are local templates. They do not fetch remote catalogs. Use only trusted images.
3. Choose a project and then a container for logs, start, stop, pause, resume, restart or terminal. External containers support inspection and lifecycle controls. Harbor does not adopt their storage or remove them.
4. **Edit & update** pulls images and stages a replacement. **Export** downloads the effective YAML, including environment secrets. Keep exports private. The database template generates its PostgreSQL password at installation. Use the exported value with Adminer, server db and user postgres.

Example import

```yaml
services:
  site:
    image: nginx:alpine
    ports: ["8081:80"]
    volumes: ["site:/usr/share/nginx/html"]
    cpus: 0.5
    mem_limit: 128m
    environment:
      TZ: UTC
    restart: unless-stopped
volumes:
  site: {}
```

The accepted subset includes list-form command and depends_on, literal environment values, TCP port pairs and project-owned named volumes. Declare all persistent data explicitly. Host mounts, build contexts, external volumes, variable interpolation, YAML aliases, privileged containers and inline host credentials from environment files are excluded. Navidrome reads the music volume. Populate that volume separately.

## Updates and recovery

Backups stop the project while copying declared named volumes through Alpine, then restart previously running services. Running official postgres services also produce SQL dumps. Restore uses the offline volume data. A replacement receives fresh volumes. If startup fails Harbor attempts to restart the original project. Compose waits for image health checks where available. Otherwise a running container is the readiness signal. Confirm application functionality before relying on an update.

Backups are checksummed and stored under HARBOR_HOME/projects alongside private project definitions. Uninstall retains backups and named volumes. Removed projects can be restored from the app list. Updates and recovery require free space for additional copies. Old generations are retained and need manual cleanup. No automatic retention, encryption or independent backup is provided. Keep an independent copy on another device. If a Docker command times out or Harbor stops mid-operation, inspect Docker and refresh the project status before taking further action.

### Update verification

In the v0.2.11 source preview, **Edit & update** keeps the original configuration, stopped containers and volumes until the replacement passes four checks spaced five seconds apart. Harbor checks service membership, container identity, start time, running state and Docker health where available. A running process alone cannot prove application functionality.

If startup or verification fails, Harbor takes down the candidate and checks that its containers are gone before starting only the previously running services. **Apps → Managed apps** shows the latest update result when you select the project. If teardown or recovery cannot be verified, check Docker manually before retrying.

Rollback applies during the update only. After promotion, later incidents use the service recovery rules. Candidate writes during verification remain in its separate volumes and are not merged into the original data. Schedule updates during a quiet period and pause external writes.

## Phones and alerts

Use a native development build with the plugins in mobile/app.json. For signing and push builds, set APPLE_TEAM_ID, EAS_PROJECT_ID and GOOGLE_SERVICES_FILE as appropriate. Configure APNs and FCM credentials with the build provider. The iOS widget and app share the group.local.harbor.monitor app group, which needs matching entitlements. Choose unique identifiers when distributing. Android and iOS widgets summarize the last check and its timestamp. Open the app to refresh.

Each phone starts read-only. Answer **Is this your own phone?** after pairing, or choose its access under **Devices**. With controls, the phone can operate managed containers, read their logs and request a password-confirmed reboot. It cannot install, remove, export, use the terminal, shut down the host or operate external containers. Commands require a fresh server-bound ticket and are never queued for offline replay.

Turn on alerts per laptop under **Settings → Tell me when**. Harbor checks once a minute while running. It sends a generic alert via Expo for low disk space, Docker unavailability or a managed app needing attention. The push provider receives a device token, profile identifier and incident identifier that may include the project name. Acknowledgement applies to the incident across devices. Disabling controls removes the subscription. Revoke access on the server before forgetting a phone. An offline host cannot send outage alerts.

## Quiet operation

Weekly summaries, critical alerts in quiet hours and remote automation controls are described in [Autonomous maintenance](autonomy.md#phone).

On a phone with controls, open **Settings** and turn on **Morning summary**. The phone displays recent recoveries, jobs that waited, manual service actions and current open alerts. The detailed incidents appear in the same controls. Turn on push alerts separately for a generic morning reminder. Your phone fetches the details directly from Harbor when you open controls.

- Each subscribed phone gets one reminder after 08:00 server time. A failed submission retries after 15 minutes. Accepted submissions are remembered across restarts. If Harbor was offline for several days it sends only the current reminder. A provider timeout after acceptance can still result in a duplicate.
- With the summary on, forecast load warnings stay in the app. Other incidents retain their immediate delivery policy. Optional quiet hours defer pushes between 22:00 and 07:00 server time. Resolved incidents drop out before delivery. **Not useful** counts that feedback once and acknowledges the incident across devices.
- **Activity → Self-healing center → Daily reports** shows up to seven server dates with readings. Partial days count as observed. Manual actions include successful start, stop, restart, unpause and restore commands. Recovery time includes the stability check. Web player stalls count buffering after playback begins, excluding seeks. Jobs that yielded for video are tracked separately. An overdue backup day means at least one observed backup older than 36 hours. A day without observations cannot confirm that backups ran.

### Independent availability check

The phone's **The laptop goes offline** alert, under Settings, works on its own. A second machine can add evidence when the phone loses contact. Use a machine with a separate route to the server and an existing private HTTPS site reachable by the phone. Keep both clocks synchronized.

1. On the second machine, install Harbor's Python dependencies. From the checkout, schedule this command once per minute with your own addresses and a dedicated output file.

   ```sh
   python -m harbor.observer https://home.example /srv/private-status/home.json
   ```

2. Serve only that status file over private HTTPS with caching disabled. The check requests the server's setup status without a pairing token. The file contains the observation time and consecutive misses. Keep the file private because it reveals availability.
3. In the phone app open **Settings → Second check**, enter the file URL such as `https://monitor.example/home.json`, then **Save**. Clear the address to disable the second check.

After three failed phone checks over at least 30 seconds, the phone consults the observer without sending Harbor credentials. A fresh success points to the phone's route. Three recent misses on both sides suggest a server or shared network outage. An unreachable observer, partial failures or a reading older than 150 seconds leave the cause unknown. A disconnected phone skips checks. Background timing depends on the phone OS. The observer supplies evidence only and cannot restart anything.

## Validation

Run `python -m pytest -q tests` and `python -m tests.browser`. To exercise real Docker operations, run `python -m pytest -q tests/test_docker.py` with HARBOR_TEST_DOCKER=1 on a disposable engine. These tests pull images, allocate temporary ports and remove their own projects and volumes. No test issues a real host power command.

The native builds, real notification delivery and live host reboot remain unverified. Review the mobile dependency audit before distribution. The tested lockfile still reports high-severity advisories in image-size, postcss and tar.
