# Wi-Fi pairing and away-from-home access: plan

**Spec:** [Pair an Android phone over home Wi-Fi](../specs/2026-12-26-wifi-pairing-design.md)

**Goal:** Install Harbor, scan one code, use the server from the phone at home, and away from home when the owner turns that on.

## Limits for every step

- Work without the new libraries, without internet and on Linux. Hide the option instead of failing.
- Nothing listens on a network the owner did not approve. Nothing is installed without a click.
- Tailscale pairing and phones paired with v0.2.38 behave as before.
- Tests listen on 127.0.0.1 only and use throwaway data.

## Steps

1. **`harbor/wifi.py`, `harbor/server.py`** Server key, network check, TLS listener, lookup reply, request gate, 15-minute codes.
   Tests in `tests/test_wifi.py`: every route except pairing and phone routes refused; wrong, reused and expired codes; code from one route refused on the other; wrong codes never lock out the owner; unapproved or changed network stops the listener; a silent connection does not block others; key survives a restart.
2. **`harbor/static/wifi.js`, `actions.js`, `app.js`** Choice of phone, home network question, code, away setup, off switches. Browser test in `tests/browser/phone.cjs`.
3. **`mobile/modules/harbor-link`, `mobile/link.js`, `mobile/pairing.js`** Pinned connections, address choice, lookup, pinned downloads. Node tests in `tests/phone-link.cjs` and `tests/phone-pairing.cjs`.
4. **`site/`** The page a phone opens after scanning. Static, no outside content.
5. **`harbor/away.py`** Tailscale download, signature check, sign-in, approval, public address, off switch. Tests in `tests/test_away.py` use a stand-in for Tailscale.
6. **`harbor/desktop.py`, `deploy/windows.ps1`, `requirements.txt`, docs** Start and stop with the launcher, bundle the libraries, prove both in the packaged self-test.

## Easy to miss

- A connection that opens and says nothing.
- Two networks that both use `192.168.1.x`.
- The windowed EXE has no console for a library to print errors to.
- Harbor killed while its Tailscale process is running.
- A phone page dropped by the browser while the app installs.
