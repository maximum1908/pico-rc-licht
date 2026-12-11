"""Reinstall the verified release, keeping valid saved preferences and Wi-Fi credentials."""
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import ast
import argparse
import os
import glob
import hashlib
import importlib.util
import json
import time
from mpremote.transport_serial import SerialTransport
from mpremote.transport import TransportError
from serial import SerialException

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'pico'
WORK = Path.home() / 'Codex' / 'Pico-WLAN'
WORK.mkdir(parents=True,exist_ok=True)
NAMES = tuple(sorted(p.name for p in SOURCE.iterdir() if (p.suffix == '.py' or p.name == 'index.html') and p.name != 'main.py')) + ('config.json', 'wifi.json', 'admin_key.json', 'main.py')
parser = argparse.ArgumentParser(description='Einmalige USB-Grundinstallation mit WLAN-Wartung')
parser.add_argument('--wifi-file', type=Path, help='Private JSON-Datei mit enabled, ssid, password')
args = parser.parse_args()

# Load the shared pure validators without importing MicroPython network drivers.
validators = {'MAX_PROFILES': 8}
validation_tree = ast.parse((SOURCE / 'wifi.py').read_text())
exec(compile(ast.Module(body=[node for node in validation_tree.body
     if isinstance(node, ast.FunctionDef) and node.name in ('profiles_config', 'validate_config')],
     type_ignores=[]), 'wifi_validators', 'exec'), validators)
validate_wifi = validators['profiles_config']

chosen_wifi = validate_wifi(json.loads(args.wifi_file.read_text())) if args.wifi_file else None
payloads = {n: (SOURCE / n).read_bytes() for n in NAMES if n != 'admin_key.json'}
for name, data in payloads.items():
    if name.endswith('.py'):
        ast.parse(data, filename=name)
spec = importlib.util.spec_from_file_location('release_settings', SOURCE / 'settings.py')
settings = importlib.util.module_from_spec(spec)
spec.loader.exec_module(settings)
settings.validate(json.loads(payloads['config.json']))
import sys
sys.path.insert(0, str(ROOT / 'tools'))
from release import verify_artifacts
release = verify_artifacts(ROOT / 'releases/current')
ports = glob.glob('/dev/cu.usbmodem*')
assert len(ports) == 1, ports
backup = WORK / ('Pico-Neuinstallation-' + datetime.now(ZoneInfo('Europe/Vienna')).strftime('%Y-%m-%d-%H%M%S'))
backup.mkdir(mode=0o700)
files_backup = backup / 'vorher'
files_backup.mkdir(mode=0o700)
report = {'port': ports[0], 'source': str(SOURCE), 'files': {}}
s = SerialTransport(ports[0])
s.serial.timeout = .2
app_running = False


def run(code):
    return s.exec('import machine; machine.WDT(timeout=2000).feed();\n' + code).decode().strip()


def read_file(name, size):
    run('import binascii; f=open(%r,"rb")' % name)
    data = bytearray()
    for _ in range(0, size, 512):
        data.extend(bytes.fromhex(run('print(binascii.hexlify(f.read(512)).decode())')))
    run('f.close()')
    assert len(data) == size, name
    return bytes(data)


def backup_tree(path=''):
    names = ast.literal_eval(run('print(os.listdir(%r))' % (path or '/')))
    for name in names:
        assert name not in ('.', '..') and '/' not in name
        relative = (path + '/' if path else '') + name
        st = ast.literal_eval(run('print(os.stat(%r))' % relative))
        target = files_backup / relative
        if st[0] & 0x4000:
            target.mkdir(parents=True, exist_ok=True)
            backup_tree(relative)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(read_file(relative, st[6]))
            print('BACKUP', relative, st[6], flush=True)


def restart(seconds):
    global app_running, s
    # Hardware reset clears the existing watchdog while imports/WLAN start.
    # USB detaches during reset; reconnect rather than treating it as a failure.
    s.exec_raw_no_follow('import machine; machine.reset()')
    try:
        s.close()
    except OSError:
        s.serial.close()
    s = None
    app_running = True
    output = bytearray()
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if s is None:
                s = SerialTransport(ports[0])
                s.serial.timeout = .2
            data = s.serial.read(4096)
            if data:
                output.extend(data)
                print(data.decode(errors='replace'), end='', flush=True)
        except (OSError, SerialException, TransportError):
            if s is not None:
                s.serial.close()
            s = None
            time.sleep(.1)
    assert s is not None, 'Pico nach Neustart nicht wieder am USB erreichbar'
    return output.decode(errors='replace')


