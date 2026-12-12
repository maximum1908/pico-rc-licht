import importlib.util
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]/'pico'
sys.path.insert(0,str(ROOT))
from menu import Joystick, Menu, PAGES, setting_change, display_value
from buttons import Buttons, AutoSave
import settings


def config(): return json.loads((ROOT/'config.json').read_text())


class NavigationTests(unittest.TestCase):
    def test_two_rows_everywhere_and_all_config_fields_accessible(self):
        self.assertTrue(all(len(items)==2 for _,items in PAGES))
        keys=[item[0] for _,items in PAGES for item in items if item[0] is not None]
        self.assertEqual(set(keys),set(settings.SCHEMA))
        self.assertEqual(len(keys),len(set(keys)))
        self.assertEqual([i[0] for i in PAGES[0][1]],['front_max','roof_max'])

    def test_four_directions_navigate_without_modifying_config(self):
        for forward,back in (('right','left'),('down','up')):
            m=Menu();c=config();before=dict(c)
            for page in range(len(PAGES)):
                self.assertEqual(m.page,page);self.assertEqual(m.handle(forward,c),{})
            self.assertEqual(m.page,0)
            for page in reversed(range(len(PAGES))):
                m.handle(back);self.assertEqual(m.page,page)
            self.assertEqual(c,before)
            for ignored in ('select','special',None):
                self.assertEqual(m.handle(ignored,c),{});self.assertEqual(m.page,0)

    def test_row_plus_minus_and_bool_are_direct_without_edit_mode(self):
        m=Menu();c=config()
        self.assertEqual(m.adjust(0,1,c),{'front_max':30})
        self.assertEqual(m.adjust(0,-1,c),{'front_max':20})
        self.assertEqual(m.adjust(1,1,c),{'roof_max':30})
        m.page=next(i for i,(_,rows) in enumerate(PAGES) if rows[1][0]=='daylight_boost')
        self.assertEqual(m.adjust(1,-1,c),{'daylight_boost':0})
        c['daylight_boost']=0;self.assertEqual(m.adjust(1,1,c),{'daylight_boost':1})
        m.home();self.assertEqual(m.signature(),(0,))

    def test_all_settings_respect_bounds_and_schema(self):
        c=config()
        for _,items in PAGES:
            for item in items:
                key=item[0]
                if key is None:continue
                for direction in (1,-1):
                    for _ in range(300):
                        c.update(setting_change(item,direction,c));settings.validate(c)
                    low,high=settings.SCHEMA[key][1:]
                    self.assertTrue(low<=c[key]<=high)
        self.assertEqual(display_value('brake_level',dict(c,brake_level=255)),'100%')

    def test_coupled_brake_limits_and_five_percent_steps(self):
        items={i[0]:i for _,rows in PAGES for i in rows if i[0]}
        c=config();c['brake_level']=64
        c.update(setting_change(items['brake_level'],1,c))
        self.assertEqual(display_value('brake_level',c),'30%')
        c['brake_threshold'],c['brake_hysteresis']=4,3
        self.assertEqual(setting_change(items['brake_threshold'],-1,c),{})
        self.assertEqual(setting_change(items['brake_hysteresis'],1,c),{})

    def test_special_startshow_and_duration_adjust_independently(self):
        m=Menu();m.page=next(i for i,(title,_) in enumerate(PAGES) if title=='SPEZIAL');c=config();before=dict(c)
        self.assertEqual(m.adjust(0,-1,c),{'startup_show':0})
        for direction in (-1,1):
            self.assertEqual(m.adjust(1,direction,c),{'startup_duration_ms':7500+500*direction})
        self.assertEqual(c,before)


