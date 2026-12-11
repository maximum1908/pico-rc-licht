"""Optional home WLAN; AP remains available. No blocking connection wait."""
import network
import json
from core import ticks_diff
import update_boot as storage

MAX_PROFILES = 8


def profiles_config(value):
    # Read old single-network files without rewriting them until a user saves.
    if isinstance(value, dict) and set(value) == {'enabled', 'ssid', 'password'}:
        legacy = validate_config(value)
        value = {'version': 2, 'enabled': legacy['enabled'], 'profiles':
                 [{'ssid': legacy['ssid'], 'password': legacy['password']}] if legacy['ssid'] else []}
    if (not isinstance(value, dict) or set(value) != {'version', 'enabled', 'profiles'} or
            type(value['version']) is not int or value['version'] != 2 or
            type(value['enabled']) is not bool or not isinstance(value['profiles'], list) or
            len(value['profiles']) > MAX_PROFILES):
        raise ValueError('Ungueltige WLAN-Liste')
    names = set()
    for profile in value['profiles']:
        if (not isinstance(profile, dict) or set(profile) != {'ssid', 'password'} or
                not isinstance(profile['ssid'], str) or not 1 <= len(profile['ssid'].encode()) <= 32 or
                not isinstance(profile['password'], str) or
                not (profile['password'] == '' or 8 <= len(profile['password'].encode()) <= 63) or
                profile['ssid'] in names):
            raise ValueError('WLAN-Name oder Passwort ungueltig oder doppelt')
        names.add(profile['ssid'])
    return value


def validate_config(value):
    if not isinstance(value, dict) or set(value) != {'enabled', 'ssid', 'password'}:
        raise ValueError('WLAN-Konfiguration ungueltig')
    if (type(value['enabled']) is not bool or not isinstance(value['ssid'], str)
            or not isinstance(value['password'], str)):
        raise ValueError('WLAN-Konfiguration ungueltig')
    if value['enabled'] and (not 1 <= len(value['ssid'].encode()) <= 32
                            or not 8 <= len(value['password'].encode()) <= 63):
        raise ValueError('WLAN-Name oder Passwortlaenge ungueltig')
    return value


def merge_legacy(previous, new):
    """Keep other saved networks when the authenticated Mac adds one network."""
    validate_config(new)
    if not isinstance(previous, dict) or previous.get('version') != 2:
        return new
    current = profiles_config(previous)
    profiles = [dict(p) for p in current['profiles'] if p['ssid'] != new['ssid']]
    if new['ssid']:
        profiles.insert(0, {'ssid': new['ssid'], 'password': new['password']})
    return profiles_config({'version': 2, 'enabled': new['enabled'], 'profiles': profiles})


def decrypt_config(data, key, device_id):
    """Only call AFTER verifying the request HMAC; never accept plaintext keys."""
    try:
        import cryptolib
        import binascii
        from remote import mac
        if (set(data) != {'scheme', 'iv', 'ciphertext'} or data['scheme'] != 'aes256-cbc-v1'
                or not isinstance(data['iv'], str) or len(data['iv']) != 32
                or not isinstance(data['ciphertext'], str)
                or not 32 <= len(data['ciphertext']) <= 2048 or len(data['ciphertext']) % 32):
            raise ValueError()
        iv = binascii.unhexlify(data['iv'])
        encrypted = binascii.unhexlify(data['ciphertext'])
        encryption_key = binascii.unhexlify(mac(key, b'pico-rc-wifi-encryption-v1'))
        plain = cryptolib.aes(encryption_key, 2, iv).decrypt(encrypted)
        padding = plain[-1]
        if not 1 <= padding <= 16 or plain[-padding:] != bytes([padding]) * padding:
            raise ValueError()
        value = json.loads(plain[:-padding].decode())
        if set(value) != {'device_id', 'wifi'} or value['device_id'] != device_id:
            raise ValueError()
        return validate_config(value['wifi'])
    except (ValueError, TypeError, KeyError, UnicodeError, IndexError):
        raise ValueError('Verschluesseltes WLAN-Paket ungueltig')


