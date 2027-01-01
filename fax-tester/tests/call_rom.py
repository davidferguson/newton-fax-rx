"""python3 call_rom.py [SCENARIO:SPEED[:GAP ms] ...] : Fax Rx on the emulated 110's real ROM <-serial-> spandsp's Class 1 modem <-audio-> our sender
SCENARIO: one, two, fine, slow, v27, noisy, broken and broken1 (half a second of silence in page 2, 2-D and 1-D)       SPEED: emulated processor speed, 1 to 5
The Newton is started once, then copied (fork) so that the calls run side by side."""
import dsp
from dsp import *
sys.path.insert(0, H + '/../../app/emulator')
from newton110 import *
import signal
signal.alarm(400)
jobs = [a.split(':') for a in sys.argv[1:] if ':' in a] or [x.split(':') for x in 'one:4 two:3 fine:4 slow:4 v27:4 noisy:2'.split()]


def refimg(rows, sh, ys, W=232, H=30):
    im = [bytearray(W) for _ in range(H)]
    for y, runs in enumerate(rows):
        r = y // ys
        if r < H and y % ys == 0:
            for a, b in runs:
                for x in range(a >> sh, min(W - 1, (b - 1) >> sh) + 1):
                    im[r][x] = 1
    return im


def fb(e):
    b = C.create_string_buffer(336 * 320)
    w, h = C.c_int(), C.c_int()
    e.l.em_fb(b, C.byref(w), C.byref(h))
    w, h = w.value, h.value
    r = b.raw
    return [bytes(1 if r[(h - 1 - x) * w + y] == 0 else 0 for x in range(h)) for y in range(w)]


def lines_kept(e, page):
    f = fb(e)
    source = refimg(page, 3, 1, H=len(page))
    near = lambda y: source[max(0, 4 * y - 24):4 * y + 25]
    return max(sum(f[y + dy][dx:dx + 232] in [bytes(r) for r in near(y)] for y in range(30)) for dx in range(8) for dy in range(8))


def cmp(e, ref):
    f = fb(e)
    return min(sum(sum(a != b for a, b in zip(f[y + dy][dx:dx + 232], ref[y])) for y in range(len(ref))) for dx in range(8) for dy in range(8))


import newton110
T0 = time.time()
e = booted()
print(f'booted and installed in {time.time() - T0:.0f} s', flush=True)
signal.alarm(0)
kids = []
for what, sp, *gp in jobs:
    k = os.fork()
    if not k:
        break
    kids.append(k)
else:
    sys.exit(any([os.waitpid(k, 0)[1] for k in kids]))
signal.alarm(400)
sp = int(sp)
out = []
print = lambda *a, **k: out.append(' '.join(map(str, a)))
import atexit
atexit.register(lambda: sys.stdout.write('\n'.join(out) + '\n'))
e.l.em_speed(sp)
e.l.em_own()
buf = C.create_string_buffer(1 << 18)
modem = C.c_void_p(P.peer_modem())
np, rate, fine, loss, noise = dict(one=(1, 96, 0, 6, 0), two=(2, 96, 0, 6, 0), fine=(1, 96, 1, 6, 0), slow=(1, 24, 0, 6, 0), v27=(1, 48, 0, 6, 0), noisy=(1, 96, 0, 15, 6), broken=(2, 96, 0, 6, 0), broken1=(2, 96, 0, 6, 0))[what]
pages = [newton110.rows(i + 1, 240 if fine else 120) for i in range(np)]
f = sender(pages, rate, fine, wait=90)
S.fax_gap(f, int(gp[0]) if gp else 75)
if what == 'broken':
    m = [mr_encode(p, 2) for p in pages]
    S.fax_2d(f, b''.join(m), (C.c_int * 2)(*map(len, m)))
if what[:6] == 'broken':
    S.fax_break(f, 1, C.c_double(.3), 500)
ln = Line(loss, noise)
q = []
nxt = 0
over = 0
at = []


def go(sec, until=lambda: False):
    global nxt, over, q
    end = e.t + sec
    while e.t < end and not until():
        for _ in range(8):
            e.run(.000625)
            n = e.l.em_tx(buf)
            if n:
                at.append((round(e.t, 2), buf.raw[:n]))
                P.peer_at(modem, buf.raw[:n], n)
            n = P.peer_out(modem, buf)
            q += buf.raw[:n]
            n and at.append((round(e.t, 2), "<", buf.raw[:min(n, 40)]))
            while q and e.t >= nxt:
                if e.l.em_rx(q[0]):
                    over += 1
                    break
                q.pop(0)
                nxt = max(nxt + 10 / 19200, e.t - .002)
        # 40 samples = 5 ms
        if calling:
            ln.step(f, modem)


def tap(x, y):
    e.l.em_down(y, 239 - x)
    go(.12)
    e.l.em_up()
    go(.3)


calling = False
tap(40, 75)
calling = True
go(70, lambda: S.fax_result(f))
calling = False
print(f'call over after {time.time() - T0:.0f} s', flush=True)
go(6)
ok = S.fax_result(f) == 1
evs = list(events(f))
print('sender:', 'all pages confirmed' if ok else 'FAILED', '| serial overruns', over, flush=True)
if what[:6] == 'broken':
    r = sum('RTN' in x for x in evs)
    print('asked again', r, 'time(s)')
    ok &= r == 1
if not ok or '-v' in sys.argv:
    print('\n'.join(evs))
    [print(x) for x in at[-40:]]
    e.shot('../../fax-tester/tests/failed-' + what)
    sys.stdout.flush()
    ok or sys.exit(1)
e.l.em_speed(20)
tap(80, 106)
bad = 1e9
for p in range(np):
    if p:
        tap(68, 271)
    ref = refimg(pages[p], 3, 8 if fine else 4)
    t = e.t
    while e.t < t + 40:
        e.run(3)
        bad = cmp(e, ref)
        if not bad:
            break
    print(f'page {p + 1} on the Newton screen: {bad} wrong dots')
    if what == 'noisy' and bad:
        # Noise may damage a few lines, and a line that is lost moves the rest up. Most must still be there, near their place
        good = lines_kept(e, pages[p])
        print(f'{good} of 30 rows are right, or within 6 rows of their place')
        ok &= good >= 24
    else:
        ok &= not bad
e.shot(f'../../fax-tester/tests/fax-{what}')
print('PASS' if ok else 'FAIL', what, 'speed', sp, 'gap', *gp or [75])
sys.exit(not ok)
