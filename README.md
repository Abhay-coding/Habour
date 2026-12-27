<div align="center">

# Harbor

### Turn a spare laptop into a home server.

Your files, your apps and your photos, running on a computer you already own.

[**Download for Windows**](https://github.com/Abhay-coding/Habour/releases/latest/download/Harbor.exe) &nbsp;·&nbsp; [Install on Linux](docs/development.md#linux-host) &nbsp;·&nbsp; [Watch with sound](docs/media/harbor.mp4)

<a href="docs/media/harbor.mp4"><img src="docs/media/harbor.webp" width="900" alt="An old laptop wakes up on a desk at night. Someone presses Start my server and the Harbor dashboard opens. A phone scans a code to connect, Harbor repairs a failed app at 3 a.m., and morning light reaches the desk. The best server is the one you already have."></a>

<sub>A 24-second look at Harbor. The screens use sample data.</sub>

</div>

## What is a home server?

It's a computer that stays on at home and looks after things for you. It can keep your files, run your apps and be there when you check in from your phone. Companies rent you theirs by the month. That laptop in the drawer can do the same job.

Harbor is the app that gets it there. You open one file, press **Start my server** and use everything else from a web page. There's no Harbor cloud account to create, and your files stay on your own drive.

> [!IMPORTANT]
> Harbor is an early preview. The Windows app isn't signed yet, so Windows may warn you about an unknown publisher. Start with copies of your files and keep a separate backup.

## Get started in five minutes

1. **Start it.** Download [Harbor.exe](https://github.com/Abhay-coding/Habour/releases/latest/download/Harbor.exe) on a 64-bit Windows PC, open it and choose **Start my server**. You don't need Python or administrator access.
2. **Make it yours.** Harbor opens in its own window. Create an owner account, then save the recovery key somewhere other than this computer. It's shown only once. On Windows, [you can also reset a forgotten password](docs/windows.md#forgot-your-password) on the PC itself.
3. **Try it out.** Open **Files** and upload a copy of a photo. Delete it, then bring it back from the **Recycle bin**.

Keep the computer awake. You can close the Harbor window at any time: the server keeps running, with an icon by the clock. **Help** inside Harbor is a short manual. The [Windows guide](docs/windows.md) covers starting with Windows, checking your download and fixing problems.

## What it does for you

### Keeps your files, even the ones you delete

![Harbor's Files page after a deleted photo is restored to the library](docs/media/restore.jpg)

Upload, search, sort and share from any browser that can reach your server. Deleted files wait in the recycle bin for 30 days. Run **Activity → Index files** once, and Harbor can also notice when a lot of files suddenly change or disappear. It then pauses folder sync and recycle bin cleanup until you've had a look.

The library is an ordinary folder on your drive, so nothing is locked in a special format. For a second copy on another disk, Linux servers can run encrypted [restic](https://restic.net) backups that Harbor test-restores each time. [Files](docs/files.md) · [Photos and backups](docs/cloud.md)

### Gets your apps running again

![A Harbor repair record. An app failed its health check at 3:04 a.m., Harbor restarted it and it is stable again](docs/media/repair.jpg)

When an app you've approved stops working, Harbor checks what it depends on, restarts it and watches to see that it stays up. If the database behind three apps goes down, Harbor deals with the database first. Every step is written down in plain words, and **Pause all** puts a stop to automatic work.

It won't keep trying forever. A server gets at most three automatic restarts in ten minutes, and an app that keeps failing is left for you to review. Apps run in [Docker](https://docs.docker.com/get-started/get-docker/), which is optional and off until you [turn it on](docs/apps.md#enable-the-integrations). Install from the small built-in catalog or bring your own Compose file. [Apps](docs/apps.md) · [Repairs](docs/autonomy.md#repairs)

### Goes easy on an old laptop

Harbor keeps an eye on heat, memory, battery and disk space. Heavy jobs, such as converting a video, wait until the computer is cool and free. Over a few weeks it learns when you're usually busy and plans around that. If you have a faster PC, you can let it take the video work instead.

These patterns come from small hourly summaries stored on your server. They never include file names or what you watched, and they aren't uploaded. [How it decides](docs/compute.md) · [Add a second computer](docs/workers.md)

### Fits in your pocket

![Harbor's home page on a phone, showing server health, memory, storage and apps](docs/media/phone.jpg)

On Android, scan the code under **Devices → Pair phone** while the phone is on your home Wi-Fi, then install the app it offers. You don't need an account. Turn on **Use Harbor away from home** if you want to reach it from other networks too. iPhones use the browser over a private [Tailscale](https://tailscale.com/download) network.

A new phone can only look. Tell the laptop it's your own and it can back up your photos, open and send files, start and stop apps, and find or lock the laptop. It also plays your films and music, sorts your photos into albums, and works as a remote for the laptop. A family phone sees one shared album and nothing else of yours. You can remove it at any time. Please don't open the dashboard to the public internet yourself. [Pair a phone](docs/windows.md#pair-a-phone)

## How it fits together

```mermaid
flowchart LR
    phone["📱 Your phone"] -- "private network" --> harbor
    browser["💻 Your browser"] --> harbor
    subgraph laptop["The spare laptop"]
        harbor["⛵ Harbor"] --> files["Files and history"]
        harbor --> apps["Your apps<br/>(Docker, optional)"]
        harbor --> care["Health checks<br/>and repairs"]
    end
    harbor -. "video jobs" .-> pc["🖥️ A faster PC<br/>(optional)"]
```

Harbor is one Python program that serves its own web page. It listens only on the laptop itself (`127.0.0.1:8787`) until you set up private access. Settings are JSON files and history is a SQLite database, so there's no separate database to run. The dashboard is plain JavaScript with no build step.

## Run it from source

You need Git and Python 3.11 or 3.12.

```sh
git clone https://github.com/Abhay-coding/Habour.git
cd Habour
python -m venv .venv
```

On Windows:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m harbor
```

On Linux:

```sh
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m harbor
```

Then open [127.0.0.1:8787](http://127.0.0.1:8787). Until you set up an owner you'll see a demo server called Atlas, so you can click around without touching a real file. To run the tests, install `pytest` and use `python -m pytest -q tests`. The [developer guide](docs/development.md) has the rest.

## Good to know

**Is it ready for my only copy of something?** No. Automated tests pass on Windows and Linux, but long runs on real old laptops and checks on physical phones are still to come. The [product status](docs/core-audit.md) lists what has been checked and what hasn't.

**Does it work without internet?** Yes, for the dashboard, files and apps you've already installed. You need a connection to download apps and updates, and to reach Harbor from outside your home.

**Is there a phone app to install?** The code you scan to pair a phone also offers the app. Android phones get a download when the release includes one. iPhones can add Harbor to the home screen. The browser version always works too.

**Where do I ask for help or report a problem?** [Open an issue](https://github.com/Abhay-coding/Habour/issues) and say what you expected and what happened. Leave out passwords, recovery keys and pairing codes.

[What's new](https://github.com/Abhay-coding/Habour/releases) · [Get to know the dashboard](docs/home.md) · [Backups, updates and recovery](docs/release.md)
