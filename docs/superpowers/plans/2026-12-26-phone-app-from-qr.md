# Phone app from the pairing code: build plan

**Goal:** One pairing code that pairs any phone and then offers the Android app or an iPhone home screen icon.

**Spec:** [design](../specs/2026-12-26-phone-app-from-qr-design.md), approved 26 December 2026.

**Method:** Built in one session, tests first. Commits wait for the owner's request.

## Fixed values

- Ticket: `secrets.token_urlsafe(32)`, hash kept in memory, 900 seconds, one use, one per device.
- Android ID `io.github.abhaycoding.harbor`, scheme `harbor`, file `Harbor.apk`, release tag `v` + `harbor.VERSION`.
- App link: `harbor://pair?url=<encoded origin>&ticket=<ticket>`, opened through an `intent://` address naming the package so another app cannot claim it in Chrome.
- iPhone address: `/#app/<ticket>`.
- New devices are viewers for 90 days.

## Tasks

1. **Server** · `harbor/phone.py`, `harbor/server.py`, `tests/test_phone.py`
   - `phone.Release.link()` returns the download address or `None` at once and refreshes in a background thread. No network in tests or while nobody is pairing.
   - `POST app-offer` → `{app}`, `POST app-ticket` → `{ticket, url}`, both for paired browsers only.
   - `POST app-pair {ticket, browser}` → token or cookie. Replaces the browser's device entry.
   - `pair` accepts a link code from the phone app as well as a browser.
   - `pair-ready` adds a Tailscale download code when the address ends in `.ts.net`.
2. **Pages** · new `harbor/static/phone.js`, `index.html`, `actions.js`, `app.js`, `household.js`, icons, `tests/browser/phone.cjs`
   - Tailscale step, single Harbor code, app card per phone type, `#app/` handling, **Use the app** button on the phone's home page.
3. **Phone app** · new `mobile/pairing.js`, `mobile/index.js`, `app.json`, `app.config.js`, `tests/phone-pairing.cjs`
   - `parse(text)` returns `{url, code}` or `{url, ticket}`, or throws.
   - Confirmation before pairing; profiles are read from storage before saving; a link opens once even when the app locks and unlocks.
4. **Build** · `deploy/android.ps1`, `docs/release.md`
5. **Emulator** · install, open link, pair, restart.
6. **Everything again** · all tests, docs.

## Review focus

- The page reloads while the person is installing the app: the card can still be reached.
- The ticket reply is lost: a plain message asks for a new code.
- The app locks between opening the link and unlocking: pairing continues.
- The link arrives before saved servers load: existing servers are kept.
- The owner revokes the phone while a ticket is open: the ticket fails.
