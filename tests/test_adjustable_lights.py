import json
import sys
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]/'pico'
sys.path.insert(0,str(ROOT))
from core import Controller, indicator_color
from menu import Menu, PAGES, setting_change, display_value
import settings


class AdjustableLightsTests(unittest.TestCase):
    def setUp(self):
        self.c=json.loads((ROOT/'config.json').read_text())
        self.c.update(startup_show=0,kitt_level=0,white_level=64)
        self.ctrl=Controller();self.ch=[992]*16
        self.ch[6]=self.ch[8]=172
        for now in (0,100,200,300):self.frame(now)

    def frame(self,now,gas=992,steer=992,front=172):
        self.ch[0],self.ch[1],self.ch[6]=gas,steer,front
        self.ctrl.receive('lq',100,now,self.c)
        self.ctrl.receive('rc',self.ch[:],now,self.c)
        return self.ctrl.lights(now,self.c)

    def test_gas_full_daylight_only_when_ch7_on_then_restore_configured_level(self):
        for raw in (172,992,1811):
            self.setUp()
            self.assertEqual(self.frame(320,gas=1200,front=raw)[0],
                             [(255,255,255)]*37 if raw!=172 else [(0,0,0)]*37)
            self.assertEqual(self.frame(340,front=raw)[0],
                             [(64,64,64)]*37 if raw!=172 else [(0,0,0)]*37)
        self.c['daylight_boost']=0
        self.assertEqual(self.frame(360,gas=1200,front=992)[0],[(64,64,64)]*37)
        self.c.update(daylight_boost=1,brake_direction=1,brake_center=1040)
        self.assertEqual(self.frame(380,gas=800,front=992)[0],[(255,255,255)]*37)
        self.assertEqual(self.frame(400,gas=1200,front=992)[0],[(64,64,64)]*37)
        lost=self.ctrl.lights(650,self.c)
        self.assertNotIn((255,255,255),lost[0])
        self.assertEqual(self.ctrl.armed,[False,False])

    def test_upper_halves_are_corrected_and_independent_of_lower_directions(self):
        for steer,key,first,other in ((172,'upper_reverse_0',0,7),
                                      (1811,'upper_reverse_1',24,17)):
            self.setUp();amber=indicator_color(self.c)
            normal=self.frame(320,steer=steer)
            self.assertEqual([i for i,p in enumerate(normal[2]) if p==amber],[first])
            self.c[key]=1
            changed=self.frame(320,steer=steer)
            self.assertEqual(changed[:2],normal[:2])
            self.assertEqual([i for i,p in enumerate(changed[2]) if p==amber],[other])
            lower_key='reverse_2' if steer==172 else 'reverse_3'
            self.c[lower_key]=1
            lower_changed=self.frame(320,steer=steer)
            self.assertEqual(lower_changed[2],changed[2])
            self.assertNotEqual(lower_changed[1],changed[1])

    def test_indicator_tone_and_level_apply_to_all_bands_without_darkening_brake(self):
        self.assertEqual(indicator_color(self.c),(255,160,0))
        for level,tone,expected in ((255,0,(255,40,0)),(255,100,(255,240,0)),
                                    (128,60,(128,80,0))):
            self.c.update(indicator_level=level,indicator_tone=tone)
            self.assertEqual(indicator_color(self.c),expected)
            bands=self.frame(320,gas=172,steer=172,front=992)
            for band in bands:self.assertIn(expected,band)
            self.assertTrue(all(p in (expected,(self.c['brake_level'],0,0)) for p in bands[1]))
            self.assertEqual(bands[2][8:17],[(self.c['brake_level'],0,0)]*9)
            self.assertTrue(all(p in (expected,(0,0,0)) for p in bands[2][:8]+bands[2][17:]))

    def test_migration_and_all_configurable_controls_have_pages(self):
        new=('daylight_boost','indicator_level','indicator_tone','upper_reverse_0','upper_reverse_1')
        old={k:v for k,v in self.c.items() if k not in new}
        old.update(reverse_2=1,reverse_3=0,front_max=35,roof_max=60)
        migrated=settings.migrate(old)
        self.assertEqual({k:migrated[k] for k in old},old)
        self.assertEqual([migrated[k] for k in new],[1,255,60,1,0])
        controls={item[0]:item for _,items in PAGES for item in items if item[0] is not None}
        self.assertEqual(set(controls),set(settings.SCHEMA))
        self.assertEqual(setting_change(controls['indicator_tone'],1,migrated),{'indicator_tone':65})
        self.assertEqual(display_value('daylight_boost',migrated),'Ein')
        m=Menu();self.assertEqual(m.page,0)
        self.assertEqual([i[0] for i in PAGES[0][1]],['front_max','roof_max'])
        m.page=next(i for i,(title,_) in enumerate(PAGES) if title=='SPEZIAL')
        self.assertEqual(m.adjust(0,-1,migrated),{'startup_show':0} if migrated['startup_show'] else {})
        self.assertEqual(m.adjust(1,1,migrated),{'startup_duration_ms':8000})
        m.home();self.assertEqual(m.signature(),(0,))



if __name__=='__main__':unittest.main()
