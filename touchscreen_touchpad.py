#!/usr/bin/env python3
"""Turn a Linux MT-B touchscreen into a native libinput touchpad.

The physical touchscreen is grabbed exclusively and re-published through
uinput as a virtual touchpad.  libinput then supplies pointer acceleration,
tap-to-click, two-finger scrolling, pinch/swipe gestures and palm rejection;
this program only translates MT-B contacts and adds the touchpad tool bits
that a HID touchscreen does not have.
"""

from __future__ import annotations

import argparse
import glob
import math
import os
import select
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Iterable, Optional

import evdev
from evdev import AbsInfo, InputDevice, UInput, ecodes

PROGRAM = "touchscreen-touchpad"
VERSION = "0.2.0"

UNITS_PER_MM = 10
VIRTUAL_NAME = "Touchscreen Touchpad"
VIRTUAL_VENDOR = 0x1209  # pid.codes prototype range
VIRTUAL_PRODUCT = 0x0001
VIRTUAL_VERSION = 1

TOOL_BY_COUNT = {
    1: ecodes.BTN_TOOL_FINGER,
    2: ecodes.BTN_TOOL_DOUBLETAP,
    3: ecodes.BTN_TOOL_TRIPLETAP,
    4: ecodes.BTN_TOOL_QUADTAP,
    5: ecodes.BTN_TOOL_QUINTTAP,
}
TOOL_CODES = tuple(TOOL_BY_COUNT.values())


@dataclass(frozen=True)
class Geometry:
    """Source logical range and the physical size of the active area."""

    src_x_min: int
    src_x_max: int
    src_y_min: int
    src_y_max: int
    width_mm: float
    height_mm: float
    invert_x: bool = False
    invert_y: bool = False
    rotation: float = 0.0

    def __post_init__(self) -> None:
        if self.src_x_max <= self.src_x_min:
            raise ValueError("source X axis has no range")
        if self.src_y_max <= self.src_y_min:
            raise ValueError("source Y axis has no range")
        if self.width_mm <= 0 or self.height_mm <= 0:
            raise ValueError("physical width and height must be positive")
        if not math.isfinite(self.rotation):
            raise ValueError("rotation must be finite")

        angle = math.radians(self.rotation)
        cos_a = math.cos(angle)
        sin_a = math.sin(angle)
        object.__setattr__(self, "_cos", cos_a)
        object.__setattr__(self, "_sin", sin_a)
        object.__setattr__(
            self,
            "_rotated_width_mm",
            abs(self.width_mm * cos_a) + abs(self.height_mm * sin_a),
        )
        object.__setattr__(
            self,
            "_rotated_height_mm",
            abs(self.width_mm * sin_a) + abs(self.height_mm * cos_a),
        )

    @property
    def rotated_width_mm(self) -> float:
        return self._rotated_width_mm

    @property
    def rotated_height_mm(self) -> float:
        return self._rotated_height_mm

    @property
    def virtual_x_max(self) -> int:
        return max(1, int(round(self.rotated_width_mm * UNITS_PER_MM)) - 1)

    @property
    def virtual_y_max(self) -> int:
        return max(1, int(round(self.rotated_height_mm * UNITS_PER_MM)) - 1)

    @property
    def resolution(self) -> int:
        return UNITS_PER_MM

    def map_point(self, x: int, y: int) -> tuple[int, int]:
        """Map a source contact to the rotated virtual touchpad.

        Positive rotation turns the touchpad mapping clockwise.  For 90/270
        degrees the axes swap exactly; for arbitrary angles the virtual device
        is the rotated bounding box, so the corners of the box are inactive.
        """
        u = (min(max(x, self.src_x_min), self.src_x_max) - self.src_x_min) / (
            self.src_x_max - self.src_x_min
        )
        v = (min(max(y, self.src_y_min), self.src_y_max) - self.src_y_min) / (
            self.src_y_max - self.src_y_min
        )
        if self.invert_x:
            u = 1.0 - u
        if self.invert_y:
            v = 1.0 - v

        # Work in millimetres around the source centre.
        px = (u - 0.5) * self.width_mm
        py = (v - 0.5) * self.height_mm

        half_w = self._rotated_width_mm / 2.0
        half_h = self._rotated_height_mm / 2.0
        rx = px * self._cos - py * self._sin
        ry = px * self._sin + py * self._cos
        vx_max = self.virtual_x_max
        vy_max = self.virtual_y_max
        u2 = (rx + half_w) / (2.0 * half_w)
        v2 = (ry + half_h) / (2.0 * half_h)
        vx = min(vx_max, max(0, int(round(u2 * vx_max))))
        vy = min(vy_max, max(0, int(round(v2 * vy_max))))
        return vx, vy


