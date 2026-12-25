# Get to know Harbor

![Harbor dashboard with sample readings, app shortcuts and recent files](dashboard.png)

[Test evidence](core-audit.md)

Start on **Home → Try the demo**. Atlas is a sample server. You can try sharing, uploading, restoring and choosing a computer without sending a file or changing the network. **Set up my server** leaves the tour and starts real setup.

## Make Home yours

1. Open **Customize** in the top bar. Use the arrows to put your most useful reading first. Choose Standard, Wide, Full row or Hidden for each chart. The preview follows your choices. On a narrow screen the charts stack in the same order.
2. Choose **Minimal layout** to put the charts away together. Switch it off to bring your arrangement back. **Reset layout** restores the default chart order and sizes. Use **Save changes** to keep your choices.
3. Try a plain background or light theme. The wallpaper respects reduced motion. Use **Ctrl+K** for search and **Tab** for keyboard navigation.

Demo preferences stay in this browser. The owner saves the live layout on the server. For setup and pairing see the [Windows guide](windows.md). Keep your recovery details somewhere outside the server.

## What needs attention?

- **Disk nearly full** means an upload could fail. Review storage before adding files.
- **Needs attention** identifies a service to investigate. Open Apps for details. **Awaiting check** means a current app reading is missing.
- **Unreachable** means Harbor lost contact. Check power and connectivity. The last reading cannot tell you whether an app has failed.

The web dashboard is for setup and detailed management. The phone starts with all paired servers, prioritizes confirmed problems and shows when each last responded. Tap a server for details. App names depend on permissions. Use the phone for quick checks and supported controls. Use the web dashboard for layout changes and storage setup.

## Design inventory for 01

These are proposed test profiles. Record actual models, RAM, disk types, sensor availability and OS versions during field testing.

| Profile | Priority checks |
| --- | --- |
| Older Windows laptop on AC and battery | First launch, login startup, uptime, CPU, memory, free space, missing temperature or GPU sensors |
| Always-on Linux server with Docker Compose and removable storage | Installer, reboot, network share, disk pressure, service failure and recovery |
| Trusted second computer | Idle video processing, disconnect and local fallback |
| Android and iOS phones on private HTTPS | Two profiles, pairing, camera copy, revoked access and last successful check |

Prioritize Navidrome for music and PostgreSQL with Adminer for a multi-service install. Jellyfin, Nextcloud, Immich, Plex and Portainer are sample shortcuts in the tour. Track compatibility separately from the built-in catalog.

## CasaOS comparison plan

Use the [pinned reference](https://github.com/IceWhaleTech/CasaOS/releases/tag/v0.4.15). All reference observations are pending. Record installed UI, app manager and storage versions, steps, errors and recovery for each task.

| Reference task | Harbor route | What to compare |
| --- | --- | --- |
| First launch and settings | Set up → Home → Customize | Owner recovery, language options, keyboard use and saved settings |
| Dashboard and shortcuts | Home → Search or pinned app | Time to launch, chart clarity and unavailable sensors |
| App management | Apps → install → logs | Ports, permissions, data folders and failed starts |
| Storage and sharing | Files → folder → Share via SMB | Host steps, read-only access, full disk and revocation |
| Recover a photo | Files → Recycle bin → Restore | Discoverability, conflict handling and recovery time |

## Deferred acceptance sessions

- **01** — At 360, 768 and 1440 px, ask a new user to open an app, share a folder, recover a lost photo and explain a waiting job without hints. Repeat with a full disk and a disconnected host. Record time, mistakes and any help needed. Check focus order, contrast, screen readers and 44 px touch targets.
- **02** — Save a custom layout, shortcuts and wallpaper. Reboot each host and verify startup, persistence and OS reduced motion. Check sign-out and recovery.
- **Phone** — Pair both phones to two hosts. Time identification of a failing server and app against the ten-second goal. Disconnect one host, check saved readings and disabled controls, then reconnect. Revoke just one phone and verify the other still works.
