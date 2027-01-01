"""MessagePad 110 ROM in the Leibniz emulator core, with a simulated Class 1 modem on its serial port"""
import sys
import ctypes as C, os, time, signal
signal.alarm(int(os.environ.get('ALARM', 400)))  # hard limit on any run
D = os.path.dirname(os.path.abspath(__file__))
ROM = os.environ.get('NEWTON_ROM') or os.path.join(D, '..', '..', 'roms', 'MessagePad 110 v1.2.rom')
HZ = 3686400


class Emu:
    def __init__(s, rom=ROM, log=0, speed=1):
        s.l = C.CDLL(D+'/libemu.dylib')
        s.l.em_time.restype = C.c_ulonglong
        s.l.em_run.restype = C.c_longlong
        s.l.em_run.argtypes = [C.c_ulonglong, C.c_int]
        s.l.em_r32.restype = C.c_uint
        s.l.em_pc.restype = C.c_uint
        assert s.l.em_new(rom.encode(), log) == 0
        s.l.em_speed(speed)
        s.n = 0

    @property
    def t(s):
        return s.l.em_time()/HZ

    def run(s, sec):
        n = s.l.em_run(int(sec*HZ), 0)
        s.n += max(n, 0)
        return n

    def watch(s, *a):
        for x in a:
            s.l.em_watch(x)

    def hits(s):
        b = (C.c_uint*(4096*20))()
        n = s.l.em_hits(b)
        return [list(b[i*20:i*20+18]) for i in range(n)]

    def shot(s, name):
        import zlib, struct
        # portrait
        b = C.create_string_buffer(336*320)
        w, h = C.c_int(), C.c_int()
        s.l.em_fb(b, C.byref(w), C.byref(h))
        w, h = w.value, h.value
        r = b.raw
        r = bytes(r[(h-1-x)*w+y] for y in range(w) for x in range(h))
        w, h = h, w
        ch = lambda t, d: struct.pack('>I', len(d))+t+d+struct.pack('>I', zlib.crc32(t+d))
        z = 2
        rows = b''.join((b'\0'+b''.join(bytes([v])*z for v in r[y*w:y*w+w]))*z for y in range(h))
        open(f'{D}/{name}.png', 'wb').write(b'\x89PNG\r\n\x1a\n'+ch(b'IHDR', struct.pack('>IIBBBBB', w*z, h*z, 8, 0, 0, 0, 0))+ch(b'IDAT', zlib.compress(rows))+ch(b'IEND', b''))
        return w, h

    def tap(s, x, y, hold=.12, after=.6):
        s.l.em_down(y, 239-x)
        s.run(hold)
        s.l.em_up()
        s.run(after)


def ready(**k):
    e = Emu(**k)
    e.run(20)
    for p in ((10, 10), (230, 310), (184, 85)):
        e.tap(*p, hold=2, after=2)
    return e


def install(e, p):
    e.l.em_pkg(p.encode())
    e.tap(90, 345, after=6)
    e.tap(118, 222, after=8)
    e.tap(48, 155)
    e.tap(173, 208)


PK = os.environ.get('PKG') or os.path.join(D, '..', 'build', 'FaxRx.pkg')


def loaded(pk=PK):
    e = ready()
    e.run(15)
    install(e, pk)
    while e.l.em_pkgpos() >= 0 and e.t < 400:
        e.run(2)
    e.run(20)
    e.shot(str(os.getpid()))
    os.remove(f'{D}/{os.getpid()}.png')
    e.tap(205, 217, after=3)
    return e


def s_(e, a, n=60):
    try:
        o = b''.join(e.l.em_r32(a+4*i).to_bytes(4, 'big') for i in range(n//4))
        return o.split(b'\0')[0]
    except Exception:
        return b'?'


def booted(pk=PK):
    "boot, install, open the Extras drawer and start the app"
    e = ready()
    e.l.em_speed(4)
    e.run(12)
    install(e, pk)
    while e.l.em_pkgpos() >= 0 and e.t < 300:
        e.run(1)
    e.run(8)
    e.tap(90, 345, after=4)
    e.watch(0x77334)
    e.hits()
    e.tap(24, 262, after=8)
    return e


def throws(e):
    for h in e.hits():
        print('  THROW', round(h[17]/1000, 2), s_(e, h[0]) if h[0] < 0x400000 else hex(h[0]), hex(h[1]), 'lr', hex(h[14]))


import heapq, itertools, random
sys.path.insert(0, os.path.join(D, '..', 'tests'))
from fax import *


class NW:
    "presents the emulator to the simulated modem"

    def __init__(s, e):
        s.e = e
        s.q = []
        s.ctr = itertools.count()
        s.vm = s
        s.out = []
        s.nextrx = 0
        s.over = 0
        s.trace = []
        s.buf = C.create_string_buffer(65536)

    @property
    def now(s):
        return s.e.t

    def at(s, dt, f):
        heapq.heappush(s.q, (s.now+dt, next(s.ctr), f))

    def arrive(s, b):
        s.out += b

    def tap(s, x, y):
        s.e.l.em_down(y, 239-x)
        s.run(.12)
        s.e.l.em_up()
        s.run(.3)

    def run(s, sec, cond=None):
        end = s.now+sec
        while s.now < end and not(cond and cond()):
            s.e.run(.0005)
            n = s.e.l.em_tx(s.buf)
            if n:
                d = s.buf.raw[:n]
                s.trace.append((round(s.now, 3), 'N>', d))
                s.m.rx(d)
            while s.q and s.q[0][0] <= s.now:
                heapq.heappop(s.q)[2]()
            while s.out and s.now >= s.nextrx:  # 19200 bps, 8N1
                if s.e.l.em_rx(s.out[0]) != 0:
                    s.over += 1
                    break
                s.out.pop(0)
                s.nextrx = max(s.nextrx+10/19200, s.now-.002)


def rows(seed, lines):
    r = random.Random(seed)
    o = []
    for y in range(lines):
        if y%16 == 0:
            g = [sorted(r.sample(range(150, 1580), 2*r.randint(12, 30))) for _ in range(4)]
        o.append([] if y%16 > 11 else list(zip(g[y%16//3][::2], g[y%16//3][1::2])))
    return o


def call(e, pages=1, lines=300, **k):
    n = NW(e)
    n.m = Modem(n)
    n.m.attach(n.arrive)
    e.l.em_own()
    n.rows = [rows(i+1, lines) for i in range(pages)]
    n.enc = [mh_encode(r) for r in n.rows]
    n.c = Caller(n, n.m, n.enc, **k)
    return n
