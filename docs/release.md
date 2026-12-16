# Release and recovery

## Access for your household

In **Devices → Household** create a separate web sign-in for each person. Leave the household name blank for owner sign-in. A role change or removal ends that member's web sessions immediately. Phone grants are independent. Review each paired phone in Devices and revoke it separately. Owner recovery removes members, sessions, phone grants and workers.

| Access | Health | Managed app controls, approved jobs and alerts | Logs and password-confirmed reboot | Files, settings and enrollment |
|---|---|---|---|---|
| Viewer | Yes | No | No | No |
| Operator | Yes | Yes | No | No |
| Trusted phone | Yes | Yes | Yes | No |
| Owner | Yes | Yes | Yes | Yes |

New phones start as viewers. Existing phones with controls retain trusted access. An operator can interrupt services. Assign this role only to people you trust. No household account needs the owner password.

## Private HTTPS

The server listens on loopback. **Devices → Server checks** reports the configured HTTPS origin, detected hardware, free space, sensors, Docker connectivity and media tools. An address alone cannot confirm remote reachability.

For a dedicated host already connected to a restricted tailnet, [Tailscale Serve](https://tailscale.com/docs/reference/tailscale-cli/serve) is one optional proxy. Finish setup locally first. Check existing routes with `sh deploy/private-access.sh status`. Reserve port 443 for Harbor and limit network access to intended devices. Set `HARBOR_URL=https://your-node.your-tailnet.ts.net` in `/etc/harbor.env` with your actual node name and restart Harbor. Run the following with permission to administer Serve.

```sh
HARBOR_URL=https://your-node.your-tailnet.ts.net sh deploy/private-access.sh start
```

Pass the same PORT if using a custom listener. Sign in through HTTPS and pair your phone there. Verify the address from a permitted device over cellular, then disconnect its private network and confirm access fails. To disable this dedicated HTTPS endpoint use `sh deploy/private-access.sh stop`. Keep public forwarding disabled.

On a separate always-on machine, set `HARBOR_ALERT_WEBHOOK` to a private HTTPS receiver and run `python -m harbor.heartbeat https://your-node.your-tailnet.ts.net`. Every 30 seconds it checks for an initialized API. Three consecutive failures trigger a JSON POST containing the server origin and status `unreachable`. The first successful check after a delivered alert sends `recovered`. Failed delivery retries on the next matching check. Alert state is in memory. This measures connectivity from the observer. Loss of the observer or receiver can prevent alerts.

## Offline recovery kit

Kits contain private files, password hashes and app secrets in **plaintext**. Use an encrypted, independently stored drive and a trusted kit. SHA-256 detects accidental damage. It cannot authenticate a replacement kit. Use a new path outside both the data directory and the repository. Only the internal library is supported. External mounts, live Docker volumes, device credentials, queued work, system configuration and host permissions are excluded.

1. Use **Apps → Back up** on every installed app. Keep the desired snapshot ID. Changes after the snapshot will be absent. Stop Harbor and all library writers.
2. As the service account, run the commands below in the project environment. Adjust paths for your installation. The destination parent must already be writable. Keep the source intact.
3. On the clean host, review the printed app snapshots, then restore into a **new** data directory. Point HARBOR_HOME there before starting Harbor. Set up private HTTPS and Docker separately. Sign in with the original owner password, check household roles and files, then use **Apps → selected app → Local backups** to restore the desired snapshot into fresh volumes. Pair devices again. Review SMB access before enabling shares.

```sh
python -m harbor.transfer backup /backup/home.harbor-kit --home /var/lib/harbor
python -m harbor.transfer verify /backup/home.harbor-kit
python -m harbor.transfer restore /backup/home.harbor-kit --home /srv/harbor/restored
```

## Upgrade and rollback

After a verified backup, run `sudo sh deploy/install.sh` on Debian or Ubuntu. Each build uses a separate directory and Python environment. The installer saves the old service definition, activates the new unit and checks the API. If startup fails it tries the previous service. Use `sudo sh deploy/install.sh rollback` to switch back manually. Pass `sudo PORT=your-port` before `sh` for a custom port. Keep previous release directories. Code rollback leaves data and app volumes unchanged. A data migration may require a separate restore.

## Acceptance record

| ID | Reference steps and outcome | Milestone | Evidence | Status |
|---|---|---|---|---|
| HW | Inspect sensors, media support and mounts on target hosts | 07 | Server checks and physical inventory pending | Unknown |
| ACL | Switch between owner, operator and viewer, then revoke | 07 | tests/test_release.py and tests/test_admin.py | Pass locally |
| RESTORE | Recover an older app volume, a file and household permissions | 07 | Disposable Navidrome and clean data directories in tests/test_docker.py and tests/test_release.py | Pass locally |
| UPDATE | Activate a bad build and roll back manually | 07 | sh tests/deploy.sh with simulated systemd | Real host pending |
| WAN | Test restricted access, phone revocation, outages and recovery | 07 | tests/test_release.py covers heartbeat transitions | Network and phones pending |
| CASA | Compare settings, localization, apps, storage, shortcuts and failure paths with running CasaOS v0.4.15 | 01, 07 | Component inventory and user trials outstanding | Unknown |

The separate scheduled backup, personal cloud and physical hardware requirements in the [roadmap](../ROADMAP.md) remain release gates.