class HomeWifi:
    def __init__(self):
        self.sta = None
        self.error = None
        self.configured = False
        self.config = {'version': 2, 'enabled': True, 'profiles': []}
        self.current = None
        self.index = -1
        self.attempted_at = None
        self.scan_pending = False
        self.scan_result = []
        self.scan_error = None
        self.reconnect_pending = False
        self.reconnect_at = None
        try:
            value = storage.read_json(storage.active_path('wifi.json'), self.config)
            self.config = profiles_config(value)
            self.configured = bool(self.config['profiles']) and self.config['enabled']
            try:
                network.hostname('pico-rc-licht')
            except (AttributeError, OSError):
                pass
            self.sta = network.WLAN(network.STA_IF)
            self.sta.active(True)
        except (OSError, ValueError, KeyError, TypeError):
            self.error = 'Heim-WLAN nicht verfuegbar; Pico-Hotspot verwenden'

    def step(self, now, radio_valid=False, maintenance=False):
        # A trial must regain the home WLAN so the Mac can confirm a migration.
        # Downloads pause reconnection, but boot probation must not lock it out.
        if self.sta is None or maintenance and not storage.trial:
            return
        if self.reconnect_pending:
            if self.reconnect_at is None:self.reconnect_at = now
            if ticks_diff(now,self.reconnect_at) < 1000:return
            self.sta.disconnect()
            self.current = None;self.attempted_at = None;self.index = -1
            self.reconnect_pending = False;self.reconnect_at = None
        if self.scan_pending and not radio_valid and not maintenance:
            # The RP2 scan API is synchronous; never run it during RC reception.
            # Normal sockets/connection attempts below remain nonblocking.
            self.scan_pending = False
            try:
                import machine
                machine.WDT(timeout=8000).feed()
                result = self.sta.scan()
                unique = {}
                for row in result[:64]:
                    try:
                        ssid = row[0].decode('utf-8')
                    except (UnicodeError, AttributeError):
                        continue
                    if ssid and len(ssid.encode()) <= 32 and (ssid not in unique or row[3] > unique[ssid]['rssi']):
                        unique[ssid] = {'ssid': ssid, 'rssi': int(row[3]), 'secure': row[4] != 0}
                self.scan_result = sorted(unique.values(), key=lambda p: -p['rssi'])[:24]
                self.scan_error = None
            except OSError:
                self.scan_error = 'WLAN-Suche fehlgeschlagen; bitte erneut versuchen'
            finally:
                machine.WDT(timeout=2000).feed()
        if not self.config['enabled'] or not self.config['profiles']:
            return
        try:
            if self.sta.isconnected():
                self.error = None
                self.attempted_at = now
                return
            # Avoid reconnect/scanning channel changes while driving.
            if radio_valid:
                return
            if self.attempted_at is None or ticks_diff(now, self.attempted_at) >= 15000:
                self.index = (self.index + 1) % len(self.config['profiles'])
                profile = self.config['profiles'][self.index]
                self.sta.disconnect()
                self.sta.connect(profile['ssid'], profile['password'])
                self.current = profile['ssid']
                self.attempted_at = now
        except OSError:
            self.error = 'WLAN-Verbindung fehlgeschlagen; naechster gespeicherter Zugang folgt'
            self.attempted_at = now

    def public_profiles(self):
        return [{'ssid': p['ssid'], 'secured': bool(p['password']), 'priority': i + 1}
                for i, p in enumerate(self.config['profiles'])]

    def edit(self, data):
        if not isinstance(data, dict):
            raise ValueError('WLAN-Aktion ungueltig')
        profiles = [dict(p) for p in self.config['profiles']]
        action, ssid = data.get('action'), data.get('ssid')
        if action in ('save', 'remove', 'first'):
            if not isinstance(ssid, str) or not 1 <= len(ssid.encode()) <= 32:
                raise ValueError('WLAN-Name ungueltig')
            old = next((p for p in profiles if p['ssid'] == ssid), None)
            if action == 'save':
                password = data.get('password', old['password'] if old else None)
                if old:
                    old['password'] = password
                else:
                    profiles.append({'ssid': ssid, 'password': password})
            elif old is None:
                raise ValueError('WLAN nicht gespeichert')
            else:
                profiles.remove(old)
                if action == 'first':profiles.insert(0, old)
        else:
            raise ValueError('WLAN-Aktion ungueltig')
        new = profiles_config({'version': 2, 'enabled': True, 'profiles': profiles})
        storage.write_json(storage.active_path('wifi.json'), new)
        # Try the edited list on the next step; AP is never turned off.
        if self.sta and (action == 'first' or ssid == self.current or not self.sta.isconnected()):
            if self.sta.isconnected():
                # Let the browser receive its save acknowledgement first.
                self.reconnect_pending = True;self.reconnect_at = None
            else:
                self.current = None;self.attempted_at = None;self.index = -1
        self.config = new
        self.configured = bool(profiles)

    def request_scan(self, radio_valid):
        if radio_valid:
            raise ValueError('Fuer die WLAN-Suche bitte den Sender ausschalten')
        if self.sta is None:
            raise ValueError('WLAN nicht verfuegbar')
        self.scan_pending = True

    def status(self):
        if self.sta is None:
            return {'connected': False, 'ip': None, 'error': self.error, 'configured': self.configured, 'code': None}
        try:
            connected = self.sta.isconnected()
            code = self.sta.status() if hasattr(self.sta, 'status') else None
            failure = self.error
            for constant, message in (
                    ('STAT_WRONG_PASSWORD', 'Heim-WLAN: Passwort abgelehnt'),
                    ('STAT_NO_AP_FOUND', 'Heim-WLAN: kein passender 2.4-GHz-Zugang gefunden'),
                    ('STAT_CONNECT_FAIL', 'Heim-WLAN: Verbindung abgelehnt')):
                if code is not None and code == getattr(network, constant, object()):
                    failure = message
            return {'connected': connected, 'ip': self.sta.ifconfig()[0] if connected else None,
                    'error': failure, 'configured': self.configured, 'code': code}
        except OSError:
            return {'connected': False, 'ip': None, 'error': 'Pico-Hotspot verwenden'}


class Discovery:
    def __init__(self, device_id):
        import socket
        self.socket = None
        self.payload = json.dumps({'device_id': device_id, 'protocol': 1, 'name': 'Pico-RC-Licht'}).encode()
        try:
            self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self.socket.bind(('0.0.0.0', 38931))
            self.socket.setblocking(False)
        except OSError:
            if self.socket:
                self.socket.close()
            self.socket = None

    def step(self):
        if self.socket:
            try:
                data, address = self.socket.recvfrom(64)
                if data == b'PICO_RC_DISCOVER_V1':
                    self.socket.sendto(self.payload, address)
            except OSError:
                pass
