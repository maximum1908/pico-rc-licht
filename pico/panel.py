"""Display presentation and keys. The radio remains the only lamp switch."""
from machine import Pin
from core import ticks_diff
from lcd import LCD, rgb
from buttons import Buttons, AutoSave
from menu import Joystick, Menu, PAGES, display_value
import pins

BG = rgb(10, 20, 32)
WHITE = rgb(240, 246, 255)
MUTED = rgb(150, 173, 193)
CYAN = rgb(0, 205, 235)
AMBER = rgb(255, 195, 35)
RED = rgb(255, 48, 48)
GREEN = rgb(65, 230, 100)
SELECT = rgb(22, 51, 68)


def footer(lcd, state):
    hint = 'Joystick:Seite  20s:Licht'
    if not state['valid']:
        hint = 'WARTE AUF EMPFANG'
    if state.get('hazard_reason'):
        hint = 'WARNBLINKER: ' + ('FAILSAFE' if state['hazard_reason'] == 'failsafe' else 'BREMSUNG')
    elif state.get('demo_active'):
        hint = 'VORFUEHRUNG: ' + state.get('demo_stage', '').upper()
    elif state.get('startup_active'):
        hint = 'STARTSHOW - ' + display_value('startup_duration_ms', state['config'])
    elif state.get('police_active'):
        hint = 'POLIZEI: ' + display_value('police_pattern', state['config'])
    lcd.big_text(hint, (240 - len(hint) * 8) // 2, 210,
                 MUTED if state['valid'] else RED)
    note = 'Ungespeichert' if state.get('dirty') else 'Gespeichert'
    if state.get('autosave_pending'):
        note = 'Speichert...'
    lcd.big_text(note, (240 - len(note) * 16) // 2, 222,
                 AMBER if state.get('dirty') else MUTED, 2)


def draw_menu(lcd, state, menu):
    title, items = PAGES[menu.page]
    lcd.big_text(title, 8, 8, WHITE, 2)
    lcd.rect(180, 5, 54, 23, CYAN)
    lcd.big_text('%d/%d' % (menu.page + 1, len(PAGES)), 186, 12, CYAN)
    for row, (key, label, _) in enumerate(items):
        y = 32 + row * 90
        color = CYAN if row == 0 else AMBER
        lcd.rect(6, y, 228, 86, color)
        lcd.big_text(label, 14, y + 7, color, 2)
        value = display_value(key, state['config']) if key else 'Vorbereitet'
        lcd.big_text(value, 14, y + 30, WHITE, 4 if len(value) <= 6 else 3 if len(value) <= 8 else 2)
        if key:
            lcd.big_text('A + / B -' if row == 0 else 'X + / Y -', 150, y + 66, color)
        else:
            lcd.big_text('Polizei / Feuerwehr', 14, y + 66, MUTED)
    footer(lcd, state)


def fault(state):
    # Operational errors outrank radio warnings. No inferred electrical faults.
    if state.get('error'):
        return state['error']
    if state.get('demo_active'):
        return None
    if not state['valid']:
        return ('SIGNAL VERLOREN' if state.get('ever_valid') else 'WARTE AUF ELRS',
                'Kein gueltiges Signal',
                'Dach 30% + TFL' if state.get('ever_valid') else 'Scheinwerfer AUS')
    if any(v['position'] == 'invalid' for v in state['switches'].values()):
        return ('SCHALTER UNGUELTIG', 'CH7 / CH9 pruefen', 'Betroffene Gruppe AUS')
    return None


def visible_fault(state, signal_dismissed=False):
    # Dismissal is presentation only. Never change valid, armed or RC state.
    if signal_dismissed and not state.get('error') and not state['valid']:
        return None
    return fault(state)


def text_lines(text, width=14):
    """Wrap the 16-pixel text to the 240-pixel display width."""
    lines = []
    for word in text.split():
        if lines and len(lines[-1]) + len(word) + 1 <= width:
            lines[-1] += ' ' + word
        else:
            while len(word) > width:
                lines.append(word[:width])
                word = word[width:]
            if word:
                lines.append(word)
    return lines


