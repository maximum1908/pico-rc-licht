"""Bounded, cooperative DNS/NTP/HTTPS for the RP2 lighting loop.

No getaddrinfo, blocking TCP connect, TLS handshake or whole-file download.
Only fixed GitHub hosts; TLS certificate and hostname validation are mandatory.
"""
import socket
import select
import struct
import os
import time
from core import ticks_diff

HOSTS = ('github.com', 'api.github.com', 'objects.githubusercontent.com',
         'release-assets.githubusercontent.com', 'raw.githubusercontent.com')
AGAIN = (11, 35, 36, 114, 115, 119, -26880, -26752)


def url_parts(url):
    if not isinstance(url, str) or not url.startswith('https://') or len(url) > 4096:
        raise ValueError('Nur HTTPS-Updates von GitHub erlaubt')
    authority, _, path = url[8:].partition('/')
    if authority not in HOSTS or any(ord(c) < 33 or ord(c) > 126 for c in url) or '#' in url:
        raise ValueError('Unzulaessige Updateadresse')
    return authority, '/' + path


def dns_name(packet, offset):
    end = None
    labels = []
    visited = set()
    for _ in range(64):
        if offset >= len(packet) or offset in visited:raise ValueError('DNS-Name ungueltig')
        visited.add(offset)
        size = packet[offset];offset += 1
        if size == 0:return '.'.join(labels), end if end is not None else offset
        if size & 0xc0 == 0xc0:
            if offset >= len(packet):raise ValueError('DNS-Zeiger ungueltig')
            if end is None:end = offset + 1
            offset = ((size & 63) << 8) | packet[offset]
        elif size <= 63 and offset + size <= len(packet):
            labels.append(packet[offset:offset+size].decode().lower());offset += size
        else:raise ValueError('DNS-Name ungueltig')
    raise ValueError('DNS-Name zu lang')


class DNSQuery:
    def __init__(self, hostname, server, now):
        self.host = hostname.lower()
        self.ident = os.urandom(2)
        self.started = now
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setblocking(False)
        self.sock.connect((server, 53))
        question = b''.join(bytes((len(p),)) + p.encode() for p in hostname.split('.')) + b'\0\0\1\0\1'
        self.sock.send(self.ident + b'\x01\0\0\1\0\0\0\0\0\0' + question)

    def close(self):
        if self.sock:self.sock.close();self.sock = None

    def step(self, now):
        if ticks_diff(now, self.started) > 5000:
            self.close();raise OSError('DNS-Zeitlimit erreicht')
        try:packet = self.sock.recv(1500)
        except OSError as exc:
            if exc.args[0] in AGAIN:return None
            raise
        if len(packet) < 12 or packet[:2] != self.ident:return None
        _, flags, questions, answers, _, _ = struct.unpack('!6H', packet[:12])
        if not flags & 0x8000 or flags & 0x0200 or flags & 15 or questions != 1 or answers > 32:
            raise OSError('DNS-Antwort ungueltig')
        name, at = dns_name(packet, 12)
        if name != self.host or packet[at:at+4] != b'\0\1\0\1':
            raise OSError('DNS-Frage stimmt nicht ueberein')
        at += 4
        for _ in range(answers):
            _, at = dns_name(packet, at)
            if at + 10 > len(packet):raise OSError('DNS-Antwort verkuerzt')
            kind, cls, _, size = struct.unpack('!HHIH', packet[at:at+10]);at += 10
            if at + size > len(packet):raise OSError('DNS-Antwort verkuerzt')
            if kind == 1 and cls == 1 and size == 4:
                result = '.'.join(str(v) for v in packet[at:at+4]);self.close();return result
            at += size
        raise OSError('Keine IPv4-Adresse fuer Updatequelle')


