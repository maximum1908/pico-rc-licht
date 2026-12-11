"""Proportional brake brightness, editable limits and migration of saved settings."""
import json
from pathlib import Path
import sys
import tempfile
import os
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'pico'
sys.path.insert(0, str(ROOT))
from core import Controller
from menu import PAGES, setting_change, display_value
import settings

BLACK = (0, 0, 0)
AMBER = (255, 160, 0)


class BrakeRampTests(unittest.TestCase):
    def setUp(self):
        self.c = json.loads((ROOT / 'config.json').read_text())
        self.c.update(startup_show=0, kitt_level=0, brake_level=200, brake_full_pct=60)
        self.ctrl = Controller()
        self.ch = [992] * 16
        self.ch[6] = self.ch[8] = 172
        for t in (0, 100, 200, 300):
            self.frame(t)

    def frame(self, now, throttle=992, front=172, steer=992):
        self.ch[0], self.ch[1], self.ch[6] = throttle, steer, front
        self.ctrl.receive('lq', 100, now, self.c)
        self.ctrl.receive('rc', self.ch[:], now, self.c)
        return self.ctrl.lights(now, self.c)

    def test_default_thirty_percent_is_half_and_sixty_is_first_full_brightness(self):
        for t, raw, level in ((320, 992, 0), (340, 910, 0), (360, 828, 66),
                              (380, 746, 100), (400, 582, 166), (420, 501, 199),
                              (440, 500, 200), (460, 172, 200), (480, 746, 100)):
            p = self.frame(t, raw)
            self.assertEqual(p[1:], [[(level, 0, 0)] * 41, [BLACK] * 8 + [(level, 0, 0)] * 9 + [BLACK] * 8])
        self.assertEqual(self.frame(500)[1:], [[BLACK] * 41, [BLACK] * 25])

    def test_adjusted_full_point_and_maximum_apply_immediately(self):
        self.c.update(brake_full_pct=80, brake_level=240)
        self.assertEqual(self.frame(320, 664)[2], [BLACK] * 8 + [(120, 0, 0)] * 9 + [BLACK] * 8)  # 40% brake.
        self.assertEqual(self.frame(340, 336)[2], [BLACK] * 8 + [(240, 0, 0)] * 9 + [BLACK] * 8)  # 80% brake.
        self.c.update(brake_full_pct=40, brake_level=120)
        self.assertEqual(self.frame(360, 664)[2], [BLACK] * 8 + [(120, 0, 0)] * 9 + [BLACK] * 8)
        self.assertEqual(self.ctrl.armed, [True, True])
        self.c['brake_level'] = 0
        self.assertEqual(self.frame(380, 172)[1:], [[BLACK] * 41, [BLACK] * 25])

    def test_inverted_direction_and_custom_neutral_use_calibrated_brake_percent(self):
        self.c.update(brake_direction=1, brake_center=1011)
        self.assertEqual(self.frame(320, 1251)[2], [BLACK] * 8 + [(100, 0, 0)] * 9 + [BLACK] * 8)  # 30% of 800.
        self.assertEqual(self.frame(340, 1491)[2], [BLACK] * 8 + [(200, 0, 0)] * 9 + [BLACK] * 8)  # 60% of 800.
        self.assertEqual(self.frame(360, 1011)[2], [BLACK] * 25)
        self.assertEqual(self.frame(380, 172)[2], [BLACK] * 25)

    def test_brake_brightness_never_decreases_with_increasing_brake(self):
        for front in (172, 992, 1811):
            self.setUp()
            before = [0] * 66
            for step in range(21):
                p = self.frame(320 + 20 * step, 992 - step * 41, front)
                red = [pixel[0] for band in p[1:] for pixel in band]
                self.assertTrue(all(a <= b <= 200 for a, b in zip(before, red)))
                before = red
            self.assertEqual(before, [200] * 41 + [0] * 8 + [200] * 9 + [0] * 8)

    def test_tail_light_is_not_darkened_by_weak_or_disabled_brake_light(self):
        self.c.update(brake_level=100, rear_tail_level=80)
        lower, upper = self.frame(320, 869, front=992)[1:]  # 15% brake: 25/255.
        self.assertEqual(lower, [(80, 0, 0)] * 6 + [(25, 0, 0)] * 29 + [(80, 0, 0)] * 6)
        self.assertEqual(upper, [BLACK] * 8 + [(25, 0, 0)] * 9 + [BLACK] * 8)
        self.c['brake_level'] = 0
        lower, upper = self.frame(340, 172, front=992)[1:]
        self.assertEqual(lower, [(80, 0, 0)] * 6 + [BLACK] * 29 + [(80, 0, 0)] * 6)
        self.assertEqual(upper, [BLACK] * 25)

    def test_orange_still_overlays_partial_brake_and_red_remains_in_blink_pause(self):
        for elapsed in range(0, 501, 20):
            p = self.frame(320 + elapsed, 746, steer=172)  # 30% -> half brightness.
            self.assertTrue(all(pixel in ((100, 0, 0), AMBER) for pixel in p[1]))
            self.assertTrue(all(pixel in (BLACK, AMBER) for pixel in p[2][:8]))
            self.assertEqual(p[2][8:], [(100, 0, 0)] * 9 + [BLACK] * 8)
            if 375 <= elapsed < 500:
                self.assertEqual(p[1:], [[(100, 0, 0)] * 41, [BLACK] * 8 + [(100, 0, 0)] * 9 + [BLACK] * 8])
        lost = self.ctrl.lights(1070, self.c)
        self.assertEqual(self.ctrl.hazard_reason, 'failsafe')
        self.assertFalse(any(pixel[0] and pixel[1:] == (0, 0) for band in lost[1:] for pixel in band))

    def test_display_pairs_maximum_and_full_brake_point_and_limits_remain_valid(self):
        items = {row[0]: row for _, rows in PAGES for row in rows if row[0]}
        page = next(rows for title, rows in PAGES if title == 'BREMSLICHT')
        self.assertEqual([row[0] for row in page], ['brake_level', 'brake_full_pct'])
        self.assertEqual(setting_change(items['brake_full_pct'], 1, self.c), {'brake_full_pct': 65})
        self.assertEqual(display_value('brake_full_pct', self.c), '60%')
        self.assertEqual(display_value('kitt_wait_ms', self.c), '2.0 s')
        self.assertEqual(setting_change(items['kitt_wait_ms'], 1, self.c), {'kitt_wait_ms': 2100})
        self.c.update(brake_threshold=59, brake_full_pct=60)
        self.assertEqual(setting_change(items['brake_threshold'], 1, self.c), {})
        self.assertEqual(setting_change(items['brake_full_pct'], -1, self.c), {})
        for invalid in (dict(self.c, brake_full_pct=59), dict(self.c, brake_full_pct=0),
                        dict(self.c, brake_full_pct=101), dict(self.c, kitt_wait_ms=-1),
                        dict(self.c, kitt_wait_ms=10001)):
            with self.assertRaises(ValueError):
                settings.validate(invalid)

    def test_legacy_preferences_get_defaults_and_round_trip_without_loss(self):
        old = {k: v for k, v in self.c.items() if k not in ('kitt_wait_ms', 'brake_full_pct')}
        old.update(front_max=35, roof_max=60, kitt_level=51, kitt_period=1900)
        upgraded = settings.migrate(old)
        self.assertEqual(upgraded, dict(old, kitt_wait_ms=2000, brake_full_pct=60))
        high = settings.migrate(dict(old, brake_threshold=90))
        self.assertEqual(high['brake_threshold'], 90)
        self.assertEqual(high['brake_full_pct'], 95)
        upgraded.update(kitt_wait_ms=3500, brake_full_pct=75, brake_level=128)
        previous = os.getcwd()
        with tempfile.TemporaryDirectory() as folder:
            try:
                os.chdir(folder)
                settings.save(upgraded)
                self.assertEqual(settings.load(), upgraded)
                self.assertFalse(settings.LOAD_ERROR)
            finally:
                os.chdir(previous)


if __name__ == '__main__':
    unittest.main()
