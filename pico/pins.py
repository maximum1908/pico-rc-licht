"""Directly stacked Waveshare Pico-LCD-1.3. Rewire BEFORE installation."""
ROOF = 22
FRONT = 28
STRIPS = ((0, 37), (4, 41), (1, 25))  # front 6+25+6, lower rear 6+29+6, upper rear 8+9+8
UART_ID, RX, TX = 1, 27, 26
RECEIVER = 'RadioMaster RP1'
CRSF_BAUD = 420000  # RP1 and RP2 both use uninverted CRSF, 8N1.
LCD_SCK, LCD_MOSI, LCD_CS, LCD_DC, LCD_RST, LCD_BL = 10, 11, 9, 8, 12, 13
KEYS = (15, 17, 19, 21)  # A, B, X, Y
JOYSTICK = (2, 18, 16, 20, 3)  # up, down, left, right, centre; active low

def validate():
    used = [ROOF, FRONT, RX, TX, LCD_SCK, LCD_MOSI, LCD_CS, LCD_DC, LCD_RST, LCD_BL]
    used += list(KEYS) + list(JOYSTICK) + [p for p, _ in STRIPS]
    if len(set(used)) != len(used):
        raise ValueError('GPIO-Konflikt')
