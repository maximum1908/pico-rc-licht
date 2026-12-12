from machine import Pin, PWM
# Initialise safe outputs before importing application/network modules.
Pin(22, Pin.OUT, value=0)
Pin(28, Pin.OUT, value=0)
roof = PWM(Pin(22), freq=1000, duty_u16=0)
front = PWM(Pin(28), freq=1000, duty_u16=0)
import machine
# Network/display initialization may exceed the normal 2-s runtime watchdog.
# This also covers an OTA trial whose watchdog is already running in boot.py.
watchdog = machine.WDT(timeout=8000)


def all_off():
    roof.duty_u16(0)
    front.duty_u16(0)


try:
    import time
    import machine
    import network
    import neopixel
    import settings
    from core import Parser, Controller, LightDemo, switch
    from web import Web
    from secrets import AP_SSID
    import update_boot
    from remote import Remote
    from wifi import HomeWifi, Discovery
    from portal import CaptiveDNS
    from github_update import GitHubUpdater
    import binascii

    import pins
    pins.validate()
    error = None
    remote = None
    updater = None
    captive = None
    panel = None
    display_failed = False
    display_error = None
    try:
        from panel import Panel
        panel = Panel()
    except Exception as exc:
        print('DISPLAY:', repr(exc))
        display_failed = True
        display_error = repr(exc)
    config = settings.load()
    saved_config = dict(config)
    if settings.LOAD_ERROR:
        error = ('KONFIGURATION', 'Standardwerte geladen', 'Bitte pruefen und speichern')
    control = Controller()
    light_demo = LightDemo()
    parser = Parser()
    uart_overflows = 0
    uart = machine.UART(pins.UART_ID, baudrate=pins.CRSF_BAUD, bits=8, parity=None, stop=1,
                        rx=Pin(pins.RX), tx=Pin(pins.TX), rxbuf=4096, timeout=0, timeout_char=0)
    strips = [neopixel.NeoPixel(Pin(pin), count)
              for pin, count in pins.STRIPS]
    for strip in strips:
        strip.fill((0, 0, 0))
        strip.write()

    ap = None
    try:
        # Open AP requested by the user; browser writes use a local CSRF token.
        # Privileged Mac maintenance keeps its separate HMAC authentication.
        ap = network.WLAN(network.AP_IF)
        ap.active(False)
        ap.config(essid=AP_SSID, security=0)
        ap.ifconfig(('192.168.4.1', '255.255.255.0', '192.168.4.1', '192.168.4.1'))
        ap.active(True)
        captive = CaptiveDNS()
        print('Konfiguration: http://192.168.4.1')
    except Exception as exc:
        error = ('WLAN-FEHLER', 'Hotspot nicht verfuegbar', 'Neustart erforderlich')
        print('WLAN:', repr(exc))

    home_wifi = HomeWifi()
    device_id = binascii.hexlify(machine.unique_id()).decode()
    discovery = Discovery(device_id)

    def status():
        now = time.ticks_ms()
        control.update_effects(now, config)
        switches = control.switch_status(now, config)
        actual = lamp_duties()
        for i, name in enumerate(('roof', 'front')):
            switches[name]['pwm_percent'] = round(actual[i] * 100 / 65535, 1)
        import gc
        return {'error': error, 'display_failed': display_failed,
                'display': {'initialized': panel is not None, 'error': display_error,
                    'backlight': panel.lcd.bl.value() if panel else None,
                    'row': panel.lcd.row if panel else None,
                    'test_active': panel.test_at is not None if panel else False,
                    'spi': str(panel.lcd.spi) if panel else None},
                'free_memory': gc.mem_free(),
                'uptime_ms': now,
                'receiver': {'model': pins.RECEIVER, 'rx_gpio': pins.RX, 'baudrate': pins.CRSF_BAUD,
                    'uart_overflows': uart_overflows,
                    'bytes': parser.bytes_received, 'crc_errors': parser.crc_errors,
                    'rc_frames': parser.rc_frames, 'lq_frames': parser.lq_frames,
                    'rc_age_ms': time.ticks_diff(now, control.rc_at) if control.rc_at is not None else None,
                    'lq_age_ms': time.ticks_diff(now, control.lq_at) if control.lq_at is not None else None},
                'remote_only': False,
                'demo_active': light_demo.active, 'demo_stage': light_demo.stage,
                'maintenance': remote.maintenance if remote else update_boot.trial,
                'update_trial': update_boot.trial, 'network': home_wifi.status(),
                'wifi': {'profiles': home_wifi.public_profiles(), 'ssid': home_wifi.current,
                    'networks': home_wifi.scan_result, 'scanning': home_wifi.scan_pending,
                    'error': home_wifi.scan_error},
                'updates': updater.status() if updater else None,
                'hazard_reason': control.hazard_reason,
                'startup_active': control.startup_at is not None,
                'police_active': control.police_active,
                'dirty': config != saved_config, 'ever_valid': control.ever_valid,
                'config': config, 'valid': control.healthy(now),
                'armed': control.armed, 'lq': control.lq,
                'channels': control.channels[:9],
                'switches': switches}

    def lamp_duties():
        manager = globals().get('remote')
        loader = globals().get('update_boot')
        github = globals().get('updater')
        demo = globals().get('light_demo')
        maintenance = ((manager is not None and manager.maintenance) or
                       (loader is not None and loader.trial) or
                       (github is not None and github.maintenance))
        now = time.ticks_ms()
        if demo is not None:
            demo.step(now, not maintenance and not control.ever_valid and not error
                      and not globals().get('display_failed', False))
        if maintenance:
            return (0, 0)
        if demo is not None and demo.active:
            return demo.pwm(config)
        return control.pwm(now, config)

    def demonstrate(action):
        if action == 'stop':
            light_demo.stop()
        elif action == 'start':
            light_demo.start(time.ticks_ms(), config)

    def display_action(action):
        global display_failed, display_error
        if panel is None:
            raise ValueError('Display nicht initialisiert: '+str(display_error))
        try:
            if action == 'test':panel.display_test(time.ticks_ms())
            else:panel.stop_test()
            display_failed = False
            display_error = None
        except Exception as exc:
            display_error = repr(exc)
            display_failed = True
            raise ValueError('Displaytest fehlgeschlagen: '+display_error)

    def preview_brightness(data):
        if not isinstance(data, dict) or not data or any(
                key not in ('roof_max', 'front_max') for key in data):
            raise ValueError('Nur Dach- und Fronthelligkeit erlaubt')
        preview_display(data)

    def preview_display(data):
        global config
        if not isinstance(data, dict) or not data or any(key not in settings.SCHEMA for key in data):
            raise ValueError('Ungueltige Displayeinstellung')
        new = dict(config)
        new.update(data)
        config = settings.validate(new)
        # Settings do not modify the received switch positions or link history.
        duties = lamp_duties()
        roof.duty_u16(duties[0])
        front.duty_u16(duties[1])

    def save_config(data):
        global config, saved_config, error
        if not isinstance(data, dict):
            raise ValueError('Konfiguration muss ein Objekt sein')
        new = dict(config)
        new.update(data)
        new = settings.validate(new)
        # Outputs are off during flash writes; normal/fallback values return after.
        all_off()
        try:
            settings.save(new)
            config = new
            saved_config = dict(new)
            if error and error[0] in ('SPEICHERFEHLER', 'KONFIGURATION'):
                error = None
        except OSError:
            error = ('SPEICHERFEHLER', 'Nicht dauerhaft gespeichert', 'B+Y halten zum Wiederholen')
            raise
        finally:
            # A real receive timeout restores the fallback outputs instead.
            duties = lamp_duties()
            roof.duty_u16(duties[0])
            front.duty_u16(duties[1])

    def save_display(data):
        global saved_config, error
        # Persist only the local button choices, not unsaved web previews.
        if not isinstance(data, dict) or not data or any(k not in settings.SCHEMA for k in data):
            raise ValueError('Ungueltige Displayeinstellung')
        new = dict(saved_config)
        new.update(data)
        # Keep the coupled onset, hysteresis and full-brightness limits valid,
        # even when the webpage has an unsaved change to another brake limit.
        brake_limits = ('brake_threshold', 'brake_hysteresis', 'brake_full_pct')
        if any(key in data for key in brake_limits):
            for key in brake_limits:
                new[key] = config[key]
        new = settings.validate(new)
        if new == saved_config:
            return
        all_off()
        try:
            settings.save(new)
            saved_config = new
            if error and error[0] == 'SPEICHERFEHLER':
                error = None
        except OSError:
            error = ('SPEICHERFEHLER', 'Nicht dauerhaft gespeichert', 'B+Y halten zum Wiederholen')
            raise
        finally:
            duties = lamp_duties()
            roof.duty_u16(duties[0])
            front.duty_u16(duties[1])

    def browser_action(path, data):
        if remote and remote.maintenance and path != '/api/update/cancel':
            raise ValueError('Wartung laeuft; bitte warten')
        if path in ('/api/config', '/api/brightness', '/api/preview'):
            changes, expected = data.get('changes'), data.get('expected')
            if (not isinstance(changes, dict) or not changes or not isinstance(expected, dict) or
                    set(changes) != set(expected) or any(key not in settings.SCHEMA for key in changes)):
                raise ValueError('Ungueltige Einstellungen')
            if any(config[key] != expected[key] for key in expected):
                raise ValueError('Konflikt: Werte inzwischen am Display oder im Browser geaendert')
            if path == '/api/brightness':
                preview_brightness(changes)
            elif path == '/api/preview':
                preview_display(changes)
            else:
                preview_display(changes)
                save_display(changes)
        elif path == '/api/wifi/scan':
            home_wifi.request_scan(control.healthy(time.ticks_ms()))
        elif path == '/api/wifi/profiles':
            if control.healthy(time.ticks_ms()):
                raise ValueError('Fuer die WLAN-Einrichtung bitte den Sender ausschalten')
            home_wifi.edit(data)
        elif path == '/api/update/check':
            updater.check()
        elif path == '/api/time':
            updater.set_time(data.get('unix'))
        elif path == '/api/update/install':
            updater.install(data.get('release'))
        elif path == '/api/update/cancel':
            updater.cancel()
        else:
            raise ValueError('Unbekannte Aktion')

    updater = GitHubUpdater(status, home_wifi, save_config, time.ticks_ms())
    web = None
    try:
        if ap is not None and ap.active():
            remote = Remote(status, save_config, preview_brightness, device_id, time.ticks_ms(),
                            demonstrate, lambda: updater.maintenance, display_action)
            web = Web(status, save_config, preview_brightness, remote, browser_action)
    except Exception as exc:
        error = ('WEB-FEHLER', 'Webseite nicht verfuegbar', 'Neustart erforderlich')
        print('WEB:', repr(exc))
    watchdog = machine.WDT(timeout=2000)
    last_led = time.ticks_ms()
    previous = None
    while True:
        now = time.ticks_ms()
        control.check(now)
        if remote is not None:
            remote.step(now)
        maintenance = (remote.maintenance if remote else update_boot.trial)
        duties = lamp_duties()
        roof.duty_u16(duties[0])
        front.duty_u16(duties[1])
        pending = uart.any()
        if pending > 2048:  # Flush stale commands and use the fallback immediately.
            uart_overflows += 1
            uart.read()
            parser = Parser()
            control.disconnect()
        elif pending:
            for kind, value in parser.feed(uart.read(min(pending, 1024)), now):
                control.receive(kind, value, now, config)
        duties = lamp_duties()
        roof.duty_u16(duties[0])
        front.duty_u16(duties[1])
        if time.ticks_diff(now, last_led) >= 20:
            pixels = ([[(0, 0, 0)] * strip.n for strip in strips] if maintenance else
                      light_demo.lights() if light_demo.active else control.lights(now, config))
            if pixels != previous:
                for index, (strip, values) in enumerate(zip(strips, pixels)):
                    if previous is not None and previous[index] == values:
                        continue
                    for i, color in enumerate(values):
                        strip[i] = color
                    strip.write()
                previous = pixels
            last_led = now
        if web is not None:
            web.step()
        if captive is not None:
            captive.step()
        discovery.step()
        if panel is not None:
            try:
                panel.step(time.ticks_ms(), status(), preview_display, save_config, save_display)
            except Exception as exc:
                print('DISPLAY:', repr(exc))
                panel = None
                display_failed = True
                display_error = repr(exc)
        updater.step(time.ticks_ms())
        home_wifi.step(time.ticks_ms(), control.healthy(time.ticks_ms()),
                       remote.maintenance if remote else update_boot.trial)
        # A newly accepted update blanks outputs before the next loop.
        maintenance = (remote.maintenance if remote else update_boot.trial)
        duties = lamp_duties()
        roof.duty_u16(duties[0])
        front.duty_u16(duties[1])
        watchdog.feed()
        time.sleep_ms(1)
except BaseException as exc:
    all_off()
    # Also darken WS2812 LEDs if setup completed far enough.
    for strip in globals().get('strips', []):
        strip.fill((0, 0, 0))
        strip.write()
    if globals().get('update_boot') is not None and update_boot.trial:
        machine.reset()  # Unconfirmed application will be rolled back by boot.py.
    if isinstance(exc, Exception) and globals().get('panel') is not None:
        try:
            panel.fatal()
            print('FATAL:', repr(exc))
            # Keep the fault visible with lamps off; explicit restart required.
            while True:
                if globals().get('watchdog') is not None:
                    watchdog.feed()
                time.sleep_ms(100)
        except Exception:
            pass
    raise
