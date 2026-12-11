#!/usr/bin/env python3
"""Maintainer: bump, sign locally and prepare assets for the publish workflow."""
import argparse
import datetime
from pathlib import Path
import re
from release import ROOT,build,verify_artifacts,module
p=argparse.ArgumentParser()
p.add_argument('version',help='YYYY.MM.DD.N, z. B. 2026.12.12.1')
p.add_argument('--key',type=Path,default=ROOT/'private/release-signing.pem')
p.add_argument('--notes',type=Path,required=True)
a=p.parse_args()
if not re.fullmatch(r'\d{4}\.\d{1,2}\.\d{1,2}\.\d{1,2}',a.version):p.error('Versionsformat YYYY.MM.DD.N')
y,m,d,n=map(int,a.version.split('.'));datetime.date(y,m,d)
if not 1<=n<=99:p.error('Revisionsnummer 1..99')
number=int('%04d%02d%02d%02d'%(y,m,d,n))
current=module('firmware_meta')
if number<=current.BUILD:p.error('Neue Version muss groesser als die vorhandene sein')
notes=a.notes.read_text().strip()
if len(notes)>2000:p.error('Versionshinweise maximal 2000 Zeichen')
target=ROOT/'pico/firmware_meta.py'
source=target.read_text();source=re.sub(r'^VERSION = .*$',"VERSION = "+repr(a.version),source,flags=re.M)
source=re.sub(r'^BUILD = .*$',"BUILD = "+str(number),source,flags=re.M)
target.write_text(source);(ROOT/'VERSION.txt').write_text(a.version+'\n')
(ROOT/'docs/RELEASE-NOTES.md').write_text(notes+'\n')
build(a.key,ROOT/'releases/current',notes);verify_artifacts(ROOT/'releases/current')
print('Signiertes Paket vorbereitet:',a.version)
print('Tests ausführen, anschließend Quellen und releases/current gemeinsam nach main pushen.')
