#!/usr/bin/env bash
set -euo pipefail

systemctl --user disable --now touchscreen-touchpad.service 2>/dev/null || true
rm -f "${HOME}/.local/bin/touchscreen-touchpad"
rm -f "${HOME}/.config/systemd/user/touchscreen-touchpad.service"
systemctl --user daemon-reload

if [[ -f /etc/udev/rules.d/99-touchscreen-touchpad.rules ]]; then
    sudo rm -f /etc/udev/rules.d/99-touchscreen-touchpad.rules
    sudo udevadm control --reload-rules
    sudo udevadm trigger --subsystem-match=input --action=change
    sudo udevadm trigger --subsystem-match=misc --sysname-match=uinput
fi

echo "Removed touchscreen-touchpad."
