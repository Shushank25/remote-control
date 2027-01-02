# macOS host notes

RemoteControl supports macOS for screen capture and pairing, but several
features are Windows only. This page lists what works and what does not.

## What works

- **Screen capture** uses `mss`, the same library as the Linux X11 path.
  It runs on macOS with no extra setup.
- **Pairing, networking, crypto and the protocol** are platform
  independent. A macOS host pairs with the Android phone the same way a
  Windows host does.
- **Python tests** run on macOS with `../.venv/bin/python -m pytest`.

## What does not work

- **Input injection** falls back to the recording injector on macOS. The
  phone can see the screen, but mouse and keyboard events are not sent to
  the Mac. Remote control is not fully functional.
- **Clipboard sync** is not available. The clipboard backend reports
  "clipboard is not supported on this system".
- **Tray icon and desktop host window** are Windows only (pywebview with
  Edge WebView2).
- **Power actions** (sleep, hibernate, shutdown, restart) are Windows
  only.
- **Audio capture** is not supported on macOS.
- **Private mode** (blank screen and mute sound) is not implemented on
  macOS. It works on Windows and Linux.
- **Wake helper and autostart** are Windows only.

## Quick start on macOS

Install Python 3.11 or newer, create a venv and install the requirements:

```sh
python3 -m venv .venv
.venv/bin/pip install -r agent/requirements.txt
```

Start the host:

```sh
cd agent
../.venv/bin/python -m remotecontrol host --bind 0.0.0.0 --port 47800
```

The host prints a `PAIRING {...}` line. Enter the address, port, code and
host ID in the phone app, or add `--qr` to print a pairing QR code.

Pairing data is stored in `~/.config/remotecontrol/pairing.json` (or
`$XDG_CONFIG_HOME/remotecontrol/pairing.json`).

## Notes

- Run the host in a graphical session so `mss` can reach the display.
- `--bind 0.0.0.0` makes the host reachable by every device that can
  route to it. Use it only on networks you trust, or over Tailscale.
- There is no macOS autostart helper yet; start the host by hand.
