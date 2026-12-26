#!/usr/bin/env python3
"""ml_netoff: run one command with no network except the machine talking to itself.

The render step starts this inside a new, empty network sandbox (Linux's
`unshare -rn`). A new sandbox has one network device, the loopback device,
and it is switched off. The browser and HyperFrames talk to each other over
loopback, so this switches it on and then runs the command given. Nothing in
the sandbox can reach another machine, because no other device exists there.

    unshare -rn python3 ml_netoff.py <command> [arguments...]
"""
import fcntl
import os
import socket
import struct
import sys

SIOCGIFFLAGS, SIOCSIFFLAGS, IFF_UP = 0x8913, 0x8914, 0x1


def main(argv):
    devices = [name for _, name in socket.if_nameindex()]
    if devices != ["lo"]:
        print(f"ml_netoff: refused. This is not an empty network sandbox: it holds {', '.join(devices)}.", file=sys.stderr)
        return 97
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        request = struct.pack("16sH", b"lo", 0)
        flags = struct.unpack("16sH", fcntl.ioctl(sock, SIOCGIFFLAGS, request))[1]
        fcntl.ioctl(sock, SIOCSIFFLAGS, struct.pack("16sH", b"lo", flags | IFF_UP))
    if len(argv) < 2:
        return 0
    os.execvp(argv[1], argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv))
