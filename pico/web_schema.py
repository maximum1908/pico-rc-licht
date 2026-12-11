"""One schema for LCD and browser, preventing divergent settings."""
from menu import PAGES
from settings import SCHEMA

LEVELS = ('brake_level', 'white_level', 'kitt_level', 'rear_tail_level', 'indicator_level')


def schema():
    pages = []
    for title, items in PAGES:
        fields = []
        for key, label, step in items:
            options = None
            if key == 'police_pattern':options = [[0,'USA'],[1,'Österreich']]
            elif key == 'brake_direction':options = [[-1,'CH1 negativ'],[1,'CH1 positiv']]
            elif key == 'front_reversed':options = [[0,'DIN links'],[1,'DIN rechts']]
            elif step == 'bool':options = [[0,'Normal'],[1,'Umgekehrt']] if ('reverse' in key) else [[0,'Aus'],[1,'Ein']]
            unit = '%' if key in LEVELS or key in ('roof_max','front_max','steer_threshold','brake_full_pct',
                'brake_threshold','brake_hysteresis','indicator_tone','kitt_deadband',
                'emergency_gas_threshold','emergency_brake_threshold') else 'ms' if (
                key.endswith('_ms') or key.endswith('_period') or key=='blink_period') else ''
            low, high = SCHEMA[key][1:]
            fields.append({'key':key,'label':label,'min':0 if key in LEVELS else low,
                'max':100 if key in LEVELS else high,'step':5 if key in LEVELS else step if type(step) is int else 1,
                'unit':unit,'options':options,'level':key in LEVELS})
        pages.append({'title':title,'fields':fields})
    return pages
