"""Optional system-curl transport for Macs where Python has no LAN access.

Authentication, device identity checks and response verification stay in Client.
No proxy, shell, redirect, credential on the command line, or TLS bypass.
"""
import json
import subprocess
import tempfile
from pico_wlan import Client, RemoteError


class CurlClient(Client):
    def raw(self, method, path, body=b'', headers=None):
        if method not in ('GET', 'POST') or not path.startswith('/admin/'):
            raise ValueError('Nur lokale Wartungsrouten erlaubt')
        with tempfile.NamedTemporaryFile(mode='w') as header_file:
            for name, value in (headers or {}).items():
                if '\n' in name+value or '\r' in name+value:
                    raise ValueError('Ungueltiger HTTP-Header')
                header_file.write(name+': '+value+'\n')
            header_file.flush()
            result = subprocess.run(['curl', '--silent', '--show-error', '--noproxy', '*',
                '--connect-timeout', str(self.timeout), '--max-time', str(self.timeout),
                '--max-filesize', '65536', '--request', method,
                '--header', '@'+header_file.name, '--data-binary', '@-',
                '--write-out', '\n%{http_code}',
                'http://'+self.host+':'+str(self.port)+path],
                input=body, capture_output=True, timeout=self.timeout+2)
        if result.returncode:
            raise OSError('Pico-HTTP-Verbindung fehlgeschlagen (curl %d)' % result.returncode)
        content, code = result.stdout.rsplit(b'\n', 1)
        if len(content)>65536:raise RemoteError('Antwort zu gross')
        return int(code), json.loads(content)
