"""KITT waits for continuously neutral received throttle, including brief pulses."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'pico'
sys.path.insert(0, str(ROOT))
from core import Controller

BLACK = (0, 0, 0)


class KittIdleTests(unittest.TestCase):
    def setUp(self):
        self.c = json.loads((ROOT / 'config.json').read_text())
        self.c.update(startup_show=0, kitt_level=140, white_level=255, kitt_in_off=1)
        self.ctrl = Controller()
        self.ch = [992] * 16
        self.ch[6] = self.ch[8] = 172

    def frame(self, now, gas=992, front=172, render=True):
        self.ch[0], self.ch[6] = gas, front
        self.ctrl.receive('lq', 100, now, self.c)
        self.ctrl.receive('rc', self.ch[:], now, self.c)
        return self.ctrl.lights(now, self.c) if render else None

    def red(self, pixels):
        return [p for p in pixels[0][6:31] if p[0] and p[1:] == (0, 0)]

    def ready(self):
        for t in range(0, 2001, 100):
            p = self.frame(t)
        self.assertTrue(self.red(p))

    def test_boot_waits_full_two_seconds_and_daylight_is_available_during_wait(self):
        for front in (172, 992, 1811):
            self.setUp()
            for t in range(0, 2000, 100):
                p = self.frame(t, front=172 if t <= 300 else front)
                self.assertFalse(self.red(p))
                if t >= 400:
                    self.assertEqual(p[0], [(255,) * 3] * 37 if front != 172 else [BLACK] * 37)
            self.assertFalse(self.red(self.frame(1999, front=front)))
            p = self.frame(2000, front=front)
            self.assertEqual(len(self.red(p)), 4 if front == 172 else 2)
            self.assertEqual(self.ctrl.pwm(2000, self.c)[1] > 0, front == 1811)

    def test_either_throttle_direction_stops_immediately_and_restarts_wait(self):
        for gas in (1811, 172):
            self.setUp(); self.ready()
            self.assertFalse(self.red(self.frame(2010, gas)))
            for t in range(2100, 4100, 100):
                self.assertFalse(self.red(self.frame(t)))
            self.assertFalse(self.red(self.frame(4099)))
            self.assertTrue(self.red(self.frame(4100)))

    def test_short_pulse_between_led_renders_is_not_missed(self):
        for gas in (1811, 172):
            self.setUp(); self.ready()
            self.frame(2010, gas, render=False)
            self.frame(2011, render=False)
            self.assertFalse(self.red(self.ctrl.lights(2020, self.c)))
            for t in range(2100, 4001, 100):
                self.frame(t)
            self.assertFalse(self.red(self.frame(4010)))
            self.assertTrue(self.red(self.frame(4011)))

    def test_jitter_within_neutral_is_ignored_but_small_actual_brake_restarts_wait(self):
        for t in range(0, 2000, 100):
            self.assertFalse(self.red(self.frame(t, 1032 if t % 200 else 952)))
        self.assertTrue(self.red(self.frame(2000, 1032)))
        self.c.update(brake_threshold=1, brake_hysteresis=0)
        self.assertFalse(self.red(self.frame(2010, 975)))  # Only 2% brake, inside 5% neutral.
        for t in range(2100, 4100, 100):
            self.assertFalse(self.red(self.frame(t)))
        self.assertTrue(self.red(self.frame(4100)))

    def test_reconnect_requires_new_neutral_wait_but_no_off_acknowledgement(self):
        for loss in ('timeout', 'zero_lq', 'disconnect'):
            self.setUp(); self.ready()
            if loss == 'timeout':
                self.ctrl.lights(2250, self.c)
            elif loss == 'zero_lq':
                self.ctrl.receive('lq', 0, 2250, self.c)
            else:
                self.ctrl.disconnect()
            for t in range(2300, 4300, 100):
                self.assertFalse(self.red(self.frame(t)))
            self.assertFalse(self.red(self.frame(4299)))
            self.assertTrue(self.red(self.frame(4300)))
            self.ctrl.disconnect()
            for t in range(4400, 6400, 100):
                self.assertFalse(self.red(self.frame(t, front=1811)))
            self.assertTrue(self.red(self.frame(6400, front=1811)))
            self.assertTrue(self.ctrl.armed[1])
            self.assertGreater(self.ctrl.pwm(6400,self.c)[1],0)

    def test_ticks_wrap_and_inverted_calibrated_throttle(self):
        self.c.update(brake_center=1040, brake_direction=1)
        start = (1 << 30) - 1000
        for elapsed in range(0, 2000, 100):
            self.assertFalse(self.red(self.frame((start + elapsed) % (1 << 30), 1040)))
        self.assertFalse(self.red(self.frame(999, 1040)))
        self.assertTrue(self.red(self.frame(1000, 1040)))
        self.assertFalse(self.red(self.frame(1010, 172)))
        self.assertFalse(self.red(self.frame(1020, 1811)))
        for t in range(1100, 3100, 100):
            self.assertFalse(self.red(self.frame(t, 1040)))
        self.assertTrue(self.red(self.frame(3100, 1040)))

    def test_brightness_preview_and_daylight_switch_do_not_restart_neutral_wait(self):
        self.ready()
        self.c.update(kitt_level=200, front_max=45, roof_max=70)
        p = self.frame(2020, front=992)
        self.assertEqual(self.red(p), [(200, 0, 0)] * 2)
        self.assertEqual(self.ctrl.armed, [True, True])
        self.c['white_level'] = 0
        self.assertEqual(self.red(self.frame(2040, front=992)), [(200, 0, 0)] * 2)
        self.assertTrue(self.red(self.frame(2060)))
        self.c['kitt_in_off'] = 0
        self.assertFalse(self.red(self.frame(2080)))
        self.c['kitt_level'] = 0
        self.assertFalse(self.red(self.frame(2100, front=992)))

    def test_configured_wait_zero_short_and_ten_seconds(self):
        for delay in (0, 100, 3500, 10000):
            self.setUp()
            self.c['kitt_wait_ms'] = delay
            for t in (0, 100, 200, 300):
                self.frame(t)
            self.frame(320, 1811)
            p = self.frame(340)
            if delay == 0:
                self.assertTrue(self.red(p))
                continue
            self.assertFalse(self.red(p))
            for elapsed in range(100, delay, 100):
                self.assertFalse(self.red(self.frame(340 + elapsed)))
            self.assertFalse(self.red(self.frame(340 + delay - 1)))
            self.assertTrue(self.red(self.frame(340 + delay)))

    def test_live_wait_edit_uses_elapsed_neutral_time_without_rearming(self):
        self.ready()
        self.c['kitt_wait_ms'] = 3000
        self.assertFalse(self.red(self.frame(2020)))
        for t in range(2100, 3000, 100):
            self.assertFalse(self.red(self.frame(t)))
        self.assertTrue(self.red(self.frame(3000)))
        self.c['kitt_wait_ms'] = 10000
        self.assertFalse(self.red(self.frame(3020)))
        self.c['kitt_wait_ms'] = 1000
        self.assertTrue(self.red(self.frame(3040)))
        self.assertEqual(self.ctrl.armed, [True, True])
        # A long neutral interval is capped safely; raising the delay still
        # uses time already spent neutral instead of a fresh wait.
        for t in range(3100, 65101, 100):
            self.frame(t)
        self.c['kitt_wait_ms'] = 10000
        self.assertTrue(self.red(self.frame(65120)))


if __name__ == '__main__':
    unittest.main()
