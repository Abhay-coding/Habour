<div align="center">

# Harbor

**Turn a spare laptop into a home server.**

Keep files at home, check on your apps and see how your laptop is doing from your phone.

[**Download for Windows (64-bit)**](https://github.com/Abhay-coding/Habour/releases/latest/download/Harbor.exe) &nbsp; · &nbsp; [Setup guide](docs/windows.md) &nbsp; · &nbsp; [What's new](https://github.com/Abhay-coding/Habour/releases)

</div>

![Harbor dashboard with sample readings, app shortcuts and recent files](docs/dashboard.png)

> [!IMPORTANT]
> Harbor is an unsigned development preview. Windows may show an unknown publisher warning. Start with copies of files and keep a separate backup.

## Your first five minutes

1. **Start Harbor.** Open [Harbor.exe](https://github.com/Abhay-coding/Habour/releases/latest/download/Harbor.exe) on your Windows PC and choose **Start my server**. No coding or Python installation needed.
2. **Make it yours.** Your browser opens automatically. Create an owner account and save the recovery key somewhere other than this computer.
3. **Try a file.** Upload a copy of a photo in **Files**. Delete it, then open **Recycle bin** to restore it. Harbor keeps deleted files for 30 days.

Keep the launcher open and the computer awake. If you close the browser, choose **Open dashboard** in the launcher to get back in.

## What can Harbor do for me?

| When you want to… | Open | What you'll find |
| --- | --- | --- |
| Find a photo or share a folder | [Files](docs/files.md) | Uploads, recovery, drives and [photo backups](docs/cloud.md) |
| Check backups, updates and access | [Devices → Server checks](docs/release.md#check-your-server) | What needs attention and where to fix it |
| Check on a slow laptop | [Activity](docs/compute.md) | What's using resources and which tasks can wait |
| Run your own apps | [Apps](docs/apps.md) | Install and manage apps with Docker |
| See why an app restarted | [Activity → Repairs](docs/autonomy.md) | What Harbor tried, what recovered and what needs your attention |

Harbor can restart apps you approve. For example, if several apps rely on the same database and it stops working, Harbor checks the database first. You can pause automation at any time.

## Check in from your phone

Use your phone's browser. You don't need to install a separate Harbor app.

1. Connect both devices to the same private [Tailscale network](docs/windows.md#pair-a-phone).
2. Choose **Enable private pairing** in the Windows launcher.
3. Open **Devices → Pair phone → Use phone camera** on the dashboard. Scan the code and tap **Pair this device**.

Your phone starts with read-only access. You choose which controls to allow in **Devices**. Keep Harbor off the public internet.

<details>
<summary><strong>More guides and developer resources</strong></summary>

- [Windows setup, automatic startup and troubleshooting](docs/windows.md)
- [Connect a second computer to help with background work](docs/workers.md)
- [Run from source, install on Linux or run tests](docs/development.md)
- [Mobile app source](mobile/) · [Release checklist](docs/release.md) · [Product status](docs/core-audit.md)

</details>
