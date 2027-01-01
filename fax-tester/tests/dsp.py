"""python3 dsp.py : our fax sender calls spandsp's fax machine over a simulated line; the received picture must match dot for dot"""
import ctypes as C, math, os, random, sys, tempfile
H = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, H + '/../../app/tests')
from fax import mh_encode
from mr import mr_encode
S = C.CDLL(H + '/libsoftfax.dylib')
P = C.CDLL(H + '/libpeer.dylib')
for l, n in ((S, 'fax_new'), (P, 'peer_fax'), (P, 'peer_modem')):
    getattr(l, n).restype = C.c_void_p
S.fax_new.argtypes = [C.c_char_p, C.c_void_p, C.c_int, C.c_int, C.c_int, C.c_char_p, C.c_double, C.c_int]


def rows(seed, n):
    r = random.Random(seed)
    o = []
    for y in range(n):
        if y % 9 == 0:
            g = [sorted(r.sample(range(1, 1727), 2 * r.randint(0, 40))) for _ in range(4)]
        o.append([] if y % 9 > 6 else list(zip(g[y % 4][::2], g[y % 4][1::2])))
    return o


def sender(pages, rate, fine=0, level=-12, wait=35):
    e = [mh_encode(p) for p in pages]
    a = (C.c_int * len(e))(*map(len, e))
    return C.c_void_p(S.fax_new(b''.join(e), a, len(e), rate, fine, b'+1 555 0100', level, wait))


def events(f):
    b = C.create_string_buffer(200)
    while S.fax_event(f, b, 200):
        yield b.value.decode()


class Line:
    """attenuation (dB), noise (rms), echo of our own signal, delay"""

    def __init__(s, loss=6, noise=0, echo=.1, seed=1):
        s.g = 10 ** (-loss / 20)
        s.noise = noise
        s.echo = echo
        s.r = random.Random(seed)
        s.a = (C.c_int16 * 40)()
        s.b = (C.c_int16 * 40)()

    def step(s, f, peer, n=40):
        P.peer_line(S.fax_audio, f, peer, s.a, s.b, n, C.c_double(s.g), C.c_double(s.echo), C.c_double(s.noise))


CASES = dict(v29_9600=(96, 7, 2, 0, 6, 0), v29_7200=(72, 7, 1, 1, 6, 0), v27_4800=(48, 7, 1, 0, 6, 0), v27_2400=(24, 7, 1, 0, 6, 0), fallback_v27=(96, 1, 1, 0, 6, 0), long_loss=(96, 7, 1, 0, 25, 2), noisy=(96, 7, 1, 0, 10, 12), two_d=(96, 263, 2, 0, 6, 0), two_d_fine=(96, 263, 1, 1, 6, 0), two_d_refused=(96, 7, 1, 0, 6, 0))
if __name__ == '__main__':
    bad = 0
    only = sys.argv[1:]
    for name, (rate, modems, np, fine, loss, noise) in CASES.items():
        if only and name not in only:
            continue
        t = tempfile.mktemp('.tif')
        pg = [rows(i + 5, 150) for i in range(np)]
        f = sender(pg, rate, fine)
        q = C.c_void_p(P.peer_fax(t.encode(), modems))
        ln = Line(loss, noise)
        k = 0
        if 'two_d' in name:
            e = [mr_encode(p, 4 if fine else 2) for p in pg]
            S.fax_2d(f, b''.join(e), (C.c_int * len(e))(*map(len, e)))
        while not S.fax_result(f) and k < 200 * 100:
            ln.step(f, q)
            k += 1
        for _ in range(100):
            ln.step(f, q)
        P.peer_close(q)
        d = []
        buf = (C.c_uint8 * (1728 * 3000))()
        for i, p in enumerate(pg):
            n = P.peer_page(t.encode(), i, buf, 3000)
            raw = bytes(buf)
            want = b''.join(bytes(sum(([0] * (a - x) + [1] * (b - a) for (a, b), x in zip(r, [0] + [q[1] for q in r])), []) + [0] * (1728 - (r[-1][1] if r else 0))) for r in p)
            d.append(f'{n} rows, {sum(x != y for x, y in zip(raw, want)) if n > 0 else "-"} wrong dots')
        ok = S.fax_result(f) == 1 and P.peer_code(q) == 0 and all(x == '150 rows, 0 wrong dots' for x in d)
        bad += not ok
        print('PASS' if ok else 'FAIL', name, d, 'spandsp code', P.peer_code(q), f'{k / 200:.0f} s call', flush=True)
        ev = list(events(f))
        used = any('using it' in x for x in ev)
        if 'two_d' in name and used != (modems > 255):
            bad += 1
            print('FAIL', name, 'wrong coding used')
        if not ok or '-v' in only:
            print('\n'.join(ev))
        if os.path.exists(t):
            os.remove(t)
    sys.exit(bad)
