# Pair an Android phone over home Wi-Fi

Status: approved by the owner on 2026-12-26, including use away from home. The proof passed on an Android emulator the same day. See [Proof result](#proof-result).

## Why

Pairing a phone today needs a Tailscale account, Tailscale on the server and Tailscale on the phone. People give up before they see Harbor work. At home, the phone and the server are already on the same Wi-Fi.

## Goals

- Android phone at home: scan, install the app, done. No account and no Tailscale.
- Traffic is encrypted, and the app only talks to the server whose code was scanned.
- Pairing survives the server getting a new Wi-Fi address.
- Tailscale pairing keeps working exactly as it does now.
- The same pairing works away from home once the owner switches that on. No second scan, and no Tailscale on the phone.

## Non-goals

- iPhone over Wi-Fi. Without a published iPhone app, Safari would show a certificate warning. iPhones keep the Tailscale route.
- Moving phones that are already paired through Tailscale.
- Linux servers in the first version. The parts are shared, but its setup screen and firewall differ.

## Must not happen

- Harbor listening on a café, hotel or other network the owner did not approve.
- The dashboard, owner sign-in or setup being reachable over Wi-Fi.
- An app download or pairing secret travelling over an unencrypted page.
- A paired phone gaining more than read-only access without the owner's decision.
- A warning screen that teaches people to click past certificate errors.

## Approaches considered

| Approach | Trade-off |
|---|---|
| Encrypted Wi-Fi link, trusted through the QR code | No accounts, works without internet once paired. Needs native code in the Android app. **Recommended.** |
| Plain HTTP on Wi-Fi | Least work. Anyone on the Wi-Fi could read the pairing key and files, or swap the app download for malware. Rejected. |
| Certificate the phone must install by hand | Works in browsers too. Several alarming steps, the opposite of the goal. Rejected. |
| Our own relay service | Works anywhere. Costs money to run and makes Harbor depend on the cloud. Rejected. |

## What people see

### On the server, once

**Devices → Pair phone** asks **How will this phone connect?**

- **Android on this Wi-Fi** (first choice)
- **iPhone, or away from home** (the present Tailscale steps)

The first time, Harbor shows the network name and asks **Is this your home Wi-Fi?** It explains that Windows will ask next, and to choose **Allow**. Only then does it start listening, because that is what triggers the Windows question.

### On the phone

1. Scan the code with the camera. A short Harbor page opens.
2. Tap **Get the app**, then **Install**.
3. Return to the page and tap **Finish in the app**.
4. The app names the server and asks **Connect to this server?**

If the app is already installed, step 2 is skipped. Scanning from inside the app skips the page as well, and needs no internet.

### When it does not work

The code screen on the server says when a phone has reached it. After 60 seconds with no contact it offers these checks: same Wi-Fi, not a guest network, Windows was told **Allow**, router does not isolate devices.

## How it works

### The code

`https://abhay-coding.github.io/Habour/#pair/<address>/<code>/<fingerprint>/<name>`

- Everything after `#` stays on the phone. Browsers do not send it to the web host.
- The page is static, loads nothing from elsewhere and is served over HTTPS. This is why the server never needs to offer an unencrypted page.
- `code` is random, single-use and lasts 15 minutes, because the app download takes time. Closing the code screen cancels it. The present two-minute limit stays for Tailscale codes.
- `fingerprint` is the SHA-256 of the server's public key.
- The page links to `releases/latest/download/Harbor.apk`. On an iPhone it says to choose the other option on the server.

### On the server

- Harbor creates one private key and self-signed certificate, kept in the data folder and never shown or included in exports. Losing it means pairing Wi-Fi phones again.
- A second listener on port 8788 speaks TLS, bound to the Wi-Fi address only. The main server stays on `127.0.0.1`.
- Requests from it are marked by the listener itself, not by a header a caller could fake. Marked requests may only pair with a valid code, or use a paired phone's key. The dashboard, sign-in, setup, recovery and pages are refused.
- Wrong codes over Wi-Fi are counted per phone address, separately from sign-in. Nobody on the Wi-Fi can lock the owner out.
- Connections, waiting time and request sizes are limited.
- It listens only on approved networks and stops when the laptop joins another one. **Emergency pause** does not cut it, matching private access today. A visible **Turn off Wi-Fi access** switch does.
- New libraries: `cryptography` (certificate, about 4 MB) and `cheroot` (TLS web server, about 0.1 MB, plus two small helpers). Python cannot create certificates by itself, and Harbor's present web server does not support TLS. If they are missing, for example after an older source install, the option is hidden and everything else runs.

### In the Android app

- A small native module accepts a Wi-Fi server only when its public key matches the saved fingerprint. All other addresses keep Android's normal checks.
- React Native lets the app replace its network client, which covers status, controls, alerts and photo backup. File downloads use a different client in Expo's file library, so received files need their own download through the module.
- Fingerprints are loaded before any background work, or photo backup would fail while the app is closed.
- If the saved address stops answering, the module asks the local network which address has this server's identity. The answer is trusted only after the fingerprint matches.
- Android 17 adds a local network permission for apps built for it. The present app is built for Android 16 and is not affected yet. The module will ask for it when the app moves up.

### Away from home

Ships together with Wi-Fi pairing. The app stores a list of addresses for each server from the first version, so nobody pairs again.

- **Use Harbor away from home** on the server walks the owner through Tailscale on the laptop and turns on Tailscale Funnel. It is off by default and can be switched off at any time.
- Harbor does everything except the clicks only the owner can make: agree to install Tailscale, approve it in Windows, sign in with Google, Microsoft, Apple or GitHub, and approve outside access on Tailscale's page. It opens each page itself and moves on when the step is done.
- The Tailscale installer comes from Tailscale's own site. Harbor checks its checksum and that Windows confirms Tailscale's signature, and refuses to run it otherwise.
- Harbor has no shared Tailscale account and never sees the owner's password.
- Addresses with a Tailscale certificate appear in a public list. A new sign-in is therefore named `harbor` instead of the computer's name. An existing Tailscale name is left alone and shown first.
- The public address uses port 8443, so the private Tailscale route on port 443 can be used at the same time.
- These settings can only be changed on the server itself, not through a remote dashboard.
- Funnel points at the restricted listener, never at the main server. Strangers can reach the public address, but only a paired phone's key gets an answer. Pairing with a code is refused there, so it stays a home-only step.
- The phone learns the public address over the trusted Wi-Fi connection. That address has an ordinary certificate, so Android's normal checks apply and the fingerprint is not used.
- Funnel hides the caller's address, so wrong keys are limited together for that route, separately from Wi-Fi and from owner sign-in.
- The app tries the Wi-Fi address first, then the public one. It must not send its key to a Wi-Fi address before the fingerprint matches.
- The laptop must be on, awake and online. Funnel limits speed, so large videos may be slow. iPhones still need Tailscale on the phone.

## Known limits

- **Windows permission.** Only an administrator account can allow Harbor through the firewall. On a standard account, Windows blocks it whatever is chosen. Harbor checks first and explains instead of asking.
- **A refused question sticks.** Choosing **Cancel** creates a block that must be removed in Windows Security. Harbor shows how.
- **Windows often marks home Wi-Fi as Public.** Harbor asks the owner and does not change that Windows setting.
- **Guest Wi-Fi and some routers** keep devices apart. Harbor cannot fix this, only explain it.
- **Away from home with outside access off,** the app cannot reach the server. Alerts must say **Away from home Wi-Fi** instead of reporting an outage.
- The first install needs internet on the phone.

## Order of work

1. **Proof.** Certificate, TLS listener and native module, with the released app's features against a test server on the emulator. Stop and report if photo backup or downloads cannot use the pinned connection.
2. **Server.** Network approval, listener, limits, code screen.
3. **App and web page.** Pairing, finding a changed address, away-from-home state.
4. **Real phone.** The owner pairs a physical phone on home Wi-Fi. This gates any release.
5. **Away from home.** Funnel setup, learning the address and switching between the two.

## Proof it works

- A server with a different key, an expired code, a reused code and an unapproved network are all refused.
- Every dashboard, sign-in and setup address is refused over Wi-Fi.
- Flooding wrong codes over Wi-Fi leaves owner sign-in working.
- Pairing survives an address change and a restart. Photo backup, downloads, alerts and the widget work over Wi-Fi.
- Tailscale pairing and phones paired with v0.2.38 behave as before.

The emulator cannot prove the Windows firewall question, router behaviour or finding a changed address on real Wi-Fi. Only step 4 can.

## Needs the owner

- Approval of this design.
- Downloading `cryptography`, `cheroot` and their small dependencies from PyPI (about 4.5 MB).
- Turning on GitHub Pages for the repository, which makes the pairing page public. Asked again when the page is ready.
- An Android phone for step 4.

## Proof result

Run on 2026-12-26 with throwaway data, a separate test app and an Android emulator. No Harbor code was changed.

**Works**

- The app accepts the paired key and refuses a different key, a key that changes later, and an impostor at a paired address.
- Ordinary websites keep Android's checks: a normal site opens, self-signed and wrong-name sites are refused.
- Pairing, status, a 20 MB download and photo backup work over the pinned connection. Trust survives restarting the app.
- Photo backup works with the app fully closed, when Android wakes it by itself.
- The listener refuses the dashboard, sign-in, setup, recovery and owner pages. A used code and a wrong code are refused, and so is TLS older than 1.2.

**The app needs these changes**

1. Expo's file download does not use the pinned connection, so inbox downloads must use the new module.
2. The app lacks `ACCESS_MEDIA_LOCATION`. Without it, photo backup stops at the first photo.
3. `expo-background-task` 1.0.10 cancels its own job when that job starts a closed app. The proof used a small patch, built from source.
4. React Native's `fetch` and timers never finish in an app started without a screen. Background work must use `expo/fetch` and must not depend on `setTimeout`. `uploads.js` and `outages.js` both need this.

Items 2 to 4 are not caused by Wi-Fi pairing. v0.2.38 has the same code, permissions and packages.

**Not tested yet:** a real phone, a real Wi-Fi network, the Windows **Allow** question, a changed address, alerts with the app closed, the widget, flooding with wrong codes, and access away from home.
