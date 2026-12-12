"""ST7789 240x240 driver; fixed Waveshare Pico-LCD-1.3 pinout.
Register configuration based on the manufacturer's panel specification.
Framebuffer words are byte swapped for the display's big-endian RGB565 bus.
"""
from machine import Pin, SPI
import framebuf
import time
import pins


def rgb(r, g, b):
    value = ((r & 248) << 8) | ((g & 252) << 3) | (b >> 3)
    return ((value & 255) << 8) | (value >> 8)


class LCD(framebuf.FrameBuffer):
    def __init__(self):
        self.bl = Pin(pins.LCD_BL, Pin.OUT, value=0)
        self.cs = Pin(pins.LCD_CS, Pin.OUT, value=1)
        self.dc = Pin(pins.LCD_DC, Pin.OUT, value=0)
        self.rst = Pin(pins.LCD_RST, Pin.OUT, value=1)
        self.buffer = bytearray(240 * 240 * 2)
        self.view = memoryview(self.buffer)
        super().__init__(self.buffer, 240, 240, framebuf.RGB565)
        self.glyph = framebuf.FrameBuffer(bytearray(8), 8, 8, framebuf.MONO_HLSB)
        self.reset_display()

    def configure_bus(self, baudrate):
        # SPI1's default MISO is GP8, used here as LCD DC. Keep it disconnected.
        self.spi = SPI(1, baudrate=baudrate, polarity=0, phase=0,
                       sck=Pin(pins.LCD_SCK), mosi=Pin(pins.LCD_MOSI), miso=None)

    def reset_display(self, baudrate=30_000_000):
        # Reuse the framebuffer; a diagnostic reset must not allocate another.
        self.bl(0)
        self.configure_bus(baudrate)
        self.rst(0)
        time.sleep_ms(20)
        self.rst(1)
        time.sleep_ms(120)
        self.command(0x01)
        time.sleep_ms(150)
        self.command(0x11)
        time.sleep_ms(120)
        self.command(0x36, b'\x70')
        self.command(0x3A, b'\x55')
        self.command(0xB2, b'\x0c\x0c\x00\x33\x33')
        self.command(0xB7, b'\x35')
        self.command(0xBB, b'\x19')
        self.command(0xC0, b'\x2c')
        self.command(0xC2, b'\x01')
        self.command(0xC3, b'\x12')
        self.command(0xC4, b'\x20')
        self.command(0xC6, b'\x0f')
        self.command(0xD0, b'\xa4\xa1')
        self.command(0x21)
        self.command(0x29)
        self.row = 240

    def command(self, cmd, data=None):
        self.cs(0)
        try:
            self.dc(0)
            self.spi.write(bytes((cmd,)))
            if data:
                self.dc(1)
                self.spi.write(data)
        finally:
            self.cs(1)

    def big_text(self, text, x, y, color, scale=1):
        if scale == 1:
            self.text(text, x, y, color)
            return
        for char in text:
            self.glyph.fill(0)
            self.glyph.text(char, 0, 0, 1)
            for gy in range(8):
                for gx in range(8):
                    if self.glyph.pixel(gx, gy):
                        self.fill_rect(x + gx * scale, y + gy * scale, scale, scale, color)
            x += 8 * scale

    def start(self):
        self.row = 0

    def flush_step(self):
        # One 16-row transfer per application loop, never a blocking full frame.
        if self.row >= 240:
            return
        y = self.row
        end = min(y + 16, 240)
        self.command(0x2A, b'\x00\x00\x00\xef')
        self.command(0x2B, bytes((0, y, 0, end - 1)))
        self.command(0x2C)
        self.cs(0)
        try:
            self.dc(1)
            self.spi.write(self.view[y * 480:end * 480])
        finally:
            self.cs(1)
        self.row = end
        if end == 240:
            self.bl(1)
