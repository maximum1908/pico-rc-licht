import ast, sys, json, types, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]/'pico'
sys.path.insert(0,str(ROOT))
from buttons import Buttons, AutoSave, brightness_step
from core import Controller
import pins, settings

class Tests(unittest.TestCase):
 def test_pin_map_and_syntax(self):
  pins.validate()
  self.assertEqual((pins.ROOF,pins.FRONT,pins.RX),(22,28,27))
  self.assertEqual(pins.STRIPS,((0,37),(4,41),(1,25)))
  for f in ROOT.glob('*.py'):ast.parse(f.read_text())
 def test_buttons(self):
  b=Buttons();off=(False,)*4
  b.step(off,0);b.step(off,40)
  b.step((False,True,False,False),50);b.step((False,True,False,False),90)
  self.assertEqual(b.step((False,True,False,False),240),(0,-1))
  self.assertEqual(b.step((False,True,False,False),700),(0,-1))
  b.step(off,710);self.assertIsNone(b.step(off,750))
  # Simultaneous chord must save once, with no brightness increments.
  chord=(False,True,False,True);b.step(chord,800);b.step(chord,840)
  self.assertIsNone(b.step(chord,2000))
  self.assertEqual(b.step(chord,2040),('save',0))
  self.assertIsNone(b.step(chord,4000))
  b.step(off,4010);b.step(off,4050)
  # Short but debounced press works on release.
  b.step((True,False,False,False),4100);b.step((True,False,False,False),4140)
  b.step(off,4180);self.assertEqual(b.step(off,4220),(0,1))
 def test_boot_held_key(self):
  b=Buttons();on=(False,True,False,False)
  for t in range(0,3000,50):self.assertIsNone(b.step(on,t))
 def test_five_percent_levels(self):
  for value, plus, minus in ((0,5,0),(25,30,20),(37,40,35),(95,100,90),(100,100,95)):
   self.assertEqual(brightness_step(value,1),plus)
   self.assertEqual(brightness_step(value,-1),minus)
 def test_auto_save(self):
  a=AutoSave();saved=[];cfg={'front_max':30,'roof_max':25}
  a.changed('front_max',30,0)
  a.step(599,False,cfg,saved.append);self.assertFalse(saved)
  a.step(700,True,cfg,saved.append);self.assertFalse(saved)
  a.changed('front_max',35,710);cfg['front_max']=35
  a.step(1310,False,cfg,saved.append);self.assertEqual(saved,[{'front_max':35}])
  a.step(2000,False,cfg,saved.append);self.assertEqual(len(saved),1)
  a.changed('front_max',40,2100);cfg['front_max']=43
  a.step(2800,False,cfg,saved.append);self.assertEqual(len(saved),1)
  a.changed('roof_max',25,3000)
  def fail(data):raise OSError('full')
  with self.assertRaises(OSError):a.step(3600,False,cfg,fail)
  self.assertIsNone(a.at)
  a.step(5000,False,cfg,fail) # No endless retries.
 def test_shared_config_and_safety(self):
  c=Controller();clock=types.SimpleNamespace(now=0);clock.ticks_ms=lambda:clock.now
  class PWM:
   def duty_u16(self,x):self.value=x
  front=PWM();roof=PWM();saved=[]
  cfg=json.loads((ROOT/'config.json').read_text());cfg['startup_show']=0
  mock=types.SimpleNamespace(validate=settings.validate,SCHEMA=settings.SCHEMA,save=lambda d:saved.append(dict(d)))
  ns=dict(config=cfg,saved_config=dict(cfg),error=None,settings=mock,control=c,time=clock,roof=roof,front=front)
  ns['all_off']=lambda:(roof.duty_u16(0),front.duty_u16(0))
  tree=ast.parse((ROOT/'main.py').read_text())
  funcs=[n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name in ('lamp_duties','preview_brightness','preview_display','save_config','save_display')]
  exec(compile(ast.Module(body=funcs,type_ignores=[]),'callbacks','exec'),ns)
  ns['preview_brightness']({'front_max':40});self.assertEqual((front.value,roof.value),(0,0))
  ch=[992]*16;ch[6]=ch[8]=1810;c.receive('lq',100,0);c.receive('rc',ch[:],0)
  ns['preview_brightness']({'front_max':40});self.assertEqual(front.value,26214)
  ch[6]=ch[8]=172
  for t in (10,110,210,310):c.receive('rc',ch[:],t)
  clock.now=320;ch[6]=ch[8]=1810;c.receive('rc',ch[:],320)
  ns['preview_brightness']({'front_max':40,'roof_max':60})
  self.assertEqual((front.value,roof.value),(26214,39321));self.assertFalse(saved)
  ns['save_config']({'blink_period':700})
  self.assertEqual(saved[-1]['front_max'],40);self.assertEqual(c.armed,[True,True])
  self.assertEqual(ns['config'],ns['saved_config'])
  ns['preview_brightness']({'roof_max':70,'front_max':45})
  ns['save_display']({'front_max':45})
  self.assertEqual(ns['saved_config']['front_max'],45)
  self.assertEqual(ns['saved_config']['roof_max'],60)
  self.assertEqual(ns['config']['roof_max'],70)
  self.assertEqual(c.armed,[True,True])
  # Menu changes affect the same live state without changing receiver state.
  ns['preview_display']({'blink_period':650,'reverse_2':1})
  ns['save_display']({'blink_period':650,'reverse_2':1})
  self.assertEqual(ns['saved_config']['blink_period'],650)
  self.assertEqual(ns['saved_config']['reverse_2'],1)
  self.assertEqual(ns['saved_config']['roof_max'],60) # Unrelated web preview stays unsaved.
  self.assertEqual(c.armed,[True,True])
  # Coupled brake fields remain valid across a local edit + unsaved web change.
  ns['preview_display']({'brake_threshold':20,'brake_hysteresis':15})
  ns['save_display']({'brake_hysteresis':15})
  self.assertEqual(ns['saved_config']['brake_threshold'],20)
  settings.validate(ns['saved_config'])
  ns['preview_display']({'brake_full_pct':80,'brake_threshold':70})
  ns['save_display']({'brake_threshold':70})
  self.assertEqual(ns['saved_config']['brake_full_pct'],80)
  self.assertEqual(ns['saved_config']['brake_threshold'],70)
  ns['preview_display']({'kitt_wait_ms':3500,'brake_level':128})
  ns['save_display']({'kitt_wait_ms':3500,'brake_level':128})
  self.assertEqual(ns['saved_config']['kitt_wait_ms'],3500)
  self.assertEqual(ns['saved_config']['brake_level'],128)
  self.assertEqual(ns['saved_config']['roof_max'],60)
  self.assertEqual(c.armed,[True,True])
  settings.validate(ns['saved_config'])
  def fail(d):raise OSError('full')
  mock.save=fail
  with self.assertRaises(OSError):ns['save_config']({'front_max':50})
  self.assertEqual(ns['error'][0],'SPEICHERFEHLER');self.assertEqual(ns['saved_config']['front_max'],45)
  mock.save=lambda d:saved.append(dict(d));ns['save_config']({});self.assertIsNone(ns['error'])
  clock.now=600;ns['preview_brightness']({'front_max':60})
  self.assertEqual(front.value,0);self.assertEqual(c.armed,[False,False])
  self.assertEqual(roof.value,65535*ns['config']['roof_max']*30//10000)
  ns['save_config']({})
  self.assertEqual((roof.value,front.value),(65535*70*30//10000,0))
  self.assertFalse(c.healthy(600));self.assertTrue(c.ever_valid)
  c.receive('rc',ch[:],600);self.assertEqual(c.pwm(600,ns['config']),(65535*70//100,65535*60//100))
  ns['remote']=types.SimpleNamespace(maintenance=True)
  ns['preview_brightness']({'front_max':65})
  self.assertEqual((roof.value,front.value),(0,0))
  ns['save_config']({});self.assertEqual((roof.value,front.value),(0,0))
  ns['remote']=None;ns['update_boot']=types.SimpleNamespace(trial=True)
  self.assertEqual(ns['lamp_duties'](),(0,0))
  ns['update_boot'].trial=False
  self.assertGreater(ns['lamp_duties']()[1],0)
  with self.assertRaises(ValueError):ns['preview_brightness']({'front_max':101})
  with self.assertRaises(ValueError):ns['preview_brightness']({'reverse_2':0})
  with self.assertRaises(ValueError):ns['preview_display']({'police':1})

if __name__=='__main__':unittest.main()
