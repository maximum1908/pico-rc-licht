#!/usr/bin/env python3
"""Build signed GitHub assets and a legacy WLAN migration ZIP. No device secrets."""
import argparse
import ast
import base64
import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'pico'))


def module(name):
    spec=importlib.util.spec_from_file_location(name,ROOT/'pico'/(name+'.py'))
    obj=importlib.util.module_from_spec(spec);spec.loader.exec_module(obj)
    return obj


def create_key(path):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    if path.exists():
        raise ValueError('Signierschluessel existiert bereits; wird nicht ersetzt')
    key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    path.parent.mkdir(parents=True,exist_ok=True)
    with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'wb') as f:
        f.write(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()))
    n='%0512x'%key.public_key().public_numbers().n
    key_id=hashlib.sha256(bytes.fromhex(n)).hexdigest()[:16]
    (ROOT/'pico/release_key.py').write_text('# Public verification key; never put the private key here.\nPUBLIC_KEY = '+
                                           repr({'id':key_id,'modulus':n})+'\n')
    return key_id


def build(key_path, output, notes=''):
    from cryptography.hazmat.primitives import hashes,serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    meta=module('firmware_meta');boot=module('update_boot');pub=module('release_key').PUBLIC_KEY
    key=serialization.load_pem_private_key(key_path.read_bytes(),password=None)
    assert key.key_size==2048 and key.public_key().public_numbers().e==65537
    assert '%0512x'%key.public_key().public_numbers().n==pub['modulus'],'Falscher Signierschluessel'
    paths=sorted(p for p in (ROOT/'pico').iterdir() if p.name not in boot.PROTECTED and
                 (p.suffix=='.py' or p.name=='index.html'))
    for p in paths:
        if p.suffix=='.py':ast.parse(p.read_text(),filename=str(p))
    files=[{'name':p.name,'size':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for p in paths]
    manifest=boot.validate_manifest({'release':meta.VERSION,'files':files})
    package=b''.join(p.read_bytes() for p in paths)
    payload={'schema':1,'repository':meta.REPOSITORY,'release':meta.VERSION,'build':meta.BUILD,
             'target':meta.TARGET,'min_runtime':list(meta.MIN_RUNTIME),'files':files,
             'package_size':len(package),'package_sha256':hashlib.sha256(package).hexdigest(),'notes':notes}
    raw=json.dumps(payload,ensure_ascii=False,separators=(',',':'),sort_keys=True).encode()
    signature=key.sign(raw,padding.PKCS1v15(),hashes.SHA256()).hex()
    envelope={'algorithm':'rsa2048-sha256','key_id':pub['id'],
              'payload':base64.b64encode(raw).decode(),'signature':signature}
    output.mkdir(parents=True,exist_ok=True)
    (output/'release.json').write_text(json.dumps(envelope,separators=(',',':')))
    (output/'firmware.bin').write_bytes(package)
    (output/'OTA-MANIFEST.json').write_text(json.dumps(manifest,indent=2)+'\n')
    # Legacy uploader accepts this and preserves the stable recovery and all settings.
    with zipfile.ZipFile(output/'Pico-RC-Licht-WLAN-Migration.zip','w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('Pico-RC-Licht/OTA-MANIFEST.json',json.dumps(manifest))
        for p in paths:z.write(p,'Pico-RC-Licht/pico/'+p.name)
    return payload


def verify_artifacts(directory):
    from release_verify import verify_envelope
    meta=module('firmware_meta');public=module('release_key').PUBLIC_KEY
    hardware={'platform':'rp2','machine':'Raspberry Pi Pico 2 W with RP2350',
              'runtime':meta.MIN_RUNTIME,'target':meta.TARGET}
    payload=verify_envelope((directory/'release.json').read_bytes(),public,hardware,meta.BUILD-1)
    assert payload['release']==meta.VERSION and payload['build']==meta.BUILD
    expected=b''.join((ROOT/'pico'/entry['name']).read_bytes() for entry in payload['files'])
    actual=(directory/'firmware.bin').read_bytes()
    assert actual==expected and hashlib.sha256(actual).hexdigest()==payload['package_sha256']
    for entry in payload['files']:
        value=(ROOT/'pico'/entry['name']).read_bytes()
        assert len(value)==entry['size'] and hashlib.sha256(value).hexdigest()==entry['sha256']
    with zipfile.ZipFile(directory/'Pico-RC-Licht-WLAN-Migration.zip') as archive:
        assert archive.testzip() is None
        manifest=json.loads(archive.read('Pico-RC-Licht/OTA-MANIFEST.json'))
        assert manifest=={'release':meta.VERSION,'files':payload['files']}
        assert set(archive.namelist())=={'Pico-RC-Licht/OTA-MANIFEST.json'}|{
            'Pico-RC-Licht/pico/'+entry['name'] for entry in payload['files']}
        for entry in payload['files']:
            assert archive.read('Pico-RC-Licht/pico/'+entry['name'])==(ROOT/'pico'/entry['name']).read_bytes()
    return payload


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('command',choices=['keygen','build','verify'])
    p.add_argument('--key',type=Path);p.add_argument('--out',type=Path,default=ROOT/'dist')
    p.add_argument('--notes',default='');a=p.parse_args()
    if a.command!='verify' and a.key is None:p.error('--key ist erforderlich')
    if a.command=='keygen':print('Public key ID:',create_key(a.key))
    elif a.command=='verify':print('Verified release:',verify_artifacts(a.out)['release'])
    else:
        r=build(a.key,a.out,a.notes);print('Signed release:',r['release'],'files:',len(r['files']),'bytes:',r['package_size'])
