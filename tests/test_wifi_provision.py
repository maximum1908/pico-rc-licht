import importlib.util
import json
import sys
import types
import unittest
from unittest.mock import patch
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
import test_wlan as fixture
PACKAGE, KEY, client_module = fixture.PACKAGE, fixture.KEY, fixture.client_module


class AES:
    def __init__(self,key,mode,iv):
        assert mode==2
        self.decoder=Cipher(algorithms.AES(key),modes.CBC(iv)).decryptor()
    def decrypt(self,data):
        return self.decoder.update(data)+self.decoder.finalize()


class WifiProvisionTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.WlanTests(); self.h.setUp(); self.addCleanup(self.h.tearDown)
        self.stub=patch.dict(sys.modules,{'network':types.SimpleNamespace(),
                                        'cryptolib':types.SimpleNamespace(aes=AES)})
        self.stub.start(); self.addCleanup(self.stub.stop)
        spec=importlib.util.spec_from_file_location('wifi',PACKAGE/'pico/wifi.py')
        wifi=importlib.util.module_from_spec(spec);spec.loader.exec_module(wifi)
        self.wifi=wifi
        self.module=patch.dict(sys.modules,{'wifi':wifi});self.module.start();self.addCleanup(self.module.stop)
        self.config={'enabled':True,'ssid':'test-home','password':'test-password-123'}
        self.wifi_path=self.h.root/'wifi.json'
        self.old={'enabled':False,'ssid':'','password':''}
        self.wifi_path.write_text(json.dumps(self.old))

    def sealed(self,device='test-pico'):
        return client_module.encrypt_wifi(KEY,device,self.config)

    def test_round_trip_is_encrypted_authenticated_and_preserves_lights(self):
        first,second=self.sealed(),self.sealed()
        self.assertNotEqual(first,second)
        wire=json.dumps(first)
        self.assertNotIn(self.config['password'],wire);self.assertNotIn(self.config['ssid'],wire)
        before=dict(self.h.config)
        self.h.post('/admin/wifi',first)
        self.assertEqual(json.loads(self.wifi_path.read_text()),self.config)
        self.assertEqual(json.loads((self.h.root/'wifi.previous.json').read_text()),self.old)
        self.assertEqual(self.h.config,before)
        self.assertTrue(self.h.remote.maintenance)
        self.assertIsNotNone(self.h.remote.restart_at)

    def test_plaintext_wrong_device_and_malformed_ciphertext_do_not_write(self):
        for data in (self.config,self.sealed('other-pico'),dict(self.sealed(),iv='00'),
                     dict(self.sealed(),ciphertext='ab'*32)):
            with self.assertRaises(client_module.RemoteError):self.h.post('/admin/wifi',data)
            self.assertEqual(json.loads(self.wifi_path.read_text()),self.old)
            self.assertFalse(self.h.remote.maintenance)

    def test_tampering_fails_authentication_before_decryption(self):
        raw=self.h.client.raw
        def tampered(method,path,body=b'',headers=None):
            if path=='/admin/wifi':
                value=json.loads(body);value['iv']='00'*16;body=json.dumps(value).encode()
            return raw(method,path,body,headers)
        self.h.client.raw=tampered
        with self.assertRaises(client_module.RemoteError):self.h.post('/admin/wifi',self.sealed())
        self.assertEqual(json.loads(self.wifi_path.read_text()),self.old)

    def test_moving_dirty_or_uploading_blocks_wifi_restart(self):
        self.h.valid=True;self.h.gas=1811
        with self.assertRaises(client_module.RemoteError):self.h.post('/admin/wifi',self.sealed())
        self.h.gas=992;self.h.config['roof_max']=55
        with self.assertRaises(client_module.RemoteError):self.h.post('/admin/wifi',self.sealed())
        self.h.saved=dict(self.h.config)
        self.h.post('/admin/begin',self.h.manifest)
        with self.assertRaises(client_module.RemoteError):self.h.post('/admin/wifi',self.sealed())
        self.assertEqual(json.loads(self.wifi_path.read_text()),self.old)

    def test_network_status_reports_failure_without_disclosing_credentials(self):
        home=object.__new__(self.wifi.HomeWifi)
        home.error=None;home.configured=True
        codes={'STAT_WRONG_PASSWORD':-3,'STAT_NO_AP_FOUND':-2,'STAT_CONNECT_FAIL':-1}
        with patch.object(self.wifi,'network',types.SimpleNamespace(**codes)):
            for code in (-3,-2,-1,1,3):
                home.sta=types.SimpleNamespace(isconnected=lambda:code==3,
                    status=lambda:code,ifconfig=lambda:('192.168.1.20',))
                result=home.status()
                self.assertEqual(result['code'],code)
                self.assertEqual(result['connected'],code==3)
                self.assertEqual(result['ip'],'192.168.1.20' if code==3 else None)
                self.assertEqual(bool(result['error']),code<0)
                self.assertNotIn('password',result)
            home.sta=None
            self.assertFalse(home.status()['connected'])


if __name__=='__main__':unittest.main()
