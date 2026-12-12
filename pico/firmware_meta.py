"""Release identity, generated and signed with every application bundle."""
VERSION = '2026.12.12.3'
BUILD = 2026121203
TARGET = 'pico2w-rc-lcd13-gp0-4-1-pwm22-28-rx27-v1'
MIN_RUNTIME = (1, 29, 0)
REPOSITORY = 'maximum1908/pico-rc-licht'


def hardware():
    import os
    import sys
    return {'machine': os.uname().machine, 'platform': sys.platform,
            'runtime': tuple(sys.implementation.version[:3]), 'target': TARGET}
