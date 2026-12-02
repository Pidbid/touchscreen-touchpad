#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="${HOME}/.local/bin"
UNIT_DIR="${HOME}/.config/systemd/user"
RULE=/etc/udev/rules.d/99-touchscreen-touchpad.rules

if [[ "${EUID}" -eq 0 ]]; then
    echo "Run this as your desktop user, not with sudo." >&2
    echo "The script invokes sudo only for the udev rule." >&2
    exit 1
fi

if ! python3 -c 'import evdev' >/dev/null 2>&1; then
    echo "python3-evdev is required. Install it first:" >&2
    echo "  sudo apt install python3-evdev" >&2
    exit 1
fi

install -Dm755 "${ROOT}/touchscreen_touchpad.py" "${BIN_DIR}/touchscreen-touchpad"
install -Dm644 "${ROOT}/systemd/touchscreen-touchpad.service" \
    "${UNIT_DIR}/touchscreen-touchpad.service"

sudo install -Dm644 "${ROOT}/udev/99-touchscreen-touchpad.rules" "${RULE}"
sudo modprobe uinput || true
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=misc --sysname-match=uinput
sudo udevadm trigger --subsystem-match=input --action=change

systemctl --user daemon-reload
systemctl --user enable --now touchscreen-touchpad.service

echo
echo "Installed. Check status with:"
echo "  systemctl --user status touchscreen-touchpad.service"
echo "  journalctl --user -u touchscreen-touchpad.service -f"
echo
echo "The virtual device should appear as a touchpad:"
echo "  touchscreen-touchpad --list"
echo "  libinput list-devices | grep -A12 -i 'Touchscreen Touchpad'"
echo
echo "If tap-to-click is off, enable it in GNOME Settings > Mouse & Touchpad."
