import ast,importlib.util,json,sys,time,types,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'pico'))
import settings
from core import Controller

class BrowserApiTests(unittest.TestCase):
 def setUp(self):
  with patch.object(time,'ticks_ms',lambda:0,create=True),patch.object(time,'ticks_diff',lambda a,b:a-b,create=True):
   spec=importlib.util.spec_from_file_location('browser_web',ROOT/'pico/web.py');self.web=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.web)
  self.calls=[];self.answers=[]
  self.handler=self.web.Web.__new__(self.web.Web)
  self.handler.token='csrf-token';self.handler.remote=None
  self.handler.browser_action=lambda path,data:self.calls.append((path,data))
  self.handler.status=lambda:{'config':{},'ok':True}
  self.handler.page=b'<html>settings</html>'
  self.handler.client=types.SimpleNamespace()  # RP2 sockets have no getsockname
  self.handler.peer=('192.168.4.2',1234)
  self.handler.reply=lambda *args:self.answers.append(args)
 def send(self,path,method='POST',data=None,headers=None):
  body=json.dumps(data or {}).encode() if method=='POST' else b''
  values={'Host':'192.168.4.1','X-Config-Token':'csrf-token','Content-Type':'application/json','Content-Length':str(len(body))}
  values.update(headers or {})
  raw=(method+' '+path+' HTTP/1.1\r\n'+''.join(k+': '+v+'\r\n' for k,v in values.items())+'\r\n').encode()+body
  self.handler.rx=bytearray(raw);self.handler.request()
  return self.answers[-1]
 def test_local_browser_can_save_but_foreign_origin_and_missing_token_cannot(self):
  response=self.send('/api/config',data={'changes':{'front_max':50},'expected':{'front_max':25}})
  self.assertEqual(response[0],'200 OK');self.assertEqual(len(self.calls),1)
  for headers in ({'X-Config-Token':'bad'},{'Origin':'https://evil.example'},{'Host':'evil.example'},{'Origin':'null'}):
   self.assertEqual(self.send('/api/config',headers=headers)[0],'403 Forbidden')
  self.assertEqual(len(self.calls),1)
 def test_captive_probes_redirect_only_access_point_clients(self):
  for path in ('/hotspot-detect.html','/generate_204','/connecttest.txt','/ncsi.txt'):
   answer=self.send(path,'GET',headers={'Host':'captive.apple.com'})
   self.assertEqual(answer[0],'302 Found');self.assertEqual(answer[-1],'http://192.168.4.1/')
  self.assertEqual(self.send('/','GET',headers={'Host':'connectivitycheck.gstatic.com'})[0],'302 Found')
  self.assertEqual(self.send('/','GET')[0],'200 OK')
  self.handler.peer=('192.168.1.77',1234)
  self.assertEqual(self.send('/generate_204','GET')[0],'404 Not Found')
 def test_all_36_fields_fit_in_one_bounded_request(self):
  config={key:rule[0] for key,rule in settings.SCHEMA.items()}
  for path in ('/api/config','/api/preview'):
   response=self.send(path,data={'changes':config,'expected':config})
   self.assertEqual(response[0],'200 OK')
   self.assertEqual(set(self.calls[-1][1]['changes']),set(config))
   self.assertEqual(self.send(path,headers={'Origin':'https://evil.example'})[0],'403 Forbidden')
  with self.assertRaises(ValueError):self.send('/api/config',data={'excess':'x'*8192})
 def test_home_wlan_host_uses_interface_status_without_getsockname(self):
  self.handler.status=lambda:{'network':{'ip':'192.168.1.99'}}
  self.assertEqual(self.send('/api/config',headers={'Host':'192.168.1.99','Origin':'http://192.168.1.99'})[0],'200 OK')
  self.assertEqual(self.send('/api/config',headers={'Host':'192.168.1.42'})[0],'403 Forbidden')
 def test_web_schema_and_confirmation_routes_do_not_directly_switch_lamps(self):
  self.assertEqual(self.send('/api/schema','GET')[0],'200 OK')
  self.assertEqual(len(self.answers[-1][1]['pages']),18)
  self.assertEqual(self.send('/api/update/install',data={'release':'candidate'})[0],'200 OK')
  self.assertEqual(self.calls[-1],('/api/update/install',{'release':'candidate'}))
  self.assertEqual(self.send('/api/light-demo')[0],'404 Not Found')
 def test_errors_are_visible_conflicts_not_silent_overwrites(self):
  def conflict(*_):raise ValueError('Konflikt: geaendert')
  self.handler.browser_action=conflict
  self.assertEqual(self.send('/api/config')[0],'409 Conflict')

