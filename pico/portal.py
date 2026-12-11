"""AP-scoped captive DNS. Never impersonate DNS on the home network."""
import socket
import struct

AP_IP = '192.168.4.1'


def dns_answer(packet):
    if len(packet) < 17 or len(packet) > 512:
        return None
    ident, flags, questions, answers, ns, ar = struct.unpack('!6H', packet[:12])
    if flags & 0x8000 or flags & 0x7800 or questions != 1 or answers or ns:
        return None
    offset = 12
    while True:
        if offset >= len(packet):return None
        count = packet[offset];offset += 1
        if count == 0:break
        if count > 63 or offset + count > len(packet):return None
        offset += count
    if offset + 4 > len(packet):return None
    kind, cls = struct.unpack('!2H', packet[offset:offset+4])
    question = packet[12:offset+4]
    answer = b''
    if kind == 1 and cls == 1:
        answer = b'\xc0\x0c' + struct.pack('!HHIH', 1, 1, 0, 4) + bytes((192,168,4,1))
    return struct.pack('!6H', ident, 0x8000 | 0x0400 | (flags & 0x0100), 1,
                       1 if answer else 0, 0, 0) + question + answer


class CaptiveDNS:
    def __init__(self):
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind((AP_IP, 53))
        self.socket.setblocking(False)

    def step(self):
        try:
            packet, peer = self.socket.recvfrom(513)
            if not peer[0].startswith('192.168.4.'):
                return
            response = dns_answer(packet)
            if response:
                self.socket.sendto(response, peer)
        except OSError:
            pass
