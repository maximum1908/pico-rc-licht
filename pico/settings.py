import json
import os

# name: (default, minimum, maximum); all values are integers.
SCHEMA = {
    'roof_max': (25, 0, 100), 'front_max': (25, 0, 100),
    'blink_period': (500, 300, 2000), 'steer_threshold': (50, 1, 99),
    'hazard_after_ms': (500, 0, 5000), 'emergency_window_ms': (600, 100, 2000),
    'emergency_gas_threshold': (30, 5, 90), 'emergency_brake_threshold': (90, 50, 100),
    'startup_show': (1, 0, 1), 'startup_duration_ms': (7500, 500, 30000),
    'police_pattern': (0, 0, 1), 'police_period': (1000, 600, 2000),
    'daylight_boost': (1, 0, 1), 'indicator_level': (255, 0, 255),
    'indicator_tone': (60, 0, 100),
    'upper_reverse_0': (0, 0, 1), 'upper_reverse_1': (0, 0, 1),
    'steer_reverse': (0, 0, 1), 'white_level': (100, 0, 255),
    'rear_tail_level': (51, 0, 255),
    'front_reversed': (1, 0, 1),
    'kitt_period': (1800, 400, 6000), 'kitt_level': (140, 0, 255),
    'kitt_wait_ms': (2000, 0, 10000),
    'kitt_deadband': (5, 0, 20), 'kitt_in_off': (1, 0, 1),
    'reverse_0': (0, 0, 1), 'reverse_1': (0, 0, 1),
    'reverse_2': (0, 0, 1), 'reverse_3': (0, 0, 1),
    'brake_center': (992, 800, 1200), 'brake_direction': (-1, -1, 1),
    'brake_threshold': (10, 1, 90), 'brake_hysteresis': (3, 0, 20),
    'brake_level': (200, 0, 255), 'brake_full_pct': (60, 5, 100),
}


def validate(data):
    if not isinstance(data, dict) or set(data) != set(SCHEMA):
        raise ValueError('Alle Konfigurationsfelder sind erforderlich.')
    result = {}
    for key, (_, low, high) in SCHEMA.items():
        value = data[key]
        if type(value) is not int or not low <= value <= high:
            raise ValueError('Ungueltiger Wert: ' + key)
        result[key] = value
    if result['brake_direction'] not in (-1, 1):
        raise ValueError('Bremsrichtung muss -1 oder 1 sein.')
    if result['brake_hysteresis'] >= result['brake_threshold']:
        raise ValueError('Hysterese muss kleiner als Bremsschwelle sein.')
    if result['brake_full_pct'] <= result['brake_threshold']:
        raise ValueError('Maximale Bremshelligkeit muss oberhalb der Bremsschwelle liegen.')
    return result


LOAD_ERROR = False


def migrate(data):
    """Accept the previous complete schema, preserving every existing choice."""
    if not isinstance(data, dict):
        raise ValueError('Konfiguration muss ein Objekt sein.')
    new = dict(data)
    # Older users may already have a brake threshold above the new default.
    # Keep their threshold; choose the next five-percent full-brightness step.
    if 'brake_full_pct' not in new:
        threshold = new.get('brake_threshold')
        new['brake_full_pct'] = max(60, (threshold // 5 + 1) * 5) if type(threshold) is int else 60
    # Preserve the previous coupled direction choices as initial upper values.
    for index in range(2):
        key = 'upper_reverse_' + str(index)
        if key not in new:
            new[key] = new.get('reverse_' + str(index + 2), SCHEMA[key][0])
    for key in ('police_pattern', 'police_period', 'startup_duration_ms', 'kitt_wait_ms', 'front_reversed', 'kitt_period', 'kitt_level', 'kitt_deadband', 'kitt_in_off',
                'rear_tail_level', 'hazard_after_ms', 'emergency_window_ms',
                'emergency_gas_threshold', 'emergency_brake_threshold', 'startup_show',
                'daylight_boost', 'indicator_level', 'indicator_tone'):
        if key not in new:
            new[key] = SCHEMA[key][0]
    return validate(new)

def load():
    global LOAD_ERROR
    LOAD_ERROR = False
    try:
        with open('config.json') as f:
            return migrate(json.load(f))
    except (OSError, ValueError, TypeError):
        LOAD_ERROR = True
        return {key: rule[0] for key, rule in SCHEMA.items()}


def save(config):
    config = validate(config)
    with open('config.tmp', 'w') as f:
        json.dump(config, f)
        f.flush()
    os.sync()
    os.rename('config.tmp', 'config.json')  # Atomic replace on Pico LittleFS.
    os.sync()
