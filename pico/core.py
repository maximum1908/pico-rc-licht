"""Hardware-independent CRSF decoder and lighting state machine."""
try:
    from time import ticks_diff
except ImportError:
    def ticks_diff(a, b):
        return ((a - b + (1 << 29)) % (1 << 30)) - (1 << 29)


def crc8(data):
    crc = 0
    for value in data:
        crc ^= value
        for _ in range(8):
            crc = ((crc << 1) ^ (0xD5 if crc & 128 else 0)) & 255
    return crc


class Parser:
    def __init__(self):
        self.buf = bytearray()
        self.last = None
        self.bytes_received = self.crc_errors = self.rc_frames = self.lq_frames = 0

    def feed(self, data, now):
        self.bytes_received += len(data)
        if self.last is not None and ticks_diff(now, self.last) > 50:
            self.buf = bytearray()
        self.last = now
        self.buf.extend(data)
        frames = []
        while len(self.buf) >= 2:
            if self.buf[0] not in (0xC8, 0x00) or not 2 <= self.buf[1] <= 62:
                self.buf = self.buf[1:]
                continue
            size = self.buf[1] + 2
            if len(self.buf) < size:
                break
            frame = self.buf[:size]
            if crc8(frame[2:-1]) != frame[-1]:
                self.crc_errors += 1
                self.buf = self.buf[1:]
                continue
            self.buf = self.buf[size:]
            kind, payload = frame[2], frame[3:-1]
            if kind == 0x14 and len(payload) == 10 and payload[2] <= 100:
                self.lq_frames += 1
                frames.append(('lq', payload[2]))
            elif kind == 0x16 and len(payload) == 22:
                self.rc_frames += 1
                acc = bits = 0
                channels = []
                for value in payload:
                    acc |= value << bits
                    bits += 8
                    while bits >= 11:
                        channels.append(acc & 2047)
                        acc >>= 11
                        bits -= 11
                frames.append(('rc', channels))
        return frames


def switch(raw):
    if 100 <= raw <= 400:
        return 0
    if 800 <= raw <= 1200:
        return 1
    if 1600 <= raw <= 1900:
        return 2
    return None


def percent(raw, center=992):
    span = (1811 - center) if raw >= center else (center - 172)
    return max(-100, min(100, (raw - center) * 100 / span))


class PoliceGesture:
    """Three debounced 0->2 moves within 3 s; passing position 1 is allowed."""
    def __init__(self):
        self.reset()

    def reset(self):
        self.candidate = self.stable = self.endpoint = self.started = None
        self.since = self.count = 0

    def feed(self, position, now):
        if position is None:
            self.reset()
            return False
        if self.started is not None and ticks_diff(now, self.started) > 3000:
            self.count, self.started = 0, None
        if position != self.candidate:
            self.candidate, self.since = position, now
        if position == 1 and ticks_diff(now, self.since) > 700:
            self.endpoint, self.started, self.count = None, None, 0
        if ticks_diff(now, self.since) < 60 or position == self.stable:
            return False
        self.stable = position
        if position == 1:
            return False
        previous, self.endpoint = self.endpoint, position
        if position == 2 and previous == 0:
            if not self.count:
                self.started = now
            self.count += 1
            if self.count == 3:
                self.count, self.started = 0, None
                return True
        return False


def front_pixels(left, middle, right, reversed_band=False):
    """Three independent segments -> one data stream, viewed from the vehicle.

    Side segments start at their inner end. By default DIN is on the vehicle's
    left outside edge: indices 0..5 left, 6..30 middle, 31..36 right.
    """
    pixels = list(reversed(left)) + middle + right
    return list(reversed(pixels)) if reversed_band else pixels


