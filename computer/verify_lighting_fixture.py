"""Isolated controller verification; never writes physical pins or live RC state.

The installer supplies the current config; this only uses a copy of it.
Compatible with MicroPython and CPython for preflight verification.
"""
from core import Controller, kitt_pixels

cc = dict(config)
cc.update(kitt_wait_ms=2000, brake_full_pct=60, front_max=40, roof_max=60, white_level=100, kitt_level=140,
          kitt_deadband=5, kitt_in_off=1, rear_tail_level=51,
          brake_center=992, brake_direction=-1, brake_threshold=10,
          brake_hysteresis=3, brake_level=200, reverse_0=0, reverse_1=0,
          reverse_2=0, reverse_3=0, front_reversed=1, steer_reverse=0,
          steer_threshold=50, blink_period=500, startup_show=0, startup_duration_ms=7500,
          emergency_window_ms=600, emergency_gas_threshold=30,
          emergency_brake_threshold=90, hazard_after_ms=500, daylight_boost=1,
          indicator_level=255, indicator_tone=60, upper_reverse_0=0, upper_reverse_1=0)
tc = Controller()
ch = [992] * 16
ch[6] = ch[8] = 172


def fixture_frame(t, throttle=992, steer=992):
    ch[0], ch[1] = throttle, steer
    tc.receive('lq', 100, t, cc)
    tc.receive('rc', ch[:], t, cc)
    return tc.lights(t, cc)


for t in (0, 100, 200, 300):
    fixture_frame(t)
assert tc.armed == [True, True]
p = fixture_frame(320)
assert list(map(len, p)) == [37, 41, 25]
assert p[0] == [(0, 0, 0)] * 37
for t in range(400, 2000, 100):
    assert fixture_frame(t)[0] == [(0, 0, 0)] * 37
assert fixture_frame(1999)[0] == [(0, 0, 0)] * 37
assert (140, 0, 0) in fixture_frame(2000)[0][6:31]
assert kitt_pixels(12, 140, 0)[9:16] == [(10,0,0),(32,0,0),(76,0,0),(140,0,0),(76,0,0),(32,0,0),(10,0,0)]
assert len([rgb for rgb in kitt_pixels(12, 140, 255, True) if rgb[1:] == (0, 0)]) == 2
fixture_frame(2010, 1811)
fixture_frame(2011)
assert (140, 0, 0) not in tc.lights(2020, cc)[0]
for t in range(2100, 4001, 100):
    fixture_frame(t)
assert (140, 0, 0) not in fixture_frame(4010)[0]
assert (140, 0, 0) in fixture_frame(4011)[0]
# Start a fresh isolated timeline for the existing switch/indicator checks.
tc = Controller()
for t in (0, 100, 200, 300):
    fixture_frame(t)
ch[6] = ch[8] = 992
fixture_frame(340)
assert tc.pwm(340, cc) == (11796, 0)
ch[6] = ch[8] = 1811
fixture_frame(360, 1811)
assert tc.pwm(360, cc) == (39321, 26214)
assert tc.lights(360, cc)[0] == [(255, 255, 255)] * 37
fixture_frame(380, 992, 172)
for t in (480, 580, 680):
    p = fixture_frame(t, 992, 172)
assert p[1][:21] == [(255, 160, 0)] * 21 and p[2][:8] == [(255, 160, 0)] * 8
assert p[1][35:] == [(51, 0, 0)] * 6
# Gas -> full brake causes hazards over the red brake background.
fixture_frame(700, 1811)
p = fixture_frame(800, 172)
assert tc.hazard_reason == 'emergency_brake'
assert p[2][0] == p[2][24] == (255, 160, 0)
assert all(rgb in ((200, 0, 0), (255, 160, 0)) for rgb in p[1])
assert p[2][8:17] == [(200, 0, 0)] * 9
assert all(rgb in ((0, 0, 0), (255, 160, 0)) for rgb in p[2][:8] + p[2][17:])
fixture_frame(900, 172)
fixture_frame(1000)
for t in (1100, 1200, 1300, 1400, 1499):
    fixture_frame(t)
    assert tc.hazard_reason == 'emergency_brake'
fixture_frame(1500)
assert not tc.hazard_reason
p = tc.lights(1750, cc)
assert tc.pwm(1750, cc) == (11796, 0) and tc.hazard_reason == 'failsafe'
assert p[0][6:31] == [(100, 100, 100)] * 25
assert p[2][0] == p[2][24] == (255, 160, 0)
# A new isolated controller simulates a boot: RGB + capped sequential PWM.
tc = Controller()
cc['startup_show'] = 1
ch[6] = ch[8] = 172
seen = [set(), set(), set()]
peaks = [0, 0]
for t in range(0, 7500, 50):
    p = fixture_frame(t)
    duties = tc.pwm(t, cc)
    assert all(0 <= value <= 16383 for value in duties)
    peaks = [max(peak, value) for peak, value in zip(peaks, duties)]
    for i, band in enumerate(p):
        seen[i].update(j for j, rgb in enumerate(band) if rgb[1])
assert list(map(len, seen)) == [37, 41, 25]
assert peaks == [16383, 16383]
fixture_frame(7500)
assert tc.startup_at is None and tc.startup_done
tc.disconnect()
fixture_frame(7550)
assert tc.startup_at is None and tc.ever_valid
# New settings: validate shorter/longer waits and the proportional brake curve.
tc = Controller()
cc.update(startup_show=0, kitt_wait_ms=500, brake_full_pct=60, brake_level=200)
ch[6] = ch[8] = 172
for t in (0,100,200,300,400,499):
    assert (140,0,0) not in fixture_frame(t)[0]
assert (140,0,0) in fixture_frame(500)[0]
fixture_frame(510,1811)
fixture_frame(520)
for t in (620,720,820,920,1019):
    assert (140,0,0) not in fixture_frame(t)[0]
assert (140,0,0) in fixture_frame(1020)[0]
cc['kitt_wait_ms'] = 1500
assert (140,0,0) not in fixture_frame(1040)[0]
cc['kitt_wait_ms'] = 500
assert (140,0,0) in fixture_frame(1060)[0]
assert fixture_frame(1080,746)[1:] == [[(100,0,0)]*41,[(0,0,0)]*8+[(100,0,0)]*9+[(0,0,0)]*8]
assert fixture_frame(1100,500)[1:] == [[(200,0,0)]*41,[(0,0,0)]*8+[(200,0,0)]*9+[(0,0,0)]*8]
cc.update(brake_full_pct=80, brake_level=160)
assert fixture_frame(1120,664)[1:] == [[(80,0,0)]*41,[(0,0,0)]*8+[(80,0,0)]*9+[(0,0,0)]*8]
assert tc.armed == [True,True]
print('PASS: 37/41/25 LEDs; upper 8 indicator + 9 brake + 8 indicator; adjustable KITT wait; proportional brake / full at 60%; grouped sweep; CH7/CH9 immediately; roof 30%; red+amber; failsafe way-home lights; 7.5s RGB + front/roof welcome at up to 25% once.')
