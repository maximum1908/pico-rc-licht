"""Pure button logic: active-high booleans mean physically pressed."""
from core import ticks_diff


class Buttons:
    def __init__(self):
        self.raw = (False,) * 4
        self.stable = self.raw
        self.changed = 0
        self.single = None
        self.since = 0
        self.repeat_at = 0
        self.fired = False
        self.chord_at = None
        self.latched = False
        self.ready = False  # Require release of keys held during boot.

    def step(self, pressed, now):
        pressed = tuple(pressed)
        if pressed != self.raw:
            self.raw, self.changed = pressed, now
        if ticks_diff(now, self.changed) < 35:
            return None
        self.stable = pressed
        if not self.ready:
            if not any(pressed):
                self.ready = True
            return None
        if self.latched:
            if not any(pressed):
                self.latched = False
            return None
        if pressed == (False, True, False, True):
            self.single = None
            if self.chord_at is None:
                self.chord_at = now
            if ticks_diff(now, self.chord_at) >= 1200:
                self.latched = True
                self.chord_at = None
                return ('save', 0)
            return None
        if self.chord_at is not None:
            self.chord_at = None
            self.latched = any(pressed)  # Release both after an aborted chord.
            return None
        if sum(pressed) != 1:
            key = self.single
            tap = not any(pressed) and key is not None and not self.fired
            self.single = None
            if tap:
                return (key // 2,
                        (1, -1, 1, -1)[key])
            return None
        key = pressed.index(True)
        if key != self.single:
            self.single, self.since, self.repeat_at = key, now, now
            self.fired = False
            return None
        age = ticks_diff(now, self.since)
        if (not self.fired and age >= 150) or (age >= 600 and ticks_diff(now, self.repeat_at) >= 120):
            self.fired, self.repeat_at = True, now
            return (key // 2,
                    (1, -1, 1, -1)[key])
        return None


def brightness_step(value, direction):
    """Next 5% level, also when the web UI previously chose e.g. 37%."""
    return max(0, min(100, (value // 5 + 1) * 5 if direction > 0
                      else ((value - 1) // 5) * 5))


class AutoSave:
    def __init__(self):
        self.pending = {}
        self.at = None

    def changed(self, key, value, now):
        self.pending[key] = value
        self.at = now

    def step(self, now, pressed, config, save):
        if self.at is None or pressed or ticks_diff(now, self.at) < 600:
            return
        # Do not overwrite a newer web change to the same setting.
        data = {k: v for k, v in self.pending.items() if config[k] == v}
        self.pending = {}
        self.at = None
        if data:
            save(data)  # One attempt; errors remain visible, B+Y retries.
