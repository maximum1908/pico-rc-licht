"""Host-side layout verification using the same draw() as the Pico.
Use the Pico's captured 8x8 font when available, otherwise a host approximation.
"""
from pathlib import Path
import sys,types,json
from PIL import Image,ImageDraw,ImageFont
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root/'pico'))
sys.modules['machine']=types.SimpleNamespace(Pin=object,SPI=object)
sys.modules['framebuf']=types.SimpleNamespace(FrameBuffer=object)
from panel import draw, fault
from menu import Menu,PAGES
font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',9)
font_path=root/'tests/font8x8.bin'
glyphs=font_path.read_bytes() if font_path.exists() else None
def color(v):
 v=((v&255)<<8)|(v>>8)
 return (((v>>11)&31)*255//31,((v>>5)&63)*255//63,(v&31)*255//31)
class Screen:
 def __init__(self):self.im=Image.new('RGB',(240,240));self.d=ImageDraw.Draw(self.im)
 def fill(self,c):self.d.rectangle((0,0,239,239),fill=color(c))
 def rect(self,x,y,w,h,c):
  assert 0<=x and 0<=y and x+w<=240 and y+h<=240
  self.d.rectangle((x,y,x+w-1,y+h-1),outline=color(c))
 def fill_rect(self,x,y,w,h,c):
  assert 0<=x and 0<=y and x+w<=240 and y+h<=240
  if w and h:self.d.rectangle((x,y,x+w-1,y+h-1),fill=color(c))
 def line(self,x,y,xx,yy,c):self.d.line((x,y,xx,yy),fill=color(c))
 def big_text(self,text,x,y,c,scale=1):
  assert x>=0 and y>=0 and x+len(text)*8*scale<=240 and y+8*scale<=240,(text,x,y,scale)
  tile=Image.new('RGB',(max(1,len(text)*8),8),color(0));td=ImageDraw.Draw(tile)
  for i,ch in enumerate(text):
   if glyphs is None:
    td.text((i*8, -2),ch,font=font,fill=color(c))
   else:
    for gy in range(8):
     for gx in range(8):
      if glyphs[ord(ch)*8+gy] & (1<<gx):
       td.point((i*8+gx,gy),fill=color(c))
  # Paste glyph pixels only, preserve underlying colored header.
  mask=tile.convert('L').point(lambda p:255 if p else 0)
  size=(tile.width*scale,tile.height*scale)
  self.im.paste(tile.resize(size,Image.Resampling.NEAREST),(x,y),mask.resize(size,Image.Resampling.NEAREST))
base={'config':json.loads((root/'pico/config.json').read_text()),'valid':True,'dirty':False,'ever_valid':True,'switches':{k:{'position':'on','armed':True} for k in ('front','roof')}}
fallback=dict(base,valid=False,hazard_reason='failsafe',switches={k:{'position':'no_signal','armed':False,'fallback':True} for k in ('front','roof')})
states=[base,fallback,dict(base,error=('SPEICHERFEHLER','Nicht dauerhaft gespeichert','B+Y halten zum Wiederholen'))]
canvas=Image.new('RGB',(1504,552),'#e9edf2');cd=ImageDraw.Draw(canvas)
for i,state in enumerate(states):
 screen=Screen();draw(screen,state)
 canvas.paste(screen.im.resize((480,480),Image.Resampling.NEAREST),(8+i*500,48))
 cd.text((8+i*500,16),('Normalbetrieb','Signalverlust','Speicherfehler')[i],font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',18),fill='#102030')
# Bounds for all labels, 100 percent and invalid state.
extra=dict(base,config={'front_max':100,'roof_max':0},switches={k:{'position':'off','armed':False} for k in ('front','roof')},dirty=True)
draw(Screen(),extra)
for title in ('WARTE AUF ELRS','SIGNAL VERLOREN','SCHALTER UNGUELTIG',
              'SPEICHERFEHLER','KONFIGURATION','WLAN-FEHLER',
              'WEB-FEHLER','PROGRAMMFEHLER'):
 draw(Screen(),dict(base,error=(title,'Testfehler','Scheinwerfer AUS')))
draw(Screen(),dict(base,autosave_pending=True))
draw(Screen(),dict(base,preview=True))
draw(Screen(),dict(base,startup_active=True))
draw(Screen(),dict(base,hazard_reason='emergency_brake'))
draw(Screen(),dict(base,valid=False,signal_dismissed=True,hazard_reason='failsafe'))
assert fault(dict(base,valid=False))[0]=='SIGNAL VERLOREN'
assert fault(dict(base,valid=False,ever_valid=False))[0]=='WARTE AUF ELRS'
assert fault(base) is None
canvas.save(root/'Display-Vorschau.png')
normal=Screen();draw(normal,base)
normal.im.resize((720,720),Image.Resampling.NEAREST).save(root/'Display-Normalbetrieb-25-Prozent.png')
menu=Menu()
cols=4
pages=Image.new('RGB',(cols*500,((len(PAGES)+cols-1)//cols)*536+8),'#e9edf2');pd=ImageDraw.Draw(pages)
for page,(title,items) in enumerate(PAGES):
 menu.home();menu.page=page
 screen=Screen();draw(screen,base,menu)
 x=8+(page%cols)*500;y=40+(page//cols)*536
 pd.text((x,y-28),'%d - %s' % (page+1,title),font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',18),fill='#102030')
 pages.paste(screen.im.resize((480,480),Image.Resampling.NEAREST),(x,y))
 for key,_,_ in items:
  if key is None:continue
  from settings import SCHEMA
  for value in SCHEMA[key][1:]:
   edge=dict(base,config=dict(base['config']));edge['config'][key]=value
   draw(Screen(),edge,menu)
pages.save(root/'Display-Menue-Vorschau.png')
offline=dict(fallback,signal_dismissed=True)
offline_pages=Image.new('RGB',(1504,552),'#e9edf2');od=ImageDraw.Draw(offline_pages)
for index,page in enumerate((None,0,1)):
 menu=Menu();menu.page=page or 0
 state=dict(offline,signal_dismissed=page is not None)
 screen=Screen();draw(screen,state,menu)
 offline_pages.paste(screen.im.resize((480,480),Image.Resampling.NEAREST),(8+index*500,48))
 od.text((8+index*500,16),('Joystick bewegen','Licht ohne Empfang','Menue ohne Empfang')[index],font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',18),fill='#102030')
for page in range(len(PAGES)):
 menu=Menu();menu.page=page
 draw(Screen(),offline,menu)
offline_pages.save(root/'Display-Ohne-Signal.png')
switch_pages=Image.new('RGB',(1504,552),'#e9edf2');sd=ImageDraw.Draw(switch_pages)
for step,(front,roof) in enumerate((('off','off'),('daylight','low'),('on','on'))):
 state=dict(base,switches={'front':{'position':front,'armed':True},'roof':{'position':roof,'armed':True}})
 screen=Screen();draw(screen,state,Menu())
 switch_pages.paste(screen.im.resize((480,480),Image.Resampling.NEAREST),(8+step*500,48))
 sd.text((8+step*500,16),('Position 0','Position 1','Position 2')[step],font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',18),fill='#102030')
switch_pages.save(root/'Display-Dreistufenschalter.png')
def page_preview(filename, examples):
 canvas=Image.new('RGB',(len(examples)*500+4,552),'#e9edf2');d=ImageDraw.Draw(canvas)
 for index,(page,title) in enumerate(examples):
  menu=Menu();menu.page=page
  screen=Screen();draw(screen,base,menu)
  canvas.paste(screen.im.resize((480,480),Image.Resampling.NEAREST),(8+index*500,48))
  d.text((8+index*500,16),title,font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',18),fill='#102030')
 canvas.save(root/filename)
page_preview('Display-Warnblinker-Startshow.png',((14,'Warn-Nachlauf: 0,5 s'),(15,'Notbrems-Erkennung'),(16,'Startshow: 7,5 Sekunden')))
page_preview('Display-Tastenbedienung.png',((0,'Startseite wie bisher'),(1,'A/B oben, X/Y unten'),(7,'Nur zwei Werte pro Seite')))
page_preview('Display-KITT-Bremslicht.png',((4,'Bremslicht: Maximum und Bremse'),(9,'KITT: Wartezeit einstellbar'),(0,'Startseite bleibt gleich')))
notlicht=Image.new('RGB',(1504,552),'#e9edf2');nd=ImageDraw.Draw(notlicht)
for index,(title,state,page) in enumerate((
 ('Dach: Stufe 1 mit 30 %',dict(base,switches={'front':{'position':'daylight'},'roof':{'position':'low'}}),0),
 ('Signalverlust: Notlicht',fallback,0),
 ('Startshow einstellen',base,16))):
 menu=Menu();menu.page=page
 screen=Screen();draw(screen,state,menu)
 notlicht.paste(screen.im.resize((480,480),Image.Resampling.NEAREST),(8+index*500,48))
 nd.text((8+index*500,16),title,font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',18),fill='#102030')
notlicht.save(root/'Display-Notlicht-Startshow.png')
maintenance=Image.new('RGB',(1004,552),'#e9edf2');md=ImageDraw.Draw(maintenance)
for index,trial in enumerate((False,True)):
 screen=Screen();draw(screen,dict(base,maintenance=True,update_trial=trial),Menu())
 maintenance.paste(screen.im.resize((480,480),Image.Resampling.NEAREST),(8+index*500,48))
 md.text((8+index*500,16),'Teststart mit Rueckkehrschutz' if trial else 'Software per WLAN uebertragen',font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',18),fill='#102030')
maintenance.save(root/'Display-WLAN-Wartung.png')
print('PASS: all two-row pages and extreme values fit 240x240; previews rendered.')

page_preview("Display-Polizei.png",((17,"Polizei: USA / Austria"),))