class JoystickTests(unittest.TestCase):
    OFF=(False,)*4
    def press(self,index):return tuple(i==index for i in range(4))

    def test_boot_held_direction_requires_release(self):
        for i in range(4):
            j=Joystick()
            for t in range(0,3000,50):self.assertIsNone(j.step(self.press(i),t))
            j.step(self.OFF,3010);j.step(self.OFF,3050)
            j.step(self.press(0),3060);self.assertEqual(j.step(self.press(0),3100),'up')

    def test_directions_debounce_repeat_and_release(self):
        for i,event in enumerate(('up','down','left','right')):
            j=Joystick();j.step(self.OFF,40);p=self.press(i)
            self.assertIsNone(j.step(p,50));self.assertEqual(j.step(p,90),event)
            self.assertIsNone(j.step(p,589));self.assertEqual(j.step(p,590),event)
            self.assertIsNone(j.step(p,769));self.assertEqual(j.step(p,770),event)
            j.step(self.OFF,780);self.assertIsNone(j.step(self.OFF,820))

    def test_missing_or_stuck_centre_is_ignored(self):
        j=Joystick();centre=(False,False,False,False,True)
        for t in (40,100,1400,3000):self.assertIsNone(j.step(centre,t))
        right=(False,False,False,True,True)
        j.step(right,3010);self.assertEqual(j.step(right,3050),'right')

    def test_diagonal_lock_and_ticks_wrap(self):
        j=Joystick();j.step(self.OFF,40)
        diagonal=(True,False,False,True)
        j.step(diagonal,50);self.assertIsNone(j.step(diagonal,90))
        j.step(self.press(3),100);self.assertIsNone(j.step(self.press(3),140))
        j.step(self.OFF,200);j.step(self.OFF,240)
        start=(1<<30)-100
        j.step(self.press(3),start);self.assertEqual(j.step(self.press(3),start+40),'right')
        self.assertEqual(j.step(self.press(3),440),'right')


