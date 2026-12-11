"""Welcome animation, bright-daylight KITT and safety/emergency hazards."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / 'pico'
sys.path.insert(0, str(ROOT))
from core import Controller, kitt_pixels
from menu import PAGES, setting_change, display_value
import settings

BLACK = (0, 0, 0)
AMBER = (255, 160, 0)


class EffectsTests(unittest.TestCase):
    def setUp(self):
        self.c = json.loads((ROOT / 'config.json').read_text())
        self.c['startup_show'] = 0
        self.ctrl = Controller()
        self.ch = [992] * 16
        self.ch[6] = self.ch[8] = 172

    def frame(self, now, gas=992, steer=992):
        self.ch[0], self.ch[1] = gas, steer
        self.ctrl.receive('lq', 100, now, self.c)
        self.ctrl.receive('rc', self.ch[:], now, self.c)
        return self.ctrl.lights(now, self.c)

    def test_kitt_restores_soft_peak_and_adds_only_one_red_led_with_daylight(self):
        for centre in range(25):
            dark = kitt_pixels(centre, 140, 0)
            self.assertEqual(dark.count((140, 0, 0)), 1)
            for i, pixel in enumerate(dark):
                d = abs(i - centre)
                self.assertEqual(pixel, (140 * (255, 140, 60, 20)[d] // 255, 0, 0)
                                 if d <= 3 else BLACK)
            for white in (0, 100, 255):
                p = kitt_pixels(centre, 140, white, True)
                indices = sorted((centre, centre + 1 if centre < 24 else centre - 1))
                self.assertEqual([i for i, rgb in enumerate(p) if rgb == (140, 0, 0)], indices)
                self.assertTrue(all(p[i] == (white,) * 3 for i in range(25) if i not in indices))
        self.assertEqual(kitt_pixels(12, 0, 255, True), [(255,255,255)]*25)

    def test_welcome_covers_all_103_leds_once_and_caps_pwm(self):
        self.c['startup_show'] = 1
        self.c['kitt_level'] = 0
        seen = [set(),set(),set()]
        for now in range(0, self.c['startup_duration_ms'], 10):
            p = self.frame(now)
            for duty, key in zip(self.ctrl.pwm(now,self.c), ('roof_max','front_max')):
                self.assertLessEqual(duty, 65535 * min(25,self.c[key]) // 100)
            self.assertEqual(list(map(len,p)),[37,41,25])
            for band,pixels in enumerate(p):
                for i,(r,g,b) in enumerate(pixels):
                    self.assertEqual(b,0)
                    if g:
                        self.assertLessEqual(r,g); seen[band].add(i)
            self.assertIsNotNone(self.ctrl.startup_at)
        self.assertEqual(list(map(len,seen)),[37,41,25])
        self.assertEqual(self.frame(7500),[[BLACK]*37,[BLACK]*41,[BLACK] * 25])
        self.assertIsNone(self.ctrl.startup_at)
        self.assertTrue(self.ctrl.startup_done)
        for now in (7600,7700,7800): self.frame(now)
        self.assertIsNone(self.ctrl.startup_at)

    def test_show_restores_current_switch_positions_after_finish(self):
        self.c['startup_show']=1
        self.ch[6]=self.ch[8]=1811
        for now in range(0, 7500, 20):
            self.frame(now)
            self.assertTrue(all(d <= 65535 * 25 // 100 for d in self.ctrl.pwm(now,self.c)))
        self.frame(7500)
        self.assertEqual(self.ctrl.pwm(7500,self.c),
                         tuple(65535*self.c[k]//100 for k in ('roof_max','front_max')))

    def test_show_aborts_for_driver_inputs_and_does_not_start_late(self):
        for gas,steer in ((1200,992),(172,992),(992,172)):
            self.setUp(); self.c['startup_show']=1
            self.frame(0); self.assertIsNotNone(self.ctrl.startup_at)
            self.frame(20,gas,steer); self.assertIsNone(self.ctrl.startup_at)
            self.frame(40); self.assertIsNone(self.ctrl.startup_at)
            self.setUp(); self.c['startup_show']=1
            self.frame(0,gas,steer); self.frame(20)
            self.assertTrue(self.ctrl.startup_done)
            self.assertIsNone(self.ctrl.startup_at)

    def test_signal_loss_and_uart_flush_never_replay_show(self):
        self.c['startup_show']=1
        self.frame(0); self.frame(100)
        p=self.ctrl.lights(350,self.c)
        self.assertEqual(self.ctrl.hazard_reason,'failsafe')
        self.assertIsNone(self.ctrl.startup_at)
        self.assertTrue(any(rgb==AMBER for band in p for rgb in band))
        self.frame(400); self.assertIsNone(self.ctrl.startup_at)
        self.ctrl.disconnect()
        self.assertTrue(self.ctrl.ever_valid)
        self.assertTrue(self.ctrl.startup_done)
        self.ctrl.lights(410,self.c)
        self.assertEqual(self.ctrl.hazard_reason,'failsafe')
        self.frame(420); self.assertIsNone(self.ctrl.startup_at)

    def test_disabling_show_then_enabling_does_not_trigger_it_live(self):
        self.ctrl.lights(0,self.c)
        self.c['startup_show']=1
        self.frame(20)
        self.assertIsNone(self.ctrl.startup_at)
        self.ctrl=Controller(); self.frame(40)
        self.assertIsNotNone(self.ctrl.startup_at)
        self.c['startup_show']=0; self.frame(60)
        self.assertIsNone(self.ctrl.startup_at)

    def test_failsafe_only_after_connection_continues_until_reception_returns(self):
        self.assertEqual(self.ctrl.lights(0,self.c),[[BLACK]*37,[BLACK]*41,[BLACK] * 25])
        self.frame(100)
        for now in range(350,6000,50):
            p=self.ctrl.lights(now,self.c)
            self.assertEqual(self.ctrl.hazard_reason,'failsafe')
            self.assertEqual(self.ctrl.pwm(now,self.c),(65535*self.c['roof_max']*30//10000,0))
            self.assertEqual(p[0][6:31],[(self.c['white_level'],)*3]*25)
            self.assertTrue(all(rgb in (BLACK,AMBER) for band in (p[0][:6]+p[0][31:],p[1],p[2]) for rgb in band))
            self.assertEqual(p[2][:8],p[2][17:][::-1])
            self.assertEqual(p[2][8:17],[BLACK]*9)
        self.ch[6]=self.ch[8]=1811
        self.frame(6000)
        self.assertEqual(self.ctrl.hazard_reason,'')
        self.assertEqual(self.ctrl.pwm(6000,self.c),tuple(65535*self.c[k]//100 for k in ('roof_max','front_max')))
        self.assertEqual(self.ctrl.armed,[True,True])

    def test_emergency_brake_holds_and_tail_lasts_exactly_half_second(self):
        self.frame(0,1811)
        p=self.frame(100,172)
        self.assertEqual(self.ctrl.hazard_reason,'emergency_brake')
        self.assertEqual([i for i,rgb in enumerate(p[0]) if rgb==AMBER],[5,31])
        self.assertEqual([i for i,rgb in enumerate(p[2]) if rgb==AMBER],[0,24])
        red=(self.c['brake_level'],0,0)
        for now in range(120,2001,20):
            p=self.frame(now,172)
            self.assertEqual(self.ctrl.hazard_reason,'emergency_brake')
            self.assertTrue(all(rgb in (red,AMBER) for rgb in p[1]))
            self.assertEqual(p[2][8:17],[red]*9)
            self.assertTrue(all(rgb in (BLACK,AMBER) for rgb in p[2][:8]+p[2][17:]))
        self.frame(2100)  # Release starts, not ends, the 500-ms tail.
        for now in (2200,2300,2400,2500,2599):
            self.frame(now); self.assertEqual(self.ctrl.hazard_reason,'emergency_brake')
        self.frame(2600); self.assertEqual(self.ctrl.hazard_reason,'')

    def test_ordinary_brake_slow_transition_and_small_gas_do_not_trigger(self):
        self.frame(0,172); self.assertEqual(self.ctrl.hazard_reason,'')
        self.setUp(); self.frame(0,1100); self.frame(100,172)
        self.assertEqual(self.ctrl.hazard_reason,'')
        self.setUp(); self.frame(0,1811)
        for now in range(100,701,100): self.frame(now)
        self.frame(800,172); self.assertEqual(self.ctrl.hazard_reason,'')
        self.setUp(); self.frame(0,1811); self.frame(100,500)
        self.assertEqual(self.ctrl.hazard_reason,'')

    def test_status_reads_never_refresh_old_gas_timestamp(self):
        self.c['emergency_window_ms']=100
        self.frame(0,1811)
        for now in (50,100,150):
            self.ctrl.update_effects(now,self.c)
            self.ctrl.lights(now,self.c)
        self.frame(200,172)
        self.assertEqual(self.ctrl.hazard_reason,'')

    def test_brake_reapplied_during_tail_restarts_tail_after_next_release(self):
        self.frame(0,1811); self.frame(100,172); self.frame(200)
        self.frame(300,500)  # Partial brake still holds the triggered event.
        for now in (400,500,600,700): self.frame(now,500)
        self.frame(800)
        for now in (900,1000,1100,1200,1299):
            self.frame(now); self.assertEqual(self.ctrl.hazard_reason,'emergency_brake')
        self.frame(1300); self.assertEqual(self.ctrl.hazard_reason,'')

    def test_reverse_channel_calibration_and_ticks_wrap(self):
        self.c.update(brake_direction=1,brake_center=1040)
        start=(1<<30)-200
        self.frame(start,172)
        self.frame(start+100,1811)
        self.assertEqual(self.ctrl.hazard_reason,'emergency_brake')
        self.frame(0,1040)
        for now in (100,200,300,400,499):
            self.frame(now,1040); self.assertEqual(self.ctrl.hazard_reason,'emergency_brake')
        self.frame(500,1040); self.assertEqual(self.ctrl.hazard_reason,'')

    def test_new_settings_migrate_and_joystick_adjusts_tail_and_blink_time(self):
        fields=('startup_show','startup_duration_ms','hazard_after_ms','emergency_window_ms',
                'emergency_gas_threshold','emergency_brake_threshold')
        old={k:v for k,v in self.c.items() if k not in fields}
        old.update(front_max=25,roof_max=60)
        migrated=settings.migrate(old)
        self.assertEqual({k:migrated[k] for k in old},old)
        self.assertEqual([migrated[k] for k in fields],[1,7500,500,600,30,90])
        item=next(i for _,items in PAGES for i in items if i[0]=='hazard_after_ms')
        self.assertEqual(display_value('hazard_after_ms',migrated),'0.5 s')
        migrated.update(setting_change(item,1,migrated))
        self.assertEqual(display_value('hazard_after_ms',migrated),'0.6 s')
        blink=PAGES[1][1][0]
        self.assertEqual(setting_change(blink,1,migrated),{'blink_period':550})
        self.assertEqual(settings.validate(migrated),migrated)


if __name__=='__main__': unittest.main()
