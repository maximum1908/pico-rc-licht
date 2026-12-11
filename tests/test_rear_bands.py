"""Physical 6+29+6 / 8+9+8 wiring, grouped sweep, priorities and persistence."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / 'pico'
sys.path.insert(0, str(ROOT))
from core import Controller
from menu import PAGES, display_value, setting_change
import settings

BLACK = (0, 0, 0)
AMBER = (255, 160, 0)


class RearBandTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ROOT / 'config.json').read_text())
        self.cfg['startup_show'] = 0
        self.control = Controller()
        self.channels = [992] * 16
        self.channels[6] = self.channels[8] = 172

    def frame(self, now, steer=992, throttle=992, front=172):
        self.channels[0], self.channels[1], self.channels[6] = throttle, steer, front
        self.control.receive('lq', 100, now)
        self.control.receive('rc', self.channels[:], now)
        return self.control.lights(now, self.cfg)

    def arm(self):
        for now in (0, 100, 200, 300):
            self.frame(now)

    def test_ch7_tail_only_on_lower_outer_sixes(self):
        self.arm()
        red = (self.cfg['rear_tail_level'], 0, 0)
        for now, front in ((320, 172), (340, 992), (360, 1811), (380, 172)):
            _, lower, upper = self.frame(now, front=front)
            self.assertEqual(lower, ([BLACK] * 41 if front == 172 else
                                     [red] * 6 + [BLACK] * 29 + [red] * 6))
            self.assertEqual(upper, [BLACK] * 25)

    def test_upper_nine_brake_leds_are_isolated_for_both_directions_and_every_phase(self):
        for reverse in (0, 1):
            for steer, active, inactive in ((172, slice(0, 8), slice(17, 25)),
                                            (1811, slice(17, 25), slice(0, 8))):
                for throttle, level in ((992, 0), (746, 100), (172, 200)):
                    self.setUp()
                    self.cfg.update(brake_level=200, brake_full_pct=60,
                                    upper_reverse_0=reverse, upper_reverse_1=reverse)
                    self.arm()
                    seen = set()
                    for elapsed in range(501):
                        upper = self.frame(320 + elapsed, steer=steer, throttle=throttle)[2]
                        self.assertEqual(len(upper), 25)
                        self.assertEqual(upper[8:17], [(level, 0, 0)] * 9)
                        self.assertEqual(upper[inactive], [BLACK] * 8)
                        self.assertTrue(all(pixel in (BLACK, AMBER) for pixel in upper[active]))
                        seen.update(i for i, pixel in enumerate(upper) if pixel == AMBER)
                        if 375 <= elapsed < 500:
                            self.assertEqual(upper[active], [BLACK] * 8)
                    self.assertEqual(seen, set(range(active.start, active.stop)))

    def test_every_normal_sweep_step_and_outer_six_switch_together(self):
        # LED 21 (index20) is shared by left/right. No opposite-side leakage.
        for steer, outer, horizontal, upper_side, front_side in (
                (172, list(range(6)), list(range(20, 5, -1)), list(range(8)), list(range(31, 37))),
                (1811, list(range(35, 41)), list(range(20, 35)), list(range(24, 16, -1)), list(range(5, -1, -1)))):
            for period in (300, 500, 2000):
                self.setUp(); self.arm(); self.cfg['blink_period'] = period
                # Sample the real clock for the whole cycle: one start, 16 steps,
                # hold fully lit, dark pause and clean restart. Fresh RC throughout.
                starts, finishes = [None] * 3, [None] * 3
                seen = []
                for elapsed in range(period):
                    bands = self.frame(320 + elapsed, steer=steer)
                    lit = [[i for i, pixel in enumerate(band) if pixel == AMBER] for band in bands]
                    for index, count in enumerate((6, 21, 8)):
                        if lit[index] and starts[index] is None:
                            starts[index] = elapsed
                        if len(lit[index]) == count and finishes[index] is None:
                            finishes[index] = elapsed
                    lower = bands[1]
                    self.assertEqual(len({lower[i] for i in outer}), 1)
                    self.assertTrue(set(lit[1]) <= set(horizontal + outer))
                    self.assertTrue(set(lit[2]) <= set(upper_side))
                    self.assertTrue(set(lit[0]) <= set(front_side))
                    pattern = tuple(lit[1])
                    if not seen or pattern != seen[-1]:
                        seen.append(pattern)
                    if all(lower[i] == AMBER for i in outer):
                        self.assertTrue(all(lower[i] == AMBER for i in horizontal))
                expected = [tuple(sorted(horizontal[:n])) for n in range(1, 16)]
                expected += [tuple(sorted(horizontal + outer)), ()]
                self.assertEqual(seen, expected)
                self.assertEqual(starts, [0, 0, 0])
                self.assertEqual(len(set(finishes)), 1)
                self.assertGreaterEqual(period * 3 // 4 - finishes[0], 50)
                restart = self.frame(320 + period, steer=steer)
                self.assertEqual([i for i, p in enumerate(restart[1]) if p == AMBER], [20])

    def test_tail_on_opposite_side_remains_red_through_sweep_and_pause(self):
        self.arm(); red = (self.cfg['rear_tail_level'], 0, 0)
        for steer, selected, other in ((172, range(21), range(35, 41)),
                                        (1811, range(20, 41), range(6))):
            self.setUp(); self.arm()
            for elapsed in range(0, 501, 10):
                _, lower, upper = self.frame(320 + elapsed, steer=steer, front=992)
                self.assertEqual([lower[i] for i in other], [red] * 6)
                self.assertTrue(all(lower[i] in (BLACK, AMBER) for i in selected))
                self.assertTrue(all(p in (BLACK, AMBER) for p in upper))
                if 375 <= elapsed < 500:
                    self.assertEqual([lower[i] for i in selected], [BLACK] * 21)
            _, lower, _ = self.frame(830, front=992)
            self.assertEqual(lower, [red] * 6 + [BLACK] * 29 + [red] * 6)

    def test_lower_indicator_over_red_and_upper_separate_brake_zone_even_with_ch7_off(self):
        for front in (172, 992, 1811):
            self.setUp(); self.arm()
            self.cfg['brake_level'] = 230
            for elapsed in range(0, 501, 10):
                bands = self.frame(320 + elapsed, steer=172, throttle=172, front=front)
                self.assertTrue(all(p in ((230,0,0),AMBER) for p in bands[1]))
                self.assertTrue(all(p in (BLACK,AMBER) for p in bands[2][:8]))
                self.assertEqual(bands[1][21:],[(230,0,0)]*20)
                self.assertEqual(bands[2][8:],[(230,0,0)]*9+[BLACK]*8)
                if 375 <= elapsed < 500:
                    self.assertEqual(bands[1:], [[(230,0,0)]*41,[BLACK] * 8 + [(230, 0, 0)] * 9 + [BLACK] * 8])
            # Releasing the brake restores the active indicator and rear tail.
            bands = self.frame(830, steer=172, front=front)
            self.assertIn(AMBER, bands[1]); self.assertIn(AMBER, bands[2])
            self.assertEqual(bands[1][35:], [(self.cfg['rear_tail_level'], 0, 0)] * 6
                             if front != 172 else [BLACK] * 6)

    def test_direction_change_restarts_at_centre_without_leaving_old_pixels(self):
        self.arm()
        self.frame(320, steer=172); self.frame(500, steer=172)
        self.frame(650, steer=172)
        bands = self.frame(670, steer=1811)
        self.assertEqual([i for i, p in enumerate(bands[1]) if p == AMBER], [20])
        self.assertEqual([i for i, p in enumerate(bands[2]) if p == AMBER], [24])
        self.assertEqual(bands[1][:20], [BLACK] * 20)
        self.assertEqual(bands[2][:8], [BLACK] * 8)

    def test_signal_loss_hazards_and_immediate_daylight_recovery(self):
        tail = [(self.cfg['rear_tail_level'],0,0)]*6 + [BLACK]*29 + [(self.cfg['rear_tail_level'],0,0)]*6
        self.assertEqual(self.frame(0, front=1811)[1:], [tail, [BLACK] * 25])
        self.arm(); self.frame(320, steer=1811, throttle=172, front=1811)
        lost=self.control.lights(570, self.cfg)
        self.assertEqual(self.control.hazard_reason,'failsafe')
        self.assertEqual([i for i,p in enumerate(lost[0]) if p==AMBER],[5,31])
        self.assertEqual([i for i,p in enumerate(lost[1]) if p==AMBER],[20])
        self.assertEqual([i for i,p in enumerate(lost[2]) if p==AMBER],[0,24])
        self.assertEqual(self.control.pwm(570,self.cfg),(65535*self.cfg['roof_max']*30//10000,0))
        self.assertEqual(lost[0][6:31],[(self.cfg['white_level'],)*3]*25)
        self.assertEqual(self.control.armed, [False, False])
        self.assertEqual(self.frame(580, front=1811)[1:], [tail, [BLACK] * 25])
        self.frame(600); self.frame(700); self.frame(800); self.frame(900)
        self.assertEqual(self.frame(920, front=992)[1][:6],
                         [(self.cfg['rear_tail_level'], 0, 0)] * 6)

    def test_optional_reverse_keeps_terminal_group_atomic_on_both_sides(self):
        for steer, key, outer, upper_first in ((172, 'reverse_2', range(6), 0),
                                              (1811, 'reverse_3', range(35, 41), 24)):
            self.setUp(); self.arm(); self.cfg[key] = 1
            bands = self.frame(320, steer=steer)
            self.assertEqual([i for i, p in enumerate(bands[1]) if p == AMBER], list(outer))
            self.assertEqual([i for i, p in enumerate(bands[2]) if p == AMBER], [upper_first])
            self.frame(500, steer=steer)
            bands = self.frame(650, steer=steer)
            self.assertEqual(sum(p == AMBER for p in bands[1]), 21)

    def test_previous_37_led_config_migrates_tail_default_and_display_five_percent_steps(self):
        previous = dict(self.cfg); del previous['rear_tail_level']
        previous.update(front_max=25, roof_max=60, white_level=255, brake_level=255)
        migrated = settings.migrate(previous)
        self.assertEqual(migrated, dict(previous, rear_tail_level=51))
        item = next(item for _, items in PAGES for item in items if item[0] == 'rear_tail_level')
        self.assertEqual(display_value('rear_tail_level', migrated), '20%')
        migrated.update(setting_change(item, 1, migrated))
        self.assertEqual(display_value('rear_tail_level', migrated), '25%')
        self.assertEqual(settings.migrate(migrated)['rear_tail_level'], 64)
        migrated.update(setting_change(item, -1, migrated))
        self.assertEqual(migrated['rear_tail_level'], 51)


if __name__ == '__main__':
    unittest.main()
