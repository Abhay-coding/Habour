# Personal cloud

## Protect the Library first

The optional Linux backup timer uses a **dedicated** [restic repository](https://restic.readthedocs.io/en/stable/030_preparing_a_new_repo.html) on independent storage. Keep the password separately and test recovery with disposable data. Harbor never enables the timer automatically.

1. Install restic and rerun the Harbor installer to stage the backup units. As the service user, configure RESTIC_REPOSITORY and RESTIC_PASSWORD_FILE for an encrypted repository. Use a private remote backend for off-site copies. Run `restic init` only for an empty repository. Put the same settings in a root-owned mode 0600 `/etc/harbor-backup.env`. The password file must be readable by the harbor user. Keep credentials outside the Library, temporary storage and Git.
2. Follow [app backup instructions](release.md#offline-recovery-kit). Create fresh app snapshots first. The timer copies existing snapshots and the internal Library, settings, roles, history and catalog. It does not capture running Docker volumes or external mounts. Schedule quiet time with no writers. Allow temporary disk space for two full kits. Temporary files contain plaintext, so use protected storage.
3. Run `sudo systemctl start harbor-backup.service`. Inspect the service journal and **Devices → Server checks**. Each run compares file hashes, restores the new snapshot into temporary storage, checks the repository and retains the last 30 tagged snapshots per host. [Restic retention](https://restic.readthedocs.io/en/stable/060_forget.html) removes snapshot references. Plan separate repository maintenance for space reclamation.
4. In the project Python environment with the same repository settings, run `python -m harbor.backup list`. Use `python -m harbor.backup preview --snapshot FULL_ID` to verify content and list paths. Recover with `python -m harbor.backup restore --snapshot FULL_ID --home /srv/recovered` into a new location. Follow the [clean installation steps](release.md#offline-recovery-kit). Check files and household access before switching hosts.
5. Once the trial passes, enable `sudo systemctl enable --now harbor-backup.timer`. The daily run starts around 03:00 server time. A delay over 36 hours since verification, a failed run or a bulk-change pause appears in server checks and the incident feed. The first run must create a report before monitoring starts.

At least 20 modified or missing files affecting at least a quarter of the previous Library pause a run. Inspect the originals and independent copies before running `python -m harbor.backup run --approve-bulk` with the same HARBOR_HOME and repository settings. This heuristic cannot detect every destructive change. Keep an independent copy outside the server's write access.

## Photos and transfers

- Use **Files → Photos** for a timeline by modification date. Folders act as albums. Image previews use originals and can consume bandwidth.
- Rebuild the native app with the new Expo modules. Select a **Trusted phone** in Devices. Open its server screen and enable camera uploads. Wi-Fi and charging are required by default. Keep that screen open in the foreground. Reopening it scans accessible local media again and resumes partial uploads. Local-only formats supported by the uploader are limited to 16 GiB each. The app checks content against an MD5 transfer checksum. This detects accidental damage and does not establish authenticity.
- Copies go to Library/Camera under a separate phone identifier. Removing a phone original leaves its server copy. Removing the server copy while the original remains eligible can cause a new upload. Pause uploads first. A successful upload is separate from a verified recovery snapshot.
- Choose **Share file** for a password-protected private HTTPS link or a specific paired phone. Links last 1–168 hours. Send passwords separately. A recipient must be able to reach the server. **Shared files** lists active grants and can revoke access. Downloaded copies cannot be recalled. The phone inbox is read-only. **Devices → phone → Send text** offers a single-use transfer for two minutes. The server holds text only in memory.
- Operators and trusted phones can opt into push alerts and mute delivery from 22:00 to 07:00 server time. Unresolved incidents can alert after quiet hours.

## Two-way folder sync

Stop writers on both sides. Set HARBOR_HOME and run `python -m harbor.sync Docs /mnt/private-peer/Docs` to preview changes between an existing Library subfolder and a trusted local or privately mounted folder. Verify the mount first. Add `--apply` to synchronize after a recent verified backup. Conflicts produce separate copies. Missing files are copied back instead of propagating deletion. Empty folders and continuous background sync are outside this command. Inspect large changes before passing `--approve-bulk`.