class PanelTests(unittest.TestCase):
    def make_panel(self):
        stub=types.SimpleNamespace(LCD=object,rgb=lambda *rgb:rgb)
        with patch.dict(sys.modules,{'machine':types.SimpleNamespace(Pin=object),'lcd':stub}):
            spec=importlib.util.spec_from_file_location('panel_under_test',ROOT/'panel.py')
            module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        views=[]
        module.draw=lambda lcd,state,menu:views.append(dict(state,page=menu.page))
        class Key:
            held=False
            def value(self):return not self.held
        class LCD:
            row=240
            rate=30_000_000
            def reset_display(self,rate):self.rate=rate
            def configure_bus(self,rate):self.rate=rate
            def fill(self,*args):pass
            def big_text(self,*args):pass
            def fill_rect(self,*args):pass
            def start(self):pass
            def flush_step(self):pass
        p=module.Panel.__new__(module.Panel)
        p.keys=[Key() for _ in range(4)];p.joystick=[Key() for _ in range(4)]
        p.navigation,p.buttons,p.menu,p.autosave=Joystick(),Buttons(),Menu(),AutoSave()
        p.last_draw=p.signature=p.had_fault=None;p.lcd=LCD();p.signal_dismissed=False
        p.last_input=None;p.input_state=(False,)*8;p.input_blocked=False
        p.test_at=None
        state=dict(config=config(),valid=True,switches={},dirty=False)
        previews=[];saves=[]
        def preview(data):previews.append(dict(data));state['config'].update(data)
        def tick(t):p.step(t,state,preview,saves.append,saves.append)
        return module,p,state,previews,saves,views,tick

    def test_display_pattern_times_out_and_yields_to_receiver_or_maintenance(self):
        for reason in ('timeout','receiver','maintenance'):
            _,p,state,previews,saves,views,tick=self.make_panel();state['valid']=False
            before=dict(state['config']);p.display_test(100)
            tick(59999);self.assertIsNotNone(p.test_at);self.assertEqual(p.lcd.rate,1_000_000)
            self.assertFalse(views)
            if reason=='receiver':state['valid']=True
            if reason=='maintenance':state['maintenance']=True
            tick(60100 if reason=='timeout' else 60000)
            self.assertIsNone(p.test_at);self.assertEqual(p.lcd.rate,30_000_000)
            self.assertTrue(views);self.assertFalse(previews);self.assertFalse(saves)
            self.assertEqual(state['config'],before)

    def tap(self,keys,index,tick,t):
        keys[index].held=True;tick(t);tick(t+40)
        keys[index].held=False;tick(t+80);tick(t+120)

    def test_all_four_keys_edit_their_rows_on_every_page_and_autosave(self):
        for page in range(len(PAGES)):
            for key,row,direction in ((0,0,1),(1,0,-1),(2,1,1),(3,1,-1)):
                _,p,state,previews,saves,_,tick=self.make_panel();tick(40);p.menu.page=page
                expected=p.menu.adjust(row,direction,state['config'])
                self.tap(p.keys,key,tick,100);tick(820)
                self.assertEqual(previews,[expected] if expected else [])
                self.assertEqual(saves,[expected] if expected else [])
                self.assertEqual(p.menu.page,page)

    def test_idle_returns_at_exactly_twenty_seconds_without_saving_or_changing(self):
        _,p,state,previews,saves,_,tick=self.make_panel();tick(40);p.menu.page=7
        original=dict(state['config']);tick(20039);self.assertEqual(p.menu.page,7)
        tick(20040);self.assertEqual(p.menu.page,0)
        self.assertEqual(state['config'],original);self.assertFalse(previews);self.assertFalse(saves)

    def test_held_input_and_release_restart_idle_timer(self):
        _,p,state,_,_,_,tick=self.make_panel();tick(40);p.menu.page=1
        state['config']['blink_period']=2000
        p.keys[0].held=True;tick(100);tick(140);tick(22000)
        self.assertEqual(p.menu.page,1)
        p.keys[0].held=False;tick(22040);tick(22080)
        tick(42039);self.assertEqual(p.menu.page,1)
        tick(42040);self.assertEqual(p.menu.page,0)

    def test_web_changes_do_not_restart_idle_timer(self):
        _,p,state,_,_,_,tick=self.make_panel();tick(40);p.menu.page=3
        for now in (5000,10000,19999):
            state['config']['roof_max']+=1;state['dirty']=True;tick(now)
        tick(20040);self.assertEqual(p.menu.page,0)

    def test_idle_timer_handles_ticks_wrap(self):
        _,p,_,_,_,_,tick=self.make_panel();start=(1<<30)-1000
        tick(start);p.menu.page=2
        tick(18999);self.assertEqual(p.menu.page,2)
        tick(19000);self.assertEqual(p.menu.page,0)

    def test_mixed_key_and_joystick_cannot_change_another_page(self):
        _,p,_,previews,saves,_,tick=self.make_panel();tick(40);p.menu.page=1
        p.keys[0].held=True;tick(100)
        p.joystick[3].held=True;tick(120);tick(200)
        p.joystick[3].held=False;tick(240);tick(1000)
        self.assertEqual(p.menu.page,1);self.assertFalse(previews)
        p.keys[0].held=False;tick(1040);tick(1080)
        self.tap(p.joystick,3,tick,1200);self.assertEqual(p.menu.page,2)
        self.assertFalse(previews);self.assertFalse(saves)

    def test_signal_notice_dismissed_by_direction_only_without_page_or_value_change(self):
        for direction in range(4):
            module,p,state,previews,saves,_,tick=self.make_panel();state['valid']=False;tick(40)
            p.joystick[direction].held=True;tick(100);tick(140);tick(1400)
            self.assertTrue(p.signal_dismissed);self.assertEqual(p.menu.page,0)
            self.assertIsNone(module.visible_fault(state,True))
            self.assertFalse(previews);self.assertFalse(saves)
            p.joystick[direction].held=False;tick(1440);tick(1480)
            self.tap(p.joystick,3,tick,1600);self.assertEqual(p.menu.page,1)
            tick(21680);self.assertEqual(p.menu.page,0)
            self.assertTrue(p.signal_dismissed);self.assertFalse(state['valid'])

    def test_fault_return_home_and_held_key_needs_release(self):
        _,p,state,previews,_,_,tick=self.make_panel();tick(40);p.menu.page=6
        state['valid']=False;tick(100);self.assertEqual(p.menu.page,0)
        p.keys[0].held=True;tick(140)
        state['valid']=True;tick(200);tick(1200);self.assertFalse(previews)
        p.keys[0].held=False;tick(1240);tick(1280)
        self.tap(p.keys,0,tick,1400);self.assertEqual(previews,[{'front_max':30}])

    def test_new_signal_loss_and_real_errors_not_hidden_by_idle(self):
        module,p,state,previews,_,_,tick=self.make_panel();state['valid']=False;tick(40)
        self.tap(p.joystick,3,tick,100);p.menu.page=4
        state['valid']=True;tick(300);self.assertEqual(p.menu.page,0)
        self.assertFalse(p.signal_dismissed)
        state['valid']=False;state['ever_valid']=True;tick(400)
        self.assertEqual(module.visible_fault(state,p.signal_dismissed)[0],'SIGNAL VERLOREN')
        self.tap(p.joystick,1,tick,500)
        state['error']=('SPEICHERFEHLER','Test','Test');tick(700)
        self.tap(p.joystick,3,tick,800);tick(21000)
        self.assertEqual(module.visible_fault(state,p.signal_dismissed)[0],'SPEICHERFEHLER')
        self.assertFalse(previews)

    def test_offline_keys_edit_save_and_remain_offline(self):
        _,p,state,previews,saves,_,tick=self.make_panel();state['valid']=False;tick(40)
        self.tap(p.joystick,3,tick,100)
        self.tap(p.keys,0,tick,300);tick(1020)
        self.assertEqual(previews,[{'front_max':30}]);self.assertEqual(saves,[{'front_max':30}])
        self.assertFalse(state['valid'])


if __name__=='__main__':unittest.main()
