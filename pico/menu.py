"""Two settings per page; four-way navigation and row-specific +/- keys."""
from core import ticks_diff
from buttons import brightness_step
from settings import SCHEMA

# A/B = first row +/-, X/Y = second row +/-. No selection or edit mode.
PAGES = (
    ('LICHT', (('front_max', 'Front', 5), ('roof_max', 'Dach', 5))),
    ('BLINKER', (('blink_period', 'Blinkdauer', 50), ('indicator_level', 'Helligkeit', 'level'))),
    ('BLINKFARBE', (('indicator_tone', 'Orangeton', 5), ('steer_threshold', 'Lenkschwelle', 5))),
    ('LENK/BREMS', (('steer_reverse', 'Lenkrichtung', 'bool'), ('brake_direction', 'Bremsrichtung', 'direction'))),
    ('BREMSLICHT', (('brake_level', 'Maximum', 'level'), ('brake_full_pct', 'Max. bei', 5))),
    ('BREMSSTART', (('brake_threshold', 'Bremsschwelle', 1), ('brake_hysteresis', 'Hysterese', 1))),
    ('GAS-MITTE', (('brake_center', 'Gas-Mitte CH1', 10), ('kitt_deadband', 'Gas-Neutral', 1))),
    ('TAGLICHT', (('white_level', 'Tagfahrlicht', 'level'), ('daylight_boost', 'Gas -> 100%', 'bool'))),
    ('KITT', (('kitt_level', 'KITT Rot', 'level'), ('kitt_period', 'KITT Dauer', 100))),
    ('KITT-START', (('kitt_wait_ms', 'Wartezeit', 100), ('kitt_in_off', 'KITT CH7 AUS', 'bool'))),
    ('FRONTLAUF', (('reverse_0', 'Vorne links', 'bool'), ('reverse_1', 'Vorne rechts', 'bool'))),
    ('LED-BAND', (('front_reversed', 'Front-Eingang', 'bool'), ('rear_tail_level', 'Ruecklicht', 'level'))),
    ('HECK UNTEN', (('reverse_2', 'Unten links', 'bool'), ('reverse_3', 'Unten rechts', 'bool'))),
    ('HECK OBEN', (('upper_reverse_0', 'Oben links', 'bool'), ('upper_reverse_1', 'Oben rechts', 'bool'))),
    ('WARNLICHT', (('hazard_after_ms', 'Warn-Nachlauf', 100), ('emergency_window_ms', 'Gas->Bremse', 100))),
    ('NOTBREMSE', (('emergency_gas_threshold', 'Gas ab', 5), ('emergency_brake_threshold', 'Vollbremse ab', 5))),
    ('SPEZIAL', (('startup_show', 'Startshow', 'bool'), ('startup_duration_ms', 'Dauer', 500))),
    ('POLIZEI', (('police_pattern', 'Muster', 'bool'), ('police_period', 'Zyklusdauer', 100))),
)


class Joystick:
    """Debounced four directions; centre contact is ignored completely."""
    def __init__(self):
        self.raw = (False,) * 4
        self.changed = 0
        self.ready = False
        self.active = None
        self.since = 0
        self.repeat_at = 0
        self.latched = False

    def step(self, pressed, now):
        pressed = tuple(pressed[:4])
        if pressed != self.raw:
            self.raw, self.changed = pressed, now
        if ticks_diff(now, self.changed) < 35:
            return None
        count = sum(pressed)
        if not self.ready or self.latched:
            if not count:
                self.ready, self.latched = True, False
            return None
        if count > 1:
            self.active = None
            self.latched = True
            return None
        if not count:
            self.active = None
            return None
        index = pressed.index(True)
        if self.active is not None and self.active != index:
            self.active = None
            self.latched = True
            return None
        if self.active != index:
            self.active, self.since, self.repeat_at = index, now, now
            return ('up', 'down', 'left', 'right')[index]
        if ticks_diff(now, self.since) >= 500 and ticks_diff(now, self.repeat_at) >= 180:
            self.repeat_at = now
            return ('up', 'down', 'left', 'right')[index]
        return None


def display_value(key, config):
    value = config[key]
    if key in ('front_max', 'roof_max', 'steer_threshold', 'brake_threshold', 'brake_hysteresis', 'kitt_deadband',
               'emergency_gas_threshold', 'emergency_brake_threshold', 'brake_full_pct'):
        return '%d%%' % value
    if key in ('brake_level', 'white_level', 'kitt_level', 'rear_tail_level', 'indicator_level'):
        return '%d%%' % ((value * 100 + 127) // 255)
    if key in ('blink_period', 'kitt_period', 'police_period'):
        return '%d ms' % value
    if key in ('hazard_after_ms', 'emergency_window_ms', 'kitt_wait_ms', 'startup_duration_ms'):
        return '%d.%d s' % (value // 1000, value % 1000 // 100)
    if key == 'indicator_tone':
        return '%d%% Gelb' % value
    if key == 'police_pattern':
        return 'USA' if value == 0 else 'Austria'
    if key in ('startup_show', 'daylight_boost'):
        return 'Ein' if value else 'Aus'
    if key == 'front_reversed':
        return 'DIN rechts' if value else 'DIN links'
    if key == 'kitt_in_off':
        return 'Erlaubt' if value else 'Aus'
    if key == 'brake_direction':
        return 'CH1 -' if value < 0 else 'CH1 +'
    if key == 'steer_reverse' or key.startswith('reverse_') or key.startswith('upper_reverse_'):
        return 'Umgekehrt' if value else 'Normal'
    return str(value)


def setting_change(item, direction, config):
    key, _, step = item
    value = config[key]
    if step == 'bool':
        new = 1 if direction > 0 else 0
    elif step == 'direction':
        new = 1 if direction > 0 else -1
    elif step == 'level':
        percent = (value * 100 + 127) // 255
        new = (brightness_step(percent, direction) * 255 + 50) // 100
    else:
        new = ((value // step + 1) * step if direction > 0
               else ((value - 1) // step) * step)
    _, low, high = SCHEMA[key]
    if key == 'brake_threshold':
        low = max(low, config['brake_hysteresis'] + 1)
        high = min(high, config['brake_full_pct'] - 1)
    elif key == 'brake_full_pct':
        low = max(low, config['brake_threshold'] + 1)
    elif key == 'brake_hysteresis':
        high = min(high, config['brake_threshold'] - 1)
    new = max(low, min(high, new))
    return {key: new} if new != value else {}


class Menu:
    def __init__(self):
        self.home()

    def home(self):
        self.page = 0

    def change_page(self, direction):
        self.page = (self.page + direction) % len(PAGES)

    def signature(self):
        return (self.page,)

    def handle(self, event, config=None):
        if event in ('up', 'left'):
            self.change_page(-1)
        elif event in ('down', 'right'):
            self.change_page(1)
        return {}

    def adjust(self, row, direction, config):
        if row not in (0, 1):
            return {}
        item = PAGES[self.page][1][row]
        return setting_change(item, direction, config) if item[0] is not None else {}
