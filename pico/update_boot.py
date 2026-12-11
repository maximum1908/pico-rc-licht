"""Stable USB-installed recovery layer. Never replaced over Wi-Fi."""
import os
import json
import hashlib
import binascii

ROOT = '/'
BASE = '/ota'
STATE = BASE + '/state.json'
PROTOCOL = 1
BASE_RELEASE = '2026-11-12-heck25'
REQUIRED = ('main.py', 'settings.py', 'pins.py', 'core.py', 'buttons.py',
            'menu.py', 'lcd.py', 'panel.py', 'web.py', 'index.html', 'remote.py', 'wifi.py')
PROTECTED = ('boot.py', 'update_boot.py', 'config.json', 'secrets.py', 'wifi.json', 'admin_key.json')
trial = False
trial_timer = None
watchdog = None


def active_path(name):
    return ROOT.rstrip('/') + '/' + name


def exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def mkdir(path):
    if not exists(path):
        os.mkdir(path)


def sync():
    os.sync()


def write_json(path, value):
    with open(path + '.tmp', 'w') as f:
        json.dump(value, f)
        f.flush()
    sync()
    os.rename(path + '.tmp', path)
    sync()


def read_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except OSError:
        return default


def digest_file(path, feed=None):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while True:
            data = f.read(512)
            if not data:
                break
            h.update(data)
            if feed:
                feed()
    return binascii.hexlify(h.digest()).decode()


def copy_file(src, dst, feed=None):
    with open(src, 'rb') as source, open(dst + '.new', 'wb') as target:
        while True:
            data = source.read(512)
            if not data:
                break
            target.write(data)
            if feed:
                feed()
        target.flush()
    sync()
    os.rename(dst + '.new', dst)
    sync()


def clean_dir(path):
    mkdir(path)
    for name in os.listdir(path):
        os.remove(path + '/' + name)


def validate_manifest(data):
    if not isinstance(data, dict) or set(data) != {'release', 'files'}:
        raise ValueError('Ungueltiges Updatepaket')
    release = data['release']
    if (not isinstance(release, str) or not 1 <= len(release) <= 48 or
            any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-' for c in release)):
        raise ValueError('Ungueltige Versionskennung')
    files = data['files']
    if not isinstance(files, list) or not len(REQUIRED) <= len(files) <= 24:
        raise ValueError('Ungueltige Dateianzahl')
    names = set()
    total = 0
    for entry in files:
        if not isinstance(entry, dict) or set(entry) != {'name', 'size', 'sha256'}:
            raise ValueError('Ungueltiger Dateieintrag')
        name, size, digest = entry['name'], entry['size'], entry['sha256']
        if (not isinstance(name, str) or name in PROTECTED or name in names or
                not 1 <= len(name) <= 40 or name.startswith('.') or
                any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-' for c in name) or
                not (name.endswith('.py') or name == 'index.html')):
            raise ValueError('Datei nicht erlaubt')
        if type(size) is not int or not 1 <= size <= 65536:
            raise ValueError('Dateigroesse nicht erlaubt')
        if not isinstance(digest, str) or len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
            raise ValueError('Ungueltige Pruefsumme')
        names.add(name)
        total += size
    if not set(REQUIRED) <= names or total > 384000:
        raise ValueError('Unvollstaendiges oder zu grosses Update')
    return data


def state():
    return read_json(STATE, {'phase': 'confirmed', 'release': BASE_RELEASE})


def recover(feed=None):
    """Pending -> trial before changing any app file; interrupted trials roll back."""
    current = state()
    phase = current.get('phase')
    if phase == 'confirmed':
        return False
    manifest = validate_manifest(current['manifest'])
    expected = set(e['name'] for e in manifest['files']) | {'config.json'}
    if not isinstance(current.get('backup'), dict) or set(current['backup']) != expected:
        raise ValueError('Sicherungsmanifest unvollstaendig')
    if phase not in ('pending', 'trial'):
        raise ValueError('Updatezustand ungueltig')
    if phase == 'pending':
        # Recheck every file before changing the first application file.
        for entry in manifest['files']:
            if digest_file(BASE + '/stage/' + entry['name'], feed) != entry['sha256']:
                raise ValueError('Update-Pruefsumme stimmt nicht')
        # The complete previous version was backed up before pending was written.
        for name, digest in current['backup'].items():
            if digest is not None and digest_file(BASE + '/backup/' + name, feed) != digest:
                raise ValueError('Sicherung unvollstaendig')
        current['phase'] = 'trial'
        write_json(STATE, current)
        for entry in manifest['files']:
            name = entry['name']
            copy_file(BASE + '/stage/' + name, active_path(name), feed)
            if digest_file(active_path(name), feed) != entry['sha256']:
                raise ValueError('Installierte Datei beschaedigt')
        return True
    # Retryable recovery: retain 'trial' until all old files are restored.
    for name, digest in current['backup'].items():
        if name not in (e['name'] for e in manifest['files']) and name != 'config.json':
            raise ValueError('Ungueltiger Sicherungspfad')
        if digest is None:
            if exists(active_path(name)):
                os.remove(active_path(name))
        else:
            source = BASE + '/backup/' + name
            if digest_file(source, feed) != digest:
                raise ValueError('Sicherung beschaedigt')
            copy_file(source, active_path(name), feed)
    write_json(STATE, {'phase': 'confirmed', 'release': current['previous'],
                       'rolled_back': manifest['release']})
    return False


def confirm(release):
    global trial, trial_timer
    current = state()
    if not trial or current.get('phase') != 'trial' or current['manifest']['release'] != release:
        raise ValueError('Kein passender Teststart')
    write_json(STATE, {'phase': 'confirmed', 'release': release})
    trial = False
    if trial_timer is not None:
        trial_timer.deinit()
        trial_timer = None


def boot():
    global trial, trial_timer, watchdog
    import machine
    mkdir(BASE)
    current = state()
    if current.get('phase') in ('pending', 'trial'):
        watchdog = machine.WDT(timeout=2000)
        try:
            trial = recover(watchdog.feed)
        except Exception:
            # A pending validation failure has not changed any active file.
            # A trial failure retries the recovery on the next watchdog boot.
            if state().get('phase') == 'pending':
                write_json(STATE, {'phase': 'confirmed', 'release': current['previous'],
                                  'rolled_back': current['manifest']['release']})
            else:
                machine.reset()
                raise
        if trial:
            # Independent of the application's loop or its web handler.
            try:
                trial_timer = machine.Timer(-1)
                trial_timer.init(period=90000, mode=machine.Timer.ONE_SHOT,
                                 callback=lambda timer: machine.reset(), hard=True)
            except Exception:
                machine.reset()
                raise
