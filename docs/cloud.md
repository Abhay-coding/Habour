# Personal cloud

## Protect the Library first

Open **Files → Backups** to check the last verified copy. An app snapshot older than 36 hours needs review even if the kit was verified today. Use **Apps → Back up** on each active app before the next encrypted run. A mounted Library needs a separate backup. For recovery, expand **Recover to a new folder** for the host wizard command described below.

The optional Linux backup timer uses a **dedicated** [restic repository](https://restic.readthedocs.io/en/stable/030_preparing_a_new_repo.html) on independent storage. Keep the password separately and test recovery with disposable data. Harbor never enables the timer automatically.

1. Install restic and rerun the Harbor installer to stage the backup units. As the service user, configure RESTIC_REPOSITORY and RESTIC_PASSWORD_FILE for an encrypted repository. Use a private remote backend for off-site copies. Run `restic init` only for an empty repository. Put the same settings in a root-owned mode 0600 `/etc/harbor-backup.env`. The password file must be readable by the harbor user. Keep credentials outside the Library, temporary storage and Git.
2. Follow [app backup instructions](release.md#offline-recovery-kit). Create fresh app snapshots first. The timer copies existing snapshots and the internal Library, settings, roles, history and catalog. It does not capture running Docker volumes or external mounts. Schedule quiet time with no writers. Allow temporary disk space for two full kits. Temporary files contain plaintext, so use protected storage.
3. Run `sudo systemctl start harbor-backup.service`. Inspect the service journal and **Devices → Server checks**. Each run compares file hashes, restores the new snapshot into temporary storage, checks the repository and retains the last 30 tagged snapshots per host. [Restic retention](https://restic.readthedocs.io/en/stable/060_forget.html) removes snapshot references. Plan separate repository maintenance for space reclamation.
4. In the project Python environment with the same repository settings, run `python -m harbor.backup list`. Use `python -m harbor.backup preview --snapshot FULL_ID` to verify content and list paths. Recover with `python -m harbor.backup restore --snapshot FULL_ID --home /srv/recovered` into a new location. Follow the [clean installation steps](release.md#offline-recovery-kit). Check files and household access before switching hosts.
5. Once the trial passes, enable `sudo systemctl enable --now harbor-backup.timer`. The daily run starts around 03:00 server time. A delay over 36 hours since verification, a failed run or a bulk-change pause appears in server checks and the incident feed. The first run must create a report before monitoring starts.

At least 20 modified or missing files affecting at least a quarter of the previous Library pause a run. Inspect the originals and independent copies before running `python -m harbor.backup run --approve-bulk` with the same HARBOR_HOME and repository settings. This heuristic cannot detect every destructive change. Keep an independent copy outside the server's write access.

## Guided recovery

Use a clean host with the Harbor environment and restic installed. Load the repository settings and separate password file as described above. Run the following from the project root with a destination that does not exist.

```sh
python -m harbor.restore /srv/harbor-restored
```

Open the private link printed in that terminal on the same machine. Choose a host and timestamp, verify the backup, review the file count, first 100 paths and app list, then confirm the destination. The wizard checks the complete kit before copying it. Allow space for both the temporary plaintext staging area and final copy. The link expires in one hour. Stop the wizard with Ctrl+C to clear the temporary copy. Follow the [clean installation guide](release.md#offline-recovery-kit) to switch servers, restore app volumes and pair devices. The existing installation is left untouched.

## Optional Btrfs capture

For a dedicated Btrfs subvolume containing the whole internal Harbor home, set HARBOR_SNAPSHOT_DIR in the backup service environment to a private existing directory on the same filesystem, outside Harbor home. The service account needs permission to create and delete its snapshots. Check this on disposable storage before scheduling it. Nested subvolumes, links and nested mounts are unsupported. Each backup uses a temporary [read-only snapshot](https://btrfs.readthedocs.io/en/latest/btrfs-subvolume.html) while copying the kit, then removes that snapshot. If snapshot creation fails, the backup stops. Inspect the snapshot directory after a hard shutdown. Retention is still managed in the independent restic repository.

## Photos and transfers

- Use **Files → Photos** for a timeline by modification date. Folders act as albums. Image previews use originals and can consume bandwidth.
- In the phone app, open **Photos** and choose **Start backup**. It copies photos and videos over Wi-Fi, also when the app is closed. Android decides when background work runs. **When to back up** changes the network and charging rules. Harbor remembers which photos it already checked, resumes unfinished ones and checks every copy against an MD5 checksum. The checksum detects accidental damage, not tampering. Each file can be up to 16 GiB. **Check every photo again** starts over without making second copies.
- The same screen shows what this phone saved on the laptop. Tap a photo to look at it, share it or save it back to the phone.
- Copies go to Library/Camera under a separate phone identifier. Removing a phone original leaves its server copy. Removing the server copy while the original remains eligible can cause a new upload. Pause uploads first. A successful upload is separate from a verified recovery snapshot.
- Choose **Share file** for a password-protected private HTTPS link or a specific paired phone. Links last 1–168 hours. Send passwords separately. A recipient must be able to reach the server. **Shared files** lists active grants and can revoke access. Downloaded copies cannot be recalled. The phone inbox is read-only. **Devices → phone → Send text** offers a single-use transfer for two minutes. The server holds text only in memory.
- Operators and trusted phones can opt into push alerts and mute delivery from 22:00 to 07:00 server time. Unresolved incidents can alert after quiet hours.

## Your own phone

After pairing, the laptop asks **Is this your own phone?** Choose **Yes, it’s mine** only for a phone you control. It gets everything a trusted phone has, and can also:

- browse, search and open files in the Library
- send files. They land in **Files → From phones** and never replace another file
- send text that pops up on the laptop while its dashboard is open. Text stays in memory for ten minutes at most
- play a sound on a Windows laptop to find it, or lock its screen. Harbor keeps running

In other Android apps, choose **Share → Harbor** to send a file. A phone that may only look can choose **Ask for access**. Nothing changes until you answer on the laptop. After a no, it can ask again in an hour. Change or remove access at any time under **Devices**. Pausing file sharing also pauses files, photos and text from phones.

## Photos, films and music on the phone

The Android app from 0.2.41 shows what is already on the laptop. The laptop needs 0.2.41 too.

- **Photos → All** lists your backed-up photos and videos by day and month, and photos from this day in earlier years. Hold a photo to choose several.
- **Albums** and **Favourites** only remember which photos belong together. Nothing is moved or copied, and deleting an album keeps its photos.
- **Search** knows file names, albums, dates in English and the word "videos". It cannot recognise faces or things.
- Videos play while they load. In **Open my laptop’s files**, films and songs play the same way, and a folder’s songs follow each other. Formats the phone cannot play open in another app. Playing stops when Harbor closes or locks.

Albums and favourites belong to one pairing and are kept in `albums.json` in the data folder. Pairing the phone again starts new ones, and backups leave them out. The photos themselves stay in **Files → Camera** and are backed up.

### Family album

When someone else’s phone connects, choose **No, a family phone** and type a name. That phone can look at the server and use the family album. It cannot see your photos or files. Change it later under **Devices**.

Everyone with the album sees all of it. Photos are copied to **Files → Family album**, so removing one there never touches the original. A family phone can remove only what it added. Removed photos stay in the Recycle Bin for 30 days.

## Your phone as a remote

The Android app from 0.2.42 can steer a Windows laptop that also runs 0.2.42. It needs **Yes, it’s mine** for that phone.

- **Films and music:** Open **Control → Films and music**. Play, pause, skip and change the volume. The phone’s volume buttons work too. Harbor presses the same media keys a keyboard has, so the player on the laptop decides what they do.
- **Slides:** Start the slideshow on the laptop, then open **Control → Slides**. Volume down goes to the next slide and volume up goes back. **Black screen** works only while a slideshow fills the screen.
- **Shared clipboard:** Open **Share → Shared clipboard** to move text either way, up to 20,000 characters. Harbor reads a clipboard only when you tap. The text is never saved. Text that a password app marks as private stays on the laptop.
- **Sleep and shut down:** Open **Control → Sleep, shut down or wake**. You have 60 seconds to cancel a shutdown, on the phone or in the message on the laptop. Programs are never forced to close, so unsaved work can hold it up.
- **Wake:** The app offers this only after **Can this phone wake it?** has worked once. It needs the same Wi-Fi, and many laptops can’t do it. A laptop that was shut down has to be turned on by hand.

Keys and slides need an unlocked laptop. Harbor can press only the six keys these pages use. It never types text or runs a command from the phone. **Activity** lists each use of the clipboard and power controls, and remote use at most once every ten minutes.

## Send between two phones

Pair both phones to the same server and give them the **Trusted phone** role. Open Harbor on each phone.

1. On the receiving phone, open **Share → Receive from a phone**. It accepts transfers for five minutes. **Stop receiving** closes the window.
2. On the sender, choose **Send a file** or **Send text**, then **Send to another phone** and pick the phone.
3. On the recipient, the file or text appears under **Waiting for you**.

Harbor relays transfers in server memory. Files up to 8 MiB are available for ten minutes. Text up to 4,096 characters expires after two minutes. Sending another message replaces pending text. A server restart clears transfers. Removing either phone or downgrading its trusted role cancels pending phone-to-phone deliveries. Files already saved on a device remain there.

## Two-way folder sync

Set the server environment variable `HARBOR_SYNC_PEERS` to a JSON object such as `{"Office":"/srv/office/Docs"}`. Each entry permits the owner to read and write that folder through sync. Use dedicated, existing directories outside Harbor data. Verify mounts before starting Harbor and use a required mount dependency for network storage. Missing or linked paths are skipped at startup. Restart Harbor after configuring folders.

Open **Files**, select a folder in the internal Library and choose **Sync folder**. Pause other writers first. Select an approved folder and preview the changes. **Send** copies to the peer, **Receive** copies into Harbor, and **Keep both** saves a conflict copy on both sides. Review within two minutes. The preview lists up to 100 changes and confirmation applies the entire count. If a file changes or confirmation expires, generate another preview. Sync is manual and can occupy the server while it compares large folders. Use verified independent backups for both sides. External Library mounts require separate protection and are excluded from dashboard sync.

### Host command

Stop writers on both sides. Set HARBOR_HOME and run `python -m harbor.sync Docs /mnt/private-peer/Docs` to preview changes between an existing Library subfolder and a trusted local or privately mounted folder. Verify the mount first. Add `--apply` to synchronize after a recent verified backup. Conflicts produce separate copies. Missing files are copied back instead of propagating deletion. Empty folders and continuous background sync are outside this command. Inspect large changes before passing `--approve-bulk`.


## Review and emergency controls

- **Files → Photos → Review duplicates** lists matches from the last verified backup. Paths are checked for existence. Compare the current files before removing any copy because their contents may have changed.
- A trusted phone can pause background jobs or pause Harbor sharing from server controls. Pausing sharing blocks new file downloads through links and the inbox, text handoffs and new camera chunks. Existing browser downloads may finish. Outstanding links retain their expiration times. Resume in the same controls or under **Files → Shared files**. SMB and third-party apps have separate controls.
- The [Expo background task](https://docs.expo.dev/versions/v54.0.0/sdk/background-task/) requires a rebuilt native app. Run `node --experimental-vm-modules tests/uploads.cjs` to exercise the JavaScript policy and simulated interruption without accessing a real photo library.


## Storage care

Open **Activity → Storage care** to review drive status, backup age, the space forecast and recent automatic cleanup. The owner can disable scheduled cleanup there. It checks hourly while Harbor is running (predictive maintenance can defer checks to idle periods) and keeps completed video copies for at least seven days after generation or recorded playback. When the playback cache volume has 10% free or less, the minimum age drops to one day. Active playback, hard links and copies without an unchanged source are skipped. This is separate from the existing 32-job history limit and 30-day recycle bin.

The library forecast needs at least twelve samples covering six hours on the same capacity. Harbor sends an incident when the growth trend suggests seven days or less remain. The estimate can change after large transfers. Physical health checks cover all reported drives. Windows uses the storage provider. Linux reads the host SMART report described in the README. Reports older than a day trigger a stale-data warning.

### Verify an existing backup

In a trusted terminal with the same restic configuration as the backup job, run `python -m harbor.backup verify --home /var/lib/harbor`. Change the path for other installations. Allow temporary space for a full restore. Harbor compares the restored kit with its manifest and saved inventory, then checks the repository. The operation never writes to the live Library or prunes snapshots. The check result appears in Storage care and failures trigger an incident. A successful check does not reset the backup age. The normal scheduled backup continues to verify each new snapshot.

## Predictive maintenance in v0.2.8

Open **Activity → Predictive maintenance** as the owner. Harbor enables this by default. Turning it off stops the forecast alerts and restores hourly cache checks. **Storage care** controls whether cleanup is allowed at all.

Harbor groups five-minute readings by hour on the server clock over the last 14 days. An hour needs six readings on each of at least two dates. A pattern must repeat on at least two dates and two thirds of qualifying dates. The [Self-healing center](compute.md#self-healing-center) separates weekday and weekend habits and limits comparisons to five recent matching dates.

- **Busy hours** have a CPU, memory or GPU reading at or above the corresponding preference in at least half the slots for that resource. The existing alert channel warns up to an hour ahead. A forecast is an estimate, and never stops jobs.
- **Idle hours** have at least 75% idle readings. CPU and available GPU readings must be below 35%, memory below 80%, and any stricter owner limits apply. Recorded playback, local jobs, battery use, focus mode, protected apps and excessive heat exclude a reading.
- **Cleanup** waits for the next eligible idle hour outside quiet hours. Without a learned window, or after 24 hours of waiting in one run, Harbor uses live conditions alone. It still checks fresh host readings, playback, active jobs, quiet hours and server care holds. Disk monitoring and backup checks run independently.

The dashboard displays dates in the viewing device’s time zone. Alerts label the server time. No additional service or cloud account is required.

## Hardware trends in v0.2.9

Check **Activity → Predictive maintenance**. These warnings use the existing incident channel. Turning predictive maintenance off suppresses trend warnings while basic drive checks continue.

- **Drives** · Harbor flags at least 90% reported wear, pending sectors, or an increase in uncorrected errors, NVMe media errors or reallocated sectors. A rise stays flagged for seven days while reports remain fresh. Counter comparisons need a stable drive identifier. Harbor stores a hash of that identifier and the most recent counters locally. Verify independent backups if warned. A drive can fail without warning, and these signals cannot predict a failure date.
- **Coverage** · Windows queries [storage reliability counters](https://learn.microsoft.com/en-us/powershell/module/storage/get-storagereliabilitycounter) when permitted. Basic health can still work without them. On Linux refresh the SMART report with the updated helper. Missing sensor fields remain unknown.
- **Battery** · Windows full charge capacity is measured relative to design capacity. Harbor compares the median of the first three and last three daily readings in its rolling 14-day history, using each UTC day's median. It needs at least six sampled dates spanning seven days. A drop of five percentage points triggers a warning. A changed design capacity or falling cycle count resets the comparison. Recalibration can affect the result.

## Preventive maintenance and server health

Open **Activity → Server health**. Select a finding to open its related controls. Phones with control access receive the same number and status. The score starts at 100 and subtracts the largest applicable deduction per category. It summarizes observed conditions and cannot predict uptime or guarantee that a backup will restore.

| Category | Deductions |
| --- | --- |
| Storage | 30 for a missing library or drive warning, 20 for low space, 15 for a forecast of seven days or less |
| Host | 25 for overheating, 20 for low battery, 10 for memory pressure or battery decline |
| Backup | 25 for a failed restore check, 20 for overdue or unsuccessful backups, 15 for no setup, 10 for a verification scheduler problem |
| Services | 10 for Docker outages, managed app incidents or recovery limits |
| Network | 10 for a private access outage |

Critical findings always show **Needs attention**. Missing temperature or drive readings are listed separately. Host readings older than 20 seconds or unavailable host metrics suppress the number.

With **Server care** and **Predictive maintenance** enabled, Harbor reserves capacity up to 30 minutes before a recurring busy hour and through that hour. Indexing uses batches of 16 files instead of 64 and new local video conversions use one encoding thread. Existing conversions keep running. Live safeguards still apply.

## Automatic restore checks

This is an optional, independent check of the latest verified internal Library backup. Set up the existing daily restic backup first. Complete one backup using the updated code so Harbor knows how much temporary space to reserve. Keep repository credentials in the backup job environment. The dashboard never needs them.

- **Linux** · Rerun the installer to stage both units. After configuring `/etc/harbor-backup.env`, enable the separate timer with `sudo systemctl enable --now harbor-verify.timer`. Inspect `journalctl -u harbor-verify.service`. The daily job and the verification timer share a lock. To stop scheduled checks, use `sudo systemctl disable --now harbor-verify.timer`.
- **Windows** · In Task Scheduler, run `python -m harbor.backup scheduled --home "PATH_TO_HARBOR_DATA"` from the source checkout every 15 minutes with the backup account, its Python environment and restic on PATH. The v0.2.14 Windows build also accepts `Harbor.exe --verify-due` using the desktop data directory or HARBOR_HOME. Prevent overlapping tasks and keep this schedule outside the daily backup window.

In v0.2.15, the timer shares a local maintenance slot with indexing and video conversion. Run the server and checker from the same version with the same Harbor data directory. A busy slot or a short idle window defers verification until another timer attempt.

The timer looks for a recent idle signal from a running Harbor server with predictive maintenance enabled. Playback, active local jobs, battery power, heat, drive warnings and forecast pressure can defer a start. Conditions are sampled before starting. An ongoing restore runs to completion. Allow protected temporary storage for plaintext files with at least 120% of the recorded backup size plus 1 GiB free.

Harbor checks the restored kit and saved inventory, then runs the repository check. It never restores over the live Library, prunes snapshots or advances the original backup date during this task. A pass schedules the next check in seven days. A failure triggers a restore incident for the snapshot and puts retries on hold for one day. Review progress under **Activity → Storage care**.
