"""One fax call on the emulated 110, with its real ROM. Exits with an error if a page is wrong or the call fails.

    python3 calls.py SCENARIO SPEED        SPEED n = about 1.8 n million instructions per second

SCENARIO: view, ring, stop, noisy, full, fullview, 2d, two, broken, zoom, scroll, quit. Screenshots are saved in this folder."""
from newton110 import *
sp = int(sys.argv[2])
what = sys.argv[1]


def refimg(rows, sh, ys, ox, oy, W=232, H=256):
    im = [bytearray(W) for _ in range(H)]
    for y, runs in enumerate(rows):
        r = (y-oy)//ys
        if y >= oy and r < H and (y-oy)%ys == 0:
            for a, b in runs:
                for x in range(max(0, (a-ox)>>sh), min(W-1, (b-1-ox)>>sh)+1):
                    im[r][x] = 1
    return im


def fb(e):
    b = C.create_string_buffer(336*320)
    w, h = C.c_int(), C.c_int()
    e.l.em_fb(b, C.byref(w), C.byref(h))
    w, h = w.value, h.value
    r = b.raw
    return [bytes(1 if r[(h-1-x)*w+y] == 0 else 0 for x in range(h)) for y in range(w)]  # portrait, 1 = black


def cmp(e, ref, H=256):
    f = fb(e)
    best = (10**9,)
    for dx in range(0, 8):
        for dy in range(0, 8):
            d = sum(sum(a != b for a, b in zip(f[y+dy][dx:dx+232], ref[y])) for y in range(0, H, 1))
            best = min(best, (d, dx, dy))
    return f'{best[0]} differing pixels at offset {best[1:]}, {sum(map(sum, ref))} black in reference'


def settle(n, H, ref, mx=90):
    t = n.now
    while n.now < t+mx:
        n.run(3)
        r = cmp(e, ref, H)
        if r.startswith('0 '):
            break
    return r+f', after {n.now-t:.0f}s'


e = booted()
e.l.em_speed(sp)
failures = []


def say(*a):
    print(what, *a, flush=True)
    for x in a:
        if 'differing pixels' in str(x) and not x.startswith('0 '):
            failures.append(x)


def check(ok, problem):
    if not ok:
        failures.append(problem)


def fin():
    n.run(75, lambda:n.c.over or n.c.done)
    n.run(5)
    check(n.c.done == 'complete', f'the call ended with: {n.c.done}')
    check(n.over == 0, f'{n.over} serial overruns')
    say('caller', n.c.done, 'overruns', n.over, [l[2].split('receiver ')[1] for l in n.m.log if l[1] == 'LINE'])


if what == 'view':
    n = call(e, 2, 120)
    n.tap(40, 75)
    fin()
    e.l.em_speed(20)
    n.tap(80, 106)
    say('page 1', settle(n, 30, refimg(n.rows[0], 3, 4, 0, 0)))
    n.tap(68, 271)
    say('page 2', settle(n, 30, refimg(n.rows[1], 3, 4, 0, 0)))
    e.shot('view')
if what == 'ring':
    n = call(e, 1, 150)
    n.tap(122, 75)
    n.run(6)
    say('modem', [l[2] for l in n.m.log][-3:])
    [n.at(i*6, lambda:n.m.say('RING') if n.m.state == 'cmd' and not n.c.events else None) for i in range(2)]
    fin()
    e.shot('ring')
    n.tap(186, 75)
    n.run(2)
    e.shot('ring2')
if what == 'stop':
    n = call(e, 1, 900)
    n.tap(40, 75)
    n.run(30, lambda:n.m.state == 'data' and n.c.events[-1:] == [132])
    n.run(4)
    n.tap(186, 75)
    n.run(4)
    e.shot('stop')
    check(any(l[1:] == ('>', 'ATH') for l in n.m.log) and not n.c.done, 'Stop did not hang up')
    say('modem state', n.m.state, [l[2] for l in n.m.log][-3:])
    n = call(e, 1, 100)
    n.tap(40, 75)
    fin()
    e.shot('stop2')
if what == 'noisy':
    n = call(e, 1, 150, noisy=2)
    n.tap(40, 75)
    fin()
    check(n.c.rate == 48, f'did not fall back to 4800 bps, but to {n.c.rate}00')
    e.shot('noisy')
if what == 'full':
    n = call(e, 1, 1100)
    say('bytes', len(n.enc[0]))
    n.tap(40, 75)
    fin()
    e.shot('full')
