"""python3 draw.py PACKAGE PAGES.pickle [SPEED] [zoom]: how long a stored page takes to appear on the emulated 110, and whether it is right.
PACKAGE has the page built in (tests/seed.py). SPEED n = about 1.8 n million instructions per second."""
import sys, pickle
from newton110 import *
signal.alarm(400)
pk, pg = sys.argv[1:3]
sp = int(sys.argv[3]) if len(sys.argv) > 3 else 2
rows = pickle.load(open(pg, 'rb'))
tag = os.path.basename(pk)
from run import refimg


def fb(e):
    b = C.create_string_buffer(336 * 320)
    w, h = C.c_int(), C.c_int()
    e.l.em_fb(b, C.byref(w), C.byref(h))
    w, h = w.value, h.value
    r = b.raw
    return [bytes(1 if r[(h - 1 - x) * w + y] == 0 else 0 for x in range(h)) for y in range(w)]


def diff(ref, H=256):
    f = fb(e)
    return min((sum(sum(a != b for a, b in zip(f[y + dy][dx:dx + 232], ref[y])) for y in range(H)), dx, dy) for dx in (1, 2, 3) for dy in (1, 2, 3))


def draw(what, ref, x, y, limit=int(os.environ.get('LIMIT', 40))):
    e.tap(x, y, after=0)
    t = e.t
    first = None
    while e.t < t + limit:
        e.run(.25)
        d = diff(ref)
        if first is None and d[0] < .9 * sum(map(sum, ref)):
            first = e.t - t
        if d[0] == 0 or e.l.em_hits(C.create_string_buffer(4096 * 80)):
            break
    print(f'{tag} speed {sp} {what}: {"complete and exact" if d[0] == 0 else f"{d[0]} pixels still differ"} after {e.t - t:.1f} s, first part after {first and round(first, 1)} s', flush=True)
    return d[0]


e = booted(pk)
e.l.em_speed(sp)
bad = draw('overview', refimg(rows, 3, 4, 0, 0), 80, 106)
if not bad and 'zoom' in sys.argv:
    for x, y in ((60, 60), (150, 200)):
        ox = max(0, min(1728 - 464, (x - 2) * 8 - 232)) // 8 * 8
        oy = max(0, (y - 2) * 4 - 128)
        bad = bad or min(draw(f'zoom at {x},{y}', refimg(rows, 1, 1, ox, oy), x, y, 20), 10**6)
        e.tap(100, 100, after=6)
e.shot('draw-' + tag)
throws(e)
sys.exit(bool(bad))
