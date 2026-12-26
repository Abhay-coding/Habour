# Get the phone app from the pairing code

Status: waiting for approval. Nothing here is built yet.

## Why

Someone setting up Harbor scans one code to pair a phone. Today that opens the browser version only. They should be offered the app at that moment instead of having to find it separately.

## Goals

- One Harbor QR code for every phone. It replaces the choice between **Use phone camera** and **Use Harbor app**.
- Android: offer the full app, then pass the pairing to it.
- iPhone: offer Harbor on the home screen, already paired.
- Skipping the app always leaves a working browser version.

## Non-goals

- Silent installation. Android and iOS do not allow it from a website.
- App Store or Play Store listings. They can replace the download link later without changing the code people scan.
- Offline use of the home screen version, or background photo backup from it.
- Publishing a release. That waits for an explicit request.

## Must not happen

- A paired phone gaining more than read-only access without the owner's decision.
- A used or expired link pairing another device.
- A dead **Get the app** button when no app has been published.
- Signing keys, passwords or built apps in Git.

## Approaches considered

| Approach | Trade-off |
|---|---|
| Android app plus home screen version | Free and covers both phones. Android shows warnings, and iPhone gets fewer features. **Chosen by the owner.** |
| Android app only | Less work, nothing for iPhone. |
| App stores | Smoothest installation. Fees, reviews and an app that has never run on a real phone. |

## What people see

### On the server

**Devices → Pair phone** checks private access as it does now, then shows:

1. **Connect the phone to Tailscale**, with a small code for the Tailscale download page. The phone cannot reach Harbor without it.
2. **Scan to pair**, with the Harbor code.

### Android

1. Scan, check the server name, tap **Pair this device**. The browser is paired.
2. A card offers **Get the Android app** and **Keep using the browser**. It explains that Android will ask for permission to install from the browser.
3. After installing, return to the page and tap **Finish in the app**. The app shows the server address and asks for confirmation before saving it.

The last tap is needed. Android's **Open** button after an installation starts the app without telling it which server it came from.

### iPhone

1. Scan, check the server name, tap **Pair this device**.
2. A card shows how to choose **Share → Add to Home Screen**.
3. The new icon opens Harbor already paired.

### Other browsers

Pairing works as before, with no app card on computers.

## How it works

### Passing the pairing on

An iPhone home screen app may not share the browser's sign-in, and an Android app never does. Both use the same one-time ticket.

- `POST /api/v1/app-ticket`, for a paired browser, returns a random ticket. Harbor stores only its hash, in memory. It lasts 15 minutes and works once. A new ticket replaces that device's previous one.
- `POST /api/v1/app-pair` exchanges the ticket. It uses the same attempt limit as pairing.
- The exchange moves the device's place to the app: the browser entry is removed and one new entry is created with the same name, so one phone stays one row in **Devices**. Access starts read-only again. The 90-day limit starts again.
- Revoking the browser, changing the private address or recovering the account cancels its ticket.
- If the reply is lost after the exchange, the phone needs a new code. Harbor says so plainly.

Android receives the ticket through `harbor://pair`. Another installed app could claim that address, so tickets are short-lived, single-use, created only on the tap and limited to read-only access. The app accepts HTTPS servers only and never pairs without confirmation.

iPhone receives it in the part of the page address after `#`, which is never sent to a server. Harbor removes it from the address after use. If the ticket has expired, the app asks for a fresh scan. If the phone does share the sign-in, the existing one is kept.

### Existing installations

- Paired phones and browsers keep working.
- The older app code format stays accepted by the API.
- The app's own scanner accepts both the old format and the new pairing link.

### Finding the Android app

The button links to `Harbor.apk` in the GitHub release matching the running version. The phone downloads it directly, which keeps the server light. Harbor shows the button only when it knows that release contains the file. The check runs in the background, is remembered and never delays pairing. Without internet, only the browser option appears.

### Home screen version

A web app manifest, icons and Apple's title and icon tags. No service worker, so an old copy of the dashboard is never shown as current.

### Building the Android app

- A script builds the release version and its SHA-256 file, and stops if the signing key is missing. It never falls back to a test key.
- The signing key lives outside the project. **It must be backed up: without it, installed apps can never be updated.**
- The build runs from a folder without spaces, since the project path contains one.
- The permanent app ID changes from `local.harbor.monitor` to `io.github.abhaycoding.harbor`. This is the last easy moment to change it, because no app has been released.

## Checks

- Server: expiry, single use, replacement, revocation, wrong tickets, attempt limit, read-only result, one row per phone, missing or unreachable release.
- Browser: Android, iPhone and desktop versions of the pairing screen, including no app published and an expired ticket.
- Phone app: link parsing, refusal of HTTP or malformed addresses, confirmation, both code formats.
- Android emulator: install the built app, open the link, pair and survive a restart.
- Real phones: one Android phone and one iPhone. Until then these stay listed as untested.

## Known risks

- Google requires verified developers for some app installations in Brazil, Indonesia, Singapore and Thailand from 30 September 2026, and plans to expand this worldwide in 2027. Sources differ on how it affects direct downloads. A free limited account may be needed later.
- Whether current iPhones share sign-in with home screen apps is unconfirmed. The ticket covers both cases, but needs a real iPhone to prove it.
- The phone app has never run on a device, so the first launch may reveal unrelated faults. Those get fixed first.

## Calls made without asking

The 15-minute ticket, the one-row-per-phone rule, linking to GitHub instead of storing the app on the server, the new app ID and no service worker.
