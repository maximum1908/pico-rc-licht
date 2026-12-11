import json,sys,struct,types,unittest,importlib.util
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'pico'))
from netfetch import BodyDecoder,url_parts,dns_name
from portal import dns_answer
from web_schema import schema
from menu import PAGES
from settings import SCHEMA
import test_wlan as fixture

class TransportTests(unittest.TestCase):
 def test_browser_time_is_bounded_and_converted_to_rtc(self):
  import netfetch
  captured=[]
  machine=types.SimpleNamespace(RTC=lambda:types.SimpleNamespace(datetime=captured.append))
  clock=netfetch.NetworkClock()
  with patch.dict(sys.modules,{'machine':machine}):
   clock.set_unix_time(1796983200)
   self.assertEqual(captured[0][:3],(2026,12,11))
   for bad in (True,0,4102444800,'now'):
    with self.assertRaises(ValueError):clock.set_unix_time(bad)
 def test_content_length_truncation_overrun_encoding_and_ambiguous_headers(self):
  out=[];body=BodyDecoder({'content-length':'5'},5,out.append);body.feed(b'abc');body.feed(b'de')
  self.assertTrue(body.finished);self.assertEqual(b''.join(out),b'abcde')
  for headers in ({'content-length':'6'},{'content-length':'-1'},{'content-encoding':'gzip'},
                  {'transfer-encoding':'chunked','content-length':'5'},{'transfer-encoding':'gzip'}):
   with self.assertRaises(ValueError):BodyDecoder(headers,5,lambda d:None)
  body=BodyDecoder({'content-length':'5'},5,lambda d:None);body.feed(b'ab')
  with self.assertRaises(ValueError):body.eof()
  with self.assertRaises(ValueError):body.feed(b'1234')
 def test_chunked_body_handles_every_split_boundary_without_unbounded_buffer(self):
  encoded=b'3\r\nabc\r\n2\r\nde\r\n0\r\n\r\n'
  for width in range(1,len(encoded)+1):
   out=[];body=BodyDecoder({'transfer-encoding':'chunked'},5,out.append)
   for at in range(0,len(encoded),width):body.feed(encoded[at:at+width])
   body.eof();self.assertEqual(b''.join(out),b'abcde');self.assertTrue(body.finished)
  for data in (b'6\r\n',b'-1\r\n',b'x\r\n',b'3\r\nabcxx',b'0\r\n\r\nextra'):
   with self.assertRaises(ValueError):BodyDecoder({'transfer-encoding':'chunked'},5,lambda d:None).feed(data)
 def test_redirects_allow_only_real_https_github_hosts(self):
  self.assertEqual(url_parts('https://github.com/a/b/releases/latest/download/release.json')[0],'github.com')
  for url in ('http://github.com/x','https://github.com.evil/x','https://github.com@evil/x','https://192.168.1.1/',
              'https://github.com:443/x','https://github.com/a\r\nX:1','https://github.com/x#fragment'):
   with self.assertRaises(ValueError):url_parts(url)
 def test_captive_dns_answers_a_no_aaaa_and_rejects_bad_packets(self):
  question=b'\x07captive\x05apple\x03com\0'+struct.pack('!HH',1,1)
  request=struct.pack('!6H',345,0x100,1,0,0,0)+question
  answer=dns_answer(request);self.assertEqual(answer[:2],request[:2]);self.assertEqual(answer[-4:],bytes((192,168,4,1)))
  aaaa=request[:-4]+struct.pack('!HH',28,1)
  self.assertEqual(struct.unpack('!6H',dns_answer(aaaa)[:12])[3],0)
  for data in (b'',request[:15],request+b'x'*512,request[:12]+b'\xc0\x0c\0\1\0\1'):
   self.assertIsNone(dns_answer(data))
  with self.assertRaises(ValueError):dns_name(b'\xc0\0',0)
 def test_web_schema_covers_every_display_setting_exactly_once(self):
  pages=schema();self.assertEqual(len(pages),18)
  keys=[f['key'] for p in pages for f in p['fields']]
  self.assertEqual(len(keys),len(set(keys)));self.assertEqual(set(keys),set(SCHEMA))
  self.assertEqual(keys,[item[0] for _,items in PAGES for item in items])
  for p in pages:self.assertEqual(len(p['fields']),2)

