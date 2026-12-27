# Twelve phone features

Asked for on 27 December 2026: build all twelve. They ship in three releases, so each can be tested and undone on its own.

## Order

1. **v0.2.41 Photos and media:** gallery, watch and listen, family album.
2. **v0.2.42 Laptop remote:** media keys, slides, clipboard, sleep, shut down and wake.
3. **v0.2.43 Files and safety:** folder backup, document scanner, private folder, share by link, free up space.

Free up space comes last because it is the only feature that takes anything off the phone.

## Approaches considered

- **One large release.** Fewer updates to install, but a fault in one part delays everything. Rejected.
- **New libraries for video, scanning and PDFs.** Less code, larger app, more downloads, Google Play services for the scanner. Rejected.
- **Small additions to our own Android module and server.** Uses the phone's own player, PDF and sharing tools over the pinned connection. Chosen.

## Rules for every feature

- Works only for a phone the owner called their own. The family album is a separate permission.
- Older laptops and phones keep working. The app hides what the laptop does not offer.
- Every action that changes something is recorded. Clipboard text is never stored or recorded.
- Harbor sends only a fixed list of keys to the laptop. It never types text or runs commands.

## Decisions

- **Gallery:** sorted by date taken. Search covers dates, names and albums, not faces or objects.
- **Video and music:** streamed in parts by the phone's own player. Formats the phone cannot play offer Open instead. Nothing is converted. Music stops when the app closes.
- **Family album:** its own folder. Family phones see only that.
- **Clipboard:** read only on a tap, text only.
- **Shut down:** 60 seconds to cancel. Needs a confirmation. Never forces apps closed.
- **Wake:** offered only after a test proves that this laptop can be woken.
- **Folders:** picked through Android's own chooser. Android blocks the main Downloads folder. Changed files keep earlier versions. Deletions are never copied.
- **Scanner:** corners are dragged by hand. No text recognition.
- **Private folder:** files are encrypted on the phone before sending. The key stays on the phone and in a recovery code shown once. Losing both loses the files, and the app says so.
- **Links:** one file, read-only, 1 hour to 7 days, can be stopped. Needs away-from-home access. Existing password links stay as they are.
- **Free up space:** compares the phone's file with a fresh checksum of the laptop's copy. Skips favourites, photos from the last 30 days and anything not proven identical. Uses Android's trash, so it can be undone for 30 days, and Android asks as well. Space comes back when the trash empties. Never runs by itself.
