"""Sends an ICMP echo request every 10 ms on a fixed schedule, and prints which were answered.

It runs inside a client container. `ping` is not used for timing because it sends more slowly
while replies are missing, stops early on some errors, and stamps replies with a clock that
can jump. This uses the monotonic clock and keeps its schedule whatever the network does."""

import json
import os
import select
import socket
import struct
import sys
import time

STEP = 0.01


def checksum(data):
    total = sum(struct.unpack(f"!{len(data) // 2}H", data))
    total = (total >> 16) + (total & 0xFFFF)
    return ~(total + (total >> 16)) & 0xFFFF


def packet(ident, seq):
    body = b"anycast!"
    empty = struct.pack("!BBHHH", 8, 0, 0, ident, seq) + body
    return struct.pack("!BBHHH", 8, 0, checksum(empty), ident, seq) + body


def main(target, seconds):
    sock = socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_ICMP)
    ident, count = os.getpid() & 0xFFFF, int(seconds / STEP)
    sent_at, answered = [], set()
    began = time.monotonic()
    while True:
        now = time.monotonic() - began
        if len(sent_at) < count and now >= len(sent_at) * STEP:
            try:
                sock.sendto(packet(ident, len(sent_at)), (target, 0))
            except OSError:
                pass  # no route at this moment, which counts as lost
            sent_at.append(now)
            continue
        if len(sent_at) == count and now > seconds + 1:
            break
        wait = len(sent_at) * STEP - now if len(sent_at) < count else 0.1
        if select.select([sock], [], [], max(0, wait))[0]:
            data = sock.recv(2048)
            kind, _, _, who, seq = struct.unpack("!BBHHH", data[20:28])
            if kind == 0 and who == ident:
                answered.add(seq)
    print(json.dumps({"sent_at": sent_at, "answered": sorted(answered)}))


if __name__ == "__main__":
    main(sys.argv[1], float(sys.argv[2]))