class ProfilesTests(unittest.TestCase):
 def setUp(self):
  self.h=fixture.WlanTests();self.h.setUp();self.addCleanup(self.h.tearDown)
  self.calls=[]
  calls=self.calls
  class Station:
   connected=False
   def active(self,v):calls.append(('active',v))
   def connect(self,ssid,password):calls.append(('connect',ssid));self.connected=False
   def disconnect(self):self.connected=False
   def isconnected(self):return self.connected
   def ifconfig(self):return ('192.168.1.10','mask','gw','dns')
   def status(self):return 1
   def scan(self):return [(b'home',None,1,-50,3,False),(b'home',None,1,-70,3,False),(b'open',None,1,-30,0,False)]
  self.station=Station()
  with patch.dict(sys.modules,{'network':types.SimpleNamespace(STA_IF=0,WLAN=lambda _:self.station,hostname=lambda _:None)}):
   spec=importlib.util.spec_from_file_location('profiles_wifi',ROOT/'pico/wifi.py');self.mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.mod)
  self.wifi=self.mod.HomeWifi()
 def test_migration_multiple_profiles_priority_delete_and_password_redaction(self):
  old={'enabled':True,'ssid':'old','password':'old-password'}
  self.assertEqual(self.mod.profiles_config(old)['profiles'],[{'ssid':'old','password':'old-password'}])
  for name in ('home','mobile'):self.wifi.edit({'action':'save','ssid':name,'password':'very-secret'})
  self.wifi.step(0);self.wifi.step(14999);self.wifi.step(15000)
  self.assertEqual([c for c in self.calls if c[0]=='connect'],[('connect','home'),('connect','mobile')])
  self.wifi.edit({'action':'first','ssid':'mobile'});self.assertEqual(self.wifi.public_profiles()[0]['ssid'],'mobile')
  self.assertNotIn('very-secret',json.dumps(self.wifi.public_profiles()))
  self.wifi.edit({'action':'save','ssid':'home'})
  self.assertEqual(self.wifi.config['profiles'][1]['password'],'very-secret')
  self.wifi.edit({'action':'remove','ssid':'home'});self.assertEqual(len(self.wifi.config['profiles']),1)
  saved=json.loads((self.h.root/'wifi.json').read_text());self.assertEqual(saved,self.wifi.config)
 def test_mac_provisioning_preserves_multiple_profiles(self):
  previous={'version':2,'enabled':True,'profiles':[{'ssid':'home','password':'secret-home'}, {'ssid':'mobile','password':'secret-mobile'}]}
  result=self.mod.merge_legacy(previous,{'enabled':True,'ssid':'home','password':'new-password'})
  self.assertEqual(result['profiles'],[{'ssid':'home','password':'new-password'},{'ssid':'mobile','password':'secret-mobile'}])
  self.assertEqual(previous['profiles'][0]['password'],'secret-home')
  disabled=self.mod.merge_legacy(previous,{'enabled':False,'ssid':'','password':''})
  self.assertFalse(disabled['enabled']);self.assertEqual(len(disabled['profiles']),2)
 def test_invalid_profiles_and_failed_write_keep_previous_config(self):
  self.wifi.edit({'action':'save','ssid':'home','password':'very-secret'});before=json.loads(json.dumps(self.wifi.config))
  for data in ({'action':'save','ssid':'bad','password':'short'},{'action':'save','ssid':'a'*33,'password':''}):
   with self.assertRaises(ValueError):self.wifi.edit(data)
  with patch.object(self.mod.storage,'write_json',side_effect=OSError('full')),self.assertRaises(OSError):
   self.wifi.edit({'action':'save','ssid':'other','password':'another-secret'})
  self.assertEqual(self.wifi.config,before)
 def test_scan_is_explicit_no_radio_and_returns_deduplicated_strength_order(self):
  with self.assertRaises(ValueError):self.wifi.request_scan(True)
  self.wifi.request_scan(False)
  machine=types.SimpleNamespace(WDT=lambda **kw:types.SimpleNamespace(feed=lambda:None))
  with patch.dict(sys.modules,{'machine':machine}):self.wifi.step(0,radio_valid=False)
  self.assertEqual([x['ssid'] for x in self.wifi.scan_result],['open','home']);self.assertFalse(self.wifi.scan_pending)
  self.assertEqual(self.wifi.scan_result[1]['rssi'],-50)
 def test_radio_defers_new_connection_attempts(self):
  self.wifi.edit({'action':'save','ssid':'home','password':'very-secret'})
  self.wifi.step(0,radio_valid=True)
  self.assertFalse(any(c[0]=='connect' for c in self.calls))
 def test_legacy_trial_reconnects_so_mac_can_confirm_without_usb(self):
  self.wifi.edit({'action':'save','ssid':'home','password':'very-secret'})
  self.wifi.step(0,radio_valid=False,maintenance=True)
  self.assertFalse(any(c[0]=='connect' for c in self.calls))
  self.wifi.request_scan(False)
  with patch.object(self.mod.storage,'trial',True):
   self.wifi.step(1,radio_valid=False,maintenance=True)
  self.assertIn(('connect','home'),self.calls)
  self.assertTrue(self.wifi.scan_pending)  # No scan while the test start runs.
 def test_connected_wifi_edit_leaves_time_for_http_save_acknowledgement(self):
  self.wifi.edit({'action':'save','ssid':'home','password':'very-secret'})
  self.station.connected=True;self.wifi.current='home'
  self.wifi.edit({'action':'first','ssid':'home'})
  self.assertTrue(self.station.connected)
  self.wifi.step(0);self.wifi.step(999);self.assertTrue(self.station.connected)
  self.wifi.step(1000);self.assertFalse(self.wifi.reconnect_pending)
  self.assertIn(('connect','home'),self.calls)

if __name__=='__main__':unittest.main()