class NetworkClock:
    def __init__(self):
        self.dns = self.sock = None
        self.started = None
        self.retry_at = None
        self.error = None

    def ready(self):
        return 2025 <= time.gmtime()[0] <= 2099

    def close(self):
        if self.dns:self.dns.close();self.dns = None
        if self.sock:self.sock.close();self.sock = None

    def set_unix_time(self, stamp):
        if type(stamp) is not int or not 1735689600 <= stamp < 4102444800:
            raise ValueError('Browser-Uhrzeit unplausibel')
        delta = 946684800 if time.gmtime(0)[0] == 2000 else 0
        value = time.gmtime(stamp - delta)
        import machine
        machine.RTC().datetime((value[0],value[1],value[2],value[6],value[3],value[4],value[5],0))
        self.close();self.started = self.retry_at = None;self.error = None

    def step(self, now, server):
        if self.ready():self.close();return True
        try:
            if self.started is None:
                if self.retry_at is not None and ticks_diff(now, self.retry_at) < 60000:return False
                self.dns = DNSQuery('pool.ntp.org', server, now);self.started = now
            if ticks_diff(now, self.started) > 10000:raise OSError('Zeitserver nicht erreichbar')
            if self.dns:
                address = self.dns.step(now)
                if address:
                    self.dns = None
                    self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    self.sock.setblocking(False);self.sock.connect((address, 123))
                    self.token = os.urandom(8)
                    self.sock.send(b'\x23' + b'\0' * 39 + self.token)
            elif self.sock:
                try:data = self.sock.recv(128)
                except OSError as exc:
                    if exc.args[0] in AGAIN:return False
                    raise
                if (len(data) < 48 or data[0] >> 6 == 3 or data[0] & 7 != 4 or
                        not 1 <= data[1] <= 15 or data[24:32] != self.token):
                    raise OSError('Zeitserver-Antwort ungueltig')
                seconds = struct.unpack('!I', data[40:44])[0]
                epoch = 3155673600 if time.gmtime(0)[0] == 2000 else 2208988800
                stamp = time.gmtime(seconds - epoch)
                if not 2025 <= stamp[0] <= 2099:raise OSError('Unplausible Netzwerkzeit')
                import machine
                machine.RTC().datetime((stamp[0],stamp[1],stamp[2],stamp[6],stamp[3],stamp[4],stamp[5],0))
                self.close();self.error = None
                return True
        except (OSError, ValueError) as exc:
            self.close();self.started = None;self.retry_at = now
            self.error = 'Zeitabfrage fehlgeschlagen: '+str(exc)
        return False


class BodyDecoder:
    """HTTP body framing; rejects truncation, ambiguous lengths and overrun."""
    def __init__(self, headers, maximum, sink):
        self.maximum, self.sink = maximum, sink
        self.count = 0
        self.finished = False
        self.buffer = b''
        transfer = headers.get('transfer-encoding')
        length = headers.get('content-length')
        if transfer and (transfer.lower() != 'chunked' or length is not None):
            raise ValueError('Ungueltige HTTP-Laenge')
        if headers.get('content-encoding', 'identity').lower() != 'identity':
            raise ValueError('Komprimierte HTTP-Antwort nicht unterstuetzt')
        self.chunked = bool(transfer)
        self.remaining = None if length is None else int(length)
        if self.remaining is not None and not 0 <= self.remaining <= maximum:
            raise ValueError('Updateantwort zu gross')
        self.chunk = None
        self.trailer = False

    def emit(self, data):
        self.count += len(data)
        if self.count > self.maximum:raise ValueError('Updateantwort zu gross')
        if data:self.sink(data)

    def feed(self, data):
        if self.finished:
            if data:raise ValueError('Daten nach HTTP-Ende')
            return
        if not self.chunked:
            if self.remaining is not None and len(data) > self.remaining:raise ValueError('HTTP-Antwort zu lang')
            self.emit(data)
            if self.remaining is not None:
                self.remaining -= len(data);self.finished = self.remaining == 0
            return
        self.buffer += data
        while self.buffer:
            if self.trailer:
                if self.buffer.startswith(b'\r\n'):
                    self.buffer = self.buffer[2:];self.finished = True
                elif b'\r\n\r\n' in self.buffer:
                    end = self.buffer.index(b'\r\n\r\n');self.buffer = self.buffer[end+4:];self.finished = True
                elif len(self.buffer) > 2048:raise ValueError('HTTP-Trailer zu gross')
                if self.finished and self.buffer:raise ValueError('Daten nach HTTP-Ende')
                return
            if self.chunk is None:
                end = self.buffer.find(b'\r\n')
                if end < 0:
                    if len(self.buffer) > 128:raise ValueError('HTTP-Chunk ungueltig')
                    return
                token = self.buffer[:end].split(b';',1)[0]
                if not token or any(c not in b'0123456789abcdefABCDEF' for c in token):raise ValueError('HTTP-Chunk ungueltig')
                self.chunk = int(token,16);self.buffer = self.buffer[end+2:]
                if self.chunk > self.maximum - self.count:raise ValueError('HTTP-Chunk zu gross')
                if self.chunk == 0:self.trailer = True;continue
            if self.chunk:
                length = min(self.chunk,len(self.buffer));self.emit(self.buffer[:length])
                self.buffer = self.buffer[length:];self.chunk -= length
            if self.chunk == 0:
                if len(self.buffer) < 2:return
                if self.buffer[:2] != b'\r\n':raise ValueError('HTTP-Chunkabschluss fehlt')
                self.buffer = self.buffer[2:];self.chunk = None

    def eof(self):
        if self.chunked and not self.finished or self.remaining not in (0,None):
            raise ValueError('Update-Download unvollstaendig')
        self.finished = True


