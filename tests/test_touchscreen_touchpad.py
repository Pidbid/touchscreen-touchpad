import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import evdev
from evdev import AbsInfo, ecodes

import touchscreen_touchpad as bridge_module
from touchscreen_touchpad import Bridge, Geometry, uinput_capabilities


def event(event_type, code, value):
    return SimpleNamespace(type=event_type, code=code, value=value)


class FakeUI:
    def __init__(self):
        self.events = []
        self.closed = False

    def write(self, event_type, code, value):
        self.events.append((event_type, code, value))

    def syn(self):
        self.events.append((ecodes.EV_SYN, ecodes.SYN_REPORT, 0))

    def close(self):
        self.closed = True


class GeometryTests(unittest.TestCase):
    def setUp(self):
        self.geom = Geometry(0, 4095, 0, 4095, 215.0, 136.0)

    def test_virtual_range_matches_physical_size(self):
        self.assertEqual(self.geom.virtual_x_max, 2149)
        self.assertEqual(self.geom.virtual_y_max, 1359)

    def test_endpoints_and_midpoint(self):
        self.assertEqual(self.geom.to_virtual_x(0), 0)
        self.assertEqual(self.geom.to_virtual_x(4095), 2149)
        self.assertEqual(self.geom.to_virtual_x(2048), 1075)
        self.assertEqual(self.geom.to_virtual_y(0), 0)
        self.assertEqual(self.geom.to_virtual_y(4095), 1359)

    def test_inversion(self):
        geom = Geometry(0, 100, 0, 100, 50.0, 50.0, invert_x=True, invert_y=True)
        self.assertEqual(geom.to_virtual_x(0), geom.virtual_x_max)
        self.assertEqual(geom.to_virtual_x(100), 0)
        self.assertEqual(geom.to_virtual_y(0), geom.virtual_y_max)
        self.assertEqual(geom.to_virtual_y(100), 0)

    def test_invalid_geometry(self):
        with self.assertRaises(ValueError):
            Geometry(0, 0, 0, 10, 10.0, 10.0)
        with self.assertRaises(ValueError):
            Geometry(0, 10, 0, 10, 0.0, 10.0)


