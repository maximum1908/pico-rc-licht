"""Create missing non-personal defaults for tests or first USB setup, never overwrite."""
import json
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'pico'))
from settings import SCHEMA
defaults={'config.json':json.dumps({key:rule[0] for key,rule in SCHEMA.items()},indent=2)+'\n',
          'wifi.json':json.dumps({'enabled':False,'ssid':'','password':''})+'\n',
          'secrets.py':"AP_SSID = 'Pico-RC-Licht'\n"}
for name,text in defaults.items():
    path=ROOT/'pico'/name
    if not path.exists():path.write_text(text)
