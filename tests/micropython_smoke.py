"""Run with actual MicroPython 1.29 Unix, not CPython. No physical I/O."""
import sys, os, json
root = os.getcwd()
sys.path.insert(0, root + '/pico')
sys.path.insert(0, root + '/tests')
from police_turn_regression import run as police_turn_regression
assert police_turn_regression() == 2400
from release_verify import verify_envelope
from release_key import PUBLIC_KEY
from firmware_meta import TARGET
from web_schema import schema
from settings import SCHEMA
from netfetch import BodyDecoder

raw = open('releases/current/release.json', 'rb').read()
device = {'platform':'rp2', 'machine':'Raspberry Pi Pico 2 W with RP2350',
          'runtime':(1,29,0), 'target':TARGET}
release = verify_envelope(raw, PUBLIC_KEY, device, 0)
bad = json.loads(raw)
bad['signature'] = ('1' if bad['signature'][0] != '1' else '2') + bad['signature'][1:]
try:
    verify_envelope(json.dumps(bad).encode(), PUBLIC_KEY, device, 0)
    raise AssertionError('Changed signature accepted')
except ValueError:
    pass
assert sum(len(page['fields']) for page in schema()) == 36
chunks = []
decoder = BodyDecoder({'transfer-encoding':'chunked'}, 4, chunks.append)
for value in b'4\r\ntest\r\n0\r\n\r\n':decoder.feed(bytes((value,)))
assert b''.join(chunks) == b'test' and decoder.finished

class Station:
    def __init__(self):self.connected = False; self.calls = []
    def active(self, value):pass
    def connect(self, ssid, password):self.calls.append(ssid)
    def disconnect(self):self.connected = False
    def isconnected(self):return self.connected
    def status(self):return 1
station = Station()
class Network:
    STA_IF = 0
    def hostname(self, name):pass
    def WLAN(self, interface):return station
sys.modules['network'] = Network()
import update_boot as storage
# Unix lacks the RP2 flash-sync API; fixtures do not emulate flash durability.
storage.sync = lambda:None
for path in ('work', 'work/micropython-smoke'):
    try:os.mkdir(path)
    except OSError:pass
storage.ROOT = root + '/work/micropython-smoke'
storage.write_json(storage.active_path('wifi.json'),
    {'enabled':True, 'ssid':'test-home', 'password':'test-password'})
from wifi import HomeWifi
wifi = HomeWifi()
storage.trial = False
wifi.step(0, maintenance=True)
assert not station.calls
storage.trial = True
wifi.step(1, maintenance=True)
assert station.calls == ['test-home']
storage.trial = False
assert 'password' not in wifi.public_profiles()[0]

import web
class Socket:
    def setsockopt(self, *args):pass
    def bind(self, *args):pass
    def listen(self, *args):pass
    def setblocking(self, *args):pass
class Sockets:
    SOL_SOCKET = SO_REUSEADDR = 1
    def socket(self):return Socket()
class Poll:
    def register(self, *args):pass
    def modify(self, *args):pass
class Select:
    POLLIN = 1
    POLLOUT = 4
    def poll(self):return Poll()
web.socket = Sockets()
web.select = Select()
os.chdir(root + '/pico')
calls = []
app = web.Web(lambda:{'ok':True}, lambda x:None, lambda x:None,
              browser_action=lambda path,data:calls.append(data))
app.client = Socket()
config = {key:rule[0] for key,rule in SCHEMA.items()}
body = json.dumps({'changes':config,'expected':config}).encode()
for path in ('/api/preview', '/api/config'):
    app.rx = bytearray(('POST '+path+' HTTP/1.1\r\nHost: 192.168.4.1\r\n'
        'X-Config-Token: '+app.token+'\r\nContent-Type: application/json\r\n'
        'Content-Length: '+str(len(body))+'\r\n\r\n').encode()+body)
    app.request()
    assert app.tx.startswith(b'HTTP/1.1 200 OK') and len(calls[-1]['changes']) == 36
print('MICROPYTHON PASS:', release['release'], 'police + turn, RSA, corrupt signature, HTTP framing, 36-field live preview + save, trial WLAN reconnection')
