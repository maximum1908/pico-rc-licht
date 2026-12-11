"""Physical LED boundaries, priorities, KITT timing, migration and failsafe."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]/'pico'
sys.path.insert(0, str(ROOT))
from core import Controller, front_pixels, kitt_pixels, switch
import settings

BLACK = (0, 0, 0)
ORANGE = (255, 160, 0)


class FrontBandTests(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads((ROOT/'config.json').read_text())
        self.cfg['startup_show'] = 0
        self.control = Controller()
        self.channels = [992]*16
        self.channels[6] = self.channels[8] = 172

    def frame(self, now, steering=992, throttle=992, front=172):
        self.channels[0] = throttle
        self.channels[1] = steering
        self.channels[6] = front
        self.control.receive('lq', 100, now)
        self.control.receive('rc', self.channels[:], now)
        return self.control.lights(now, self.cfg)

    def arm(self):
        for now in (0, 100, 200, 300):
            self.frame(now)
        self.assertEqual(self.control.armed, [True, True])

    def wait_neutral(self, end=2000, **kwargs):
        for now in range(400, end + 1, 100):
            result = self.frame(now, **kwargs)
        return result

    def test_physical_mapping_of_three_virtual_segments(self):
        left = list(range(6)); middle = list(range(100,125)); right = list(range(200,206))
        self.assertEqual(front_pixels(left,middle,right),left[::-1]+middle+right)
        self.assertEqual(front_pixels(left,middle,right,True),right[::-1]+middle[::-1]+left)
        # User's DIN is right: six right LEDs, 25 centre, six left LEDs.
        self.assertEqual(self.cfg['front_reversed'],1)
        physical = front_pixels(left,middle,right,True)
        self.assertEqual(physical[:6],right[::-1])
        self.assertEqual(physical[6:31],middle[::-1])
        self.assertEqual(physical[31:],left)

    def test_ch7_off_neutral_kitt_and_no_signal_dark(self):
        self.assertEqual(self.control.lights(0,self.cfg),[[BLACK]*37,[BLACK]*41,[BLACK] * 25])
        self.arm()
        self.cfg['kitt_in_off'] = 1
        self.wait_neutral()
        for physical in (self.frame(2020),self.frame(2040)):
            self.assertEqual(list(map(len,physical)),[37,41,25])
            front = physical[0]
            self.assertEqual(front[:6]+front[31:],[BLACK]*12)
            self.assertTrue(any(pixel[0] for pixel in front[6:31]))
            self.assertTrue(all(pixel[1:] == (0,0) for pixel in front[6:31]))
            self.assertEqual(physical[1:],[ [BLACK]*41, [BLACK] * 25 ])
        self.assertEqual(self.control.pwm(2040,self.cfg),(0,0))
        self.cfg['kitt_in_off'] = 0
        self.assertEqual(self.frame(2060)[0],[BLACK]*37)

    def test_daylight_on_all_37_with_red_scanner_overlay(self):
        self.arm()
        self.wait_neutral(front=1811)
        pixels = self.frame(2020,front=1811)[0]
        white = (self.cfg['white_level'],)*3
        self.assertEqual(pixels[:6]+pixels[31:],[white]*12)
        self.assertIn(white,pixels[6:31])
        self.assertIn((self.cfg['kitt_level'],0,0),pixels[6:31])
        self.cfg['kitt_level'] = 0
        self.assertEqual(self.frame(2040,front=1811)[0],[white]*37)
        self.assertTrue(self.control.pwm(2040,self.cfg)[1] > 0)

    def test_outward_indicators_stay_in_six_led_segments(self):
        for direction,first,indices in ((172,31,range(31,37)),(1811,5,range(6))):
            self.setUp();self.arm()
            initial = self.frame(320,steering=direction,front=1811)
            self.assertEqual([i for i,p in enumerate(initial[0]) if p==ORANGE],[first])
            self.assertEqual(sum(p==ORANGE for p in initial[1]),1)
            self.assertEqual(sum(p==ORANGE for p in initial[2]),1)
            self.frame(500,steering=direction,front=1811)
            final = self.frame(650,steering=direction,front=1811)
            self.assertEqual([i for i,p in enumerate(final[0]) if p==ORANGE],list(indices))
            self.assertEqual(sum(p==ORANGE for p in final[1]),21)
            self.assertEqual(sum(p==ORANGE for p in final[2]),8)
            off = self.frame(710,steering=direction,front=1811)
            self.assertTrue(all(off[0][i]==BLACK for i in indices))
            self.assertEqual(off[2],[BLACK] * 25)
            self.assertFalse(any(p==ORANGE for p in off[0][6:31]))

    def test_centre_is_independent_and_indicator_overlays_rear_brake(self):
        self.arm()
        self.wait_neutral(front=992)
        baseline = self.frame(2020,front=992)
        self.assertTrue(any(p[0] for p in baseline[0][6:31]))
        centre = baseline[0][6:31]
        turning = self.frame(2020,steering=172,front=992)
        self.assertEqual(turning[0][6:31],centre)
        action = self.frame(2040,steering=172,throttle=172,front=992)
        self.assertEqual(action[0][6:31],[(self.cfg['white_level'],)*3]*25)
        red = (self.cfg['brake_level'],0,0)
        self.assertTrue(all(p in (red,ORANGE) for p in action[1]))
        self.assertTrue(all(p in (BLACK,ORANGE) for p in action[2][:8]+action[2][17:]))
        for band in action[1:]:
            self.assertIn(ORANGE,band)
        self.assertEqual(action[1][21:],[red]*20)
        self.assertEqual(action[2][8:],[red]*9+[BLACK]*8)
        self.assertIn(ORANGE,action[0][31:])

    def test_kitt_reaches_both_ends_and_returns_without_ticks_wrap_jump(self):
        c = self.control
        self.cfg['kitt_period'] = 4800
        self.cfg['kitt_in_off'] = 1
        self.arm()
        start = (1 << 30)-200
        c.rc_at = c.lq_at = c.kitt_at = start
        c.kitt_neutral_at = start
        c.kitt_neutral_ms = 2000
        c.kitt_ready = True
        peaks=[]
        for elapsed in range(0,4801,100):
            front=self.frame((start+elapsed)%(1<<30))[0]
            if elapsed in (0,100,2400,2500,4700,4800):
                peaks.append(front.index((self.cfg['kitt_level'],0,0)))
        self.assertEqual(peaks,[30,29,6,7,29,30])
        self.assertEqual(kitt_pixels(12,0,100),[(100,100,100)]*25)

    def test_daylight_immediate_with_ch7_on_and_preserved_on_signal_loss(self):
        first=self.frame(0,front=1811)[0]
        white = (self.cfg['white_level'],)*3
        self.assertEqual(first,[white]*37)
        self.assertEqual(self.control.pwm(0,self.cfg),(0,65535*self.cfg['front_max']//100))
        self.arm();self.frame(320,front=1811)
        lost=self.control.lights(600,self.cfg)
        self.assertEqual([i for i,p in enumerate(lost[0]) if p==ORANGE],[5,31])
        self.assertEqual(lost[0][6:31],[white]*25)
        self.assertEqual(self.control.armed,[False,False])
        self.assertEqual(self.control.pwm(600,self.cfg),(65535*self.cfg['roof_max']*30//10000,0))
        recovered=self.frame(610,front=1811)
        self.assertEqual(recovered[0],[white]*37)
        self.assertGreater(self.control.pwm(610,self.cfg)[1],0)

    def test_kitt_only_at_neutral_and_white_at_both_throttle_directions(self):
        self.arm()
        white = (self.cfg['white_level'],)*3
        for now,throttle in ((320,1100),(340,880),(360,1033),(380,950)):
            pixels = self.frame(now,throttle=throttle,front=992)
            self.assertEqual(pixels[0],[(255,)*3]*37 if throttle in (1100,1033) else [white]*37)
            self.assertEqual(self.control.pwm(now,self.cfg)[1],0)
        self.assertEqual(self.frame(400,throttle=1032,front=992)[0],[white]*37)
        for now in range(500,2401,100):
            p = self.frame(now,throttle=1032,front=992)[0]
        self.assertIn((self.cfg['kitt_level'],0,0),p)
        self.cfg['brake_threshold']=1;self.cfg['brake_hysteresis']=0
        self.assertEqual(self.frame(2420,throttle=975,front=992)[0],[white]*37)
        self.cfg['brake_center']=1040
        self.assertEqual(self.frame(2440,throttle=1040,front=992)[0],[white]*37)
        for now in range(2540,4441,100):
            p = self.frame(now,throttle=1040,front=992)[0]
        self.assertIn((self.cfg['kitt_level'],0,0),p)

    def test_all_three_switch_positions_and_independent_failsafe(self):
        for raw,expected in ((172,0),(992,1),(1811,2),(600,None),(1300,None),(0,None)):
            self.assertEqual(switch(raw),expected)
        self.arm()
        for now,raw,factor,front_on,front_status,roof_status in (
                (320,172,0,False,'off','off'),
                (340,992,.3,False,'daylight','low'),
                (360,1811,1,True,'on','on')):
            self.channels[8]=raw
            physical=self.frame(now,throttle=1811,front=raw)
            roof,front=self.control.pwm(now,self.cfg)
            self.assertEqual(roof,int(65535*self.cfg['roof_max']/100*factor))
            self.assertEqual(front,int(65535*self.cfg['front_max']/100) if front_on else 0)
            self.assertEqual(physical[0],[(255,)*3]*37 if raw!=172 else [BLACK]*37)
            status=self.control.switch_status(now,self.cfg)
            self.assertEqual(status['front']['position'],front_status)
            self.assertEqual(status['roof']['position'],roof_status)
            self.assertEqual(status['front']['position_index'],switch(raw))
        self.frame(380,front=600)
        self.assertEqual(self.control.armed,[True,False])
        self.assertEqual(self.control.pwm(380,self.cfg)[1],0)
        self.assertEqual(self.control.switch_status(380,self.cfg)['front']['position'],'invalid')
        self.frame(400,front=1811)
        self.assertEqual(self.control.pwm(400,self.cfg)[1],65535*self.cfg['front_max']//100)


class MigrationTests(unittest.TestCase):
    def test_old_saved_values_survive(self):
        current=json.loads((ROOT/'config.json').read_text())
        legacy={k:v for k,v in current.items() if k not in ('front_reversed','kitt_level','kitt_period','kitt_deadband','kitt_in_off','rear_tail_level','startup_show','hazard_after_ms','emergency_window_ms','emergency_gas_threshold','emergency_brake_threshold')}
        legacy.update(front_max=35,roof_max=65,reverse_0=1,brake_center=1010)
        upgraded=settings.migrate(legacy)
        self.assertTrue(all(upgraded[k]==v for k,v in legacy.items()))
        self.assertEqual(upgraded['front_reversed'],1)
        self.assertEqual(upgraded['kitt_period'],1800)
        self.assertEqual(upgraded['rear_tail_level'],51)
        self.assertEqual(settings.migrate(upgraded),upgraded)
        with tempfile.TemporaryDirectory() as folder:
            before=os.getcwd()
            try:
                os.chdir(folder)
                Path('config.json').write_text(json.dumps(legacy))
                self.assertEqual(settings.load(),upgraded)
                self.assertFalse(settings.LOAD_ERROR)
                self.assertEqual(json.loads(Path('config.json').read_text()),legacy)
            finally:os.chdir(before)
        for invalid in (dict(legacy,front_max=101),dict(legacy,unknown=1),{}):
            with self.assertRaises(ValueError):settings.migrate(invalid)


if __name__=='__main__':unittest.main()