class BrowserSettingsIntegrationTests(unittest.TestCase):
 def setUp(self):
  cfg={key:rule[0] for key,rule in settings.SCHEMA.items()};cfg['startup_show']=0
  saved=[];control=Controller()
  pwm=lambda:types.SimpleNamespace(duty_u16=lambda value:None)
  fake=types.SimpleNamespace(SCHEMA=settings.SCHEMA,validate=settings.validate,save=lambda value:saved.append(dict(value)))
  self.ns={'config':cfg,'saved_config':dict(cfg),'error':None,'settings':fake,'control':control,
   'time':types.SimpleNamespace(ticks_ms=lambda:0),'roof':pwm(),'front':pwm(),'all_off':lambda:None,'remote':None}
  names=('lamp_duties','preview_brightness','preview_display','save_config','save_display','browser_action')
  tree=ast.parse((ROOT/'pico/main.py').read_text());funcs=[n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name in names]
  exec(compile(ast.Module(body=funcs,type_ignores=[]),'callbacks','exec'),self.ns)
  self.saved=saved
 def test_all_settings_preview_changes_light_output_without_flash_or_switch_changes(self):
  ctrl=self.ns['control'];cfg=self.ns['config'];saved=dict(self.ns['saved_config'])
  channels=[992]*16
  ctrl.receive('lq',100,0,cfg);ctrl.receive('rc',channels[:],0,cfg)
  previous=ctrl.lights(0,cfg);armed=ctrl.armed[:]
  changes=dict(cfg)
  changes.update(white_level=102,indicator_tone=75,blink_period=750,kitt_wait_ms=3000,brake_level=128,police_pattern=1)
  self.ns['browser_action']('/api/preview',{'changes':changes,'expected':dict(cfg)})
  self.assertEqual(self.ns['config'],changes)
  self.assertFalse(self.saved);self.assertEqual(self.ns['saved_config'],saved)
  after=ctrl.lights(0,self.ns['config'])
  self.assertNotEqual(previous,after);self.assertEqual(after[0][18],(102,102,102))
  self.assertEqual(ctrl.channels,channels);self.assertEqual(ctrl.armed,armed)
  self.assertTrue(ctrl.healthy(0))
  self.ns['browser_action']('/api/config',{'changes':changes,'expected':changes})
  self.assertEqual(self.saved[-1],changes)
 def test_preview_rejects_stale_invalid_and_maintenance_requests_without_changes(self):
  original=dict(self.ns['config']);action=self.ns['browser_action']
  for data in ({'changes':{'blink_period':700},'expected':{'blink_period':900}},
               {'changes':{'brake_full_pct':5},'expected':{'brake_full_pct':60}},
               {'changes':{'unknown':1},'expected':{'unknown':0}}):
   with self.assertRaises(ValueError):action('/api/preview',data)
   self.assertEqual(self.ns['config'],original)
  self.ns['remote']=types.SimpleNamespace(maintenance=True)
  with self.assertRaises(ValueError):action('/api/preview',{'changes':{'blink_period':700},'expected':{'blink_period':500}})
  self.assertFalse(self.saved);self.assertEqual(self.ns['config'],original)
 def test_partial_save_preserves_unrelated_display_edits_and_rejects_stale_draft(self):
  self.ns['config']['roof_max']=70;self.ns['saved_config']['roof_max']=70
  action=self.ns['browser_action'];action('/api/brightness',{'changes':{'front_max':40},'expected':{'front_max':25}})
  self.assertFalse(self.saved);self.assertEqual(self.ns['config']['front_max'],40)
  action('/api/config',{'changes':{'front_max':40},'expected':{'front_max':40}})
  self.assertEqual(self.saved[-1]['roof_max'],70);self.assertEqual(self.saved[-1]['front_max'],40)
  with self.assertRaisesRegex(ValueError,'Konflikt'):action('/api/config',{'changes':{'roof_max':10},'expected':{'roof_max':25}})
  self.assertEqual(self.ns['config']['roof_max'],70)
 def test_invalid_partial_configuration_never_reaches_flash(self):
  for data in ({'changes':{'front_max':101},'expected':{'front_max':25}},
               {'changes':{'unknown':1},'expected':{'unknown':0}},
               {'changes':{'front_max':50},'expected':{}},
               {'changes':{'brake_full_pct':5},'expected':{'brake_full_pct':60}}):
   with self.assertRaises(ValueError):self.ns['browser_action']('/api/config',data)
  self.assertFalse(self.saved)

if __name__=='__main__':unittest.main()