def kitt_pixels(position, level, white, daylight=False):
    """Original soft single peak; two clear red neighbours with daylight.

    Without daylight the old, much dimmer three-pixel edges return. With
    daylight only two LEDs replace white, keeping the scanner easy to see
    without turning the centre strip into a broad red bar.
    """
    pixels = [(white, white, white)] * 25
    if level:
        if daylight:
            neighbour = position + 1 if position < 24 else position - 1
            pixels[position] = pixels[neighbour] = (level, 0, 0)
        else:
            for index in range(25):
                distance = abs(index - position)
                if distance <= 3:
                    strength = (255, 140, 60, 20)[distance]
                    pixels[index] = (level * strength // 255, 0, 0)
    return pixels


BLACK = (0, 0, 0)
AMBER = (255, 160, 0)  # Brighter amber: full red, twice the former green.


def indicator_color(c):
    level = c['indicator_level']
    return (level, (40 + 2 * c['indicator_tone']) * level // 255, 0)


# Lower rear: DIN left; 0..5 vertical left, 6..34 horizontal, 35..40 right.
# Its odd centre (20) starts either direction; each outer six is one step.
LOWER_GROUPS = (
    tuple((i,) for i in range(20, 5, -1)) + (tuple(range(6)),),
    tuple((i,) for i in range(20, 35)) + (tuple(range(35, 41)),),
)
# Upper: eight indicators at either end, nine brake-only LEDs in the middle.
# Preserve the previously corrected sweep order and independent direction settings.
UPPER_GROUPS = (tuple((i,) for i in range(8)),
                tuple((i,) for i in range(24, 16, -1)))


def paint_indicator(pixels, groups, step, reverse=False, clear=True, color=AMBER):
    """Paint whole groups together; retain red underneath when braking.

    Shared steps 0..15 make all bands start and finish their sweep together.
    None is the pause. With clear=False the brake background survives both
    the unfilled part of the sweep and its pause. Other pixels stay untouched.
    """
    if clear:
        for group in groups:
            for index in group:
                pixels[index] = BLACK
    if step is None:
        return
    count = 1 + (len(groups) - 1) * step // 15
    for offset in range(count):
        group = groups[len(groups) - 1 - offset if reverse else offset]
        for index in group:
            pixels[index] = color


def startup_pixels(elapsed, reversed_front):
    """RGB part of the normalized 0..2499 welcome timeline."""
    result = []
    for count in (37, 41, 25):
        if elapsed < 1800:
            # Sweep across the complete band, then back; include both ends.
            progress = elapsed if elapsed <= 900 else 1800 - elapsed
            position = progress * (count - 1) // 900
            pixels = []
            for index in range(count):
                distance = abs(index - position)
                strength = (220, 160, 95, 40, 12)[distance] if distance <= 4 else 0
                pixels.append((strength * 4 // 5, strength, 0))
        else:
            # A soft whole-car yellow pulse, ending in a fade to black.
            progress = elapsed - 1800
            level = progress * 160 // 250 if progress < 250 else max(0, (700 - progress) * 160 // 450)
            pixels = [(level * 4 // 5, level, 0)] * count
        result.append(pixels)
    if reversed_front:
        result[0].reverse()
    return result


def startup_pwm(elapsed, config):
    """Front, roof, then a shared finale; absolute 25% ceiling and user caps."""
    def pulse(t, length, rise, hold):
        if t < 0 or t >= length:
            return 0
        if t < rise:
            return t * 65535 // rise
        if t < hold:
            return 65535
        return (length - t) * 65535 // (length - hold)
    if elapsed < 1800:
        front = pulse(elapsed, 900, 250, 550)
        roof = pulse(elapsed - 900, 900, 250, 550)
    else:
        front = roof = pulse(elapsed - 1800, 700, 250, 250)
    return (roof * min(25, config['roof_max']) // 100,
            front * min(25, config['front_max']) // 100)


POLICE_CYCLES = 8
# Five coherent modules per strip: outer / inner / centre / inner / outer.
# The lower six-LED vertical ends are always treated as complete modules.
POLICE_MODULES = ((6, 9, 7, 9, 6), (6, 10, 9, 10, 6), (4, 4, 9, 4, 4))


def police_burst(phase, triple=False):
    """Pulse widths in a normalised 500-unit half-cycle; no blocking delays."""
    return (0 <= phase < 65 or 115 <= phase < 180
            or (triple and 230 <= phase < 295))


def police_pixels(elapsed, config, daylight=False, white=0):
    """Original model-car choreography inspired by real modular warning bars."""
    period = config['police_period']
    phase = (elapsed % period) * 1000 // period
    cycle = elapsed // period % POLICE_CYCLES
    usa = config['police_pattern'] == 0
    result = []
    for band, modules in enumerate(POLICE_MODULES):
        pixels = []
        for module, length in enumerate(modules):
            zone = 0 if module in (0, 4) else 1 if module in (1, 3) else 2
            for led in range(length):
                # The centre module also participates; the odd centre changes
                # with the active half-cycle rather than being permanently dark.
                side = (0 if module < 2 else 1 if module > 2 else
                        0 if led < length // 2 else 1 if led > length // 2 else phase // 500)
                level = 0
                if usa:
                    if cycle < 4:
                        # Front/lower rear answer upper rear diagonally. Inner
                        # modules follow the corner heads by 80/160 units.
                        local = (phase - side * 500 - (500 if band == 2 else 0)
                                 - zone * 80) % 1000
                        level = 255 if police_burst(local, True) else 0
                    elif cycle < 6:
                        # Broad outer, then inner modules; no pixel checkerboard.
                        local = (phase - zone * 250 - (250 if band == 2 else 0)) % 500
                        level = 255 if police_burst(local) else 0
                    else:
                        # Slower half-bar changes with a short trailing fade.
                        local = (phase - side * 500 - (500 if band == 2 else 0)) % 1000
                        level = (255 if local < 240 else
                                 max(0, (360 - local) * 255 // 120) if local < 360 else 0)
                    color = (level, 0, 0) if side == 0 else (0, 0, level)
                    # White accents are ONLY three RGB pixels in the front
                    # centre, twice in every fourth cycle; never either PWM.
                    if (band == 0 and module == 2 and abs(led - length // 2) <= 1
                            and cycle in (3, 7) and 400 <= phase % 500 < 465):
                        color = (180, 180, 180)
                else:
                    # A steady double-flash rhythm. Upper rear leads; front
                    # and the lower bar's corners/inner modules answer in turn.
                    offset = (100, 250, 0)[band]
                    if cycle < 6:
                        offset += zone * 100
                    local = (phase - side * 500 - offset) % 1000
                    level = 255 if police_burst(local) else 0
                    color = (0, 0, level)
                if color == BLACK and daylight:
                    if band == 0 and module == 2:
                        color = (min(white, 28),) * 3
                    elif band == 1 and zone == 0:
                        color = (min(config['rear_tail_level'], 24), 0, 0)
                pixels.append(color)
        result.append(pixels)
    if config['front_reversed']:
        result[0].reverse()
    return result


class LightDemo:
    """Authenticated, finite light-only demonstration; never simulates RC input."""
    def __init__(self):
        self.stop()

    def stop(self):
        self.started = None
        self.stage = ''
        self.elapsed = 0

    @property
    def active(self):
        return self.started is not None

    def start(self, now, config):
        self.started = now
        self.config = dict(config)
        self.stage = 'bereit'
        self.elapsed = 0
        welcome = config['startup_duration_ms']
        police = POLICE_CYCLES * config['police_period'] * 2
        # Five seconds to look at the car; two complete police cycles each.
        self.parts = (('bereit', 5000), ('begruessung', welcome), ('pause', 1000),
                      ('usa', police), ('pause', 1000), ('austria', police))

    def step(self, now, allowed):
        if not self.active:
            return
        if not allowed:
            self.stop()
            return
        elapsed = ticks_diff(now, self.started)
        for stage, duration in self.parts:
            if elapsed < duration:
                self.stage, self.elapsed = stage, elapsed
                return
            elapsed -= duration
        self.stop()

    def pwm(self, config=None):
        if self.active and self.stage == 'begruessung':
            return startup_pwm(self.elapsed * 2500 // self.config['startup_duration_ms'],
                               self.config if config is None else config)
        return (0, 0)

    def lights(self):
        if self.active and self.stage == 'begruessung':
            return startup_pixels(self.elapsed * 2500 // self.config['startup_duration_ms'],
                                  self.config['front_reversed'])
        if self.active and self.stage in ('usa', 'austria'):
            self.config['police_pattern'] = 0 if self.stage == 'usa' else 1
            return police_pixels(self.elapsed, self.config, True, self.config['white_level'])
        return [[BLACK] * 37, [BLACK] * 41, [BLACK] * 25]


class Controller:
    RC_TIMEOUT = 250
    LQ_TIMEOUT = 1500
    ROOF_LOW_PERCENT = 30
    STARTUP_TIMELINE_MS = 2500

    def __init__(self):
        self.channels = [992] * 16
        self.rc_at = self.lq_at = None
        self.rc_sequence = 0
        self.lq = 0
        self.ever_valid = False
        self.startup_done = False
        self.startup_at = None
        self.police_gesture = PoliceGesture()
        self.reset()
        self.side = 0
        self.phase_at = 0
        self.braking = False
        self.kitt_at = None
        self.kitt_phase = 0

    def reset(self):
        self.police_gesture.reset()
        self.police_active = False
        self.police_at = None
        self.police_phase = 0
        self.armed = [False, False]
        self.startup_at = None
        self.gas_at = None
        self.kitt_neutral_at = None
        self.kitt_neutral_ms = 0
        self.kitt_ready = False
        self.effects_sequence = self.rc_sequence
        self.emergency_active = False
        self.emergency_release_at = None
        self.hazard_reason = 'failsafe' if self.ever_valid else ''

    def disconnect(self):
        """Flush a broken link without forgetting the once-per-boot history."""
        self.reset()
        self.rc_at = self.lq_at = None
        self.lq = 0
        self.braking = False
        self.kitt_at = None
        self.kitt_phase = 0

    def healthy(self, now):
        return (self.rc_at is not None and self.lq_at is not None
                and ticks_diff(now, self.rc_at) < self.RC_TIMEOUT
                and ticks_diff(now, self.lq_at) < self.LQ_TIMEOUT and self.lq > 0)

    def check(self, now):
        if not self.healthy(now):
            self.reset()

    def receive(self, kind, value, now, config=None):
        self.check(now)  # Evaluate old timestamps before accepting new data.
        if kind == 'lq':
            self.lq, self.lq_at = value, now
            if not value:
                self.reset()
                self.rc_at = None
        else:
            self.channels, self.rc_at = value, now
            self.rc_sequence = (self.rc_sequence + 1) % (1 << 30)
        if self.healthy(now):
            self.ever_valid = True
            # Status only: valid switch positions take effect immediately.
            # No OFF acknowledgement is required after boot or reconnect.
            self.armed = [switch(self.channels[ch]) is not None for ch in (8, 6)]
            if kind == 'rc':
                position = switch(self.channels[6])
                if position is None:
                    self.police_active = False
                if self.police_gesture.feed(position, now):
                    self.police_active = not self.police_active
                    self.police_at, self.police_phase = now, 0
                    self.startup_done, self.startup_at = True, None
        # Evaluate each received RC frame, even when several arrive in a batch.
        if config is not None:
            self.update_effects(now, config)

    def update_effects(self, now, c):
        self.check(now)
        valid = self.healthy(now)
        throttle = percent(self.channels[0], c['brake_center'])
        brake = throttle * c['brake_direction']
        if not valid:
            self.braking = False
        else:
            self.ever_valid = True
            threshold = c['brake_threshold'] - (c['brake_hysteresis'] if self.braking else 0)
            self.braking = brake > threshold
            if self.effects_sequence != self.rc_sequence:
                self.effects_sequence = self.rc_sequence
                if -brake >= c['emergency_gas_threshold']:
                    self.gas_at = self.rc_at
                if self.gas_at is not None:
                    age = ticks_diff(self.rc_at, self.gas_at)
                    if age > c['emergency_window_ms']:
                        self.gas_at = None
                    elif self.braking and brake >= c['emergency_brake_threshold']:
                        self.emergency_active = True
                        self.emergency_release_at = None
                        self.gas_at = None
            if self.emergency_active:
                if self.braking:
                    self.emergency_release_at = None
                elif self.emergency_release_at is None:
                    self.emergency_release_at = now
                if (self.emergency_release_at is not None and
                        ticks_diff(now, self.emergency_release_at) >= c['hazard_after_ms']):
                    self.emergency_active = False
                    self.emergency_release_at = None
        # Run for every received RC frame, not just rendered LED frames, so
        # even a brief gas/brake pulse in a UART batch restarts the wait.
        if not valid or abs(throttle) > c['kitt_deadband'] or self.braking:
            self.kitt_neutral_at = None
            self.kitt_neutral_ms = 0
            self.kitt_ready = False
        else:
            if self.kitt_neutral_at is not None:
                # Accumulate across tick wraps; cap above the largest setting.
                self.kitt_neutral_ms = min(60000, self.kitt_neutral_ms +
                                           max(0, ticks_diff(now, self.kitt_neutral_at)))
            self.kitt_neutral_at = now
            # Re-evaluate live edits against the time already spent neutral.
            self.kitt_ready = self.kitt_neutral_ms >= c['kitt_wait_ms']
        self.hazard_reason = ('failsafe' if self.ever_valid and not valid else
                              'emergency_brake' if self.emergency_active else '')
        steer = percent(self.channels[1]) * (-1 if c['steer_reverse'] else 1)
        side = (-1 if steer < -c['steer_threshold'] else
                1 if steer > c['steer_threshold'] else 0) if valid else 0
        return valid, throttle, side

    def startup_phase(self, now, c, valid, throttle, side):
        # At first valid reception only. If already driving/turning, skip the
        # show; do not surprise the driver later when they come to a stop.
        calm = (valid and abs(throttle) <= c['kitt_deadband'] and not self.braking
                and not side and not self.hazard_reason)
        if not c['startup_show']:
            self.startup_done = True
            self.startup_at = None
        if valid and not self.startup_done:
            self.startup_done = True
            if calm:
                self.startup_at = now
        if self.startup_at is None:
            return None
        elapsed = ticks_diff(now, self.startup_at)
        if not calm or elapsed >= c['startup_duration_ms']:
            self.startup_at = None
            return None
        return elapsed * self.STARTUP_TIMELINE_MS // c['startup_duration_ms']

    def pwm(self, now, config):
        valid, throttle, side = self.update_effects(now, config)
        startup = self.startup_phase(now, config, valid, throttle, side)
        if not valid:
            # Only a lost established link activates the way-home light.
            # Before the first valid reception, including binding, stay dark.
            return (65535 * config['roof_max'] * self.ROOF_LOW_PERCENT // 10000
                    if self.ever_valid else 0, 0)
        if startup is not None:
            return startup_pwm(startup, config)
        roof_pos = switch(self.channels[8])
        roof_percent = (0, self.ROOF_LOW_PERCENT, 100)[roof_pos] if roof_pos is not None else 0
        front_percent = 100 if switch(self.channels[6]) == 2 else 0
        return (65535 * config['roof_max'] * roof_percent // 10000,
                65535 * config['front_max'] * front_percent // 10000)

    def switch_status(self, now, config):
        duties = self.pwm(now, config)
        valid = self.healthy(now)
        result = {}
        for i, (name, ch) in enumerate((('roof', 8), ('front', 6))):
            position = switch(self.channels[ch]) if valid else None
            result[name] = {
                'channel': ch + 1,
                'position': (('off', 'low' if name == 'roof' else 'daylight', 'on')[position]
                             if position is not None else ('invalid' if valid else 'no_signal')),
                'position_index': position,
                'armed': valid and position is not None,
                'fallback': self.ever_valid and not valid,
                'raw': self.channels[ch] if valid else None,
                'pwm_percent': round(duties[i] * 100 / 65535, 1),
            }
        return result

    def lights(self, now, c):
        valid, throttle, turn_side = self.update_effects(now, c)
        startup = self.startup_phase(now, c, valid, throttle, turn_side)
        if startup is not None:
            self.kitt_at = None
            self.kitt_phase = 0
            return startup_pixels(startup, c['front_reversed'])
        # Keep white daylight during link loss; outer indicators still sweep.
        mode = switch(self.channels[6]) if valid else None
        fallback = self.ever_valid and not valid
        daylight = fallback or (valid and mode in (1, 2))
        # Stale throttle must never boost the fallback brightness.
        gas = valid and c['daylight_boost'] and throttle * c['brake_direction'] < -c['kitt_deadband']
        white = (255 if gas else c['white_level']) if daylight else 0
        neutral = (valid and abs(throttle) <= c['kitt_deadband']
                   and not self.braking and not self.hazard_reason)
        scanner = (neutral and self.kitt_ready and mode is not None
                   and (mode != 0 or c['kitt_in_off']))
        # Integrating elapsed time avoids a jump when MicroPython ticks wrap.
        if scanner and self.kitt_at is not None:
            self.kitt_phase += max(0, ticks_diff(now, self.kitt_at))
        self.kitt_at = now if scanner else None
        if not scanner:
            self.kitt_phase = 0
        self.kitt_phase %= c['kitt_period']
        slot = self.kitt_phase * 48 // c['kitt_period']
        position = slot if slot <= 24 else 48 - slot
        middle = kitt_pixels(position, c['kitt_level'] if scanner else 0, white, daylight)
        side = 2 if self.hazard_reason else turn_side
        if side != self.side:
            self.side, self.phase_at = side, now
        phase = ticks_diff(now, self.phase_at) % c['blink_period']
        active = c['blink_period'] * 3 // 4
        # Sweep in the first 60%, hold the completed pattern until 75%, then
        # pause. The final six-LED group stays visible, even at fast settings.
        sweep = c['blink_period'] * 3 // 5
        step = min(15, phase * 16 // sweep) if phase < active else None
        front = [[(white,) * 3] * 6 for _ in range(2)]
        tail = (c['rear_tail_level'], 0, 0) if daylight else BLACK
        lower = [tail] * 6 + [BLACK] * 29 + [tail] * 6
        upper = [BLACK] * 25
        amber = indicator_color(c)
        if self.braking:
            brake_pct = max(0, throttle * c['brake_direction'])
            level = int(c['brake_level'] * min(brake_pct / c['brake_full_pct'], 1))
            red = (level, 0, 0)
            # The existing tail light must not dim when light braking starts.
            outer = (max(tail[0], level), 0, 0)
            lower = [outer] * 6 + [red] * 29 + [outer] * 6
            upper = [BLACK] * 8 + [red] * 9 + [BLACK] * 8
        for index in ((0, 1) if side == 2 else (0,) if side == -1 else (1,) if side == 1 else ()):
            paint_indicator(front[index], tuple((i,) for i in range(6)), step,
                            c['reverse_' + str(index)], color=amber)
            reverse = c['reverse_' + str(index + 2)]
            # Shared lower centre is cleared just once for simultaneous hazards.
            if side == 2 and not self.braking and index == 0:
                lower = [BLACK] * 41
            paint_indicator(lower, LOWER_GROUPS[index], step, reverse,
                            clear=not self.braking and side != 2, color=amber)
            paint_indicator(upper, UPPER_GROUPS[index], step,
                            c['upper_reverse_' + str(index)], color=amber)
        normal = [front_pixels(front[0], middle, front[1], c['front_reversed']), lower, upper]
        if not self.police_active or not valid or self.hazard_reason:
            self.police_at = now
            return normal
        if self.police_at is not None:
            self.police_phase += max(0, ticks_diff(now, self.police_at))
        self.police_at = now
        self.police_phase %= c['police_period'] * POLICE_CYCLES
        effect = police_pixels(self.police_phase, c, daylight, white)
        # Brake and ordinary turn indications keep their existing behaviour.
        if self.braking:
            effect[1] = lower[:]
            effect[2][8:17] = upper[8:17]
        for index in ((0,) if turn_side == -1 else (1,) if turn_side == 1 else ()):
            physical_left = (index == 0) != bool(c['front_reversed'])
            # MicroPython supports a[b:c], but not constructing slice(a, b).
            # Copy the six indicator LEDs without allocating a slice object.
            start = 0 if physical_left else 31
            for led in range(start, start + 6):
                effect[0][led] = normal[0][led]
            for group in LOWER_GROUPS[index]:
                for led in group:
                    effect[1][led] = lower[led]
            for group in UPPER_GROUPS[index]:
                for led in group:
                    effect[2][led] = upper[led]
        return effect
