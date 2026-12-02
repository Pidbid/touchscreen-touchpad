# touchscreen-touchpad

Turn an MT-B touchscreen into a **native Linux touchpad** on Ubuntu.

The physical touchscreen is grabbed exclusively, then re-published through
`uinput` as a virtual MT-B touchpad.  libinput does the rest: pointer
acceleration, tap-to-click, two-finger scrolling, pinch/swipe gestures and palm
rejection.  The bridge only translates contacts and adds the touchpad tool bits
that a HID touchscreen does not expose.

This was developed against a `1a86:e2e4 SHI Touch` 5-contact MT-B panel on
Ubuntu 26.04 / GNOME Wayland.  It should work with any touchscreen that reports
slotted MT protocol B (`ABS_MT_SLOT`, `ABS_MT_TRACKING_ID`,
`ABS_MT_POSITION_X/Y`).

## Why a virtual touchpad?

A normal HID touchscreen is a **direct** device.  Its input device has
`INPUT_PROP_DIRECT`, no `BTN_TOOL_FINGER`, and libinput treats it as a
touchscreen.  Merely changing a udev tag is not enough: libinput's touchpad
sanity check requires `BTN_TOOL_FINGER`, which many touchscreens do not expose.

The bridge adds the missing pieces in a virtual device:

- `INPUT_PROP_POINTER` (not `INPUT_PROP_DIRECT`)
- `BTN_TOOL_FINGER` / double-tap / triple-tap tool bits
- `BTN_TOUCH`
- MT-B slots, tracking IDs and positions
- logical axes in 0.1 mm units with a real `resolution`, so libinput can use the
  physical panel size

libinput then sees a touchpad and applies its normal gesture and pointer logic.

## Status

Verified on Ubuntu 26.04 / GNOME Wayland with a synthetic MT-B source:

- libinput reports the virtual device as a touchpad with `pointer gesture`
  capabilities, tap-to-click, tap-and-drag and two-finger edge scrolling.
- Synthetic contacts produce pointer motion, and a tap produces
  `BTN_LEFT` press/release through libinput.
- `--rotate 90` swaps the virtual size from 100×60 mm to 60×100 mm and rotates
  pointer motion; two-finger motion produces a libinput scroll event.
- The SHI Touch touchscreen is grabbed and its virtual device is visible to
  libinput as a touchpad with size 215×136 mm.

Physical finger gestures were not automated; the same frame translation was
verified with the synthetic MT-B source.

## Requirements

- Ubuntu 26.04 (or another distribution with libinput and uinput)
- Python 3.10+
- `python3-evdev`

```sh
sudo apt install python3-evdev
```

## Install

```sh
./install.sh
```

The script installs:

- `~/.local/bin/touchscreen-touchpad`
- `~/.config/systemd/user/touchscreen-touchpad.service`
- `/etc/udev/rules.d/99-touchscreen-touchpad.rules` (via `sudo`)

The udev rule gives the active desktop user access to `/dev/uinput` and to
touchscreens.  Then it reloads udev and enables the user service.

The script must be run as your desktop user, not as root.  It uses `sudo` only
for the system udev rule.

## Run manually

```sh
# Find the touchscreen
touchscreen-touchpad --list

# Auto-detect a DIRECT MT-B touchscreen and run in the foreground
touchscreen-touchpad --debug

# Pin a specific device
touchscreen-touchpad --device /dev/input/event21 --debug

# Pin by identity instead of a changing event number
touchscreen-touchpad --name "SHI Touch" --vendor 0x1a86 --product 0xe2e4
```

Useful options:

