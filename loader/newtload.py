#!/usr/bin/env python3
"""Install packages on a Newton OS 1.x MessagePad over a serial cable. Needs nothing but Python and a serial port.

    python3 newtload.py [-v] PORT App.pkg [More.pkg ...]

Start this first, then on the Newton: Extras, Connection, choose Serial, tap Connect.
The link is MNP-style framing at 38400 bps; the sequence of messages follows UnixNPI/NewTen."""
import os, select, struct, sys, termios, time
LR, LD, LT, LA = 1, 2, 4, 5  # link request, disconnect, data, acknowledge
BLOCK = 256


def crc(data, c=0):
    for x in data:
        c ^= x
        for _ in range(8):
            c = (c >> 1) ^ 0xA001 if c & 1 else c >> 1
    return c


def frame(head, info=b''):
    body = bytes([len(head)]) + head + info
    return b'\x16\x10\x02' + body.replace(b'\x10', b'\x10\x10') + b'\x10\x03' + struct.pack('<H', crc(body + b'\x03'))


class Gone(Exception):
    pass


class Port:
    def __init__(s, path, speed=termios.B38400):
        s.fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        t = termios.tcgetattr(s.fd)
        t[0] = termios.IGNBRK
        t[1] = t[3] = 0
        t[2] = termios.CREAD | termios.CLOCAL | termios.CS8
        t[4] = t[5] = speed
        t[6][termios.VMIN] = 0
        t[6][termios.VTIME] = 0
        termios.tcsetattr(s.fd, termios.TCSANOW, t)
        termios.tcflush(s.fd, termios.TCIOFLUSH)

    def read(s, wait):
        if not select.select([s.fd], [], [], max(0, wait))[0]:
            return b''
        try:
            return os.read(s.fd, 4096)
        except BlockingIOError:
            return b''

    def write(s, b):
        while b:
            select.select([], [s.fd], [])
            try:
                b = b[os.write(s.fd, b):]
            except BlockingIOError:
                pass


class Link:
    """acknowledged, in-order messages, one block outstanding"""

    def __init__(s, port, log=lambda *a: None):
        s.p = port
        s.log = log
        s.buf = b''
        s.seq = 0
        s.got = None
        s.inbox = []

    def frames(s, wait):
        """one (type, rest of header, info), or None if nothing valid arrives in time"""
        end = time.monotonic() + wait
        while True:
            i = s.buf.find(b'\x16\x10\x02')
            if i >= 0:
                j = i + 3
                body = bytearray()
                while j + 1 < len(s.buf):
                    if s.buf[j] != 0x10:
                        body.append(s.buf[j])
                        j += 1
                        continue
                    if s.buf[j + 1] == 0x10:
                        body.append(0x10)
                        j += 2
                        continue
                    break
                if j + 3 < len(s.buf):  # found 10 xx, and both check bytes are here
                    ok = s.buf[j + 1] == 3 and len(body) > 1 and crc(body + b'\x03') == s.buf[j + 2] | s.buf[j + 3] << 8
                    s.buf = s.buf[j + 4:] if ok else s.buf[i + 3:]
                    if ok:
                        n = body[0]
                        f = (body[1], bytes(body[2:n + 1]), bytes(body[n + 1:]))
                        s.log('<', f[0], f[1].hex(), f[2][:40])
                        return f
                    s.log('damaged frame')
                    continue
            left = end - time.monotonic()
            if left <= 0:
                return None
            s.buf = s.buf[-4096:] + s.p.read(left)

    def send(s, head, info=b''):
        s.log('>', head.hex(), info[:40])
        s.p.write(frame(head, info))

    def take(s, wait):
        """handles one incoming frame; returns an acknowledged sequence number or None"""
        f = s.frames(wait)
        if not f:
            return None
        t, h, info = f
        if t == LD:
            raise Gone('The Newton ended the connection.')
        if t == LT:
            s.send(bytes([LA, h[0], 1]))
            # a repeat is acknowledged but not delivered twice
            if h[0] != s.got:
                s.got = h[0]
                s.inbox.append(info)
        return h[0] if t == LA else None

    def reliable(s, send, seq):
        for _ in range(20):
            send()
            end = time.monotonic() + 1
            while time.monotonic() < end:
                if s.take(end - time.monotonic()) == seq:
                    return
        raise Gone('The Newton stopped answering.')

    def connect(s):
        while True:
            f = s.frames(1)
            if f and f[0] == LR:
                break
        lr = bytes.fromhex('01 02 010601000000 00ff 020102 030101 04024000 080103')
        s.reliable(lambda: s.send(lr), 0)
        s.seq = 1

    def put(s, info):
        q = s.seq
        s.reliable(lambda: s.send(bytes([LT, q]), info), q)
        s.seq = (q + 1) & 255

    def get(s, want, wait=60):
        end = time.monotonic() + wait
        m = b''
        while True:
            while s.inbox:
                m += s.inbox.pop(0)
                if len(m) >= 16 and len(m) >= 16 + struct.unpack('>I', m[12:16])[0]:
                    if m[:8] != b'newtdock':
                        raise Gone(f'Unexpected message {m[:16]!r}')
                    if m[8:12] == want:
                        return m[16:]
                    m = b''
            if time.monotonic() > end:
                raise Gone(f'The Newton did not send "{want.decode()}".')
            s.take(.5)


