"""Signed public GitHub Releases, staged install and existing boot rollback."""
import os
import json
import hashlib
import binascii
import gc
import update_boot as recovery
from core import ticks_diff
from firmware_meta import VERSION, BUILD, REPOSITORY, hardware
from release_key import PUBLIC_KEY
from release_verify import verify_envelope
from netfetch import HTTPSDownload, NetworkClock


def sha_hex(h):
    return binascii.hexlify(h.digest()).decode()


class StageWriter:
    """Split the signed concatenated artifact, hashing both package and files."""
    def __init__(self, manifest):
        self.manifest = manifest
        self.total_hash = hashlib.sha256()
        self.total = self.index = self.offset = 0
        self.file = None
        self.finished = False
        recovery.clean_dir(recovery.BASE + '/stage')

    def close(self):
        if self.file:self.file.close();self.file = None

    def write(self, data):
        self.total += len(data)
        if self.total > self.manifest['package_size']:raise ValueError('Updatepaket zu gross')
        self.total_hash.update(data)
        while data:
            if self.index >= len(self.manifest['files']):raise ValueError('Zusaetzliche Updatedaten')
            entry = self.manifest['files'][self.index]
            if self.file is None:
                self.file = open(recovery.BASE+'/stage/'+entry['name'],'wb')
                self.file_hash = hashlib.sha256()
            take = min(len(data), entry['size']-self.offset)
            part = data[:take];data = data[take:]
            self.file.write(part);self.file_hash.update(part);self.offset += take
            if self.offset == entry['size']:
                self.file.flush();self.close()
                if sha_hex(self.file_hash) != entry['sha256']:raise ValueError('Datei-Pruefsumme falsch: '+entry['name'])
                self.index += 1;self.offset = 0

    def finish(self):
        self.close()
        if self.index != len(self.manifest['files']) or self.total != self.manifest['package_size']:
            raise ValueError('Updatepaket unvollstaendig')
        if sha_hex(self.total_hash) != self.manifest['package_sha256']:
            raise ValueError('Paket-Pruefsumme falsch')
        recovery.sync();self.finished = True


def prepare_commit(manifest, previous, feed):
    """Old files remain active until pending is durable; trial is boot-owned."""
    small = {'release':manifest['release'],'files':manifest['files']}
    recovery.validate_manifest(small)
    for entry in small['files']:
        path=recovery.BASE+'/stage/'+entry['name']
        if recovery.digest_file(path,feed)!=entry['sha256']:
            raise ValueError('Staging-Datei wurde veraendert')
        if entry['name'].endswith('.py'):
            with open(path) as f:code=compile(f.read(),entry['name'],'exec')
            del code;gc.collect();feed()
    recovery.clean_dir(recovery.BASE+'/backup')
    backup={}
    for name in [entry['name'] for entry in small['files']]+['config.json']:
        path=recovery.active_path(name)
        if recovery.exists(path):
            recovery.copy_file(path,recovery.BASE+'/backup/'+name,feed)
            backup[name]=recovery.digest_file(recovery.BASE+'/backup/'+name,feed)
        else:backup[name]=None
    recovery.write_json(recovery.STATE,{'phase':'pending','manifest':small,
        'backup':backup,'previous':previous,'source':'signed-github','build':manifest['build']})