if what in ('fullview', '2d'):
    from mr import mr_encode
    n = call(e, 1, 1100, twod=[mr_encode(rows(1, 1100), 2)] if what == '2d' else None)
    n.tap(40, 75)
    fin()
    t = n.now
    n.tap(80, 106)
    ref = refimg(n.rows[0], 3, 4, 0, 0)
    while n.now < t+40 and not cmp(e, ref).startswith('0 '):
        n.run(.5)
    say(len(n.c.sending[0]), 'bytes, 2-D' if n.c.mr else 'bytes, 1-D', 'overview', cmp(e, ref), f'after {n.now-t:.1f} s')
    e.shot(what)
    t = n.now
    n.tap(100, 200)
    ox = max(0, min(1728-464, 98*8-232))//8*8
    ref = refimg(n.rows[0], 1, 1, ox, 198*4-128)
    while n.now < t+20 and not cmp(e, ref).startswith('0 '):
        n.run(.5)
    say('zoom near the bottom', cmp(e, ref), f'after {n.now-t:.1f} s')
if what == 'two':  # the two pages of the real 2-D call on 1 January 2027, back and forth and zoomed
    sys.path.insert(0, os.path.join(D, '..', '..', 'fax-tester'))
    import faxsend
    from mr import mr_encode
    from fax import mh_encode
    R = [faxsend.picture(os.path.join(D, '..', '..', 'fax-tester', f'testpage{i}.png'), False) for i in (3, 2)]
    n = call(e, 2, 40, twod=[mr_encode(p, 2) for p in R] if os.environ.get('CODING') != '1' else None)
    n.c.pages = [mh_encode(p) for p in R]
    n.tap(40, 75)
    fin()
    say('coding', '2-D' if n.c.mr else '1-D', [len(x) for x in n.c.sending])
    e.l.em_speed(20)
    n.tap(80, 106)
    def look(name, ref):
        t = n.now
        while n.now < t+20 and not cmp(e, ref).startswith('0 '):
            n.run(1)
        say(name, cmp(e, ref), f'after {n.now-t:.1f} s')
        e.shot('two-'+name.replace(' ', '-')) if not cmp(e, ref).startswith('0 ') else None
    O = [refimg(p, 3, 4, 0, 0) for p in R]
    look('page 1', O[0])
    n.tap(68, 271)
    look('page 2', O[1])
    n.tap(28, 271)
    look('page 1 again', O[0])
    n.tap(68, 271)
    look('page 2 again', O[1])
    n.tap(100, 200)
    ox = max(0, min(1728-464, 98*8-232))//8*8
    look('page 2 zoomed', refimg(R[1], 1, 1, ox, 198*4-128))
if what == 'broken':  # the signal is lost in page 2: the app must ask for it again and show it whole
    from mr import mr_encode
    n = call(e, 2, 120, twod=[mr_encode(rows(i+1, 120), 2) for i in range(2)], breaks=[(1, .3)])
    n.tap(40, 75)
    fin()
    check(n.c.events.count(0x4C) == 1, 'did not ask for the broken page again once')
    say('asked again', n.c.events.count(0x4C), 'time(s)')
    e.l.em_speed(20)
    n.tap(80, 106)
    say('page 1', settle(n, 30, refimg(n.rows[0], 3, 4, 0, 0)))
    n.tap(68, 271)
    say('page 2', settle(n, 30, refimg(n.rows[1], 3, 4, 0, 0)))
    e.shot('broken')
if what == 'zoom':
    n = call(e, 1, 40)
    n.tap(40, 75)
    n.run(40, lambda:n.c.over or n.c.done)
    n.run(2)
    e.l.em_speed(12)
    n.tap(80, 106)
    n.run(4)
    e.shot('ov')
    n.tap(100, 12)
    n.run(10)
    e.shot('zoom')
    f = [r[2:234] for r in fb(e)[2:42]]
    best = min((sum(p != q for a, b in zip(f, refimg(n.rows[0], 1, 1, ox, 0, H=40)) for p, q in zip(a, b)), ox) for ox in range(400, 700, 8))
    check(best[0] == 0, 'the zoomed page is wrong')
    say('zoom', best[0], 'wrong dots, source x', best[1])
    n.tap(100, 30)
    n.run(2)
    n.tap(120, 271)
    n.run(2)
    e.shot('deleted')
if what == 'scroll':
    n = call(e, 2, 40)
    n.tap(40, 75)
    n.run(50, lambda:n.c.over or n.c.done)
    n.run(2)
    e.l.em_speed(12)
    n.tap(80, 106)
    n.run(4)
    n.tap(121, 378)
    n.run(4)
    say('scroll down shows page 2:', cmp(e, refimg(n.rows[1], 3, 4, 0, 0, H=10), 10))
    n.tap(205, 271)
    n.run(2)
    e.shot('closed')
if what == 'quit':
    n = call(e, 1, 100)
    n.tap(122, 75)
    n.run(5)
    n.tap(228, 311)
    n.run(3)
    e.shot('quit')
    n.tap(24, 262)
    n.run(5)
    n.tap(40, 75)
    n.run(1.5)
    e.shot('quit2')
    seen = [l[2] for l in n.m.log][-3:]
    check('ATA' in seen or 'CONNECT' in seen, 'the app did not answer after it was quit and opened again')
    say('modem sees', seen)
throws(e)
for f in failures:
    print('FAILED', what, f)
sys.exit(bool(failures))
