#!/usr/bin/env python3
"""Pico RC maintenance client. Standard-library maintenance; cryptography for encrypted WLAN setup."""
import argparse
import ast
from datetime import datetime
import hashlib
import hmac
import http.client
import ipaddress
import json
import os
from pathlib import Path
import socket
import time
import urllib.parse
import zipfile


class RemoteError(RuntimeError):
    pass


def encrypt_wifi(key, device_id, config):
    """AES-CBC with a separate derived key; Client.request authenticates ciphertext."""
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    if (not isinstance(config, dict) or set(config) != {'enabled', 'ssid', 'password'}
            or type(config['enabled']) is not bool or not isinstance(config['ssid'], str)
            or not isinstance(config['password'], str)):
        raise ValueError('Ungueltige WLAN-Datei')
    if config['enabled'] and (not 1 <= len(config['ssid'].encode()) <= 32
                             or not 8 <= len(config['password'].encode()) <= 63):
        raise ValueError('WLAN-Name oder Passwortlaenge ungueltig')
    plain = json.dumps({'device_id': device_id, 'wifi': config}, separators=(',', ':')).encode()
    padding = 16 - len(plain) % 16
    plain += bytes([padding]) * padding
    iv = os.urandom(16)
    encryption_key = hmac.new(key, b'pico-rc-wifi-encryption-v1', hashlib.sha256).digest()
    encryptor = Cipher(algorithms.AES(encryption_key), modes.CBC(iv)).encryptor()
    ciphertext = encryptor.update(plain) + encryptor.finalize()
    return {'scheme': 'aes256-cbc-v1', 'iv': iv.hex(), 'ciphertext': ciphertext.hex()}


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Client:
    def __init__(self, host, device, timeout=5):
        address = urllib.parse.urlsplit(host if '://' in host else 'http://' + host)
        if address.scheme != 'http' or address.username or address.password or address.path not in ('', '/') or address.query or address.fragment:
            raise ValueError('Lokale Pico-Adresse erwartet')
        self.host, self.port = address.hostname, address.port or 80
        if not self.host:
            raise ValueError('Pico-Adresse fehlt')
        # Direct HTTPConnection avoids proxies; the device key never crosses the network.
        self.device_id = device['device_id']
        self.key = bytes.fromhex(device['key'])
        if len(self.key) != 32 or not self.device_id:
            raise ValueError('Ungueltige lokale Schluesseldatei')
        self.timeout = timeout

    def raw(self, method, path, body=b'', headers=None):
        connection = http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            content = response.read(65537)
            if len(content) > 65536:
                raise RemoteError('Antwort zu gross')
            return response.status, json.loads(content.decode())
        finally:
            connection.close()

    def request(self, method, path, data=None):
        code, challenge = self.raw('GET', '/admin/challenge')
        if code != 200 or challenge.get('protocol') != 1:
            raise RemoteError('WLAN-Wartung fehlt; einmalige USB-Grundinstallation erforderlich')
        if challenge.get('device_id') != self.device_id:
            raise RemoteError('Anderer Pico: Geraetekennung passt nicht zur Schluesseldatei')
        if not challenge.get('ready'):
            raise RemoteError('Wartungsschluessel am Pico noch nicht eingerichtet')
        nonce = challenge.get('nonce')
        if not isinstance(nonce, str) or len(nonce) != 48 or any(c not in '0123456789abcdef' for c in nonce):
            raise RemoteError('Ungueltige Antwort des Pico')
        body = json.dumps(data, separators=(',', ':')).encode() if data is not None else b''
        signed = (nonce + '\n' + method + '\n' + path + '\n' + digest(body)).encode()
        signature = hmac.new(self.key, signed, hashlib.sha256).hexdigest()
        code, result = self.raw(method, path, body, {'Content-Type': 'application/json',
            'X-Admin-Nonce': nonce, 'X-Admin-Mac': signature})
        if not isinstance(result, dict) or not isinstance(result.get('payload'), str):
            raise RemoteError('Keine authentifizierte Antwort; Wartungsschluessel oder Verbindung pruefen')
        payload = result['payload']
        expected = hmac.new(self.key, (nonce + '\n' + str(code) + '\n' + digest(payload.encode())).encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(str(result.get('mac', '')), expected):
            raise RemoteError('Antwort-Pruefung fehlgeschlagen; keine weiteren Aenderungen')
        value = json.loads(payload)
        if code != 200:
            raise RemoteError(value.get('error', 'Anfrage abgelehnt'))
        return value

    def status(self):
        for attempt in range(3):
            try:
                return self.request('GET', '/admin/status')
            except (OSError, http.client.HTTPException):
                if attempt == 2:
                    raise
                time.sleep(.4)


def discover(seconds=2):
    found = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind(('', 0))
        sock.settimeout(.2)
        for host in ('255.255.255.255', '192.168.4.1'):
            try:
                sock.sendto(b'PICO_RC_DISCOVER_V1', (host, 38931))
            except OSError:
                pass
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                data, address = sock.recvfrom(1024)
                value = json.loads(data)
                if value.get('protocol') == 1 and isinstance(value.get('device_id'), str):
                    found[(value['device_id'], address[0])] = {'device_id': value['device_id'], 'host': address[0]}
            except (OSError, ValueError, AttributeError):
                pass
    # Discovery is a hint only. Client.request subsequently authenticates the peer.
    return list(found.values())


def backup(status, directory, label):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (datetime.now().strftime('%Y-%m-%d-%H%M%S-%f') + '-' + label + '.json')
    path.write_text(json.dumps(status, indent=2, ensure_ascii=False))
    path.chmod(0o600)
    return path


def change(client, values, directory, preview=False, include_preview=False):
    status = client.status()
    for key, value in values.items():
        if key not in status['config'] or type(value) is not int:
            raise ValueError('Unbekannte Einstellung oder kein Ganzzahlwert: ' + key)
        if preview and key not in ('front_max', 'roof_max'):
            raise ValueError('Live-Vorschau nur fuer Front-/Dachmaximum')
    if not preview and status['dirty'] and not include_preview:
        raise RemoteError('Ungespeicherte Vorschau vorhanden; bewusst mit --include-preview uebernehmen')
    saved = backup(status, directory, 'vor-einstellung')
    client.request('POST', '/admin/brightness' if preview else '/admin/config',
                   {'changes': values, 'revision': status['revision'], 'include_preview': include_preview})
    after = client.status()
    if any(after['config'][key] != value for key, value in values.items()):
        raise RemoteError('Ruecklesen abweichend; moeglicherweise inzwischen am Display geaendert')
    return saved, after


def load_bundle(path):
    path = Path(path)
    if path.is_dir():
        manifest = json.loads((path / 'OTA-MANIFEST.json').read_text())
        read = lambda name: (path / 'pico' / name).read_bytes()
        archive = None
    else:
        archive = zipfile.ZipFile(path)
        candidates = [n for n in archive.namelist() if n.endswith('/OTA-MANIFEST.json') or n == 'OTA-MANIFEST.json']
        if len(candidates) != 1:
            archive.close()
            raise ValueError('Genau ein WLAN-Updatepaket erwartet')
        prefix = candidates[0][:-len('OTA-MANIFEST.json')]
        manifest = json.loads(archive.read(candidates[0]))
        read = lambda name: archive.read(prefix + 'pico/' + name)
    try:
        # Same whitelist rules as the installed stable recovery layer.
        files = manifest['files']
        if not isinstance(files, list) or not 12 <= len(files) <= 24:
            raise ValueError('Ungueltiges Manifest')
        payloads = {}
        protected = {'boot.py','update_boot.py','config.json','secrets.py','wifi.json','admin_key.json'}
        total = 0
        for entry in files:
            name = entry['name']
            if (not isinstance(name, str) or name in protected or name.startswith('.') or
                    any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-' for c in name) or
                    not (name.endswith('.py') or name == 'index.html') or name in payloads):
                raise ValueError('Nicht erlaubter Updatepfad')
            if type(entry['size']) is not int or not 1 <= entry['size'] <= 65536:
                raise ValueError('Ungueltige Dateigroesse')
            data = read(name)
            total += len(data)
            if len(data) != entry['size'] or digest(data) != entry['sha256'] or total > 384000:
                raise ValueError('Paket-Pruefsumme oder Groesse falsch: ' + name)
            if name.endswith('.py'):
                ast.parse(data, filename=name)
            payloads[name] = data
        return manifest, payloads
    finally:
        if archive:
            archive.close()


def upload(client, bundle, directory, log=print, wait_seconds=100):
    manifest, payloads = load_bundle(bundle)
    before = client.status()
    saved = backup(before, directory, 'vor-softwareupdate')
    client.request('POST', '/admin/begin', manifest)
    try:
        for name, content in payloads.items():
            for offset in range(0, len(content), 256):
                chunk = {'name': name, 'offset': offset, 'data': content[offset:offset+256].hex()}
                for attempt in range(4):
                    try:
                        client.request('POST', '/admin/chunk', chunk)
                        break
                    except (OSError, http.client.HTTPException):
                        if attempt == 3:
                            raise
                        time.sleep(.5)
                        progress = client.status()['admin']
                        received = progress.get('received', {}).get(name)
                        expected_end = offset + min(256, len(content) - offset)
                        if (not progress['maintenance'] or progress['trial']
                                or received not in (offset, expected_end)):
                            raise RemoteError('Upload-Zustand verloren; aktive Software bleibt erhalten')
                        log('Dateiblock nach Verbindungsunterbrechung geprueft: '+name+' @ '+str(offset))
                time.sleep(.15)
            log('Geprueft: ' + name)
    except Exception:
        try:
            client.request('POST', '/admin/cancel', {})
        except Exception:
            pass
        raise
    # Do not blindly retry commit: a lost reply may mean that the reboot started.
    try:
        client.request('POST', '/admin/commit', {})
    except (OSError, http.client.HTTPException):
        log('Neustartantwort unterbrochen; pruefe den Wiederanlauf.')
    log('Neue Version startet; automatische Rueckkehr bleibt bis zur Bestaetigung aktiv.')
    start = time.monotonic()
    while time.monotonic() - start < wait_seconds:
        time.sleep(1)
        try:
            status = client.status()
            info = status['admin']
            if info.get('rolled_back') == manifest['release'] and not info['trial']:
                raise RemoteError('Neue Version nicht bestaetigt; vorherige Version wieder aktiv')
            if info['release'] != manifest['release']:
                continue
            if info['trial']:
                if status.get('error') or status.get('display_failed'):
                    raise RemoteError('Teststart meldet Fehler; wird automatisch zurueckgesetzt')
                try:
                    client.request('POST', '/admin/confirm', {'release': manifest['release']})
                except RemoteError as exc:
                    if 'noch nicht' in str(exc):
                        continue
                    raise
                status = client.status()
            if not status['admin']['trial'] and status['admin']['release'] == manifest['release'] and not status['admin']['maintenance']:
                backup(status, directory, 'nach-softwareupdate')
                return saved, status
        except (OSError, http.client.HTTPException, json.JSONDecodeError):
            continue
    raise RemoteError('Wiederanlauf nicht bestaetigt. Verbindung pruefen; unbestaetigte Version wird zurueckgesetzt.')


def main():
    parser = argparse.ArgumentParser(description='Pico-Licht per WLAN warten')
    parser.add_argument('--host', default='192.168.4.1')
    parser.add_argument('--device-file', type=Path)
    parser.add_argument('--backup-dir', type=Path, default=Path.home()/'Codex'/'Pico-WLAN-Sicherungen')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('discover')
    sub.add_parser('status')
    for name in ('set','preview'):
        command=sub.add_parser(name)
        command.add_argument('values', nargs='+', help='Feld=Ganzzahl')
        command.add_argument('--include-preview', action='store_true')
    command=sub.add_parser('update');command.add_argument('bundle',type=Path)
    command=sub.add_parser('wifi');command.add_argument('wifi_file',type=Path)
    sub.add_parser('cancel')
    args=parser.parse_args()
    if args.command=='discover':
        print(json.dumps(discover(),indent=2));return
    if args.device_file is None:
        parser.error('--device-file aus der einmaligen USB-Einrichtung erforderlich')
    client=Client(args.host,json.loads(args.device_file.read_text()))
    if args.command=='wifi':
        backup(client.status(),args.backup_dir,'vor-wlan-einrichtung')
        encrypted=encrypt_wifi(client.key,client.device_id,json.loads(args.wifi_file.read_text()))
        result=client.request('POST','/admin/wifi',encrypted)
    elif args.command=='status':
        result=client.status()
    elif args.command=='cancel':
        result=client.request('POST','/admin/cancel',{})
    elif args.command=='update':
        saved,result=upload(client,args.bundle,args.backup_dir)
        print('Sicherung:',saved)
    else:
        values={}
        for pair in args.values:
            key,value=pair.split('=',1)
            if key in values:raise ValueError('Doppeltes Feld: '+key)
            values[key]=int(value)
        saved,result=change(client,values,args.backup_dir,args.command=='preview',args.include_preview)
        print('Sicherung:',saved)
    print(json.dumps(result,indent=2,ensure_ascii=False))


if __name__=='__main__':
    try:
        main()
    except (RemoteError,OSError,ValueError,KeyError,http.client.HTTPException) as exc:
        raise SystemExit('Fehler: '+str(exc))
