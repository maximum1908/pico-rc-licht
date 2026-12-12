import sys,types,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'pico'))
class Pin:
 OUT=1
 functions={}
 def __init__(self,p,*a,value=0):
  self.p=p;self.value=value
  if a:self.functions[p]='gpio'
 def __call__(self,v):self.value=v
class SPI:
 def __init__(self,*a,**k):
  self.writes=[]
  # Model the RP2 default: omitting MISO configures GP8 as SPI input.
  self.miso=k.get('miso',8)
  for key in ('sck','mosi'):Pin.functions[k[key].p]='spi'
  if self.miso is not None:
   Pin.functions[self.miso.p if isinstance(self.miso,Pin) else self.miso]='spi'
 def write(self,b):self.writes.append(bytes(b))
class FB:
 def __init__(self,*a):pass
sys.modules['machine']=types.SimpleNamespace(Pin=Pin,SPI=SPI)
sys.modules['framebuf']=types.SimpleNamespace(FrameBuffer=FB,RGB565=1,MONO_HLSB=2)
import time
time.sleep_ms=lambda t:None
from lcd import LCD,rgb
class Tests(unittest.TestCase):
 def test_dc_remains_gpio(self):
  lcd=LCD()
  self.assertEqual(Pin.functions[8],'gpio')
  self.assertIsNone(lcd.spi.miso)
 def test_chunks(self):
  lcd=LCD();self.assertEqual(len(lcd.buffer),115200)
  lcd.start();lcd.spi.writes=[]
  for _ in range(15):lcd.flush_step()
  self.assertEqual(lcd.row,240);self.assertEqual(lcd.bl.value,1)
  chunks=[x for x in lcd.spi.writes if len(x)>100]
  self.assertEqual(len(chunks),15);self.assertTrue(all(len(x)==7680 for x in chunks))
  self.assertEqual(sum(map(len,chunks)),115200)
 def test_bus_colors(self):
  self.assertEqual(rgb(255,0,0),0x00f8)
  self.assertEqual(rgb(0,255,0),0xe007)
  self.assertEqual(rgb(0,0,255),0x1f00)
 def test_diagnostic_reset_reuses_buffer_and_keeps_dc_as_gpio(self):
  lcd=LCD();buffer=lcd.buffer
  lcd.reset_display(1_000_000)
  self.assertIs(lcd.buffer,buffer);self.assertEqual(Pin.functions[8],'gpio')
  self.assertIsNone(lcd.spi.miso);self.assertEqual(lcd.bl.value,0)
  lcd.start()
  for _ in range(15):lcd.flush_step()
  self.assertEqual(lcd.bl.value,1)
if __name__=='__main__':unittest.main()