try:
    s.enter_raw_repl(soft_reset=False)
    identity = run("import sys,os,binascii; print(sys.implementation); print(os.uname()); print(binascii.hexlify(machine.unique_id()).decode())")
    print('IDENTITY', identity, flush=True)
    assert 'Pico 2 W' in identity and 'RP2350' in identity, identity
    report['identity'] = identity
    phase = run("import json\ntry:\n with open('/ota/state.json') as file: print(json.load(file).get('phase'))\nexcept OSError: print('none')")
    assert phase not in ('pending','trial'), 'WLAN-Teststart zuerst abschliessen oder Rueckkehr abwarten'
    run("globals().get('all_off',lambda:None)(); machine.Pin(22,machine.Pin.OUT,value=0); machine.Pin(28,machine.Pin.OUT,value=0)")
    backup_tree()
    report['preserved_config'] = False
    old = files_backup / 'config.json'
    if old.exists():
        try:
            previous = json.loads(old.read_bytes())
            migrated = settings.migrate(previous)
            payloads['config.json'] = (old.read_bytes() if migrated == previous else
                                       json.dumps(migrated).encode())
            report['config_migrated'] = migrated != previous
            report['preserved_config'] = True
        except (ValueError, TypeError):
            pass
    report['preserved_wifi'] = False
    old = files_backup / 'secrets.py'
    if old.exists():
        try:
            values = {}
            for node in ast.parse(old.read_bytes()).body:
                if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                    values[node.targets[0].id] = ast.literal_eval(node.value)
            if isinstance(values.get('AP_SSID'), str) and 1 <= len(values['AP_SSID']) <= 32:
                payloads['secrets.py'] = ('AP_SSID = ' + repr(values['AP_SSID']) + '\n').encode()
                report['preserved_wifi'] = True
        except (SyntaxError, ValueError, TypeError):
            pass
    # Home WLAN credentials remain local; the Pico's own AP is open.
    old = files_backup / 'wifi.json'
    if chosen_wifi is not None:
        payloads['wifi.json'] = json.dumps(chosen_wifi).encode()
    elif old.exists():
        validate_wifi(json.loads(old.read_bytes()))
        payloads['wifi.json'] = old.read_bytes()
    report['home_wifi_configured'] = json.loads(payloads['wifi.json'])['enabled']
    old = files_backup / 'admin_key.json'
    key = None
    if old.exists():
        try:
            candidate = json.loads(old.read_bytes())['key']
            if isinstance(candidate,str) and len(candidate)==64 and all(c in '0123456789abcdef' for c in candidate):
                key = candidate
        except (ValueError,TypeError,KeyError):
            pass
    if key is None:
        key = os.urandom(32).hex()
    payloads['admin_key.json'] = json.dumps({'key':key}).encode()
    chip_id = run('print(binascii.hexlify(machine.unique_id()).decode())')
    device_path = WORK / ('pico-wlan-' + chip_id + '.json')
    descriptor = os.open(str(device_path),os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
    with os.fdopen(descriptor,'w') as file:
        json.dump({'device_id':chip_id,'key':key},file)
    device_path.chmod(0o600)
    report['local_device_file'] = str(device_path)
    print('BACKUP COMPLETE', backup, flush=True)
    names_before = ast.literal_eval(run("print(os.listdir('/'))"))
    for name in NAMES:
        data = payloads[name]
        temporary = name + '.new'
        run('f=open(%r,"wb")' % temporary)
        for offset in range(0, len(data), 512):
            run('f.write(%r)' % data[offset:offset+512])
        run('f.close(); os.sync()')
        assert read_file(temporary, len(data)) == data, name
        run('os.rename(%r,%r); os.sync()' % (temporary, name))
        if name.endswith('.py') and name[:-3] + '.mpy' in names_before:
            run('os.remove(%r)' % (name[:-3] + '.mpy'))
        report['files'][name] = hashlib.sha256(data).hexdigest()
        print('INSTALLED AND VERIFIED', name, flush=True)
    run("import sys; sys.modules.pop('update_boot',None); import update_boot; update_boot.mkdir(update_boot.BASE); update_boot.write_json(update_boot.STATE, {'phase':'confirmed','release':%r})" % release['release'])
    report['first_boot'] = restart(10)
    s.enter_raw_repl(soft_reset=False)
    app_running = False
    state = json.loads(run(
        "import json,gc; gc.collect(); print(json.dumps({'status':status(),'panel':panel is not None,"
        "'dc_function':machine.mem32[0x40028004+8*8]&31,'spi':str(panel.lcd.spi) if panel else None,"
        "'lcd_row':panel.lcd.row if panel else None,'backlight':panel.lcd.bl.value() if panel else None,"
        "'ap':ap.active(),'ip':ap.ifconfig()[0],'uart':str(uart),'roof_freq':roof.freq(),"
        "'front_freq':front.freq(),'saved_config':saved_config,'free_memory':gc.mem_free(),"
        "'strip_lengths':[getattr(s,'n',None) for s in strips],'strip_pins':pins.STRIPS,"
        "'admin':remote.info() if remote else None,'home_wifi':home_wifi.status()}))"
    ))
    report['runtime'] = state
    print('RUNTIME', json.dumps(state), flush=True)
    # Pure logic only: verify updates without synthesizing RC or changing physical lamps.
    report['button_check'] = run(
        "from buttons import Buttons,AutoSave,brightness_step\n"
        "actions=[]\n"
        "for index in range(4):\n"
        " b=Buttons(); b.step((False,)*4,40)\n"
        " p=tuple(i==index for i in range(4)); b.step(p,50); b.step(p,90)\n"
        " actions.append(b.step(p,240))\n"
        "assert actions==[(0,1),(0,-1),(1,1),(1,-1)]\n"
        "assert brightness_step(25,1)==30 and brightness_step(25,-1)==20\n"
        "a=AutoSave(); calls=[]; a.changed('front_max',30,0)\n"
        "a.step(599,False,{'front_max':30},calls.append); assert not calls\n"
        "a.step(600,False,{'front_max':30},calls.append); assert calls==[{'front_max':30}]\n"
        "a.step(900,False,{'front_max':30},calls.append); assert len(calls)==1\n"
        "print('A/X plus, B/Y minus; 5 percent steps; autosave delay and single write: PASS')\n"
    )
    for name in NAMES:
        if name == 'config.json':
            current = json.loads(run("with open('config.json') as f: print(f.read())"))
            settings.validate(current)
            report['current_saved_config'] = current
            report['settings_changed_after_start'] = current != json.loads(payloads[name])
            assert current == state['saved_config']
            continue
        digest = run("import hashlib,binascii; f=open(%r,'rb'); print(binascii.hexlify(hashlib.sha256(f.read()).digest()).decode()); f.close()" % name)
        assert digest == report['files'][name], name
    report['menu_check'] = run((ROOT / 'computer/verify_menu_fixture.py').read_text())
    report['lighting_check'] = run((ROOT / 'computer/verify_lighting_fixture.py').read_text())
    # Draw into the framebuffer only; never inject radio input or enable lamps.
    report['render_checks'] = []
    for page in range(int(run('print(len(PAGES))'))):
        result = run(
            "from panel import draw; from menu import Menu; import time\n"
            "test_menu=Menu(); test_menu.page=%d\n" % page +
            "view={'config':dict(config),'valid':True,'switches':{'front':{'armed':False,'position':'off'},'roof':{'armed':False,'position':'off'}}}\n"
            "start=time.ticks_us(); draw(panel.lcd,view,test_menu)\n"
            "print(time.ticks_diff(time.ticks_us(),start))\n"
        )
        report['render_checks'].append({'page':page+1,'microseconds':int(result)})
    print('PROGRAM HASHES AND CURRENT SAVED CONFIG VERIFIED AFTER REBOOT', flush=True)
    print(report['button_check'], flush=True)
    print(report['menu_check'], flush=True)
    print(report['lighting_check'], flush=True)
    print('RENDER CHECKS', report['render_checks'], flush=True)
    report['final_boot'] = restart(10)
    assert state['admin'] and state['admin']['ready'] and not state['admin']['trial'] and not state['admin']['maintenance'], state
    assert not state['status']['remote_only'], state
    assert state['panel'] and not state['status']['display_failed'] and state['status']['error'] is None, state
    assert state['dc_function'] == 5 and 'miso=None' in state['spi'], state
    assert state['lcd_row'] == 240 and state['backlight'] == 1, state
    assert state['ap'] and state['ip'] == '192.168.4.1', state
    assert state['roof_freq'] == state['front_freq'] == 1000, state
    assert state['strip_lengths'] == [37,41,25] and state['strip_pins'] == [[0,37],[4,41],[1,25]], state
    assert report['final_boot'].count('Konfiguration:') == 1, report['final_boot']
    assert all(msg not in report['final_boot'] for msg in ('FATAL:', 'DISPLAY:', 'WLAN:', 'WEB:')), report['final_boot']
    report['passed'] = True
    print('LATEST RELEASE REINSTALLED AND VERIFIED; APPLICATION RUNNING', flush=True)
finally:
    if s is not None and not app_running:
        try:
            s.exit_raw_repl()
            s.serial.write(b'\x04')
        except Exception:
            pass
    (backup / 'installationsbericht.json').write_text(json.dumps(report, indent=2, ensure_ascii=False))
    if s is not None:
        try:
            s.close()
        except OSError:
            s.serial.close()
