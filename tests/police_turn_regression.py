"""Exercise the reported police/turn crash on CPython and MicroPython.

No machine, UART or network I/O; actual Controller code runs for every frame.
"""
from core import Controller, indicator_color
from settings import SCHEMA


def run():
    frames = 0
    for pattern in (0, 1):
        for reversed_front in (0, 1):
            for throttle in (992, 746):
                for front_mode in (172, 992, 1811):
                    config = {key: rule[0] for key, rule in SCHEMA.items()}
                    config.update(startup_show=0, police_pattern=pattern,
                                  front_reversed=reversed_front, blink_period=500)
                    normal, police = Controller(), Controller()
                    channels = [992] * 16
                    channels[0], channels[6] = throttle, front_mode
                    now = 0
                    # Activate through the same CH7 gesture used in the car.
                    for position in (172, 1811, 172, 1811, 172, 1811):
                        channels[6] = position
                        for _ in range(5):
                            police.receive('lq', 100, now, config)
                            police.receive('rc', channels[:], now, config)
                            police.lights(now, config)
                            now += 20
                    assert police.police_active
                    channels[6] = front_mode
                    # Full sweep, pause and return to centre on both sides.
                    for steer in (172, 992, 1811, 992):
                        channels[1] = steer
                        saw_amber = saw_pause = False
                        for _ in range(25):
                            for ctrl in (normal, police):
                                ctrl.receive('lq', 100, now, config)
                                ctrl.receive('rc', channels[:], now, config)
                            expected = normal.lights(now, config)
                            actual = police.lights(now, config)
                            assert [len(band) for band in actual] == [37, 41, 25]
                            assert police.healthy(now) and police.police_active
                            assert police.pwm(now, config) == normal.pwm(now, config)
                            if steer != 992:
                                left = steer == 172
                                start = 0 if left != bool(reversed_front) else 31
                                front = actual[0][start:start + 6]
                                assert front == expected[0][start:start + 6]
                                lower_start, lower_end = (0, 21) if left else (20, 41)
                                upper_start, upper_end = (0, 8) if left else (17, 25)
                                assert actual[1][lower_start:lower_end] == expected[1][lower_start:lower_end]
                                assert actual[2][upper_start:upper_end] == expected[2][upper_start:upper_end]
                                amber = indicator_color(config)
                                saw_amber = saw_amber or amber in front
                                saw_pause = saw_pause or amber not in front
                            if throttle == 746:
                                assert actual[1] == expected[1]
                                assert actual[2][8:17] == expected[2][8:17]
                            now += 20
                            frames += 1
                        if steer != 992:
                            assert saw_amber and saw_pause
                    # The receiver and PWM commands still work after turning.
                    channels[8] = 1811
                    police.receive('lq', 100, now, config)
                    police.receive('rc', channels[:], now, config)
                    assert police.pwm(now, config)[0] == 65535 * config['roof_max'] // 100
                    assert police.healthy(now)
    return frames


if __name__ == '__main__':
    print('POLICE + TURN PASS:', run(), 'frames, USA/AT, both sides, front mapping, braking, PWM')
