import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'pico'
sys.path.insert(0, str(ROOT))
from core import Controller, PoliceGesture, Parser, police_pixels, crc8, BLACK, POLICE_CYCLES
from menu import PAGES, Menu, display_value
import settings


class PoliceTests(unittest.TestCase):
    def test_police_turn_runtime_regression(self):
        from police_turn_regression import run
        self.assertEqual(run(), 2400)

    def setUp(self):
        self.config = json.loads((ROOT / 'config.json').read_text())
        self.config['startup_show'] = 0
        self.ctrl = Controller()
        self.ch = [992] * 16
        self.ch[6] = self.ch[8] = 172
        self.now = 0

    def frame(self, raw=None, duration=100):
        if raw is not None:
            self.ch[6] = raw
        for _ in range(duration // 20):
            self.ctrl.receive('lq', 100, self.now, self.config)
            self.ctrl.receive('rc', self.ch[:], self.now, self.config)
            pixels = self.ctrl.lights(self.now, self.config)
            self.now += 20
        return pixels

    def gesture(self):
        for raw in (172, 1811, 172, 1811, 172, 1811):
            self.frame(raw)

    def test_exact_three_moves_enable_and_repeat_disables_without_repeat_on_hold(self):
        for raw in (172, 1811, 172, 1811, 172):
            self.frame(raw)
            self.assertFalse(self.ctrl.police_active)
        self.frame(1811)
        self.assertTrue(self.ctrl.police_active)
        self.frame(duration=4000)
        self.assertTrue(self.ctrl.police_active)
        self.gesture()
        self.assertFalse(self.ctrl.police_active)

    def test_middle_passage_allowed_but_bounce_slow_and_boot_high_do_not_activate(self):
        self.frame(1811, 1000)
        self.assertFalse(self.ctrl.police_active)
        for _ in range(3):
            self.frame(172)
            self.frame(992, 40)
            self.frame(1811)
        self.assertTrue(self.ctrl.police_active)
        self.setUp()
        for _ in range(6):
            self.frame(172, 20); self.frame(1811, 20)
        self.assertFalse(self.ctrl.police_active)
        for _ in range(3):
            self.frame(172, 2000); self.frame(1811, 2000)
        self.assertFalse(self.ctrl.police_active)
        for _ in range(3):
            self.frame(172); self.frame(992, 900); self.frame(1811)
        self.assertFalse(self.ctrl.police_active)

    def test_loss_and_invalid_switch_disarm_and_partial_sequence_is_discarded(self):
        self.gesture(); self.assertTrue(self.ctrl.police_active)
        self.ctrl.lights(self.now + 250, self.config)
        self.assertFalse(self.ctrl.police_active)
        self.now += 300
        self.frame(1811)
        self.assertFalse(self.ctrl.police_active)
        self.gesture(); self.assertTrue(self.ctrl.police_active)
        self.frame(600)
        self.assertFalse(self.ctrl.police_active)

    def test_pwm_never_depends_on_police_or_flash_phase(self):
        self.gesture()
        for roof in (172, 992, 1811):
            self.ch[8] = roof
            for front in (172, 992, 1811):
                for _ in range(20):
                    self.frame(front)
                    self.ctrl.police_active = True
                    with_police = self.ctrl.pwm(self.now - 20, self.config)
                    self.ctrl.police_active = False
                    self.assertEqual(with_police, self.ctrl.pwm(self.now - 20, self.config))
                    self.ctrl.police_active = True

    def test_us_and_at_colors_pulse_counts_all_leds_and_front_mapping(self):
        for pattern, colors, pulse_count in ((0, {(n,0,0) for n in range(256)} | {(0,0,n) for n in range(256)} | {(180,180,180)}, 3),
                                               (1, {(0,0,255)}, 2)):
            self.config.update(police_pattern=pattern, police_period=1000, front_reversed=0)
            seen = [set(), set(), set()]
            for t in range(0, 8000, 20):
                pixels = police_pixels(t, self.config)
                self.assertEqual(list(map(len, pixels)), [37, 41, 25])
                for band, values in enumerate(pixels):
                    self.assertTrue(set(values) <= colors | {BLACK})
                    seen[band].update(i for i, color in enumerate(values) if color != BLACK)
            self.assertEqual(list(map(len, seen)), [37, 41, 25])
            on=[police_pixels(t,self.config)[0][0]!=BLACK for t in range(500)]
            self.assertEqual(sum(v and (i==0 or not on[i-1]) for i,v in enumerate(on)),pulse_count)
            normal = police_pixels(0, self.config)
            self.config['front_reversed'] = 1
            reversed_front = police_pixels(0, self.config)
            self.assertEqual(reversed_front[0], normal[0][::-1])
            self.assertEqual(reversed_front[1:], normal[1:])

    def test_coherent_modules_white_only_at_front_and_exact_repeat(self):
        self.config['front_reversed']=0
        for pattern in (0,1):
            self.config['police_pattern']=pattern
            for period in (600,1000,2000):
                self.config['police_period']=period
                for t in range(0,period*POLICE_CYCLES,20):
                    bands=police_pixels(t,self.config)
                    # Vertical rear segments are complete warning heads.
                    self.assertEqual(len(set(bands[1][:6])),1)
                    self.assertEqual(len(set(bands[1][-6:])),1)
                    for bi,band in enumerate(bands):
                        for i,(r,g,b) in enumerate(band):
                            if g:
                                self.assertEqual((pattern,bi),(0,0))
                                self.assertIn(i,(17,18,19))
                            if not pattern and i<len(band)//2 and not g:self.assertEqual(b,0)
                            if not pattern and i>len(band)//2 and not g:self.assertEqual(r,0)
                    self.assertEqual(bands,police_pixels(t+period*POLICE_CYCLES,self.config))
        self.config.update(police_pattern=0,police_period=1000)
        cross=police_pixels(0,self.config)
        self.assertEqual(cross[0][0],(255,0,0))
        self.assertEqual(cross[2][-1],(0,0,255))
        self.assertEqual(cross[2][0],BLACK)

    def test_daylight_and_tail_are_retained_only_between_warning_pulses(self):
        for pattern in (0,1):
            self.config.update(police_pattern=pattern,front_reversed=0)
            found_white=found_tail=False
            for t in range(0,8000,20):
                dark=police_pixels(t,self.config)
                lit=police_pixels(t,self.config,True,100)
                for bi,(before,after) in enumerate(zip(dark,lit)):
                    for i,(a,b) in enumerate(zip(before,after)):
                        if a!=BLACK:self.assertEqual(a,b)
                        elif a!=b:
                            if bi==0:
                                self.assertIn(i,range(15,22));self.assertEqual(b,(28,28,28));found_white=True
                            else:
                                self.assertEqual(bi,1);self.assertTrue(i<6 or i>=35)
                                self.assertEqual(b,(24,0,0));found_tail=True
            self.assertTrue(found_white and found_tail)
        self.config['rear_tail_level']=0
        zero=police_pixels(400,self.config,True,0)
        self.assertEqual(zero,police_pixels(400,self.config))

    def test_controller_has_eight_cycle_period_and_normal_mode_is_unchanged(self):
        self.gesture()
        self.ctrl.police_at=1000;self.ctrl.police_phase=7990
        self.ctrl.rc_at=1000;self.ctrl.lq_at=1000
        self.now=1020
        self.frame(1811,20)
        self.assertEqual(self.ctrl.police_phase,10)
        self.ctrl.police_active=False
        other=Controller();other.startup_done=True
        for now in (2000,2020,2040):
            for ctrl in (other,self.ctrl):
                ctrl.receive('lq',100,now,self.config);ctrl.receive('rc',self.ch[:],now,self.config)
                ctrl.kitt_at=None;ctrl.kitt_phase=0;ctrl.kitt_ready=False
            self.assertEqual(other.lights(now,self.config),self.ctrl.lights(now,self.config))

    def test_brake_turn_and_hazards_keep_their_outputs(self):
        self.gesture()
        self.ch[0], self.ch[1] = 746, 172
        active = self.frame()
        self.ctrl.police_active = False
        normal = self.ctrl.lights(self.now - 20, self.config)
        self.assertEqual(active[1], normal[1])
        self.assertEqual(active[2][8:17], normal[2][8:17])
        self.assertEqual(active[2][:8], normal[2][:8])
        self.assertEqual(active[0][31:], normal[0][31:])
        self.ctrl.police_active = True
        self.ch[0] = 1811; self.frame()
        self.ch[0] = 172; hazards = self.frame()
        self.assertEqual(self.ctrl.hazard_reason, 'emergency_brake')
        self.ctrl.police_active = False
        self.assertEqual(hazards, self.ctrl.lights(self.now - 20, self.config))

    def test_display_defaults_migration_and_tick_wrap(self):
        old = {k:v for k,v in self.config.items() if not k.startswith('police_')}
        self.assertEqual(settings.migrate(old), dict(old, police_pattern=0, police_period=1000))
        menu = Menu(); menu.page = next(i for i,(title,_) in enumerate(PAGES) if title=='POLIZEI')
        self.assertEqual(menu.adjust(0,1,self.config), {'police_pattern':1})
        self.assertEqual(menu.adjust(1,-1,self.config), {'police_period':900})
        self.assertEqual(display_value('police_pattern',self.config),'USA')
        gesture = PoliceGesture(); toggles=[]; now=(1<<30)-300
        for pos in (0,2,0,2,0,2):
            for dt in (0,20,40,60,80):
                if gesture.feed(pos,(now+dt) % (1<<30)):toggles.append(pos)
            now+=100
        self.assertEqual(toggles,[2])

    def test_rp1_parser_diagnostics_do_not_accept_bad_checksums(self):
        p=Parser(); payload=bytes((0x16,))+bytes(22)
        frame=bytes((0xC8,24))+payload+bytes((crc8(payload),))
        broken=frame[:-1]+bytes((frame[-1]^255,))
        self.assertEqual(p.feed(broken,0),[])
        self.assertEqual(p.crc_errors,1)
        self.assertEqual(len(p.feed(frame,100)),1)
        self.assertEqual(p.rc_frames,1)
        self.assertEqual(p.bytes_received,len(frame)*2)


if __name__=='__main__':unittest.main()
