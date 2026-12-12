"""Authenticated configuration and staged application updates; no remote REPL."""
import os
import json
import hashlib
import binascii
import gc
from core import ticks_diff, percent
import update_boot as recovery


def hexdigest(data):
    return binascii.hexlify(hashlib.sha256(data).digest()).decode()


def mac(key, message):
    if len(key) > 64:
        key = hashlib.sha256(key).digest()
    key = key + b'\0' * (64 - len(key))
    inner = hashlib.sha256(bytes(b ^ 0x36 for b in key) + message).digest()
    return hexdigest(bytes(b ^ 0x5c for b in key) + inner)


def equal(a, b):
    if not isinstance(a, str) or len(a) != len(b):
        return False
    diff = 0
    for x, y in zip(a, b):
        diff |= ord(x) ^ ord(y)
    return diff == 0


def revision(config):
    return hexdigest(json.dumps(sorted(config.items())).encode())


class Remote:
    def __init__(self, status, save, preview, device_id, now, demo=None, busy=None, display=None):
        self.get_status, self.save, self.preview = status, save, preview
        self.demo = demo
        self.display = display
        self.external_busy = busy
        self.device_id = device_id
        self.started = now
        self.key = None
        try:
            data = recovery.read_json(recovery.active_path('admin_key.json'))
            key = data['key']
            if len(key) == 64 and all(c in '0123456789abcdef' for c in key):
                self.key = binascii.unhexlify(key)
        except (OSError, ValueError, TypeError, KeyError):
            pass
        self.nonce = self.new_nonce()
        self.manifest = None
        self.received = {}
        self.verified = set()
        self.touched = now
        self.restart_at = None
        self.note = ''
        self.response_nonce = None

    def new_nonce(self):
        return binascii.hexlify(os.urandom(24)).decode()

    @property
    def maintenance(self):
        return (self.manifest is not None or recovery.trial or self.restart_at is not None or
                bool(self.external_busy and self.external_busy()))

    def info(self):
        state = recovery.state()
        release = state['manifest']['release'] if state.get('phase') == 'trial' else state.get('release', state.get('previous', recovery.BASE_RELEASE))
        return {'protocol': recovery.PROTOCOL, 'device_id': self.device_id,
                'release': release, 'trial': recovery.trial,
                'maintenance': self.maintenance, 'ready': self.key is not None,
                'received': self.received, 'note': self.note,
                'rolled_back': state.get('rolled_back')}

    def authenticate(self, method, path, body, headers):
        nonce = headers.get('x-admin-nonce')
        if self.key is None or not equal(nonce, self.nonce):
            return False
        signed = (nonce + '\n' + method + '\n' + path + '\n' + hexdigest(body)).encode()
        if not equal(headers.get('x-admin-mac'), mac(self.key, signed)):
            return False
        self.nonce = self.new_nonce()  # Single use, including rejected authenticated requests.
        return True

    def stationary(self, status):
        return (not status['valid'] or
                abs(percent(status['channels'][0], status['config']['brake_center'])) <=
                status['config']['kitt_deadband'])

    def cancel(self):
        if self.restart_at is not None or recovery.trial:
            raise ValueError('Neustart oder Teststart laeuft')
        self.manifest = None
        self.received = {}
        self.verified = set()
        self.note = 'Uebertragung abgebrochen; bisherige Software aktiv'

    def step(self, now):
        if self.restart_at is not None and ticks_diff(now, self.restart_at) >= 500:
            import machine
            machine.reset()
        if self.manifest is not None and self.restart_at is None:
            if ticks_diff(now, self.touched) > 45000 or not self.stationary(self.get_status()):
                self.cancel()

    def envelope(self, code, result):
        payload = json.dumps(result)
        signed = (self.response_nonce + '\n' + code.split()[0] + '\n' + hexdigest(payload.encode())).encode()
        return {'payload': payload, 'mac': mac(self.key, signed)}

    def handle(self, method, path, body, headers, now):
        self.response_nonce = None
        if method == 'GET' and path == '/admin/challenge':
            return '200 OK', {'protocol': recovery.PROTOCOL, 'device_id': self.device_id,
                              'nonce': self.nonce, 'ready': self.key is not None}
        if not self.authenticate(method, path, body, headers):
            return '403 Forbidden', {'error': 'Wartungsschluessel erforderlich'}
        self.response_nonce = headers.get('x-admin-nonce')
        try:
            data = json.loads(body.decode()) if body else {}
            if not isinstance(data, dict):
                raise ValueError('JSON-Objekt erforderlich')
            status = self.get_status()
            if method == 'GET' and path == '/admin/status':
                result = dict(status)
                result['admin'] = self.info()
                result['revision'] = revision(status['config'])
                return '200 OK', result
            if method != 'POST':
                return '404 Not Found', {'error': 'Nicht gefunden'}
            if path in ('/admin/config', '/admin/brightness'):
                if self.maintenance:
                    raise ValueError('Wartung laeuft')
                if data.get('revision') != revision(status['config']):
                    return '409 Conflict', {'error': 'Werte inzwischen geaendert; neu lesen'}
                if path == '/admin/config' and status['dirty'] and not data.get('include_preview', False):
                    return '409 Conflict', {'error': 'Ungespeicherte Vorschau vorhanden'}
                changes = data.get('changes')
                if not isinstance(changes, dict) or not changes:
                    raise ValueError('Keine Aenderungen')
                (self.save if path == '/admin/config' else self.preview)(changes)
            elif path == '/admin/display':
                if self.display is None or set(data) != {'action'} or data['action'] not in ('test','normal'):
                    raise ValueError('Ungueltiger Displaytest')
                if self.maintenance or status['valid']:
                    raise ValueError('Displaytest nur mit ausgeschaltetem Sender ohne Wartung')
                self.display(data['action'])
            elif path == '/admin/light-demo':
                if self.demo is None or set(data) != {'action'} or data['action'] not in ('start', 'stop'):
                    raise ValueError('Ungueltige Lichtvorfuehrung')
                if data['action'] == 'start' and (self.maintenance or status['valid'] or
                        status.get('ever_valid') or status.get('error') or status.get('display_failed')):
                    raise ValueError('Vorfuehrung nur nach Neustart mit ausgeschaltetem Sender ohne Wartung')
                self.demo(data['action'])
            elif path == '/admin/wifi':
                if self.maintenance or not self.stationary(status):
                    raise ValueError('WLAN-Einrichtung nur im Stillstand ohne Wartung')
                if status['dirty']:
                    raise ValueError('Zuerst vorhandene Einstellungen speichern')
                from wifi import decrypt_config, merge_legacy
                config = decrypt_config(data, self.key, self.device_id)
                target = recovery.active_path('wifi.json')
                if recovery.exists(target):
                    previous = recovery.read_json(target)
                    config = merge_legacy(previous, config)
                    recovery.write_json(recovery.active_path('wifi.previous.json'), previous)
                recovery.write_json(target, config)
                self.restart_at = now
                self.note = 'WLAN gespeichert; Neustart, Pico-Hotspot bleibt erreichbar'
            elif path == '/admin/begin':
                if self.maintenance or not self.stationary(status):
                    raise ValueError('Update nur ohne Gas/Bremse und ohne laufende Wartung')
                if status['dirty']:
                    raise ValueError('Zuerst vorhandene Einstellungen speichern')
                manifest = recovery.validate_manifest(data)
                stats = os.statvfs(recovery.ROOT)
                needed = sum(e['size'] for e in manifest['files']) * 2 + 131072
                if stats[1] * stats[4] < needed:
                    raise ValueError('Zu wenig Speicher fuer Update und Sicherung')
                recovery.mkdir(recovery.BASE)
                recovery.clean_dir(recovery.BASE + '/stage')
                self.manifest = manifest
                self.received = {e['name']: 0 for e in manifest['files']}
                self.verified = set()
                self.touched = now
                self.note = 'Software wird uebertragen'
            elif path == '/admin/chunk':
                if self.manifest is None or self.restart_at is not None:
                    raise ValueError('Kein offenes Update')
                if not self.stationary(status):
                    self.cancel()
                    raise ValueError('Gas/Bremse: Update abgebrochen')
                name, offset, encoded = data.get('name'), data.get('offset'), data.get('data')
                if (name not in self.received or type(offset) is not int or offset < 0 or
                        not isinstance(encoded, str) or not 2 <= len(encoded) <= 1024 or len(encoded) % 2):
                    raise ValueError('Ungueltiger Dateiblock')
                content = binascii.unhexlify(encoded)
                entry = next(e for e in self.manifest['files'] if e['name'] == name)
                if offset + len(content) > entry['size']:
                    raise ValueError('Block groesser als Datei')
                target = recovery.BASE + '/stage/' + name
                if offset < self.received[name]:
                    with open(target, 'rb') as f:
                        f.seek(offset)
                        if f.read(len(content)) != content or offset + len(content) > self.received[name]:
                            raise ValueError('Widerspruechlicher wiederholter Block')
                else:
                    if offset != self.received[name]:
                        raise ValueError('Falsche Blockreihenfolge')
                    with open(target, 'wb' if offset == 0 else 'ab') as f:
                        f.write(content)
                    self.received[name] += len(content)
                if self.received[name] == entry['size'] and name not in self.verified:
                    if recovery.digest_file(target) != entry['sha256']:
                        raise ValueError('Datei-Pruefsumme stimmt nicht')
                    if name.endswith('.py'):
                        with open(target) as f:
                            code = compile(f.read(), name, 'exec')
                        del code
                        gc.collect()
                    self.verified.add(name)
                self.touched = now
            elif path == '/admin/commit':
                if self.manifest is None or self.restart_at is not None or not self.stationary(status):
                    raise ValueError('Kein aktivierbares Update')
                if self.verified != set(self.received):
                    raise ValueError('Update noch nicht vollstaendig geprueft')
                import machine
                feed = machine.WDT(timeout=2000).feed
                recovery.clean_dir(recovery.BASE + '/backup')
                backup = {}
                for name in list(self.received) + ['config.json']:
                    source = recovery.active_path(name)
                    if recovery.exists(source):
                        recovery.copy_file(source, recovery.BASE + '/backup/' + name, feed)
                        backup[name] = recovery.digest_file(recovery.BASE + '/backup/' + name, feed)
                    else:
                        backup[name] = None
                recovery.write_json(recovery.STATE, {'phase': 'pending', 'manifest': self.manifest,
                    'backup': backup, 'previous': self.info()['release']})
                self.restart_at = now
                self.note = 'Neustart mit neuer Software'
            elif path == '/admin/cancel':
                self.cancel()
            elif path == '/admin/confirm':
                if (status.get('error') or status.get('display_failed') or
                        ticks_diff(now, self.started) < 3000):
                    raise ValueError('Neustart noch nicht fehlerfrei geprueft')
                if not recovery.trial or data.get('release') != self.info()['release']:
                    raise ValueError('Kein passender Teststart')
                self.save({})  # Persist newly migrated defaults before accepting this version.
                recovery.confirm(data.get('release'))
                self.note = 'Neue Version bestaetigt'
            else:
                return '404 Not Found', {'error': 'Nicht gefunden'}
            return '200 OK', {'ok': True}
        except (ValueError, TypeError, KeyError, SyntaxError) as exc:
            return '400 Bad Request', {'error': str(exc)}
        except MemoryError:
            gc.collect()
            if self.restart_at is None and not recovery.trial:
                self.cancel()
            return '503 Service Unavailable', {'error': 'Zu wenig Arbeitsspeicher; Uebertragung abgebrochen'}
        except ImportError:
            return '503 Service Unavailable', {'error': 'Erforderliches Softwaremodul fehlt; nichts bestaetigt'}
        except OSError:
            return '500 Internal Server Error', {'error': 'Speicherzugriff fehlgeschlagen; Update nicht bestaetigt'}