def draw(lcd, state, menu=None):
    lcd.fill(BG)
    if state.get('maintenance'):
        lcd.big_text('SOFTWARE', 8, 12, CYAN, 3)
        lcd.big_text('Teststart' if state.get('update_trial') else 'Update laeuft', 8, 70, WHITE, 2)
        lcd.big_text('Lampen AUS', 8, 108, AMBER, 2)
        progress = (state.get('updates') or {}).get('progress')
        lcd.big_text(('%d %%' % progress) if progress is not None else 'Bitte warten', 8, 176, MUTED, 2)
        return
    error = visible_fault(state, state.get('signal_dismissed', False))
    if error:
        heading = text_lines(error[0])[:2]
        lcd.fill_rect(0, 0, 240, 12 + len(heading) * 20, RED)
        for i, line in enumerate(heading):
            lcd.big_text(line, 8, 8 + i * 20, WHITE, 2)
        lcd.line(120, 60, 96, 98, RED)
        lcd.line(96, 98, 144, 98, RED)
        lcd.line(144, 98, 120, 60, RED)
        lcd.big_text('!', 112, 76, WHITE, 2)
        details, hint = {
            'WARTE AUF ELRS': (('Kein Signal', 'Scheinwerfer', 'AUS'),
                              ('Joystick', 'bewegen: Menue')),
            'SIGNAL VERLOREN': (('Dach 30% + TFL', 'Warnblinker AN', 'Frontlicht AUS'),
                                ('Joystick', 'bewegen: Menue')),
            'SCHALTER UNGUELTIG': (('CH7 / CH9', 'pruefen', 'Gruppe AUS'),
                                   ('Sender pruefen',)),
            'SPEICHERFEHLER': (('Werte NICHT', 'gespeichert'),
                               ('B+Y halten:', 'neu speichern')),
            'KONFIGURATION': (('Standardwerte', 'geladen'),
                              ('Werte pruefen', 'B+Y speichern')),
            'WLAN-FEHLER': (('Hotspot nicht', 'verfuegbar'),
                            ('Neustart', 'erforderlich')),
            'WEB-FEHLER': (('Webseite nicht', 'verfuegbar'),
                           ('Neustart', 'erforderlich')),
            'PROGRAMMFEHLER': (('Steuerung', 'angehalten', 'Lampen AUS'),
                               ('Neustart', 'erforderlich')),
        }.get(error[0], (text_lines(error[1])[:3], ('Details im Web',)))
        for i, line in enumerate(details):
            lcd.big_text(line, 8, 112 + i * 22, WHITE, 2)
        for i, line in enumerate(hint):
            lcd.big_text(line, 8, 194 + i * 22, MUTED, 2)
        return
    if menu is not None and menu.page:
        draw_menu(lcd, state, menu)
        return
    lcd.big_text('VORSCHAU' if state.get('preview') else 'LICHT', 8, 8, WHITE, 2)
    if not state.get('preview'):
        lcd.big_text('1/%d' % len(PAGES), 112, 12, MUTED)
    lcd.big_text('ELRS', 168, 8, GREEN if state['valid'] else RED, 2)
    for name, key, title, color, y, keys in (
            ('front', 'front_max', 'FRONT', CYAN, 32, 'A+/B-'),
            ('roof', 'roof_max', 'DACH', AMBER, 122, 'X+/Y-')):
        lcd.rect(6, y, 228, 86, color)
        lcd.big_text(title, 14, y + 8, color, 2)
        switch = state['switches'][name]
        labels = ({'off': '0 AUS', 'daylight': '1 TFL', 'on': '2 EIN'} if name == 'front'
                  else {'off': '0 AUS', 'low': '1 30%', 'on': '2 100%'})
        label = ('NOT30%' if name == 'roof' else 'NOTTFL') if switch.get('fallback') else labels.get(
            switch['position'], 'FEHLER' if switch['position'] == 'invalid' else 'AUS')
        lcd.big_text(label, 226 - len(label) * 16, y + 8, color, 2)
        value = state['config'][key]
        lcd.big_text('%d%%' % value, 14, y + 30, WHITE, 4)
        lcd.big_text(keys, 150, y + 42, color, 2)
        lcd.rect(14, y + 70, 212, 8, MUTED)
        lcd.fill_rect(15, y + 71, value * 210 // 100, 6, color)
    footer(lcd, state)


class Panel:
    IDLE_MS = 20000

    def __init__(self):
        self.lcd = LCD()
        self.keys = [Pin(p, Pin.IN, Pin.PULL_UP) for p in pins.KEYS]
        self.joystick = [Pin(p, Pin.IN, Pin.PULL_UP) for p in pins.JOYSTICK[:4]]
        self.navigation = Joystick()
        self.menu = Menu()
        self.buttons = Buttons()
        self.autosave = AutoSave()
        self.last_draw = None
        self.signature = None
        self.had_fault = None
        self.signal_dismissed = False
        self.last_input = None
        self.input_state = (False,) * 8
        self.input_blocked = False
        self.test_at = None

    def display_test(self, now):
        self.lcd.reset_display(1_000_000)
        self.lcd.fill(BG)
        self.lcd.big_text('DISPLAY TEST', 24, 16, WHITE, 2)
        for i, color in enumerate((rgb(255,0,0), rgb(0,255,0), rgb(0,0,255))):
            self.lcd.fill_rect(i * 80, 60, 80, 110, color)
        self.lcd.big_text('ROT GRUEN BLAU', 8, 192, WHITE, 2)
        self.lcd.big_text('Nur Display - 60 s', 44, 222, WHITE)
        self.test_at = now
        self.lcd.start()

    def stop_test(self):
        self.test_at = None
        self.lcd.configure_bus(30_000_000)
        self.lcd.row = 240
        self.signature = None

    def step(self, now, state, preview, save, save_display):
        if self.test_at is not None:
            if state['valid'] or state.get('maintenance') or ticks_diff(now,self.test_at) >= 60000:
                self.stop_test()
            else:
                self.lcd.flush_step()
                return
        if state.get('maintenance'):
            self.buttons = Buttons()
            self.navigation = Joystick()
            signature = ('maintenance', state.get('update_trial'), (state.get('updates') or {}).get('progress'))
            if self.lcd.row >= 240 and signature != self.signature:
                draw(self.lcd, state, self.menu)
                self.lcd.start()
                self.signature = signature
            self.lcd.flush_step()
            return
        pressed = [not key.value() for key in self.keys]
        stick = [not key.value() for key in self.joystick[:4]]
        inputs = tuple(pressed + stick)
        if self.last_input is None or any(inputs) or inputs != self.input_state:
            self.last_input = now
        self.input_state = inputs
        if state['valid']:
            if self.signal_dismissed:
                self.menu.home()
                self.buttons = Buttons()
                self.navigation = Joystick()
                self.last_input = now
            self.signal_dismissed = False
        has_fault = visible_fault(state, self.signal_dismissed) is not None
        if has_fault != self.had_fault:
            self.menu.home()
            self.buttons = Buttons()
            self.navigation = Joystick()
            self.had_fault = has_fault
            self.last_input = now
        # Never let a held +/- key carry over to another page. Mixed joystick
        # and key inputs are ignored until every contact has been released.
        if any(pressed) and any(stick):
            self.input_blocked = True
        if self.input_blocked:
            self.buttons = Buttons()
            self.navigation = Joystick()
            action = event = None
            if not any(inputs):
                self.input_blocked = False
        else:
            action = self.buttons.step(pressed, now)
            event = self.navigation.step(stick, now)
        if event and not any(pressed) and has_fault and not state.get('error') and not state['valid']:
            self.signal_dismissed = True
            self.menu.home()
            self.buttons = Buttons()
            self.navigation = Joystick()
            self.had_fault = has_fault = False
            action = event = None  # Acknowledge only; require release before navigation.
        if event and not has_fault and not any(pressed):
            self.menu.handle(event)
            self.buttons = Buttons()
            action = None
        if action:
            if action[0] == 'save':
                try:
                    save(dict(state['config']))
                    self.autosave = AutoSave()
                except OSError:
                    pass
            elif not has_fault and not any(stick):
                changes = self.menu.adjust(action[0], action[1], state['config'])
                if changes:
                    preview(changes)
                    for key, value in changes.items():
                        self.autosave.changed(key, value, now)
        try:
            self.autosave.step(now, any(inputs), state['config'], save_display)
        except OSError:
            pass
        if (not has_fault and self.menu.page and not any(inputs)
                and ticks_diff(now, self.last_input) >= self.IDLE_MS):
            self.menu.home()
            self.buttons = Buttons()
            self.navigation = Joystick()
            self.last_input = now
        signature = (tuple(state['config'].values()), self.menu.signature(),
                     str(state['switches']), fault(state), self.signal_dismissed,
                     state.get('dirty'), self.autosave.at is not None,
                     state.get('hazard_reason'), state.get('startup_active'), state.get('police_active'))
        if self.lcd.row >= 240 and signature != self.signature and (
                self.last_draw is None or ticks_diff(now, self.last_draw) >= 200):
            view = dict(state)
            view['autosave_pending'] = self.autosave.at is not None
            view['signal_dismissed'] = self.signal_dismissed
            draw(self.lcd, view, self.menu)
            self.lcd.start()
            self.signature, self.last_draw = signature, now
        self.lcd.flush_step()

    def fatal(self):
        draw(self.lcd, {'error': ('PROGRAMMFEHLER', 'Steuerung angehalten', 'Scheinwerfer AUS')})
        self.lcd.start()
        for _ in range(15):
            self.lcd.flush_step()