def _abs_info(dev: InputDevice, code: int):
    try:
        return dev.absinfo(code)
    except (OSError, ValueError):
        return None


def udev_properties(path: str) -> dict[str, str]:
    """Read udev properties without requiring the pyudev package."""
    try:
        result = subprocess.run(
            ["udevadm", "info", "--query=property", "--name", path],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    if result.returncode != 0:
        return {}
    props: dict[str, str] = {}
    for line in result.stdout.splitlines():
        if "=" in line:
            key, value = line.split("=", 1)
            props[key] = value
    return props


def _size_from_resolution(info, axis_range: int) -> Optional[float]:
    resolution = getattr(info, "resolution", 0)
    if resolution and resolution > 0:
        return axis_range / resolution
    return None


def geometry_from_device(dev: InputDevice, args: argparse.Namespace) -> Geometry:
    x_info = _abs_info(dev, ecodes.ABS_MT_POSITION_X) or _abs_info(dev, ecodes.ABS_X)
    y_info = _abs_info(dev, ecodes.ABS_MT_POSITION_Y) or _abs_info(dev, ecodes.ABS_Y)
    if x_info is None or y_info is None:
        raise RuntimeError(f"{dev.path}: no absolute X/Y axes")

    props = udev_properties(dev.path)
    width = args.width_mm
    height = args.height_mm
    if width is None:
        width = float(props.get("ID_INPUT_WIDTH_MM", 0) or 0) or None
    if height is None:
        height = float(props.get("ID_INPUT_HEIGHT_MM", 0) or 0) or None
    if width is None:
        width = _size_from_resolution(x_info, x_info.max - x_info.min)
    if height is None:
        height = _size_from_resolution(y_info, y_info.max - y_info.min)
    if width is None:
        print(
            f"{PROGRAM}: no size hint for {dev.path}; assuming 100 mm wide",
            file=sys.stderr,
        )
        width = 100.0
    if height is None:
        print(
            f"{PROGRAM}: no size hint for {dev.path}; assuming 60 mm high",
            file=sys.stderr,
        )
        height = 60.0

    return Geometry(
        src_x_min=x_info.min,
        src_x_max=x_info.max,
        src_y_min=y_info.min,
        src_y_max=y_info.max,
        width_mm=width,
        height_mm=height,
        invert_x=args.invert_x,
        invert_y=args.invert_y,
        rotation=args.rotate,
    )


def source_max_slots(dev: InputDevice) -> int:
    info = _abs_info(dev, ecodes.ABS_MT_SLOT)
    if info is None:
        return 1
    return max(1, info.max + 1)


def source_touch_major(dev: InputDevice, disabled: bool):
    if disabled:
        return None
    info = _abs_info(dev, ecodes.ABS_MT_TOUCH_MAJOR)
    if info is None or info.max <= info.min:
        return None
    return info


def uinput_capabilities(geom: Geometry, max_slots: int, major_info):
    axes = [
        (ecodes.ABS_X, AbsInfo(0, 0, geom.virtual_x_max, 0, 0, geom.resolution)),
        (ecodes.ABS_Y, AbsInfo(0, 0, geom.virtual_y_max, 0, 0, geom.resolution)),
        (ecodes.ABS_MT_SLOT, AbsInfo(0, 0, max_slots - 1, 0, 0, 0)),
        (ecodes.ABS_MT_TRACKING_ID, AbsInfo(0, -1, 65535, 0, 0, 0)),
        (
            ecodes.ABS_MT_POSITION_X,
            AbsInfo(0, 0, geom.virtual_x_max, 0, 0, geom.resolution),
        ),
        (
            ecodes.ABS_MT_POSITION_Y,
            AbsInfo(0, 0, geom.virtual_y_max, 0, 0, geom.resolution),
        ),
    ]
    if major_info is not None:
        axes.append((ecodes.ABS_MT_TOUCH_MAJOR, AbsInfo(0, 0, 255, 0, 0, 0)))
    return {
        ecodes.EV_KEY: [ecodes.BTN_TOUCH, *TOOL_CODES],
        ecodes.EV_ABS: axes,
    }


def create_uinput(geom: Geometry, max_slots: int, major_info) -> UInput:
    return UInput(
        uinput_capabilities(geom, max_slots, major_info),
        name=VIRTUAL_NAME,
        vendor=VIRTUAL_VENDOR,
        product=VIRTUAL_PRODUCT,
        version=VIRTUAL_VERSION,
        bustype=ecodes.BUS_VIRTUAL,
        input_props=[ecodes.INPUT_PROP_POINTER],
    )


class Bridge:
    """Translate MT-B events from a touchscreen to a virtual touchpad."""

    def __init__(
        self,
        ui,
        geom: Geometry,
        max_slots: int,
        major_info=None,
        debug: bool = False,
    ) -> None:
        self.ui = ui
        self.geom = geom
        self.max_slots = max_slots
        self.major_info = major_info
        self.debug = debug
        self.slot = 0
        self.active: dict[int, int] = {}
        self.released: set[int] = set()
        self.positions: dict[int, tuple[int, int]] = {}
        self.major: dict[int, int] = {}
        self.tool: Optional[int] = None
        self.btn_touch = 0
        self.last_abs: Optional[tuple[int, int]] = None
        self.dirty = False

    def _write(self, event_type: int, code: int, value: int) -> None:
        self.ui.write(event_type, code, value)
        self.dirty = True

    def _release_slot(self, slot: int) -> None:
        self._write(ecodes.EV_ABS, ecodes.ABS_MT_SLOT, slot)
        self._write(ecodes.EV_ABS, ecodes.ABS_MT_TRACKING_ID, -1)

    def _map_major(self, value: int) -> int:
        info = self.major_info
        if info is None:
            return 0
        span = max(1, info.max - info.min)
        return min(255, max(0, int(round((value - info.min) * 255 / span))))

    def feed(self, event) -> None:
        event_type = event.type
        code = event.code
        value = event.value

        if event_type == ecodes.EV_ABS:
            if code == ecodes.ABS_MT_SLOT:
                self.slot = value
            elif code == ecodes.ABS_MT_TRACKING_ID:
                if value >= 0:
                    self.active[self.slot] = value
                    self.released.discard(self.slot)
                else:
                    self.active.pop(self.slot, None)
                    self.released.add(self.slot)
                    self.positions.pop(self.slot, None)
                    self.major.pop(self.slot, None)
                self.dirty = True
            elif code in (ecodes.ABS_MT_POSITION_X, ecodes.ABS_MT_POSITION_Y):
                x, y = self.positions.get(self.slot, (0, 0))
                if code == ecodes.ABS_MT_POSITION_X:
                    x = value
                else:
                    y = value
                self.positions[self.slot] = (x, y)
                self.dirty = True
            elif code == ecodes.ABS_MT_TOUCH_MAJOR and self.major_info is not None:
                self.major[self.slot] = value
                self.dirty = True
        elif event_type == ecodes.EV_SYN and code == ecodes.SYN_REPORT:
            self.finish_frame()
        elif event_type == ecodes.EV_SYN and code == ecodes.SYN_DROPPED:
            self.reset()
        # BTN_TOUCH and all other source events are intentionally ignored:
        # the virtual touchpad produces its own tool/touch state.

    def finish_frame(self) -> None:
        if not self.dirty:
            return

        # Release contacts that ended since the previous frame.
        for slot in sorted(self.released):
            self._release_slot(slot)
        self.released.clear()

        # Rotation couples X and Y, so emit each active contact as a complete
        # slot after all source events for this frame have been collected.
        primary = None
        for slot in sorted(self.active):
            tid = self.active[slot]
            x, y = self.positions.get(slot, (0, 0))
            vx, vy = self.geom.map_point(x, y)
            if primary is None:
                primary = (vx, vy)
            self._write(ecodes.EV_ABS, ecodes.ABS_MT_SLOT, slot)
            self._write(ecodes.EV_ABS, ecodes.ABS_MT_TRACKING_ID, tid)
            self._write(ecodes.EV_ABS, ecodes.ABS_MT_POSITION_X, vx)
            self._write(ecodes.EV_ABS, ecodes.ABS_MT_POSITION_Y, vy)
            if self.major_info is not None and slot in self.major:
                self._write(
                    ecodes.EV_ABS,
                    ecodes.ABS_MT_TOUCH_MAJOR,
                    self._map_major(self.major[slot]),
                )

        count = len(self.active)
        tool = TOOL_BY_COUNT.get(count)
        if tool != self.tool:
            if self.tool is not None:
                self._write(ecodes.EV_KEY, self.tool, 0)
            if tool is not None:
                self._write(ecodes.EV_KEY, tool, 1)
            self.tool = tool

        touch = 1 if count else 0
        if touch != self.btn_touch:
            self._write(ecodes.EV_KEY, ecodes.BTN_TOUCH, touch)
            self.btn_touch = touch

        if count:
            virtual = primary
            if virtual != self.last_abs:
                self._write(ecodes.EV_ABS, ecodes.ABS_X, virtual[0])
                self._write(ecodes.EV_ABS, ecodes.ABS_Y, virtual[1])
                self.last_abs = virtual
        else:
            self.last_abs = None

        self.ui.syn()
        self.dirty = False

    def release_all(self) -> None:
        for slot in sorted(set(self.active) | self.released):
            self._release_slot(slot)
        self.active.clear()
        self.released.clear()
        self.positions.clear()
        self.major.clear()

        if self.tool is not None:
            self._write(ecodes.EV_KEY, self.tool, 0)
            self.tool = None
        if self.btn_touch:
            self._write(ecodes.EV_KEY, ecodes.BTN_TOUCH, 0)
            self.btn_touch = 0
        self.last_abs = None
        if self.dirty:
            self.ui.syn()
            self.dirty = False

    def reset(self) -> None:
        if self.debug:
            print(f"{PROGRAM}: SYN_DROPPED; releasing contacts", file=sys.stderr)
        self.release_all()


def has_multitouch(dev: InputDevice) -> bool:
    try:
        caps = dev.capabilities(absinfo=False)
    except OSError:
        return False
    abs_codes = set(caps.get(ecodes.EV_ABS, []))
    return {
        ecodes.ABS_MT_SLOT,
        ecodes.ABS_MT_TRACKING_ID,
        ecodes.ABS_MT_POSITION_X,
        ecodes.ABS_MT_POSITION_Y,
    }.issubset(abs_codes)


def _device_matches(dev: InputDevice, args: argparse.Namespace, explicit: bool) -> bool:
    if args.name is not None and dev.name != args.name:
        return False
    if args.vendor is not None and dev.info.vendor != args.vendor:
        return False
    if args.product is not None and dev.info.product != args.product:
        return False
    if not has_multitouch(dev):
        return False
    if not explicit:
        try:
            props = set(dev.input_props())
        except OSError:
            return False
        if ecodes.INPUT_PROP_DIRECT not in props:
            return False
    return True


def _device_path(argument: str) -> str:
    if argument.startswith("/"):
        return argument
    if argument.startswith("event") or argument.isdigit():
        return os.path.join("/dev/input", argument)
    return argument


def find_device(args: argparse.Namespace) -> Optional[InputDevice]:
    if args.device:
        path = _device_path(args.device)
        dev = InputDevice(path)
        if not _device_matches(dev, args, explicit=True):
            dev.close()
            raise RuntimeError(f"{path} does not look like an MT-B touchscreen")
        return dev

    for path in evdev.list_devices():
        try:
            dev = InputDevice(path)
        except (PermissionError, OSError):
            continue
        if _device_matches(dev, args, explicit=False):
            return dev
        dev.close()
    return None


def list_devices() -> int:
    found = False
    for path in sorted(glob.glob("/dev/input/event*")):
        try:
            dev = InputDevice(path)
        except (PermissionError, OSError) as exc:
            print(f"{path}: unavailable ({exc})")
            continue
        try:
            caps = dev.capabilities(absinfo=False)
            abs_codes = set(caps.get(ecodes.EV_ABS, []))
            props = set(dev.input_props())
            flags = []
            if ecodes.INPUT_PROP_DIRECT in props:
                flags.append("DIRECT")
            if ecodes.INPUT_PROP_POINTER in props:
                flags.append("POINTER")
            slots = "?"
            if ecodes.ABS_MT_SLOT in abs_codes:
                info = _abs_info(dev, ecodes.ABS_MT_SLOT)
                slots = str(info.max + 1) if info is not None else "?"
            kind = "touchscreen" if has_multitouch(dev) else "-"
            print(
                f"{path}  {dev.info.vendor:04x}:{dev.info.product:04x}  "
                f"{dev.name!r}  {kind}  mt_slots={slots}  props={','.join(flags) or '-'}"
            )
            found = True
        finally:
            dev.close()
    if not found:
        print("No accessible input devices. Check the udev rule / permissions.")
    return 0


def run_device(dev: InputDevice, args: argparse.Namespace, stop: threading.Event) -> None:
    geom = geometry_from_device(dev, args)
    max_slots = source_max_slots(dev)
    major_info = source_touch_major(dev, args.no_touch_major)
    if args.debug:
        print(
            f"{PROGRAM}: {dev.path} {dev.name!r}: "
            f"{geom.src_x_max - geom.src_x_min + 1}x"
            f"{geom.src_y_max - geom.src_y_min + 1} -> "
            f"{geom.virtual_x_max + 1}x{geom.virtual_y_max + 1} "
            f"({geom.width_mm:.1f}x{geom.height_mm:.1f} mm, "
            f"rotate={geom.rotation:g} deg, "
            f"{max_slots} slots, touch_major={major_info is not None})",
            file=sys.stderr,
        )

    ui = create_uinput(geom, max_slots, major_info)
    bridge = Bridge(ui, geom, max_slots, major_info, debug=args.debug)
    grabbed = False
    try:
        dev.grab()
        grabbed = True
        while not stop.is_set():
            try:
                ready, _, _ = select.select([dev.fd], [], [], 0.25)
            except InterruptedError:
                continue
            if not ready:
                continue
            for event in dev.read():
                bridge.feed(event)
    finally:
        if grabbed:
            try:
                bridge.release_all()
            except OSError:
                pass
            try:
                dev.ungrab()
            except OSError:
                pass
        ui.close()


def parse_args(argv: Optional[Iterable[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog=PROGRAM,
        description="Expose an MT-B touchscreen as a native libinput touchpad.",
    )
    parser.add_argument(
        "-d",
        "--device",
        help="input event device (default: auto-detect a DIRECT MT-B touchscreen)",
    )
    parser.add_argument("--name", help="match the exact input device name")
    parser.add_argument(
        "--vendor", type=lambda value: int(value, 0), help="match USB/HID vendor id"
    )
    parser.add_argument(
        "--product", type=lambda value: int(value, 0), help="match USB/HID product id"
    )
    parser.add_argument(
        "--width-mm", type=float, help="override the active-area width in mm"
    )
    parser.add_argument(
        "--height-mm", type=float, help="override the active-area height in mm"
    )
    parser.add_argument("--invert-x", action="store_true", help="invert the X axis")
    parser.add_argument("--invert-y", action="store_true", help="invert the Y axis")
    parser.add_argument(
        "--rotate",
        type=float,
        default=0.0,
        metavar="DEG",
        help="rotate the touchpad mapping clockwise by DEG degrees "
        "(90/180/270 are exact; other angles use the bounding box)",
    )
    parser.add_argument(
        "--no-touch-major",
        action="store_true",
        help="do not forward ABS_MT_TOUCH_MAJOR (touch size/palm hint)",
    )
    parser.add_argument("--debug", action="store_true", help="verbose diagnostics")
    parser.add_argument(
        "--list", action="store_true", help="list input devices and exit"
    )
    parser.add_argument("--version", action="version", version=f"{PROGRAM} {VERSION}")
    return parser.parse_args(argv)


def main(argv: Optional[Iterable[str]] = None) -> int:
    args = parse_args(argv)
    if args.list:
        return list_devices()

    stop = threading.Event()

    def handle_signal(signum, frame) -> None:  # noqa: ARG001
        stop.set()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    warned = False
    while not stop.is_set():
        dev: Optional[InputDevice] = None
        try:
            dev = find_device(args)
            if dev is None:
                if not warned:
                    print(
                        f"{PROGRAM}: no accessible DIRECT MT-B touchscreen found; "
                        "check the udev rule or use --device",
                        file=sys.stderr,
                    )
                    warned = True
                stop.wait(1.0)
                continue
            warned = False
            run_device(dev, args, stop)
        except KeyboardInterrupt:
            stop.set()
        except (OSError, RuntimeError) as exc:
            if not stop.is_set():
                print(f"{PROGRAM}: {exc}", file=sys.stderr)
                stop.wait(1.0)
        finally:
            if dev is not None:
                dev.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
