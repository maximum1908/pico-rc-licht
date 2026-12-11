from machine import Pin
# Stable USB-installed recovery; future Wi-Fi bundles cannot replace this file.
Pin(22, Pin.OUT, value=0)
Pin(28, Pin.OUT, value=0)
import update_boot
update_boot.boot()
