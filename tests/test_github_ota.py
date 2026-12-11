"""Signed payloads, strict device match, staged writes, power loss and probation."""
import base64, hashlib, json, sys, tempfile, types, unittest
from pathlib import Path
from unittest.mock import patch
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'pico'))
import update_boot as boot
import release_verify as verify
import github_update as ota
from firmware_meta import TARGET,REPOSITORY
import test_wlan as fixture

HW={'platform':'rp2','machine':'Raspberry Pi Pico 2 W with RP2350','runtime':(1,29,0),'target':TARGET}

class SignedReleaseTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
  cls.public={'id':'test-signing-key','modulus':'%0512x'%cls.key.public_key().public_numbers().n}
 def setUp(self):
  self.h=fixture.WlanTests();self.h.setUp();self.addCleanup(self.h.tearDown)
  self.data=self.h.payloads
  package=b''.join(self.data.values())
  self.manifest={'schema':1,'repository':REPOSITORY,'release':'test-release-2','build':2,'target':TARGET,
   'min_runtime':[1,24,0],'files':self.h.make_manifest(self.data)['files'],
   'package_size':len(package),'package_sha256':hashlib.sha256(package).hexdigest(),'notes':'Geprüft'}
  self.package=package
 def seal(self,changes=None):
  payload=json.dumps(dict(self.manifest,**(changes or {})),separators=(',',':'),ensure_ascii=False).encode()
  envelope={'algorithm':verify.ALGORITHM,'key_id':self.public['id'],'payload':base64.b64encode(payload).decode(),
   'signature':self.key.sign(payload,padding.PKCS1v15(),hashes.SHA256()).hex()}
  return json.dumps(envelope).encode()
 def test_valid_signature_matches_standard_library_and_exact_payload(self):
  self.assertEqual(verify.verify_envelope(self.seal(),self.public,HW,1),self.manifest)
  envelope=json.loads(self.seal());envelope['payload']=base64.b64encode(b' '+base64.b64decode(envelope['payload'])).decode()
  with self.assertRaisesRegex(ValueError,'Echtheitspruefung'):verify.verify_envelope(json.dumps(envelope).encode(),self.public,HW,1)
 def test_bad_key_algorithm_signature_and_truncated_payload_rejected(self):
  raw=self.seal();envelope=json.loads(raw)
  for key,value in [('algorithm','sha256'),('key_id','attacker'),('signature','00'*256),('signature',envelope['signature'][:-2]),('payload','abcd')]:
   with self.subTest(key=key),self.assertRaises(ValueError):
    verify.verify_envelope(json.dumps(dict(envelope,**{key:value})).encode(),self.public,HW,1)
  other=rsa.generate_private_key(public_exponent=65537,key_size=2048)
  with self.assertRaises(ValueError):verify.verify_envelope(raw,dict(self.public,modulus='%0512x'%other.public_key().public_numbers().n),HW,1)
 def test_signed_wrong_board_layout_runtime_repository_or_old_build_rejected(self):
  for changes in ({'target':'different-pins'},{'repository':'attacker/repo'},{'build':1},{'build':0},{'build':True},{'min_runtime':[1,99,0]}):
   with self.subTest(changes=changes),self.assertRaises(ValueError):verify.verify_envelope(self.seal(changes),self.public,HW,1)
  for changes in ({'machine':'Raspberry Pi Pico W with RP2040'},{'platform':'esp32'},{'target':'different-pins'}):
   with self.assertRaises(ValueError):verify.verify_envelope(self.seal(),self.public,dict(HW,**changes),1)
 def test_signed_traversal_config_and_invalid_package_sizes_rejected(self):
  for name in ('../main.py','/main.py','config.json','wifi.json','admin_key.json','boot.py','update_boot.py'):
   files=[dict(e) for e in self.manifest['files']];files[0]['name']=name
   with self.subTest(name=name),self.assertRaises(ValueError):verify.verify_envelope(self.seal({'files':files}),self.public,HW,1)
  with self.assertRaises(ValueError):verify.verify_envelope(self.seal({'package_size':1}),self.public,HW,1)
 def stage(self):
  writer=ota.StageWriter(self.manifest)
  for at in range(0,len(self.package),7):writer.write(self.package[at:at+7])
  writer.finish();return writer
 def test_streaming_is_complete_verified_and_leaves_active_files_unchanged(self):
  writer=self.stage();self.assertTrue(writer.finished);self.h.assert_original()
  for name,data in self.data.items():self.assertEqual((self.h.root/'ota/stage'/name).read_bytes(),data)
 def test_truncation_corruption_and_overrun_cannot_commit(self):
  writer=ota.StageWriter(self.manifest);writer.write(self.package[:-1])
  with self.assertRaises(ValueError):writer.finish()
  writer=ota.StageWriter(self.manifest)
  with self.assertRaises(ValueError):writer.write(bytes([self.package[0]^1])+self.package[1:])
  writer.close();writer=ota.StageWriter(self.manifest)
  with self.assertRaises(ValueError):writer.write(self.package+b'x')
  self.h.assert_original();self.assertEqual(boot.state()['phase'],'confirmed')
 def test_commit_and_failed_trial_restore_program_and_saved_settings(self):
  before=(self.h.root/'config.json').read_bytes()
  (self.h.root/'wifi.json').write_text('private access stays local')
  self.stage();ota.prepare_commit(self.manifest,'previous',lambda:None)
  self.h.assert_original();self.assertEqual(boot.state()['source'],'signed-github')
  boot.recover();(self.h.root/'config.json').write_text('{}')
  boot.recover();self.h.assert_original()
  self.assertEqual((self.h.root/'config.json').read_bytes(),before)
  self.assertEqual((self.h.root/'wifi.json').read_text(),'private access stays local')
  self.assertEqual(boot.state()['rolled_back'],self.manifest['release'])
 def test_power_loss_during_each_file_activation_is_recoverable(self):
  for stop_after in range(1,len(self.data)+1):
   with self.subTest(stop_after=stop_after):
    self.stage();ota.prepare_commit(self.manifest,'previous',lambda:None)
    copy=boot.copy_file;calls=[]
    def interrupted(*args):
     copy(*args);calls.append(1)
     if len(calls)==stop_after:raise OSError('simulated power loss')
    with patch.object(boot,'copy_file',interrupted),self.assertRaises(OSError):boot.recover()
    self.assertEqual(boot.state()['phase'],'trial');boot.recover();self.h.assert_original()
 def test_backup_failure_keeps_previous_active_and_never_arms_reboot(self):
  self.stage()
  with patch.object(boot,'copy_file',side_effect=OSError('full')),self.assertRaises(OSError):
   ota.prepare_commit(self.manifest,'previous',lambda:None)
  self.h.assert_original();self.assertEqual(boot.state()['phase'],'confirmed')
 def manager(self,raw=None):
  class Fetcher:
   def __init__(inner,url,dns,now,maximum,sink):inner.sink=sink;inner.error=None
   def step(inner,now):inner.sink(raw or self.seal());return True
   def close(inner):pass
  self.status={'valid':False,'dirty':False,'maintenance':False,'error':None,'display_failed':False}
  wifi=types.SimpleNamespace(status=lambda:{'connected':True},sta=types.SimpleNamespace(ifconfig=lambda:('ip','mask','gw','192.168.1.1')),scan_pending=False)
  manager=ota.GitHubUpdater(lambda:self.status,wifi,lambda changes:None,0,Fetcher)
  manager.clock=types.SimpleNamespace(step=lambda now,dns:True,ready=lambda:True,error=None)
  return manager
 def test_automatic_check_only_announces_and_requires_exact_confirmation(self):
  manager=self.manager()
  with patch.object(ota,'PUBLIC_KEY',self.public),patch.object(ota,'BUILD',1),patch.object(ota,'hardware',lambda:HW):
   manager.step(0);manager.step(10)
   self.assertEqual(manager.state,'available');self.assertFalse(manager.maintenance);self.h.assert_original()
   with self.assertRaises(ValueError):manager.install('wrong-release')
   for field in ('valid','dirty','maintenance','error','display_failed'):
    self.status[field]=True
    with self.assertRaises(ValueError):manager.install('test-release-2')
    self.status[field]=False
   manager.install('test-release-2');self.assertTrue(manager.maintenance);self.h.assert_original()
   self.status['valid']=True;manager.step(20)
   self.assertEqual(manager.state,'error');self.assertFalse(manager.maintenance);self.h.assert_original()
 def test_unhealthy_trial_never_confirms_and_healthy_trial_confirms_after_probation(self):
  self.stage();ota.prepare_commit(self.manifest,'previous',lambda:None);boot.recover();boot.trial=True
  manager=self.manager();self.status['error']='display error'
  for i in range(200):manager._trial(20000+i)
  self.assertTrue(boot.trial)
  self.status['error']=None
  with patch.object(ota,'VERSION','test-release-2'),patch.object(ota,'BUILD',2):
   for i in range(99):manager._trial(20000+i)
   self.assertTrue(boot.trial);manager._trial(20100)
   self.assertFalse(boot.trial);self.assertEqual(boot.state()['release'],'test-release-2')
 def test_optional_network_capability_failure_does_not_escape_into_lighting_loop(self):
  manager=self.manager()
  def unavailable(*args):raise AttributeError('TLS capability unavailable')
  manager.fetcher=unavailable
  manager.step(0)
  self.assertEqual(manager.state,'error')
  self.assertFalse(manager.maintenance)
  self.assertIn('TLS capability',manager.error)
  self.h.assert_original()
 def test_captive_dns_is_never_used_for_internet_updates(self):
  manager=self.manager();calls=[]
  manager.wifi.sta.ifconfig=lambda:('192.168.1.99','mask','192.168.1.1','192.168.4.1')
  manager.clock.step=lambda now,dns:calls.append(dns) or False
  manager.step(0);self.assertEqual(calls,['192.168.1.1'])
  manager.clock.error='DNS failure';manager.step(1)
  self.assertEqual(calls[-1],'1.1.1.1')
 def test_radio_reception_defers_crypto_checks_and_cancels_an_ongoing_check(self):
  manager=self.manager();self.status['valid']=True
  manager.step(0);self.assertIsNone(manager.fetch);self.assertTrue(manager.requested)
  self.status['valid']=False;manager.step(1);self.assertIsNotNone(manager.fetch)
  self.status['valid']=True;manager.step(2)
  self.assertIsNone(manager.fetch);self.assertTrue(manager.requested);self.assertFalse(manager.maintenance)

if __name__=='__main__':unittest.main()
