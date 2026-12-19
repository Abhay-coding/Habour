# Personal cloud

## Protect the Library first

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
- Rebuild the native app with the new Expo modules. Select a **Trusted phone** in Devices. Open its server screen and enable camera uploads. Wi-Fi and charging are required by default. Enable **Background uploads** on each desired server to allow short system-scheduled checks. Wi-Fi, charging, photo access and stored credentials must still be available. The operating system controls timing. Open the server screen to continue immediately. Reopening it scans accessible local media again and resumes partial uploads. Local-only formats supported by the uploader are limited to 16 GiB each. The app checks content against an MD5 transfer checksum. This detects accidental damage and does not establish authenticity.
- Copies go to Library/Camera under a separate phone identifier. Removing a phone original leaves its server copy. Removing the server copy while the original remains eligible can cause a new upload. Pause uploads first. A successful upload is separate from a verified recovery snapshot.
- Choose **Share file** for a password-protected private HTTPS link or a specific paired phone. Links last 1–168 hours. Send passwords separately. A recipient must be able to reach the server. **Shared files** lists active grants and can revoke access. Downloaded copies cannot be recalled. The phone inbox is read-only. **Devices → phone → Send text** offers a single-use transfer for two minutes. The server holds text only in memory.
- Operators and trusted phones can opt into push alerts and mute delivery from 22:00 to 07:00 server time. Unresolved incidents can alert after quiet hours.

## Two-way folder sync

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

Harbor groups five-minute readings by hour on the server clock over the last 14 days. An hour needs six readings on each of at least two dates. A pattern must repeat on at least two dates and two thirds of qualifying dates.

- **Busy hours** have a CPU, memory or GPU reading at or above the corresponding preference in at least half the slots for that resource. The existing alert channel warns up to an hour ahead. A forecast is an estimate, and never stops jobs.
- **Idle hours** have at least 75% idle readings. CPU and available GPU readings must be below 35%, memory below 80%, and any stricter owner limits apply. Recorded playback, local jobs, battery use, focus mode, protected apps and excessive heat exclude a reading.
- **Cleanup** waits for the next eligible idle hour outside quiet hours. Without a learned window, or after 24 hours of waiting in one run, Harbor uses live conditions alone. It still checks fresh host readings, playback, active jobs, quiet hours and server care holds. Disk monitoring and backup checks run independently.

The dashboard displays dates in the viewing device’s time zone. Alerts label the server time. No additional service or cloud account is required.

## Hardware trends in v0.2.9-preview

Check **Activity → Predictive maintenance**. These warnings use the existing incident channel. Turning predictive maintenance off suppresses trend warnings while basic drive checks continue.

- **Drives** · Harbor flags at least 90% reported wear, pending sectors, or an increase in uncorrected errors, NVMe media errors or reallocated sectors. A rise stays flagged for seven days while reports remain fresh. Counter comparisons need a stable drive identifier. Harbor stores a hash of that identifier and the most recent counters locally. Verify independent backups if warned. A drive can fail without warning, and these signals cannot predict a failure date.
- **Coverage** · Windows queries [storage reliability counters](https://learn.microsoft.com/en-us/powershell/module/storage/get-storagereliabilitycounter) when permitted. Basic health can still work without them. On Linux refresh the SMART report with the updated helper. Missing sensor fields remain unknown.
- **Battery** · Windows full charge capacity is measured relative to design capacity. Harbor compares the median of the first three and last three daily readings in its rolling 14-day history, using each UTC day's median. It needs at least six sampled dates spanning seven days. A drop of five percentage points triggers a warning. A changed design capacity or falling cycle count resets the comparison. Recalibration can affect the result.
