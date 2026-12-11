"""Established-link fallback, immediate switch response, and RGB welcome duration."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'pico'
sys.path.insert(0, str(ROOT))
from core import Controller, startup_pixels
from buttons import AutoSave
from menu import Menu, PAGES, display_value
import settings

BLACK = (0, 0, 0)


class FallbackTests(unittest.TestCase):
    def setUp(self):
        self.c = json.loads((ROOT / 'config.json').read_text())
        self.c.update(roof_max=60, front_max=40, white_level=80,
                      daylight_boost=1, startup_show=0, kitt_level=0)
        self.ctrl = Controller()
        self.ch = [992] * 16
        self.ch[6] = self.ch[8] = 172

    def frame(self, t, roof=172, front=172, gas=992):
        self.ch[8], self.ch[6], self.ch[0] = roof, front, gas
        self.ctrl.receive('lq', 100, t, self.c)
        self.ctrl.receive('rc', self.ch[:], t, self.c)
        return self.ctrl.lights(t, self.c)

    def assert_fallback(self, t):
        pixels = self.ctrl.lights(t, self.c)
        self.assertEqual(self.ctrl.pwm(t, self.c), (11796, 0))  # 18% = 30% of roof max 60%.
        self.assertEqual(pixels[0][6:31], [(80,)*3]*25)
        self.assertEqual(self.ctrl.hazard_reason, 'failsafe')
        states = self.ctrl.switch_status(t, self.c)
        for state in states.values():
            self.assertTrue(state['fallback'])
            self.assertEqual(state['position'], 'no_signal')
            self.assertIsNone(state['position_index'])
            self.assertIsNone(state['raw'])
        self.assertEqual(states['roof']['pwm_percent'], 18.0)
        self.assertEqual(states['front']['pwm_percent'], 0)

    def test_boot_binding_and_partial_reception_remain_dark(self):
        for kind in (None, 'lq', 'rc'):
            self.setUp()
            if kind:
                self.ctrl.receive(kind, 100 if kind == 'lq' else [1811]*16, 0, self.c)
            for t in (0, 100, 250, 1500, 5000):
                self.assertEqual(self.ctrl.pwm(t, self.c), (0, 0))
                self.assertEqual(self.ctrl.lights(t, self.c), [[BLACK]*37, [BLACK]*41, [BLACK] * 25])
                self.assertFalse(self.ctrl.ever_valid)
                self.assertFalse(self.ctrl.switch_status(t, self.c)['roof']['fallback'])

    def test_first_received_positions_apply_without_off_acknowledgement(self):
        for raw, duties in ((172, (0, 0)), (992, (11796, 0)), (1811, (39321, 26214))):
            self.setUp()
            self.frame(0, raw, raw)
            self.assertEqual(self.ctrl.pwm(0, self.c), duties)
            self.assertEqual(self.ctrl.switch_status(0, self.c)['roof']['position'],
                             {172:'off', 992:'low', 1811:'on'}[raw])

    def test_each_loss_path_enters_notlicht_even_if_both_switches_were_off(self):
        for raw in (172, 992, 1811):
            for loss in ('rc_timeout', 'lq_timeout', 'zero_lq', 'uart_flush'):
                self.setUp()
                self.frame(0, raw, raw, gas=1811)
                t = 250
                if loss == 'lq_timeout':
                    for now in range(100, 1501, 100):
                        self.ctrl.receive('rc', self.ch[:], now, self.c)
                    t = 1500
                elif loss == 'zero_lq':
                    t = 10
                    self.ctrl.receive('lq', 0, t, self.c)
                elif loss == 'uart_flush':
                    t = 10
                    self.ctrl.disconnect()
                self.assert_fallback(t)
                for later in (t+100, t+2000, t+50000):
                    self.ctrl.check(later)
                    self.assert_fallback(later)

    def test_reconnect_uses_current_positions_immediately(self):
        for roof, front, expected in ((1811,1811,(39321,26214)), (992,992,(11796,0)),
                                      (172,172,(0,0)), (600,1811,(0,26214)),
                                      (1811,600,(39321,0))):
            self.setUp()
            self.frame(0)
            self.assert_fallback(250)
            self.frame(260, roof, front)
            self.assertEqual(self.ctrl.pwm(260,self.c),expected)
            self.assertFalse(self.ctrl.hazard_reason)
            self.assertTrue(self.ctrl.healthy(260))
            self.assertFalse(self.ctrl.switch_status(260,self.c)['roof']['fallback'])

    def test_invalid_switch_is_not_signal_loss_or_a_latched_lock(self):
        self.frame(0,600,1811)
        self.assertEqual(self.ctrl.pwm(0,self.c),(0,26214))
        self.assertEqual(self.ctrl.switch_status(0,self.c)['roof']['position'],'invalid')
        self.assertFalse(self.ctrl.hazard_reason)
        self.frame(10,992,600)
        self.assertEqual(self.ctrl.pwm(10,self.c),(11796,0))
        self.frame(20,1811,1811)
        self.assertEqual(self.ctrl.pwm(20,self.c),(39321,26214))

    def test_live_brightness_updates_work_in_fallback_including_zero(self):
        self.frame(0,1811,1811,1811)
        self.assert_fallback(250)
        self.c.update(roof_max=80, white_level=160, front_max=100)
        self.assertEqual(self.ctrl.pwm(260,self.c),(15728,0))
        self.assertEqual(self.ctrl.lights(260,self.c)[0][6:31],[(160,)*3]*25)
        self.c.update(roof_max=0, white_level=0)
        self.assertEqual(self.ctrl.pwm(270,self.c),(0,0))
        self.assertEqual(self.ctrl.lights(270,self.c)[0][6:31],[BLACK]*25)
        self.assertTrue(self.ctrl.ever_valid)

    def test_timeout_across_ticks_wrap_and_fresh_reboot(self):
        self.frame((1<<30)-100,1811,1811)
        self.assertEqual(self.ctrl.pwm(149,self.c),(39321,26214))
        self.assert_fallback(150)
        self.ctrl=Controller()
        self.assertEqual(self.ctrl.pwm(160,self.c),(0,0))
        self.assertFalse(self.ctrl.ever_valid)


class WelcomeDurationTests(unittest.TestCase):
    def setUp(self):
        self.c = json.loads((ROOT / 'config.json').read_text())
        self.c.update(startup_show=1, kitt_level=0)
        self.ctrl=Controller()
        self.ch=[992]*16
        self.ch[6]=self.ch[8]=172

    def frame(self,t):
        self.ctrl.receive('lq',100,t,self.c)
        self.ctrl.receive('rc',self.ch[:],t,self.c)
        return self.ctrl.lights(t,self.c)

    def test_default_is_three_times_original_and_every_phase_is_stretched(self):
        self.assertEqual(self.c['startup_duration_ms'],7500)
        for t in range(0,7500,10):
            self.assertEqual(self.frame(t),startup_pixels(t//3,self.c['front_reversed']))
            self.assertIsNotNone(self.ctrl.startup_at)
        self.assertEqual(self.frame(7500),[[BLACK]*37,[BLACK]*41,[BLACK] * 25])
        self.assertIsNone(self.ctrl.startup_at)

    def test_configured_durations_finish_exactly_and_do_not_replay_on_reconnect(self):
        for duration in (500,5000,30000):
            self.setUp();self.c['startup_duration_ms']=duration
            for t in range(0,duration,100):
                self.frame(t)
                self.assertIsNotNone(self.ctrl.startup_at)
            self.frame(duration-1)
            self.assertIsNotNone(self.ctrl.startup_at)
            self.frame(duration)
            self.assertIsNone(self.ctrl.startup_at)
            self.ctrl.disconnect()
            self.frame(duration+100)
            self.assertIsNone(self.ctrl.startup_at)

    def test_duration_migration_keeps_user_values_and_disabled_show(self):
        old=dict(self.c,front_max=35,roof_max=60,startup_show=0)
        del old['startup_duration_ms']
        updated=settings.migrate(old)
        self.assertEqual(updated,dict(old,startup_duration_ms=7500))
        for v in (499,30001,True,7.5):
            with self.assertRaises(ValueError):
                settings.validate(dict(updated,startup_duration_ms=v))
        for v in (500,7500,30000):
            self.assertEqual(settings.validate(dict(updated,startup_duration_ms=v))['startup_duration_ms'],v)

    def test_display_duration_steps_and_autosave(self):
        menu=Menu();menu.page=next(i for i,(title,_) in enumerate(PAGES) if title=='SPEZIAL')
        self.assertEqual(PAGES[menu.page][1][0][0],'startup_show')
        changes=menu.adjust(1,1,self.c)
        self.assertEqual(changes,{'startup_duration_ms':8000})
        self.c.update(changes)
        self.assertEqual(display_value('startup_duration_ms',self.c),'8.0 s')
        save=AutoSave();calls=[]
        save.changed('startup_duration_ms',8000,100)
        save.step(699,False,self.c,calls.append)
        self.assertFalse(calls)
        save.step(700,False,self.c,calls.append)
        save.step(900,False,self.c,calls.append)
        self.assertEqual(calls,[changes])
        self.assertEqual(menu.adjust(0,-1,self.c),{'startup_show':0})
        self.assertEqual(menu.adjust(1,-1,self.c),{'startup_duration_ms':7500})


if __name__=='__main__':unittest.main()