class HTTPSDownload:
    def __init__(self, url, dns, now, maximum, sink):
        self.dns_server, self.maximum, self.sink = dns, maximum, sink
        self.redirects = 0
        self.done = False
        self.error = None
        self.sock = self.query = None
        self.count = 0
        self._start(url, now)

    def _start(self, url, now):
        self.close()
        self.host,self.path = url_parts(url)
        self.started = self.progress_at = now
        self.query = DNSQuery(self.host,self.dns_server,now)
        self.phase = 'dns'
        self.header = bytearray()
        self.body = None
        self.offset = 0

    def close(self):
        if self.query:self.query.close();self.query = None
        if self.sock:self.sock.close();self.sock = None

    def _tls(self):
        import ssl
        import sys
        from tls_roots import CA_PEM
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.load_verify_locations(cadata=CA_PEM if sys.implementation.name=='micropython' else CA_PEM.decode())
        self.sock = ctx.wrap_socket(self.sock, server_hostname=self.host, do_handshake_on_connect=False)
        self.sock.setblocking(False)
        self.request = ('GET %s HTTP/1.1\r\nHost: %s\r\nUser-Agent: Pico-RC-Licht/1\r\n'
                        'Accept: application/octet-stream\r\nAccept-Encoding: identity\r\n'
                        'Connection: close\r\n\r\n' % (self.path,self.host)).encode()
        self.phase = 'request'

    def step(self, now):
        if self.done:return True
        try:
            if ticks_diff(now,self.progress_at) > 15000 or ticks_diff(now,self.started) > 120000:
                raise OSError('Update-Download: Zeitlimit erreicht')
            if self.phase=='dns':
                address = self.query.step(now)
                if address:
                    self.query = None
                    self.sock=socket.socket();self.sock.setblocking(False)
                    try:self.sock.connect((address,443))
                    except OSError as exc:
                        if exc.args[0] not in AGAIN:raise
                    self.poll=select.poll();self.poll.register(self.sock,select.POLLOUT)
                    self.phase='connect'
                return False
            if self.phase=='connect':
                events=self.poll.poll(0)
                if events:
                    if events[0][1] & (select.POLLERR|select.POLLHUP):raise OSError('HTTPS-Verbindung fehlgeschlagen')
                    self.poll.unregister(self.sock);self._tls()
                return False
            if self.phase=='request':
                wrote=self.sock.write(self.request[self.offset:])
                if wrote:
                    self.offset+=wrote;self.progress_at=now
                    if self.offset==len(self.request):self.phase='response';self.request=None
                return False
            data=self.sock.read(1024)
            if data is None:return False
            if not data:
                if self.body is None:raise ValueError('HTTP-Antwort fehlt')
                self.body.eof()
            else:
                self.progress_at=now
                if self.body is None:
                    self.header.extend(data)
                    end=self.header.find(b'\r\n\r\n')
                    if end<0:
                        if len(self.header)>8192:raise ValueError('HTTP-Header zu gross')
                        return False
                    if end>8192:raise ValueError('HTTP-Header zu gross')
                    lines=bytes(self.header[:end]).decode().split('\r\n')
                    status=int(lines[0].split(' ')[1]);headers={}
                    for line in lines[1:]:
                        key,value=line.split(':',1);key=key.lower()
                        if key in headers and key in ('content-length','transfer-encoding','location'):
                            raise ValueError('Doppelter HTTP-Header')
                        headers[key]=value.strip()
                    if status in (301,302,303,307,308):
                        self.redirects+=1
                        if self.redirects>5:raise ValueError('Zu viele HTTPS-Weiterleitungen')
                        location=headers.get('location','')
                        if location.startswith('/'):location='https://'+self.host+location
                        self._start(location,now);return False
                    if status!=200:raise OSError('GitHub antwortet mit HTTP '+str(status))
                    self.body=BodyDecoder(headers,self.maximum,self.sink)
                    data=bytes(self.header[end+4:]);self.header=None
                self.body.feed(data)
            self.count=self.body.count
            if self.body.finished:
                self.done=True;self.close()
            return self.done
        except OSError as exc:
            # CPython SSLWantRead/Write errors use 2/3; only TLS I/O has these.
            if exc.args and (exc.args[0] in AGAIN or
                    self.phase in ('request','response') and type(exc).__name__ in ('SSLWantReadError','SSLWantWriteError')):
                return False
            self.close();self.done=True;self.error=str(exc);return True
        except (ValueError,TypeError,KeyError,IndexError,UnicodeError) as exc:
            self.close();self.done=True;self.error=str(exc);return True
