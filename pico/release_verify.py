"""Strict RSASSA-PKCS1-v1_5 SHA-256 verification (RFC 8017), public key only.

The signature covers exact UTF-8 manifest bytes, not a JSON reserialization.
No downloaded key, digest or GitHub account token can grant signing authority.
"""
import binascii
import hashlib
import json
import update_boot
from firmware_meta import TARGET, REPOSITORY

ALGORITHM = 'rsa2048-sha256'
DIGEST_INFO = binascii.unhexlify('3031300d060960864801650304020105000420')


def hex_digest(value):
    return binascii.hexlify(hashlib.sha256(value).digest()).decode()


def verify_signature(payload, signature, modulus):
    if (not isinstance(signature, str) or len(signature) != 512 or
            any(c not in '0123456789abcdef' for c in signature) or
            not isinstance(modulus, str) or len(modulus) != 512):
        raise ValueError('Ungueltige Update-Signatur')
    number, n = int(signature, 16), int(modulus, 16)
    if n < (1 << 2047) or n >= (1 << 2048) or not 0 < number < n:
        raise ValueError('Ungueltige Update-Signatur')
    decoded = binascii.unhexlify('%0512x' % pow(number, 65537, n))
    digest = DIGEST_INFO + hashlib.sha256(payload).digest()
    expected = b'\x00\x01' + b'\xff' * (256 - len(digest) - 3) + b'\x00' + digest
    difference = 0
    for a, b in zip(decoded, expected):
        difference |= a ^ b
    if difference:
        raise ValueError('Echtheitspruefung fehlgeschlagen: Update nicht signiert oder veraendert')


def verify_envelope(raw, public_key, hardware, current_build):
    if not isinstance(raw, (bytes, bytearray)) or len(raw) > 16384:
        raise ValueError('Updatebeschreibung zu gross')
    try:
        envelope = json.loads(raw)
        if (set(envelope) != {'algorithm', 'key_id', 'payload', 'signature'} or
                envelope['algorithm'] != ALGORITHM or envelope['key_id'] != public_key['id'] or
                not isinstance(envelope['payload'], str) or len(envelope['payload']) > 12000):
            raise ValueError('Unbekannte Update-Signatur')
        payload = binascii.a2b_base64(envelope['payload'])
        verify_signature(payload, envelope['signature'], public_key['modulus'])
        data = json.loads(payload)
        if set(data) != {'schema', 'repository', 'release', 'build', 'target', 'min_runtime',
                         'files', 'package_size', 'package_sha256', 'notes'}:
            raise ValueError('Unvollstaendige Updatebeschreibung')
        if type(data['schema']) is not int or data['schema'] != 1 or data['repository'] != REPOSITORY:
            raise ValueError('Updatequelle nicht kompatibel')
        if (data['target'] != TARGET or hardware.get('target') != TARGET or
                hardware.get('platform') != 'rp2' or
                'Pico 2 W' not in hardware.get('machine', '') or
                'RP2350' not in hardware.get('machine', '')):
            raise ValueError('Firmware passt nicht zu diesem Pico und Anschlussplan')
        minimum = data['min_runtime']
        if (not isinstance(minimum, list) or len(minimum) != 3 or
                any(type(v) is not int or not 0 <= v < 1000 for v in minimum) or
                tuple(hardware['runtime']) < tuple(minimum)):
            raise ValueError('MicroPython-Version ist fuer dieses Update zu alt')
        if type(data['build']) is not int or not current_build < data['build'] <= 9999999999:
            raise ValueError('Keine neuere freigegebene Version')
        manifest = update_boot.validate_manifest({'release': data['release'], 'files': data['files']})
        # Additional mutable secrets/metadata must never be supplied by a release.
        denied = {'wifi_profiles.py', 'admin_key.py'}
        if any(f['name'] in denied for f in manifest['files']):
            raise ValueError('Geschuetzte Datei im Update')
        if (type(data['package_size']) is not int or
                data['package_size'] != sum(f['size'] for f in manifest['files']) or
                not isinstance(data['package_sha256'], str) or len(data['package_sha256']) != 64 or
                any(c not in '0123456789abcdef' for c in data['package_sha256']) or
                not isinstance(data['notes'], str) or len(data['notes']) > 2000):
            raise ValueError('Updatepaket ungueltig')
        return data
    except (TypeError, KeyError, UnicodeError, IndexError):
        raise ValueError('Ungueltige Updatebeschreibung')