class CapabilityTests(unittest.TestCase):
    def setUp(self):
        self.geom = Geometry(0, 4095, 0, 4095, 215.0, 136.0)

    def test_capabilities_are_touchpad_shaped(self):
        caps = uinput_capabilities(self.geom, 5, None)
        key_codes = set(caps[ecodes.EV_KEY])
        abs_codes = {code for code, _ in caps[ecodes.EV_ABS]}

        self.assertIn(ecodes.BTN_TOUCH, key_codes)
        self.assertIn(ecodes.BTN_TOOL_FINGER, key_codes)
        self.assertIn(ecodes.BTN_TOOL_DOUBLETAP, key_codes)
        self.assertIn(ecodes.ABS_X, abs_codes)
        self.assertIn(ecodes.ABS_Y, abs_codes)
        self.assertIn(ecodes.ABS_MT_SLOT, abs_codes)
        self.assertIn(ecodes.ABS_MT_TRACKING_ID, abs_codes)
        self.assertIn(ecodes.ABS_MT_POSITION_X, abs_codes)
        self.assertIn(ecodes.ABS_MT_POSITION_Y, abs_codes)

    def test_tracking_id_allows_release_value(self):
        caps = uinput_capabilities(self.geom, 5, None)
        info = dict(caps[ecodes.EV_ABS])[ecodes.ABS_MT_TRACKING_ID]
        self.assertEqual(info.min, -1)
        self.assertGreaterEqual(info.max, 65535)

    def test_optional_touch_major(self):
        major = AbsInfo(0, 0, 100, 0, 0, 0)
        caps = uinput_capabilities(self.geom, 5, major)
        abs_codes = {code for code, _ in caps[ecodes.EV_ABS]}
        self.assertIn(ecodes.ABS_MT_TOUCH_MAJOR, abs_codes)

    def test_create_uinput_declares_pointer_property(self):
        captured = {}

        class FakeUInput:
            def __init__(self, caps, **kwargs):
                captured["caps"] = caps
                captured["kwargs"] = kwargs

        with mock.patch.object(bridge_module, "UInput", FakeUInput):
            bridge_module.create_uinput(self.geom, 5, None)

        self.assertEqual(
            captured["kwargs"]["input_props"], [ecodes.INPUT_PROP_POINTER]
        )
        self.assertEqual(captured["kwargs"]["bustype"], ecodes.BUS_VIRTUAL)
        self.assertEqual(captured["kwargs"]["name"], "Touchscreen Touchpad")


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.geom = Geometry(0, 4095, 0, 4095, 215.0, 136.0)
        self.ui = FakeUI()
        self.bridge = Bridge(self.ui, self.geom, max_slots=5)

    def feed(self, event_type, code, value):
        self.bridge.feed(event(event_type, code, value))

    def test_single_contact_frame(self):
        self.feed(ecodes.EV_ABS, ecodes.ABS_MT_SLOT, 0)
        self.feed(ecodes.EV_ABS, ecodes.ABS_MT_TRACKING_ID, 10)
        self.feed(ecodes.EV_ABS, ecodes.ABS_MT_POSITION_X, 0)
        self.feed(ecodes.EV_ABS, ecodes.ABS_MT_POSITION_Y, 0)
        self.feed(ecodes.EV_SYN, ecodes.SYN_REPORT, 0)

        self.assertIn((ecodes.EV_KEY, ecodes.BTN_TOOL_FINGER, 1), self.ui.events)
        self.assertIn((ecodes.EV_KEY, ecodes.BTN_TOUCH, 1), self.ui.events)
        self.assertIn((ecodes.EV_ABS, ecodes.ABS_X, 0), self.ui.events)
        self.assertIn((ecodes.EV_ABS, ecodes.ABS_Y, 0), self.ui.events)
        self.assertIn(
            (ecodes.EV_SYN, ecodes.SYN_REPORT, 0), self.ui.events
        )

    def test_two_contacts_switch_tool_bits(self):
        self.feed(ecodes.EV_ABS, ecodes.ABS_MT_SLOT, 0)
        self.feed(ecodes.EV_ABS, ecodes.ABS_MT_TRACKING_ID, 10)
        self.feed(ecodes.EV_ABS, ecodes.ABS_MT_POSITION_X, 0)
        self.feed(ecodes.EV_ABS, ecodes.ABS_MT_POSITION_Y, 0)
        self.feed(ecodes.EV_SYN, ecodes.SYN_REPORT, 0)

        self.ui.events.clear()
        self.feed(ecodes.EV_ABS, ecodes.ABS_MT_SLOT, 1)
        self.feed(ecodes.EV_ABS, ecodes.ABS_MT_TRACKING_ID, 11)
        self.feed(ecodes.EV_ABS, ecodes.ABS_MT_POSITION_X, 4095)
        self.feed(ecodes.EV_ABS, ecodes.ABS_MT_POSITION_Y, 4095)
        self.feed(ecodes.EV_SYN, ecodes.SYN_REPORT, 0)

        self.assertIn((ecodes.EV_KEY, ecodes.BTN_TOOL_FINGER, 0), self.ui.events)
        self.assertIn(
            (ecodes.EV_KEY, ecodes.BTN_TOOL_DOUBLETAP, 1), self.ui.events
        )

    def test_release_all_contacts(self):
        self.feed(ecodes.EV_ABS, ecodes.ABS_MT_SLOT, 0)
        self.feed(ecodes.EV_ABS, ecodes.ABS_MT_TRACKING_ID, 10)
        self.feed(ecodes.EV_SYN, ecodes.SYN_REPORT, 0)
        self.feed(ecodes.EV_ABS, ecodes.ABS_MT_TRACKING_ID, -1)
        self.feed(ecodes.EV_SYN, ecodes.SYN_REPORT, 0)

        self.assertIn((ecodes.EV_KEY, ecodes.BTN_TOOL_FINGER, 0), self.ui.events)
        self.assertIn((ecodes.EV_KEY, ecodes.BTN_TOUCH, 0), self.ui.events)

    def test_release_all_on_exit(self):
        self.feed(ecodes.EV_ABS, ecodes.ABS_MT_SLOT, 0)
        self.feed(ecodes.EV_ABS, ecodes.ABS_MT_TRACKING_ID, 10)
        self.feed(ecodes.EV_SYN, ecodes.SYN_REPORT, 0)

        self.ui.events.clear()
        self.bridge.release_all()
        self.assertIn(
            (ecodes.EV_ABS, ecodes.ABS_MT_TRACKING_ID, -1), self.ui.events
        )
        self.assertIn((ecodes.EV_KEY, ecodes.BTN_TOUCH, 0), self.ui.events)

    def test_syn_dropped_releases(self):
        self.feed(ecodes.EV_ABS, ecodes.ABS_MT_SLOT, 0)
        self.feed(ecodes.EV_ABS, ecodes.ABS_MT_TRACKING_ID, 10)
        self.feed(ecodes.EV_SYN, ecodes.SYN_REPORT, 0)

        self.ui.events.clear()
        self.feed(ecodes.EV_SYN, ecodes.SYN_DROPPED, 0)
        self.assertIn(
            (ecodes.EV_ABS, ecodes.ABS_MT_TRACKING_ID, -1), self.ui.events
        )
        self.assertIn((ecodes.EV_KEY, ecodes.BTN_TOUCH, 0), self.ui.events)

    def test_touch_major_scaled(self):
        info = AbsInfo(0, 0, 100, 0, 0, 0)
        bridge = Bridge(self.ui, self.geom, max_slots=5, major_info=info)
        bridge.feed(event(ecodes.EV_ABS, ecodes.ABS_MT_SLOT, 0))
        bridge.feed(event(ecodes.EV_ABS, ecodes.ABS_MT_TRACKING_ID, 10))
        bridge.feed(event(ecodes.EV_ABS, ecodes.ABS_MT_TOUCH_MAJOR, 50))
        bridge.feed(event(ecodes.EV_SYN, ecodes.SYN_REPORT, 0))
        self.assertIn(
            (ecodes.EV_ABS, ecodes.ABS_MT_TOUCH_MAJOR, 128), self.ui.events
        )


if __name__ == "__main__":
    unittest.main()
