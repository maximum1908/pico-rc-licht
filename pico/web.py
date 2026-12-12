"""Bounded, nonblocking HTTP service. One client; no lamp switching API."""
import socket
import select
import json
import os
from time import ticks_ms, ticks_diff


class Web:
    def __init__(self, get_status, save_config, preview_brightness, remote=None, browser_action=None):
        self.status, self.save_config = get_status, save_config
        self.preview_brightness = preview_brightness
        self.remote = remote
        self.browser_action = browser_action
        self.token = ''.join('%02x' % b for b in os.urandom(16))
        with open('index.html') as f:
            self.page = f.read().replace('__TOKEN__', self.token).encode()
        self.server = socket.socket()
        self.server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server.bind(('0.0.0.0', 80))
        self.server.listen(1)
        self.server.setblocking(False)
        self.poll = select.poll()
        self.poll.register(self.server, select.POLLIN)
        self.client = None

    def close(self):
        if self.client:
            self.poll.unregister(self.client)
            self.client.close()
        self.client = None
        self.rx = bytearray()
        self.tx = b''
        self.offset = 0

    def reply(self, code, body, content_type='application/json', location=None):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.tx = ('HTTP/1.1 %s\r\nContent-Type: %s\r\nContent-Length: %d\r\n'
                   'Connection: close\r\nCache-Control: no-store\r\n'
                   'X-Content-Type-Options: nosniff\r\n'
                   'Referrer-Policy: no-referrer\r\n%s\r\n' %
                   (code, content_type, len(body), 'Location: '+location+'\r\n' if location else '')).encode() + body
        self.offset = 0
        self.poll.modify(self.client, select.POLLOUT)

    def request(self):
        split = self.rx.find(b'\r\n\r\n')
        if split < 0:
            if len(self.rx) > 2048:
                self.reply('431 Request Header Fields Too Large', {'error': 'Header zu gross'})
            return
        if split > 2048:
            raise ValueError('Header zu gross')
        lines = bytes(self.rx[:split]).decode().split('\r\n')
        method, path, version = lines[0].split(' ')
        headers = {}
        for line in lines[1:]:
            key, value = line.split(':', 1)
            key = key.lower()
            if key in headers:
                raise ValueError('Doppelter Header')
            headers[key] = value.strip()
        if 'transfer-encoding' in headers:
            raise ValueError('Chunked nicht unterstuetzt')
        length = int(headers.get('content-length', '0'))
        limit = 8192 if path.startswith(('/admin/', '/api/')) else 2048
        if not 0 <= length <= limit:
            raise ValueError('Inhalt zu gross')
        if len(self.rx) < split + 4 + length:
            return
        if path.startswith('/admin/') and self.remote is not None:
            body = bytes(self.rx[split + 4:split + 4 + length])
            code, value = self.remote.handle(method, path, body, headers, ticks_ms())
            if self.remote.response_nonce is not None:
                value = self.remote.envelope(code, value)
            self.reply(code, value)
        elif method == 'GET' and path == '/':
            if (getattr(self,'peer',('',))[0].startswith('192.168.4.') and
                    headers.get('host','').split(':',1)[0] not in ('192.168.4.1','pico-rc-licht.local')):
                self.reply('302 Found',b'', 'text/plain','http://192.168.4.1/')
            else:
                self.reply('200 OK', self.page, 'text/html; charset=utf-8')
        elif method == 'GET' and path == '/api/config':
            self.reply('200 OK', self.status())
        elif method == 'GET' and path == '/api/schema':
            from web_schema import schema
            self.reply('200 OK', {'pages':schema()})
        elif method == 'POST' and self.browser_action is not None and path in (
                '/api/config','/api/brightness','/api/preview','/api/wifi/scan','/api/wifi/profiles',
                '/api/update/check','/api/update/install','/api/update/cancel','/api/time'):
            # Local UI CSRF protection. No CORS, no public lamp-switching route.
            # RP2/lwIP sockets do not implement getsockname(). Read the actual
            # interface address through the existing network status instead.
            addresses = ['192.168.4.1', 'pico-rc-licht.local']
            station = self.status().get('network', {}).get('ip')
            if station:addresses.append(station)
            hosts = addresses + [address+':80' for address in addresses]
            host = headers.get('host', '')
            origin = headers.get('origin')
            if (host not in hosts or headers.get('x-config-token') != self.token or
                    origin is not None and origin != 'http://'+host):
                self.reply('403 Forbidden', {'error':'Bitte die Seite direkt am Pico neu oeffnen'});return
            if headers.get('content-type','').split(';',1)[0] != 'application/json':
                raise ValueError('JSON erforderlich')
            data=json.loads(bytes(self.rx[split+4:split+4+length]).decode())
            if not isinstance(data,dict):raise ValueError('JSON-Objekt erforderlich')
            try:
                self.browser_action(path,data)
            except ValueError as exc:
                self.reply('409 Conflict' if str(exc).startswith('Konflikt:') else '400 Bad Request',{'error':str(exc)})
                return
            except OSError:
                self.reply('500 Internal Server Error',{'error':'Speichern fehlgeschlagen; bisherige Datei bleibt erhalten'})
                return
            self.reply('200 OK',self.status())
        elif method == 'POST' and path in ('/api/config', '/api/brightness'):
            if self.remote is not None:
                self.reply('403 Forbidden', {'error': 'Offener Hotspot: Aenderungen nur mit Wartungsschluessel'})
                return
            if headers.get('x-config-token') != self.token:
                self.reply('403 Forbidden', {'error': 'Konfigurationstoken fehlt'})
                return
            if headers.get('content-type') != 'application/json':
                raise ValueError('JSON erforderlich')
            data = json.loads(bytes(self.rx[split + 4:split + 4 + length]).decode())
            try:
                if path == '/api/brightness':
                    self.preview_brightness(data)
                else:
                    self.save_config(data)
            except OSError:
                self.reply('500 Internal Server Error', {'error': 'Flash-Speichern fehlgeschlagen'})
                return
            self.reply('200 OK', {'ok': True})
        elif method == 'GET' and getattr(self,'peer',('',))[0].startswith('192.168.4.'):
            self.reply('302 Found',b'', 'text/plain', 'http://192.168.4.1/')
        else:
            self.reply('404 Not Found', {'error': 'Nicht gefunden'})

    def step(self):
        now = ticks_ms()
        if self.client and ticks_diff(now, self.started) > 3000:
            self.close()
        for obj, event in self.poll.poll(0):
            if obj is self.server:
                try:conn, peer = self.server.accept()
                except OSError:continue
                if self.client:
                    conn.close()
                else:
                    self.close()
                    self.client = conn
                    self.peer = peer
                    conn.setblocking(False)
                    self.started = now
                    self.poll.register(conn, select.POLLIN)
                continue
            if self.client is None:
                continue
            if event & (select.POLLERR | select.POLLHUP):
                self.close()
                continue
            try:
                if event & select.POLLOUT:
                    sent = self.client.send(self.tx[self.offset:self.offset + 512])
                    if sent:
                        self.offset += sent
                    if self.offset >= len(self.tx):
                        self.close()
                elif event & select.POLLIN:
                    data = self.client.recv(512)
                    if not data:
                        self.close()
                        continue
                    self.rx.extend(data)
                    if len(self.rx) > 10240:
                        raise ValueError('Anfrage zu gross')
                    self.request()
            except ValueError as exc:
                self.reply('400 Bad Request', {'error': str(exc)})
            except OSError as exc:
                if exc.args[0] not in (11, 35):
                    self.close()
            except Exception:
                # A malformed/unsupported web request must not stop lighting.
                try:self.reply('500 Internal Server Error', {'error':'Webanfrage konnte nicht verarbeitet werden'})
                except Exception:self.close()
