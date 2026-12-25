# Trusted video workers

An owner can send one pending video conversion to a computer they trust. The server still owns the library and publishes the result. Databases, containers, indexing and direct playback stay on the server. Use **Choose automatically** to allow multiple computers for just this job.

## Pair a computer

1. Set up a private HTTPS origin as described in the [server guide](development.md#linux-host). The worker must trust its certificate. Plain HTTP is accepted only on loopback for local testing.
2. On the second computer, use the same Harbor checkout, a Python virtual environment with `requirements.txt`, and a maintained FFmpeg build with H.264 and AAC encoders on PATH. The server needs FFmpeg and ffprobe as well.
3. Sign in as the owner and open **Devices → Pair worker**. In an activated environment on the worker, run the following with your own private server address.

   ```sh
   python -m harbor.worker --pair https://harbor.example --name "Studio PC"
   ```

4. At the hidden prompt enter the single-use code within two minutes. Leave the command running. Subsequent sessions only need `python -m harbor.worker`. Use `--once` to poll for one job and exit.

The worker makes outbound requests and stores its credential in `~/.harbor-worker/worker-credentials.json`. Protect that file like a password. The server stores its digest. To pair with a different server, revoke the old credential under Devices and move the local credential file out of the way. Owner account recovery revokes all workers.

## Send a job

Open **Files → Preview** on a video that needs conversion. Select **Send to worker** or use that action on a pending job in **Activity**. Choose a paired machine and confirm the original file transfer. If the job is already running locally, pause it before assigning it.

The remote machine receives the entire original file, including embedded metadata. Use only computers you control. Harbor supplies the conversion settings, and the worker creates temporary files for the input and output. A worker cannot browse other files or control apps. Revocation prevents further requests but cannot recall content already transferred.

## Scheduling and recovery

In **v0.2.9**, choose **Choose automatically** and select trusted computers for one video. If they are busy, the video queues locally. Until local processing starts, Harbor checks again when workers report availability and on scheduler ticks. It assigns higher-priority videos first. An assigned worker that reports overload before transfer yields to another approved computer or the local queue. Pausing, cancelling, starting locally or restarting the server ends automatic redistribution for that job. Library indexing and unapproved videos stay local.

- **Devices** shows recent check-ins, CPU, available memory and current work. Set allowed hours in server time. Equal start and end hours mean all day. Battery operation is off by default.
- The worker polls every five seconds and takes one video at a time. A missing encoder, busy CPU, low memory, high temperature, battery limits or insufficient free disk can block processing. Each transfer must be below 1 GiB. Configure compatible limits in your HTTPS proxy.
- **Wake-on-LAN** is optional. Enter the worker's MAC address only if the machine supports wake and shares the server's broadcast network. An explicit assignment can trigger a wake request at most once every five minutes per machine. Clear the MAC address to disable it.
- The assignment lasts 60 seconds. A busy worker renews every 12 seconds for up to two hours. On expiry, revocation, restart, focus mode or a failed wake, the job returns to the local queue under the normal resource limits. Pause or cancel a job to withdraw its assignment.
- The server checks the source metadata, result format and duration, then rechecks authorization before replacing the output atomically. Expired and duplicate submissions cannot publish a second result. These checks do not prove that a worker returned the correct content.
- **Activity** records assignment and fallback events. The device map connects the server to each enrolled computer. Select a computer for its settings or select an entry in placement history to open Activity.
- Automatic placement excludes busy, stale, unreported and low-space computers. The software encoder runs on any reported architecture with compatible FFmpeg. Estimates use input and output size, link speed (100 Mbps default), video duration and available CPU cores. The default 65 W estimate can be adjusted. With energy-aware placement enabled, normal jobs favor the lowest estimated energy within both 15% and 60 seconds of the fastest eligible computer. High-priority jobs favor speed. Adjust these estimates under Devices. The scheduler keeps the assignment until completion or failure and tries each selected computer at most once. Only manual assignments wake sleeping computers.
- Set `HARBOR_YIELD_TO` on a worker to comma-separated process names such as `game.exe,obs64.exe`. While any listed process runs, the worker declines new work and yields active work at its next renewal.

## Verification

Run `python -m pytest -q tests/test_workers.py` with FFmpeg and ffprobe installed. This exercises a real worker over HTTP and, with OpenSSL installed, HTTPS on loopback, generated video conversion, access boundaries, power restrictions, wake failure, revocation, local fallback and rejection of late results. Physical Wake-on-LAN and cross-machine networking require a separate hardware check.