class GitHubUpdater:
    CHECK_MS=6*60*60*1000

    def __init__(self, status, wifi, save, now, fetcher=HTTPSDownload):
        self.get_status,self.wifi,self.save=status,wifi,save
        self.fetcher=fetcher
        self.clock=NetworkClock()
        self.fetch=self.writer=None
        self.candidate=None
        self.state='idle'
        self.message='Suche startet nach Verbindung mit dem Internet'
        self.error=None
        self.checked=False
        self.checked_at=None
        self.requested=True
        self.next_try=now
        self.started=now
        self.restart_at=None
        self.progress=0
        self.healthy_loops=0
        self.trial_state=recovery.state() if recovery.trial else None
        self.rolled_back=recovery.state().get('rolled_back')

    @property
    def maintenance(self):
        return self.state in ('downloading','verifying','backup','restarting') or self.restart_at is not None

    def status(self):
        trial = recovery.trial and self.trial_state and self.trial_state.get('source') == 'signed-github'
        return {'installed':VERSION,'build':BUILD,'state':'probation' if trial else self.state,
            'message':'Neue Version gestartet; Funktionspruefung laeuft' if trial else self.message,
            'error':self.error,'available':self.candidate['release'] if self.candidate else None,
            'notes':self.candidate['notes'] if self.candidate else '',
            'progress':98 if trial else self.progress,'checked':self.checked,'rolled_back':self.rolled_back,
            'source':'https://github.com/'+REPOSITORY+'/releases',
            'verified':self.candidate is not None,'busy':self.maintenance,
            'time_needed':not self.clock.ready()}

    def set_time(self, stamp):
        if self.maintenance or recovery.trial:raise ValueError('Update laeuft bereits')
        self.clock.set_unix_time(stamp)
        self.requested=True;self.next_try=None

    def check(self):
        if self.maintenance or recovery.trial:raise ValueError('Update laeuft bereits')
        self.requested=True;self.next_try=None

    def install(self, release):
        status=self.get_status()
        if self.maintenance or status.get('maintenance') or recovery.trial:
            raise ValueError('Andere Wartung laeuft')
        if status['valid']:
            raise ValueError('Fuer die Installation bitte den Sender ausschalten')
        if status['dirty']:
            raise ValueError('Bitte zuerst die geaenderten Einstellungen speichern')
        if status.get('error') or status.get('display_failed'):
            raise ValueError('Bitte zuerst den angezeigten Geraetefehler beheben')
        if self.candidate is None or release != self.candidate['release']:
            raise ValueError('Bitte zuerst nach einem signierten Update suchen')
        if not self.wifi.status()['connected']:
            raise ValueError('Keine Internetverbindung ueber ein gespeichertes WLAN')
        stats=os.statvfs(recovery.ROOT)
        if stats[1]*stats[4] < self.candidate['package_size']*2+131072:
            raise ValueError('Zu wenig Speicher fuer Update und Sicherung')
        self.state='downloading';self.progress=0;self.error=None
        self.message='Update wird heruntergeladen'
        self.writer=StageWriter(self.candidate)
        self.fetch=None

    def cancel(self):
        if self.state in ('backup','restarting') or recovery.trial:
            raise ValueError('Aktivierung laeuft bereits')
        if self.fetch:self.fetch.close()
        if self.writer:self.writer.close()
        self.fetch=self.writer=None
        self.state='available' if self.candidate else 'idle'
        self.message='Abgebrochen; bisherige Version unveraendert'
        self.progress=0

    def fail(self, message, now):
        if self.fetch:self.fetch.close()
        if self.writer:self.writer.close()
        self.fetch=self.writer=None
        self.state='error';self.error=message
        self.message='Bisherige Version bleibt aktiv'
        self.requested=False;self.next_try=now

    def _trial(self, now):
        if not recovery.trial or not self.trial_state or self.trial_state.get('source')!='signed-github':return
        status=self.get_status()
        if status.get('error') or status.get('display_failed'):
            self.message='Neustart meldet Fehler; bisherige Version wird wiederhergestellt'
            return  # Stable boot timer/watchdog will roll back; never self-confirm errors.
        self.healthy_loops+=1
        if ticks_diff(now,self.started)<10000 or self.healthy_loops<100:return
        if (self.trial_state['manifest']['release']!=VERSION or self.trial_state.get('build')!=BUILD):
            raise ValueError('Versionskennung nach Neustart stimmt nicht')
        self.save({})
        recovery.confirm(VERSION)
        self.state='idle';self.progress=100;self.message='Update erfolgreich installiert'
        self.requested=False;self.next_try=now

    def step(self, now):
        try:
            self._trial(now)
            if recovery.trial:return
            if self.restart_at is not None:
                if ticks_diff(now,self.restart_at)>=1000:
                    import machine
                    machine.reset()
                return
            network=self.wifi.status()
            if not network.get('connected'):
                if self.maintenance:self.fail('WLAN-Verbindung unterbrochen; bitte erneut installieren',now)
                elif not self.fetch:self.message='Internet-WLAN verbinden, um nach Updates zu suchen'
                return
            if not self.maintenance and self.get_status()['valid']:
                # Certificate/signature work can take longer than one RC frame.
                # Keep automatic checks pending until the transmitter is off.
                if self.fetch:
                    self.fetch.close();self.fetch=None;self.requested=True;self.state='idle'
                self.message='Updatepruefung wartet, bis der Sender ausgeschaltet ist'
                return
            address, _, gateway, dns = self.wifi.sta.ifconfig()
            # lwIP shares its DNS setting across AP and STA. Never send an
            # internet lookup to our own captive DNS responder.
            if dns in ('0.0.0.0', '192.168.4.1', address):
                dns = gateway if gateway not in ('0.0.0.0','192.168.4.1',address) else '1.1.1.1'
            if self.clock.error:
                dns = '1.1.1.1'  # retry independently of a stale DHCP DNS entry
            if self.maintenance and self.get_status()['valid']:
                self.fail('Sender eingeschaltet: Update abgebrochen, bisherige Version aktiv',now);return
            if not self.clock.step(now,dns):
                self.message=self.clock.error or 'Uhrzeit fuer sichere Verbindung wird abgefragt';return
            if self.state=='downloading':
                if self.fetch is None:
                    url='https://github.com/'+REPOSITORY+'/releases/download/'+self.candidate['release']+'/firmware.bin'
                    self.fetch=self.fetcher(url,dns,now,self.candidate['package_size'],self.writer.write)
                done=self.fetch.step(now)
                self.progress=min(85,self.writer.total*85//self.candidate['package_size'])
                if done:
                    if self.fetch.error:raise OSError(self.fetch.error)
                    self.writer.finish();self.fetch=None;self.state='verifying'
                    self.message='Signatur und Dateien werden vor Installation erneut geprueft'
                return
            if self.state=='verifying':
                # The exact signed bytes are retained; revalidate, never trust UI fields.
                self.candidate=verify_envelope(bytes(self.manifest_bytes),PUBLIC_KEY,hardware(),BUILD)
                self.state='backup';self.progress=90;self.message='Bisherige Version und Einstellungen werden gesichert'
                return
            if self.state=='backup':
                import machine
                prepare_commit(self.candidate,VERSION,machine.WDT(timeout=2000).feed)
                self.state='restarting';self.progress=95;self.message='Neustart und Funktionspruefung'
                self.restart_at=now;return
            if self.fetch:
                if self.fetch.step(now):
                    if self.fetch.error:raise OSError(self.fetch.error)
                    self.fetch=None
                    try:
                        self.candidate=verify_envelope(bytes(self.manifest_bytes),PUBLIC_KEY,hardware(),BUILD)
                        self.state='available';self.message='Signiertes, kompatibles Update verfuegbar'
                    except ValueError as exc:
                        if str(exc)=='Keine neuere freigegebene Version':
                            self.candidate=None;self.state='current';self.message='Installierte Version ist aktuell'
                        else:raise
                    self.checked=True;self.checked_at=now;self.next_try=now;self.error=None
                return
            wait=self.CHECK_MS if self.checked else 60000
            if not self.requested and self.next_try is not None and ticks_diff(now,self.next_try)<wait:return
            # Do not run alongside a Mac upload or an asynchronous WLAN scan.
            if self.get_status().get('maintenance') or self.wifi.scan_pending:return
            self.requested=False;self.state='checking';self.error=None
            self.candidate=None
            self.message='Neue Versionen werden gesucht'
            self.manifest_bytes=bytearray()
            url='https://github.com/'+REPOSITORY+'/releases/latest/download/release.json'
            self.fetch=self.fetcher(url,dns,now,16384,self.manifest_bytes.extend)
        except Exception as exc:
            # Optional update networking must never stop the RC lighting loop.
            # This includes a TLS capability missing from a runtime build.
            self.fail(str(exc) or 'Nicht genug Arbeitsspeicher fuer Update',now)
