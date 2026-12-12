"""WLAN auth, open-AP write isolation, upload integrity and interrupted-boot recovery."""
import hashlib
import hmac
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

PACKAGE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(PACKAGE/'pico'))
import update_boot as boot
from remote import Remote, mac, revision
import settings
spec=importlib.util.spec_from_file_location('pico_wlan_client',PACKAGE/'computer/pico_wlan.py')
client_module=importlib.util.module_from_spec(spec);spec.loader.exec_module(client_module)
KEY=bytes(range(32))


class WlanTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.patches=[patch.object(boot,'ROOT',str(self.root)),
                      patch.object(boot,'BASE',str(self.root/'ota')),
                      patch.object(boot,'STATE',str(self.root/'ota/state.json')),
                      patch.object(boot,'trial',False),patch.object(boot,'trial_timer',None),
                      patch.object(boot,'watchdog',None),patch.object(boot,'sync',lambda:None)]
        for p in self.patches:p.start()
        (self.root/'ota').mkdir()
        (self.root/'admin_key.json').write_text(json.dumps({'key':KEY.hex()}))
        self.config=json.loads((PACKAGE/'pico/config.json').read_text())
        self.saved=dict(self.config)
        (self.root/'config.json').write_text(json.dumps(self.config))
        self.now=0;self.valid=False;self.gas=992;self.error=None;self.display_failed=False
        self.saves=[]
        self.remote=Remote(self.status,self.save,self.preview,'test-pico',0)
        self.device={'key':KEY.hex(),'device_id':'test-pico'}
        self.client=client_module.Client('192.168.4.1',self.device)
        self.client.raw=self.raw
        self.old={name:('# original '+name+'\n').encode() if name.endswith('.py') else b'<p>original</p>' for name in boot.REQUIRED}
        for name,data in self.old.items():(self.root/name).write_bytes(data)
        self.payloads={name:('# updated '+name+'\nvalue=1\n').encode() if name.endswith('.py') else b'<p>updated</p>' for name in boot.REQUIRED}
        self.manifest=self.make_manifest(self.payloads)

    def tearDown(self):
        for p in reversed(self.patches):p.stop()
        self.temp.cleanup()

    def make_manifest(self,payloads):
        return {'release':'test-release-2','files':[{'name':name,'size':len(data),'sha256':hashlib.sha256(data).hexdigest()} for name,data in payloads.items()]}

    def status(self):
        ch=[992]*9;ch[0]=self.gas
        return {'config':dict(self.config),'dirty':self.config!=self.saved,'valid':self.valid,
                'channels':ch,'error':self.error,'display_failed':self.display_failed}

    def save(self,data):
        self.config=settings.validate(dict(self.config,**data))
        self.saved=dict(self.config);self.saves.append(data)
        (self.root/'config.json').write_text(json.dumps(self.config))

    def preview(self,data):
        if set(data)-{'front_max','roof_max'}:raise ValueError('Nur Scheinwerfer')
        self.config=settings.validate(dict(self.config,**data))

    def raw(self,method,path,body=b'',headers=None):
        headers={k.lower():v for k,v in (headers or {}).items()}
        code,result=self.remote.handle(method,path,body,headers,self.now)
        if self.remote.response_nonce is not None:result=self.remote.envelope(code,result)
        return int(code.split()[0]),result

    def post(self,path,data):
        return self.client.request('POST',path,data)

    def staged(self):
        self.post('/admin/begin',self.manifest)
        for name,content in self.payloads.items():
            self.post('/admin/chunk',{'name':name,'offset':0,'data':content.hex()})

    def commit(self):
        machine=types.SimpleNamespace(WDT=lambda **kw:types.SimpleNamespace(feed=lambda:None))
        with patch.dict(sys.modules,{'machine':machine}):self.post('/admin/commit',{})

    def assert_original(self):
        for name,data in self.old.items():self.assertEqual((self.root/name).read_bytes(),data)

    def test_hmac_matches_standard_library_and_response_is_verified(self):
        for key in (KEY,b'x'*100):
            self.assertEqual(mac(key,b'test'),hmac.new(key,b'test',hashlib.sha256).hexdigest())
        self.assertEqual(self.client.status()['admin']['device_id'],'test-pico')
        raw=self.client.raw
        def forged(*args,**kwargs):
            code,value=raw(*args,**kwargs)
            if 'payload' in value:value['payload']='{"config":{"roof_max":100}}'
            return code,value
        self.client.raw=forged
        with self.assertRaisesRegex(client_module.RemoteError,'Antwort-Pruefung'):self.client.status()

    def test_light_demonstration_requires_auth_and_is_not_a_config_write(self):
        calls=[];self.remote.demo=calls.append
        code,_=self.remote.handle('POST','/admin/light-demo',b'{"action":"start"}',{},0)
        self.assertTrue(code.startswith('403'));self.assertFalse(calls)
        before=dict(self.config)
        self.post('/admin/light-demo',{'action':'start'})
        self.post('/admin/light-demo',{'action':'stop'})
        self.assertEqual(calls,['start','stop'])
        self.assertEqual(self.config,before);self.assertFalse(self.saves)
        for data in ({'action':'invalid'},{'action':'start','duration':99999},{}):
            with self.assertRaises(client_module.RemoteError):self.post('/admin/light-demo',data)
        self.assertEqual(calls,['start','stop'])

    def test_display_test_requires_auth_and_idle_and_never_writes_settings(self):
        calls=[];self.remote.display=calls.append
        code,_=self.remote.handle('POST','/admin/display',b'{"action":"test"}',{},0)
        self.assertTrue(code.startswith('403'));self.assertFalse(calls)
        self.post('/admin/display',{'action':'test'})
        self.post('/admin/display',{'action':'normal'})
        self.assertEqual(calls,['test','normal']);self.assertFalse(self.saves)
        self.valid=True
        with self.assertRaises(client_module.RemoteError):self.post('/admin/display',{'action':'test'})
        self.valid=False;self.post('/admin/begin',self.manifest)
        with self.assertRaises(client_module.RemoteError):self.post('/admin/display',{'action':'test'})
        self.assertEqual(calls,['test','normal']);self.assertFalse(self.saves)

    def test_light_demo_start_is_rejected_during_reception_failure_or_update(self):
        calls=[];self.remote.demo=calls.append
        for field in ('valid','error','display_failed'):
            setattr(self,field,True)
            with self.assertRaises(client_module.RemoteError):self.post('/admin/light-demo',{'action':'start'})
            setattr(self,field,False)
        original=self.remote.get_status
        self.remote.get_status=lambda:dict(original(),ever_valid=True)
        with self.assertRaises(client_module.RemoteError):self.post('/admin/light-demo',{'action':'start'})
        self.remote.get_status=original
        self.post('/admin/begin',self.manifest)
        with self.assertRaises(client_module.RemoteError):self.post('/admin/light-demo',{'action':'start'})
        self.post('/admin/light-demo',{'action':'stop'})
        self.assertEqual(calls,['stop'])

    def test_unauthenticated_wrong_key_and_replayed_requests_do_not_write(self):
        code,_=self.remote.handle('POST','/admin/config',b'{}',{},0)
        self.assertTrue(code.startswith('403'));self.assertFalse(self.saves)
        client=client_module.Client('192.168.4.1',dict(self.device,key='ff'*32));client.raw=self.raw
        with self.assertRaises(client_module.RemoteError):client.status()
        nonce=self.remote.nonce;path='/admin/config'
        body=json.dumps({'changes':{'front_max':40},'revision':revision(self.config)}).encode()
        signature=hmac.new(KEY,(nonce+'\nPOST\n'+path+'\n'+hashlib.sha256(body).hexdigest()).encode(),hashlib.sha256).hexdigest()
        headers={'x-admin-nonce':nonce,'x-admin-mac':signature}
        self.assertEqual(self.remote.handle('POST',path,body,headers,0)[0],'200 OK')
        self.assertTrue(self.remote.handle('POST',path,body,headers,0)[0].startswith('403'))
        self.assertEqual(self.saves,[{'front_max':40}])

    def test_wrong_device_and_missing_device_key_fail_closed(self):
        client=client_module.Client('192.168.4.1',dict(self.device,device_id='other'));client.raw=self.raw
        with self.assertRaisesRegex(client_module.RemoteError,'Anderer Pico'):client.status()
        (self.root/'admin_key.json').unlink()
        self.remote=Remote(self.status,self.save,self.preview,'test-pico',0)
        with self.assertRaisesRegex(client_module.RemoteError,'noch nicht'):self.client.status()

    def test_config_revision_partial_save_validation_and_backup(self):
        current=self.client.status()
        self.config['roof_max']=65;self.saved=dict(self.config)
        with self.assertRaisesRegex(client_module.RemoteError,'inzwischen'):
            self.post('/admin/config',{'revision':current['revision'],'changes':{'front_max':40}})
        before=dict(self.config)
        saved,result=client_module.change(self.client,{'front_max':40},self.root/'backups')
        self.assertEqual(json.loads(saved.read_text())['config'],before)
        self.assertEqual(result['config']['roof_max'],65)
        self.assertEqual(result['config']['front_max'],40)
        with self.assertRaises(client_module.RemoteError):
            client_module.change(self.client,{'roof_max':101},self.root/'backups')
        self.assertEqual(self.config['roof_max'],65)

    def test_preview_requires_explicit_adoption_and_maintenance_blocks_changes(self):
        client_module.change(self.client,{'roof_max':55},self.root/'backups',preview=True)
        self.assertTrue(self.client.status()['dirty'])
        with self.assertRaises(client_module.RemoteError):
            client_module.change(self.client,{'front_max':40},self.root/'backups')
        client_module.change(self.client,{'front_max':40},self.root/'backups',include_preview=True)
        self.assertEqual(self.saved['roof_max'],55)
        self.post('/admin/begin',self.manifest)
        with self.assertRaises(client_module.RemoteError):
            client_module.change(self.client,{'front_max':60},self.root/'backups')

    def test_protected_paths_bad_manifests_and_capacity_are_rejected(self):
        for name in ('boot.py','update_boot.py','secrets.py','wifi.json','admin_key.json','../main.py','/main.py','.hidden.py'):
            bad=dict(self.payloads);bad[name]=b'value=2\n'
            with self.assertRaises(client_module.RemoteError):self.post('/admin/begin',self.make_manifest(bad))
        incomplete=dict(self.payloads);del incomplete['main.py']
        with self.assertRaises(client_module.RemoteError):self.post('/admin/begin',self.make_manifest(incomplete))
        with patch('os.statvfs',return_value=(1,1,1,1,1)):
            with self.assertRaisesRegex(client_module.RemoteError,'Speicher'):self.post('/admin/begin',self.manifest)
        self.assert_original()

    def test_incomplete_corrupt_out_of_order_and_duplicate_chunks(self):
        self.post('/admin/begin',self.manifest)
        with self.assertRaisesRegex(client_module.RemoteError,'vollstaendig'):self.post('/admin/commit',{})
        name='main.py';content=self.payloads[name]
        with self.assertRaisesRegex(client_module.RemoteError,'reihenfolge'):
            self.post('/admin/chunk',{'name':name,'offset':1,'data':content[1:].hex()})
        chunk={'name':name,'offset':0,'data':content.hex()}
        self.post('/admin/chunk',chunk);self.post('/admin/chunk',chunk)
        self.assertEqual(self.remote.received[name],len(content))
        with self.assertRaises(client_module.RemoteError):
            self.post('/admin/chunk',dict(chunk,data=(b'X'+content[1:]).hex()))
        name='core.py';content=self.payloads[name]
        with self.assertRaisesRegex(client_module.RemoteError,'Pruefsumme'):
            self.post('/admin/chunk',{'name':name,'offset':0,'data':(b'X'+content[1:]).hex()})
        self.assertNotIn(name,self.remote.verified)
        self.assert_original()

    def test_invalid_python_is_not_committable(self):
        self.payloads['main.py']=b'def broken(:\n'
        self.manifest=self.make_manifest(self.payloads)
        self.post('/admin/begin',self.manifest)
        with self.assertRaises(client_module.RemoteError):
            self.post('/admin/chunk',{'name':'main.py','offset':0,'data':self.payloads['main.py'].hex()})
        self.assertNotIn('main.py',self.remote.verified)
        self.assert_original()

    def test_disconnect_timeout_gas_and_reboot_during_upload_leave_old_version(self):
        self.valid=True;self.gas=1811
        with self.assertRaises(client_module.RemoteError):self.post('/admin/begin',self.manifest)
        self.gas=992;self.post('/admin/begin',self.manifest)
        self.gas=172;self.remote.step(10)
        self.assertFalse(self.remote.maintenance)
        self.gas=992;self.post('/admin/begin',self.manifest)
        self.remote.step(45001);self.assertFalse(self.remote.maintenance)
        self.post('/admin/begin',self.manifest)
        restarted=Remote(self.status,self.save,self.preview,'test-pico',0)
        self.assertFalse(restarted.maintenance)
        self.assertFalse(boot.recover())
        self.assert_original()

    def test_staging_does_not_touch_active_files_and_commit_snapshots_config(self):
        self.staged();self.assert_original()
        self.commit();self.assert_original()
        state=boot.state()
        self.assertEqual(state['phase'],'pending')
        self.assertEqual(set(state['backup']),set(boot.REQUIRED)|{'config.json'})
        self.assertEqual(json.loads((self.root/'ota/backup/config.json').read_text()),self.saved)
        self.assertTrue(self.remote.maintenance)

    def test_trial_boot_confirm_and_next_boot_keep_new_release(self):
        self.staged();self.commit()
        self.assertTrue(boot.recover());boot.trial=True
        for name,data in self.payloads.items():self.assertEqual((self.root/name).read_bytes(),data)
        self.remote=Remote(self.status,self.save,self.preview,'test-pico',0)
        self.now=1000
        with self.assertRaisesRegex(client_module.RemoteError,'noch nicht'):self.post('/admin/confirm',{'release':'test-release-2'})
        self.now=4000;self.error=('DISPLAY','bad')
        with self.assertRaises(client_module.RemoteError):self.post('/admin/confirm',{'release':'test-release-2'})
        self.error=None
        with self.assertRaises(client_module.RemoteError):self.post('/admin/confirm',{'release':'wrong'})
        self.post('/admin/confirm',{'release':'test-release-2'})
        self.assertFalse(boot.trial);self.assertFalse(boot.recover())
        self.assertEqual(boot.state()['release'],'test-release-2')
        self.assertEqual((self.root/'admin_key.json').read_text(),json.dumps({'key':KEY.hex()}))

    def test_unconfirmed_trial_restores_code_and_previous_configuration(self):
        self.staged();self.commit();boot.recover()
        (self.root/'config.json').write_text('{"broken-new-schema":true}')
        self.assertFalse(boot.recover())
        self.assert_original()
        self.assertEqual(json.loads((self.root/'config.json').read_text()),self.saved)
        self.assertEqual(boot.state()['rolled_back'],'test-release-2')

    def test_power_loss_during_install_or_rollback_can_be_recovered(self):
        self.staged();self.commit()
        original=boot.copy_file
        calls=[]
        def interrupted(src,dst,feed=None):
            original(src,dst,feed);calls.append(dst)
            if len(calls)==3:raise OSError('power lost')
        with patch.object(boot,'copy_file',interrupted):
            with self.assertRaises(OSError):boot.recover()
        self.assertEqual(boot.state()['phase'],'trial')
        calls.clear()
        with patch.object(boot,'copy_file',interrupted):
            with self.assertRaises(OSError):boot.recover()
        self.assertEqual(boot.state()['phase'],'trial')
        boot.recover();self.assert_original()
        self.assertEqual(boot.state()['phase'],'confirmed')

    def test_boot_wrapper_never_confirms_partial_copy_and_arms_independent_timer(self):
        self.staged();self.commit()
        original=boot.copy_file
        def interrupted(src,dst,feed=None):
            original(src,dst,feed)
            raise OSError('power lost')
        timers=[]
        class Timer:
            ONE_SHOT=0
            def __init__(self,*args):timers.append(self)
            def init(self,**kwargs):self.args=kwargs
            def deinit(self):self.stopped=True
        machine=types.SimpleNamespace(WDT=lambda **kw:types.SimpleNamespace(feed=lambda:None),Timer=Timer,reset=lambda:None)
        with patch.dict(sys.modules,{'machine':machine}),patch.object(boot,'copy_file',interrupted):
            with self.assertRaises(OSError):boot.boot()
        self.assertEqual(boot.state()['phase'],'trial')
        with patch.dict(sys.modules,{'machine':machine}):boot.boot()
        self.assert_original()
        self.remote.restart_at=None;self.remote.manifest=None
        self.staged();self.commit()
        with patch.dict(sys.modules,{'machine':machine}):boot.boot()
        self.assertTrue(boot.trial)
        self.assertEqual(timers[-1].args['period'],90000)
        self.assertTrue(timers[-1].args['hard'])
        boot.confirm('test-release-2');self.assertTrue(timers[-1].stopped)

    def test_unsupported_trial_timer_forces_restart_for_recovery(self):
        self.staged();self.commit()
        resets=[]
        class Timer:
            ONE_SHOT=0
            def __init__(self,*args):pass
            def init(self,**kwargs):raise TypeError('unsupported timer mode')
        machine=types.SimpleNamespace(WDT=lambda **kw:types.SimpleNamespace(feed=lambda:None),
                                      Timer=Timer,reset=lambda:resets.append(True))
        with patch.dict(sys.modules,{'machine':machine}):
            with self.assertRaises(TypeError):boot.boot()
        self.assertEqual(resets,[True])
        self.assertEqual(boot.state()['phase'],'trial')
        boot.recover();self.assert_original()

    def test_bad_staged_hash_at_boot_cannot_touch_live_files(self):
        self.staged();self.commit()
        (self.root/'ota/stage/core.py').write_text('corrupt')
        with self.assertRaises(ValueError):boot.recover()
        self.assert_original()

    def test_backup_failure_never_schedules_activation(self):
        self.staged()
        with patch.object(boot,'copy_file',side_effect=OSError('disk')):
            with self.assertRaises(client_module.RemoteError):self.commit()
        self.assertEqual(boot.state()['phase'],'confirmed')
        self.assertIsNone(self.remote.restart_at)
        self.assert_original()

    def test_new_module_is_removed_when_trial_rolls_back(self):
        self.payloads['sound.py']=b'value=0\n';self.manifest=self.make_manifest(self.payloads)
        self.staged();self.commit();boot.recover()
        self.assertTrue((self.root/'sound.py').exists())
        boot.recover();self.assertFalse((self.root/'sound.py').exists());self.assert_original()

    def test_public_legacy_api_cannot_write_even_with_its_old_csrf_token(self):
        # Import the HTTP parser without opening any socket or a physical device.
        import time
        with patch.object(time,'ticks_ms',lambda:0,create=True),patch.object(time,'ticks_diff',lambda a,b:a-b,create=True):
            spec=importlib.util.spec_from_file_location('test_wlan_web',PACKAGE/'pico/web.py')
            web=importlib.util.module_from_spec(spec);spec.loader.exec_module(web)
        handler=web.Web.__new__(web.Web)
        handler.browser_action=None
        handler.remote=self.remote;handler.token='old-web-token'
        handler.save_config=lambda data:self.fail('Public write must never be called')
        results=[];handler.reply=lambda *args:results.append(args)
        body=b'{"front_max":100}'
        handler.rx=bytearray(b'POST /api/config HTTP/1.1\r\nX-Config-Token: old-web-token\r\nContent-Type: application/json\r\nContent-Length: '+str(len(body)).encode()+b'\r\n\r\n'+body)
        handler.request()
        self.assertEqual(results[0][0],'403 Forbidden');self.assertFalse(self.saves)

    def run_host_upload(self, lose_commit_reply=False, lose_chunk_reply=False):
        bundle=self.root/'bundle';(bundle/'pico').mkdir(parents=True)
        (bundle/'OTA-MANIFEST.json').write_text(json.dumps(self.manifest))
        for name,data in self.payloads.items():(bundle/'pico'/name).write_bytes(data)
        def advance(_):
            self.now+=1000
            if boot.state()['phase']=='pending':
                boot.trial=boot.recover()
                self.remote=Remote(self.status,self.save,self.preview,'test-pico',self.now)
        if lose_commit_reply:
            normal=self.client.raw
            def dropped(method,path,*args,**kwargs):
                result=normal(method,path,*args,**kwargs)
                if path=='/admin/commit':raise OSError('lost reply')
                return result
            self.client.raw=dropped
        if lose_chunk_reply:
            normal=self.client.raw
            dropped_once=[]
            def chunk_dropped(method,path,*args,**kwargs):
                result=normal(method,path,*args,**kwargs)
                if path=='/admin/chunk' and not dropped_once:
                    dropped_once.append(True)
                    raise OSError('lost chunk acknowledgement')
                return result
            self.client.raw=chunk_dropped
        machine=types.SimpleNamespace(WDT=lambda **kw:types.SimpleNamespace(feed=lambda:None))
        with patch.dict(sys.modules,{'machine':machine}),patch.object(client_module.time,'sleep',advance),patch.object(client_module.time,'monotonic',lambda:self.now/1000):
            saved,status=client_module.upload(self.client,bundle,self.root/'backups',log=lambda message:None)
        self.assertTrue(saved.exists())
        self.assertEqual(status['admin']['release'],'test-release-2')
        self.assertFalse(status['admin']['trial']);self.assertFalse(status['admin']['maintenance'])
        self.assert_original_backup()

    def assert_original_backup(self):
        for name,data in self.old.items():
            self.assertEqual((self.root/'ota/backup'/name).read_bytes(),data)

    def test_desktop_upload_end_to_end_with_readback_and_confirmation(self):
        self.run_host_upload()

    def test_desktop_handles_lost_commit_reply_without_second_commit(self):
        self.run_host_upload(lose_commit_reply=True)

    def test_desktop_checks_progress_before_retrying_lost_chunk_acknowledgement(self):
        self.run_host_upload(lose_chunk_reply=True)

    def test_home_wlan_connect_is_nonblocking_and_failure_keeps_ap_untouched(self):
        wifi_path=self.root/'wifi.json'
        wifi_path.write_text(json.dumps({'enabled':True,'ssid':'home','password':'private-password'}))
        calls=[]
        class Station:
            connected=False
            def active(self,value):calls.append(('active',value))
            def connect(self,ssid,password):calls.append(('connect',ssid));self.connected=True
            def disconnect(self):self.connected=False
            def isconnected(self):return self.connected
            def ifconfig(self):return ('192.168.1.25','mask','gw','dns')
        network=types.SimpleNamespace(STA_IF=0,WLAN=lambda interface:Station(),hostname=lambda name:None)
        builtin_open=open
        def local_open(name,*args,**kwargs):
            return builtin_open(wifi_path if name=='wifi.json' else name,*args,**kwargs)
        with patch.dict(sys.modules,{'network':network}),patch('builtins.open',local_open):
            spec=importlib.util.spec_from_file_location('test_station',PACKAGE/'pico/wifi.py')
            module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
            station=module.HomeWifi()
            self.assertEqual(calls,[('active',True)])
            station.step(0)
            self.assertEqual(calls,[('active',True),('connect','home')])
            self.assertEqual(station.status()['ip'],'192.168.1.25')
            network.WLAN=lambda interface:(_ for _ in ()).throw(OSError('failed'))
            self.assertIn('Hotspot',module.HomeWifi().status()['error'])

    def test_ap_is_open_and_station_credentials_are_not_overwritten_by_ota(self):
        source=(PACKAGE/'pico/main.py').read_text()
        self.assertIn('ap.config(essid=AP_SSID, security=0)',source)
        self.assertNotIn('AP_PASSWORD',source)
        (self.root/'wifi.json').write_text('{"ssid":"private"}')
        self.staged();self.commit();boot.recover();boot.recover()
        self.assertEqual((self.root/'wifi.json').read_text(),'{"ssid":"private"}')


if __name__=='__main__':unittest.main()