def command(name, data=b''):
    return b'newtdock' + name + struct.pack('>I', len(data)) + data


def install(port, files, say=print, log=lambda *a: None):
    pk = []
    for f in files:
        with open(f, 'rb') as x:
            pk.append((os.path.basename(f), x.read()))
    for n, d in pk:
        if d[:7] != b'package':
            raise Gone(f'{n} is not a Newton package.')
        if d[7:8] != b'0':
            raise Gone(f'{n} is in the Newton OS 2 package format. A 1.x MessagePad refuses it.')
        if struct.unpack('>I', d[28:32])[0] != len(d):
            raise Gone(f'{n} is damaged: its length is not what it says.')
    l = Link(port, log)
    say('Waiting for the Newton: Extras, Connection, Serial, Connect.')
    l.connect()
    say('Connected.')
    l.get(b'rtdk')
    l.put(command(b'dock', b'\0\0\0\4'))
    name = l.get(b'name')
    try:
        who = name[4 + struct.unpack('>I', name[:4])[0]:].decode('utf-16-be').split('\0')[0]
    except Exception:
        who = ''
    if who:
        say('Newton of', who)
    l.put(command(b'stim', struct.pack('>I', 30)))
    res(l)
    for n, d in pk:
        t = time.monotonic()
        l.put(b'newtdocklpkg' + struct.pack('>I', len(d)))
        d2 = d + bytes(-len(d) % 4)
        for i in range(0, len(d2), BLOCK):
            l.put(d2[i:i + BLOCK])
            if sys.stdout.isatty():
                print(f'\r{n}: {min(i + BLOCK, len(d))} of {len(d)}', end='', flush=True)
        res(l)
        say(('\r' if sys.stdout.isatty() else '') + f'{n}: installed, {len(d)} bytes in {time.monotonic() - t:.0f} s')
    l.put(command(b'disc'))
    try:
        end = time.monotonic() + 5
        while time.monotonic() < end:
            l.take(1)
    except Gone:
        pass
    say('Done.')


def res(l):
    e = struct.unpack('>i', l.get(b'dres', 120)[:4])[0]
    if e == -10410:
        raise Gone('This package is already on the Newton. Remove it there first: Extras, Prefs, Memory, Remove Software. Its data stays.')
    if e:
        raise Gone(f'The Newton refused: error {e}.' + (' (not enough free memory)' if e in (-48210, -10007) else ''))


if __name__ == '__main__':
    a = sys.argv[1:]
    v = '-v' in a
    a = [x for x in a if x != '-v']
    if len(a) < 2:
        sys.exit(__doc__)
    try:
        install(Port(os.path.expanduser(a[0])), a[1:], log=(lambda *x: print(*x, file=sys.stderr)) if v else lambda *x: None)
    except Gone as e:
        sys.exit(f'\n{e}')
    except (OSError, termios.error) as e:
        sys.exit(f'\nSerial port {a[0]}: {e.args[-1]}')
    except KeyboardInterrupt:
        sys.exit('\nStopped.')
