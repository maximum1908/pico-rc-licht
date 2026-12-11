"""On-device navigation checks without touching GPIOs or the live panel."""
from menu import Menu, Joystick, PAGES
from panel import Panel
from settings import SCHEMA

assert Panel.IDLE_MS == 20000
assert len(PAGES) == 18 and all(len(items) == 2 for _, items in PAGES)
menu_test = Menu()
config_before = dict(config)
keys_seen = []
for page_index, (_, items) in enumerate(PAGES):
    assert menu_test.page == page_index
    for row_index, item in enumerate(items):
        if item[0] is not None:
            keys_seen.append(item[0])
        for direction in (-1, 1):
            change = menu_test.adjust(row_index, direction, config)
            assert set(change) <= set((item[0],)) if item[0] else not change
            candidate = dict(config)
            candidate.update(change)
            from settings import validate
            validate(candidate)
    menu_test.handle('right')
assert menu_test.page == 0
assert len(keys_seen) == len(set(keys_seen)) and set(keys_seen) == set(SCHEMA)
for _ in PAGES:
    menu_test.handle('up')
assert menu_test.page == 0
assert config == config_before
for event in ('select', 'special'):
    menu_test.handle(event)
    assert menu_test.page == 0
j = Joystick()
assert j.step((False, False, False, False, True), 40) is None
assert j.step((False, False, False, False, True), 1400) is None
j.step((False, False, False, True, True), 1500)
assert j.step((False, False, False, True, True), 1540) == 'right'
assert 0 <= panel.menu.page < len(PAGES)
print('PASS: 18 two-row pages; all fields; direct +/-; four-way navigation; centre ignored; idle setting 20s.')
