# Clipper Engine shortcut (macOS)

A Brave web-app shortcut that opens `http://localhost:7377/`. It does not contain
the Clipper Engine server, so that must already be running on the same Mac.

- Needs Brave Browser and an Apple silicon Mac.
- The profile path in `Info.plist` has been replaced with `YOUR_USERNAME`, so the
  original code signature no longer matches and macOS may refuse to open it.
- The simplest way to get a working shortcut is to open `http://localhost:7377/`
  in Brave and install the page as an app.
