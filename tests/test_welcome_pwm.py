"""Real PWM ordering, aborts, caps and bounded offline lamp demonstration."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'pico'
sys.path.insert(0, str(ROOT))
from core import Controller, LightDemo, startup_pwm, startup_pixels, police_pixels


class WelcomePwmTests(unittest.TestCase):
    def setUp(self):
        self.c = json.loads((ROOT / 'config.json').read_text())
        self.c.update(startup_show=1, startup_duration_ms=7500, roof_max=75, front_max=75)
        self.ctrl = Controller()
        self.ch = [992] * 16
        self.ch[6] = self.ch[8] = 172

    def receive(self, now):
        self.ctrl.receive('lq',100,now,self.c)
        self.ctrl.receive('rc',self.ch[:],now,self.c)

    def test_first_pwm_write_starts_show_without_flash_at_selected_maximum(self):
        self.ch[6] = self.ch[8] = 1811
        self.receive(0)
        self.assertEqual(self.ctrl.pwm(0,self.c),(0,0))
        seen = [False,False]
        for t in range(0,7500,10):
            self.receive(t)
            duties = self.ctrl.pwm(t,self.c)
            for i, duty in enumerate(duties):
                self.assertLessEqual(duty,16383)
                seen[i] |= duty == 16383
            self.assertEqual(duties,startup_pwm(t//3,self.c))
        self.assertEqual(seen,[True,True])
        self.receive(7500)
        self.assertEqual(self.ctrl.pwm(7500,self.c),(49151,49151))

    def test_front_then_roof_then_shared_fade_and_user_caps(self):
        self.assertEqual(startup_pwm(400,self.c),(0,16383))
        self.assertEqual(startup_pwm(1300,self.c),(16383,0))
        self.assertEqual(startup_pwm(2050,self.c),(16383,16383))
        self.assertEqual(startup_pwm(2500,self.c),(0,0))
        self.c.update(front_max=10,roof_max=0)
        self.assertEqual(startup_pwm(2050,self.c),(0,6553))
        for p in range(2500):
            roof,front = startup_pwm(p,self.c)
            self.assertEqual(roof,0)
            self.assertLessEqual(front,6553)

    def test_pwm_alone_cancels_on_throttle_brake_turn_and_disable(self):
        for channel,value in ((0,1811),(0,172),(1,172)):
            self.setUp(); self.receive(0); self.ctrl.pwm(0,self.c)
            self.ch[channel]=value; self.receive(100)
            self.assertEqual(self.ctrl.pwm(100,self.c),(0,0))
            self.assertIsNone(self.ctrl.startup_at)
        self.setUp();self.receive(0);self.ctrl.pwm(0,self.c)
        self.c['startup_show']=0;self.receive(100)
        self.assertEqual(self.ctrl.pwm(100,self.c),(0,0))

    def test_loss_restores_fallback_immediately_and_reconnect_does_not_replay(self):
        self.receive(0);self.ctrl.pwm(0,self.c)
        for t in range(100,1201,100):self.receive(t);self.ctrl.pwm(t,self.c)
        self.assertGreater(self.ctrl.pwm(1200,self.c)[1],0)
        self.assertEqual(self.ctrl.pwm(1450,self.c),(14745,0))
        self.receive(1460)
        self.assertEqual(self.ctrl.pwm(1460,self.c),(0,0))
        self.assertIsNone(self.ctrl.startup_at)

    def test_duration_and_ticks_wrap_apply_to_both_leds_and_pwm(self):
        for duration in (500,7500,30000):
            self.setUp();self.c['startup_duration_ms']=duration
            begin=(1<<30)-400
            for elapsed in range(0,duration+1,10):
                now=(begin+elapsed)%(1<<30);self.receive(now)
                actual=self.ctrl.pwm(now,self.c)
                expected=startup_pwm(elapsed*2500//duration,self.c) if elapsed<duration else (0,0)
                self.assertEqual(actual,expected)
            self.assertIsNone(self.ctrl.startup_at)

    def test_demo_is_finite_preserves_settings_and_uses_real_sequences(self):
        original=dict(self.c);demo=LightDemo();demo.start(0,self.c)
        demo.step(4999,True);self.assertEqual(demo.stage,'bereit');self.assertEqual(demo.pwm(),(0,0))
        demo.step(6200,True)
        self.assertEqual(demo.pwm(),(0,16383))
        self.assertEqual(demo.lights(),startup_pixels(400,self.c['front_reversed']))
        usa_at=5000+7500+1000
        demo.step(usa_at,True);self.assertEqual(demo.stage,'usa');self.assertEqual(demo.pwm(),(0,0))
        self.assertEqual(demo.lights(),police_pixels(0,dict(self.c,police_pattern=0),True,self.c['white_level']))
        at_at=usa_at+16*self.c['police_period']+1000
        demo.step(at_at,True);self.assertEqual(demo.stage,'austria')
        self.assertEqual(demo.lights(),police_pixels(0,dict(self.c,police_pattern=1),True,self.c['white_level']))
        demo.step(at_at+16*self.c['police_period'],True)
        self.assertFalse(demo.active);self.assertEqual(self.c,original)

    def test_demo_cancels_for_receiver_or_maintenance_and_never_restarts(self):
        demo=LightDemo();demo.start((1<<30)-100,self.c)
        demo.step(6000,True);self.assertEqual(demo.stage,'begruessung')
        demo.step(6010,False);self.assertFalse(demo.active);self.assertEqual(demo.pwm(),(0,0))
        demo.step(6020,True);self.assertFalse(demo.active)


if __name__ == '__main__':unittest.main()