| Option | Meaning |
|---|---|
| `--device PATH` | input event node; accepts `event21` shorthand |
| `--name NAME` | exact input device name |
| `--vendor ID` / `--product ID` | USB/HID ids, decimal or `0x` hex |
| `--width-mm` / `--height-mm` | override the active-area physical size |
| `--rotate DEG` | rotate the touchpad mapping clockwise by `DEG` degrees |
| `--invert-x` / `--invert-y` | invert an axis |
| `--no-touch-major` | do not forward `ABS_MT_TOUCH_MAJOR` |
| `--list` | list input devices and their properties |
| `--debug` | print device selection and geometry |

The daemon exits and is restarted by systemd if the touchscreen is unplugged.
It loops while waiting for a device at startup.

## Orientation

The panel may be used in different orientations.  `--rotate` rotates the
mapping clockwise:

```sh
# Device rotated 90 degrees counter-clockwise / used in portrait
touchscreen-touchpad --rotate 90

# Upside down
touchscreen-touchpad --rotate 180

# Other portrait direction
touchscreen-touchpad --rotate 270
```

At 90/270 the virtual touchpad's width and height swap exactly.  Other angles
are supported too; the virtual touchpad becomes the rotated bounding box, so
the corners of the bounding box are not part of the active rectangular panel.
Use the nearest 90-degree step if you want no inactive corners.

If a 90-degree choice makes the pointer move in the opposite direction, use
270 instead (or combine with `--invert-x` / `--invert-y`).

To make the systemd service use a rotation permanently:

```sh
systemctl --user edit touchscreen-touchpad.service
```

Add:

```ini
[Service]
ExecStart=
ExecStart=%h/.local/bin/touchscreen-touchpad --rotate 90
```

Then reload and restart:

```sh
systemctl --user daemon-reload
systemctl --user restart touchscreen-touchpad.service
```

## GNOME settings

After installation, open **Settings → Mouse & Touchpad**.  The virtual device
appears as **Touchscreen Touchpad**.

- Enable **Tap to Click** (there is no physical button).
- Configure natural scrolling, pointer speed and gestures normally.

If the touchpad is missing:

```sh
systemctl --user status touchscreen-touchpad.service
journalctl --user -u touchscreen-touchpad.service -f
libinput list-devices | grep -A12 -i "Touchscreen Touchpad"
```

The virtual device should be tagged as a touchpad:

```sh
udevadm info --query=property --name=/dev/input/eventN \
  | grep -E 'ID_INPUT_(TOUCHPAD|TOUCHSCREEN)'
```

For the virtual device, `ID_INPUT_TOUCHPAD=1` must be present.

## Tuning

libinput derives pointer speed and gesture thresholds from the physical size.
If the panel is too fast or too slow, set the measured active-area size:

```sh
touchscreen-touchpad --width-mm 191.7 --height-mm 115.3
```

The source logical range is read from `EVIOCGABS`; udev
`ID_INPUT_WIDTH_MM` / `ID_INPUT_HEIGHT_MM` is used when available, then the
source axis resolution.  The defaults are only a fallback.

If the cursor moves in the wrong direction, use `--invert-x` or `--invert-y`.
If palm rejection behaves badly, try `--no-touch-major` (the panel's touch-size
values may be unreliable).

## Limitations

- There is no physical click; tap-to-click is required.
- The virtual device is an external touchpad, so GNOME may expose it separately
  from a built-in laptop touchpad.
- Multi-finger gestures are provided by libinput, not by this daemon.
- The touchscreen and the virtual touchpad are mutually exclusive: while the
  bridge is running, the physical device is grabbed and cannot also be used as
  a touchscreen.
- No on-screen keyboard or tablet-mode policy is implemented.

## Development

Unit tests do not need a touchscreen or `/dev/uinput`:

```sh
python3 -m unittest discover -s tests -v
python3 -m py_compile touchscreen_touchpad.py
```

The tests cover coordinate mapping, capability declaration and the MT-B to
touchpad frame translation.  End-to-end runtime verification requires the udev
rule and access to `/dev/uinput`.

## Uninstall

```sh
./uninstall.sh
```

## License

MIT.  See [LICENSE](LICENSE).
