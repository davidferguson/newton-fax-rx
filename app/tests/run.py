#!/usr/bin/env python3
"""Usage: run.py [scenario ...]   (no arguments: every scenario, in parallel)"""
import sys, os, random, time
from concurrent.futures import ProcessPoolExecutor
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)
from newton import *
from fax import *
from mr import mr_encode
PKG = here + '/../build/FaxRx.pkg'


def pagerows(seed, lines=1100, dense=False):
    r = random.Random(seed)
    rows = []
    y = 0
    while y < lines:
        gl = [sorted(r.sample(range(150, 1580), 2 * r.randint(12, 40))) for _ in range(4)]
        for k in range(16):
            rows.append([] if k > 11 and not dense else [(a, b) for a, b in zip(g[::2], g[1::2])] if (g := gl[k // 3 % 4]) else [])
        y += 16
    return rows[:lines]


def start(caller=True, refuse=None, cost=20, frm='3,24,48,72,96', arm=0.15, ring=False, pages=(1,), lines=1100, dense=False, k=0, **kw):
    nw = Newton(PKG, cost)
    nw.modem = m = Modem(nw, frm=frm, arm=arm)
    nw.refuse = refuse
    nw.launch()
    nw.rows = [pagerows(p, lines, dense) for p in pages]
    c = Caller(nw, m, [mh_encode(r) for r in nw.rows], twod=[mr_encode(r, k) for r in nw.rows] if k else None, **kw) if caller else None
    nw.click('Wait for ring' if ring else 'Answer now')
    if ring:
        nw.run(nw.vm.now + 60)
        [nw.at(i * 6, lambda: m.say('RING') if nw.app.g('mode') == Sym('ring') else None) for i in range(3)]
    return nw, m, c


def data(nw, n, pg):
    b = b''.join(bytes(e.g('d').d) for e in nw.soups['FaxRxData:DFX'].e if n * 65536 + pg * 1024 <= e.g('k') < n * 65536 + pg * 1024 + 1024)
    o = bytearray()
    i = 0
    while i < len(b):
        if b[i] == 16:
            if b[i + 1] == 3:
                break
            o.append(b[i + 1])
            i += 2
        else:
            o.append(b[i])
            i += 1
    return bytes(o)


def verify(nw, c, npages, ok=True, done='complete'):
    h = nw.soups['FaxRx:DFX'].e
    assert not nw.uncaught and nw.lost == 0, (nw.uncaught, nw.lost)
    assert c.done == done, c.done
    assert len(h) == 1, h
    h = h[0]
    assert h.g('pages') == npages and bool(h.g('ok')) == ok, dict(h)
    assert h.g('from').t == c.ident.replace(' ', ''), h.g('from').t
    for i in range(npages):
        assert data(nw, 1, i) == c.sending[i], f'page {i} differs'
    return h


def end(nw, t=400):
    nw.run(nw.vm.now + t, lambda: nw.app.g('ep') is None or nw.app.g('mode') == Sym('ring') and nw.soups['FaxRx:DFX'].e)


S = {}


def sc(f):
    S[f.__name__] = f
    return f


@sc
def one_page():
    nw, m, c = start()
    end(nw)
    nw.run(nw.vm.now + 2)
    verify(nw, c, 1)
    s = nw.app.g('status').t
    assert 'error' not in s and nw.ep.fifocap == 3072, (s, nw.ep.fifocap)
    return s


@sc
def every_tail_alignment():  # end marker split at each place around a 512-byte block
    T = []
    for extra in range(0, 40):
        nw = Newton(PKG, 20)
        nw.modem = m = Modem(nw)
        nw.launch()
        base = mh_encode(pagerows(1, 60, False))
        wire = lambda d: len(d) + d.count(b'\x10') + 27
        pg = base + bytes((extra - 8 - wire(base)) % 512)
        assert wire(pg) % 512 == (extra - 8) % 512
        c = Caller(nw, m, [pg])
        nw.click('Answer now')
        end(nw)
        h = nw.soups['FaxRx:DFX'].e
        assert c.done == 'complete' and h[0].g('ok') and not [e for e in c.events if e == 0x4C], (extra, c.done, c.events)
        T.append(nw.vm.now)
    assert max(T) - min(T) < 2.5, [round(x, 1) for x in T]  # nobody had to wait for a timeout
    return f'{len(T)} alignments, {min(T):.1f} to {max(T):.1f} s'


@sc
def input_overrun_mid_page():
    nw, m, c = start(pages=(1, 2))
    nw.run(60, lambda: (nw.app.g('got') or 0) > 5000 and nw.app.g('phase') == Sym('page'))
    nw.arrive(bytes(4000))
    assert nw.lost
    end(nw)
    h = nw.soups['FaxRx:DFX'].e
    assert not nw.uncaught and c.done == 'complete' and len(h) == 1 and h[0].g('pages') == 2 and h[0].g('ok') and data(nw, 1, 1) == c.pages[1], (c.done, h)
    return 'call survived, page 2 intact'


@sc
def three_pages_fine():
    nw, m, c = start(pages=(1, 2, 3), fine=True)
    end(nw)
    h = verify(nw, c, 3)
    assert h.g('fine')
    return nw.log[-1][1]


@sc
def wait_for_ring_twice_ready():
    nw, m, c = start(ring=True)
    end(nw)
    verify(nw, c, 1)
    assert nw.app.g('mode') == Sym('ring')
    return 'still waiting afterwards'


@sc
def eom_between_pages():
    nw, m, c = start(pages=(1, 2), eom=True)
    end(nw)
    verify(nw, c, 2)
    return nw.log[-1][1]


@sc
def noisy_line_retrains():
    nw, m, c = start(noisy=2)
    end(nw)
    h = verify(nw, c, 1)
    assert h.g('rate') == 4800, h.g('rate')
    return f"fell back to {h.g('rate')} bps"


@sc
def lost_mcf():
    nw, m, c = start(pages=(1, 2), drop_mcf=1)
    end(nw)
    verify(nw, c, 2)
    return 'no duplicate page'


@sc
def damaged_dcs():
    nw, m, c = start(badframes=1)
    end(nw)
    verify(nw, c, 1)
    return 'recovered'


@sc
def modem_without_v29():
    nw, m, c = start(frm='3,24,48')
    end(nw)
    h = verify(nw, c, 1)
    assert h.g('rate') == 4800
    return '4800 bps negotiated'


@sc
def cut_off_mid_page():
    nw, m, c = start(pages=(1, 2), hangup_page=1)
    end(nw)
    h = nw.soups['FaxRx:DFX'].e[0]
    assert not nw.uncaught and h.g('pages') >= 1 and not h.g('ok') and data(nw, 1, 0) == c.pages[0]
    return nw.log[-1][1]


@sc
def buffer_option_refused():
    nw, m, c = start(refuse=-10021)
    end(nw)
    verify(nw, c, 1)
    return 'fell back to default 256-byte buffer'


@sc
def dead_modem():
    nw, m, c = start(caller=False)
    m.cmd = lambda c: None
    nw.vm.now += 0
    nw.modem.cb = lambda b: None
    end(nw, 30)
    assert 'No answer from the modem' in nw.log[-1][1]
    return nw.log[-1][1]


@sc
def no_caller():
    nw, m, c = start(caller=False)
    end(nw, 100)
    assert nw.app.g('ep') is None and not nw.uncaught
    return nw.log[-1][1]


@sc
def stop_mid_page_then_reuse():
    nw, m, c = start()
    nw.run(40, lambda: (nw.app.g('got') or 0) > 5000 and nw.app.g('phase') == Sym('page'))
    nw.click('Stop')
    nw.run(nw.vm.now + 2)
    h = nw.soups['FaxRx:DFX'].e
    assert len(h) == 1 and not h[0].g('ok') and nw.app.g('ep') is None and not nw.uncaught
    return nw.log[-1][1]


@sc
def dense_page():
    nw, m, c = start(dense=True, lines=1100, fine=True)
    end(nw)
    h = verify(nw, c, 1)
    return f"{h.g('bytes')} bytes"


def slow(cost):
    def f():
        nw, m, c = start(cost=cost, pages=(1, 2))
        end(nw)
        arm = [l[2] for l in m.log if l[1] == 'LINE']
        r = '; '.join(a.split('receiver ')[1] for a in arm)
        try:
            verify(nw, c, 2)
        except AssertionError as e:
            raise AssertionError(f'{e} | {c.done}, lost {nw.lost} | {r}')
        return r
    f.__name__ = f'cpu_{cost}us_per_bytecode'
    S[f.__name__] = f


for c_ in (20, 60, 120, 200):
    slow(c_)


def refimg(rows, sh, ys, ox, oy, W=232, H=256):  # samples one line per pixel row, as the app does
    im = [bytearray(W) for _ in range(H)]
    for y, runs in enumerate(rows):
        r = (y - oy) // ys
        if y >= oy and r < H and (y - oy) % ys == 0:
            for a, b in runs:
                for x in range(max(0, (a - ox) >> sh), min(W - 1, (b - 1 - ox) >> sh) + 1):
                    im[r][x] = 1
    return im


def bitmap(nw, img, W=232, H=256):
    b = img.g('bits').d
    assert len(b) == 16 + 32 * H and b[4:6] == b'\0 ' and b[8:16] == bytes([0, 0, 0, 0, 1, 0, 0, W]), b[:16].hex()
    return [bytearray(b[16 + 32 * y + x // 8] >> (7 - x % 8) & 1 for x in range(W)) for y in range(H)]


@sc
def viewer_matches_reference():
    nw, m, c = start(pages=(1, 2))
    end(nw)
    verify(nw, c, 2)
    app = nw.app
    rows = nw.rows
    out = []
    vl = app.g('vList')
    nw.vm.send(vl, 'viewDrawScript')
    assert any('+15550100' in d[1] and '2p' in d[1] for d in nw.drawn), nw.drawn
    nw.vm.send(vl, 'viewClickScript', {1: vl.g('viewBounds').g('top') + 5} if False else {0: 20, 1: nw.vm.proto(vl, Sym('viewBounds'))[Sym('viewBounds')].g('top') + 5})
    v = app.g('viewer')
    assert nw.vm.proto(v, Sym('viewFlags'))[Sym('viewFlags')] & 516 == 516, 'viewer would get no taps or scroll arrows'
    def settle():
        t = nw.vm.now
        nw.run(t + 600, lambda: v.g('st') is None)
        return nw.vm.now - t
    t = settle()
    assert bitmap(nw, v.g('img')) == refimg(rows[0], 3, 4, 0, 0), 'overview'
    out.append(f'overview {t:.0f}s')
    nw.vm.send(v, 'viewClickScript', {0: 100 + 2, 1: 60 + 2})
    ox, oy = v.g('ox'), v.g('oy')
    t = settle()
    assert v.g('zoom') and ox > 0 and bitmap(nw, v.g('img')) == refimg(rows[0], 1, 1, ox, oy), 'zoom'
    out.append(f'zoom {t:.0f}s')
    nw.vm.send(v, 'viewClickScript', {0: 50, 1: 50})
    settle()
    nw.vm.send(v, 'viewScrollDownScript')
    settle()
    assert v.g('page') == 1 and bitmap(nw, v.g('img')) == refimg(rows[1], 3, 4, 0, 0), 'page 2'
    nav = lambda: (v.g('vPlace').g('text').t, not v.g('vPrev').hidden, not v.g('vNext').hidden)
    assert nav() == ('Page 2 of 2', True, False), nav()
    nw.vm.send(v, 'Turn', 1)
    assert v.g('page') == 1
    nw.vm.send(v, 'Turn', -1)
    settle()
    assert nav() == ('Page 1 of 2', False, True), nav()
    nw.vm.send(v, 'viewClickScript', {0: 100, 1: 5})
    settle()
    assert nav() == ('Page 1 of 2, zoomed', False, True), nav()
    for k in range(20):
        nw.vm.send(v, 'Turn', 1)
        settle()
    assert nav() == ('Page 1 of 2, zoomed', True, False) and 1100 - 256 < v.g('oy') < 1100, (nav(), v.g('oy'))
    nw.vm.send(v, 'viewClickScript', {0: 100, 1: 5})
    settle()
    assert nav()[0] == 'Page 1 of 2'
    nw.vm.send(v.kids[2], 'buttonClickScript')
    assert not nw.soups['FaxRx:DFX'].e and not nw.soups['FaxRxData:DFX'].e and not v.open
    return ', '.join(out) + ' at 20us/bytecode'


@sc
def two_dimensional_pages():
    out = []
    for k, fine in ((2, False), (4, True)):
        nw, m, c = start(pages=(1, 2), k=k, fine=fine)
        end(nw)
        verify(nw, c, 2)
        assert c.mr and nw.soups['FaxRxData:DFX'].e[0].g('m')
        f = int(fine)
        app = nw.app
        nw.vm.send(app, 'OpenFax', app.g('hdrs')[0])
        v = app.g('viewer')
        settle = lambda: nw.run(nw.vm.now + 600, lambda: v.g('st') is None)
        settle()
        assert bitmap(nw, v.g('img')) == refimg(nw.rows[0], 3, 4 << f, 0, 0), 'overview'
        for at in ((100, 200), (30, 40), (200, 120)):  # jumps about, so decoding resumes from saved states
            nw.vm.send(v, 'viewClickScript', {0: at[0], 1: at[1]})
            ox, oy = v.g('ox'), v.g('oy')
            settle()
            assert v.g('zoom') and bitmap(nw, v.g('img')) == refimg(nw.rows[0], 1, 1 << f, ox, oy), ('zoom', at)
            nw.vm.send(v, 'viewClickScript', {0: 50, 1: 50})
            settle()
        out.append(f'K={k}: {len(c.sending[0])} bytes, 1-D {len(c.pages[0])}, {len(v.g("idx"))} saved states')
    nw, m, c = start(pages=(1,), k=4)
    app = nw.app
    end(nw)
    verify(nw, c, 1)
    nw.click('Answer now')
    return '; '.join(out)


@sc
def signal_lost_mid_page():  # as in the real 2-D call on 1 January 2027, where half a page was confirmed
    out = []
    for k in (0, 2):
        for breaks, bad, msg in (([(1, .2)], None, 'Received 3 page(s)'), ([(1, .6), (1, .2)], None, 'Received 3 page(s)'), ([(1, .2), (1, .6), (1, .4)], [2], 'Received 3 page(s), 1 incomplete'), ([(2, .999)], None, 'Received 3 page(s)'), ([(1, .2, 'rubbish')], None, 'Received 3 page(s)')):
            nw, m, c = start(pages=(1, 2, 3), k=k, breaks=breaks)
            end(nw)
            nw.run(nw.vm.now + 2)
            h = nw.soups['FaxRx:DFX'].e[0]
            assert not nw.uncaught and c.done == 'complete' and h.g('pages') == 3, (nw.uncaught, c.done, h)
            for i in range(3):
                g = data(nw, 1, i)
                if bad and i == 1:
                    assert c.sending[1].startswith(g[:-60]) and len(g) > .55 * len(c.sending[1]), ('the longest part should be kept', len(g), len(c.sending[1]))
                else:
                    assert g == c.sending[i], (k, breaks, i, len(g), len(c.sending[i]))
            assert (list(h.g('bad')) if h.g('bad') else None) == bad and nw.app.g('status').t == msg, (h.g('bad'), nw.app.g('status').t)
            if bad:
                nw.vm.send(nw.app, 'OpenFax', nw.app.g('hdrs')[0])
                v = nw.app.g('viewer')
                nw.vm.send(v, 'Turn', 1)
                assert 'incomplete' in str(v.g('vPlace').g('text').t if v.g('vPlace') is not None else 'incomplete')
            out.append(c.events.count(0x4C))
    assert out == [1, 2, 2, 1, 1] * 2, out
    return 'asked again ' + ', '.join(map(str, out)) + ' times'


@sc
def viewer_survives_line_errors():
    nw, m, c = start()
    end(nw)
    e = nw.soups['FaxRxData:DFX'].e
    r = random.Random(5)
    for x in e[::4]:
        for _ in range(1):
            x.g('d').d[r.randrange(1, len(x.g('d').d) - 1)] ^= 1 << r.randrange(8)
    nw.vm.send(nw.app, 'OpenFax', nw.app.g('hdrs')[0])
    v = nw.app.g('viewer')
    nw.run(nw.vm.now + 900, lambda: v.g('st') is None)
    assert v.g('st') is None and not nw.uncaught
    g, w = bitmap(nw, v.g('img')), refimg(nw.rows[0], 3, 4, 0, 0)
    L = refimg(nw.rows[0], 3, 1, 0, 0, H=1100)  # any source line close to the right place counts
    k = sum(any(g[y] == L[z] for z in range(max(0, 4 * y - 24), min(1100, 4 * y + 25))) for y in range(256))
    assert k > 230, k
    return f'{k} of 256 rows survive (within 6 rows of their place)'


@sc
def every_speed():
    out = []
    for rate in (96, 72, 48, 24):
        nw, m, c = start(rate=rate, lines=300)
        end(nw)
        h = verify(nw, c, 1)
        assert h.g('rate') == rate * 100, h.g('rate')
        out.append(str(h.g('rate')))
    return ', '.join(out) + ' bps'


@sc
def caller_without_an_id():
    nw, m, c = start(ident='', lines=300)
    end(nw)
    verify(nw, c, 1)
    nw.vm.send(nw.app.g('vList'), 'viewDrawScript')
    assert any('1p' in d[1] for d in nw.drawn), nw.drawn
    return nw.log[-1][1]


@sc
def newton_without_a_fax_number():
    nw = Newton(PKG, 20)
    nw.vm.globals['$userconfiguration'] = Frame()
    nw.modem = m = Modem(nw)
    nw.launch()
    c = Caller(nw, m, [mh_encode(pagerows(1, 300))])
    nw.click('Answer now')
    end(nw)
    verify(nw, c, 1)
    return 'answers with a blank number'


@sc
def blank_and_black_pages():
    for k in (0, 4):
        nw = Newton(PKG, 20)
        nw.modem = m = Modem(nw)
        nw.launch()
        nw.rows = [[[] for _ in range(1100)], [[(0, 1728)] for _ in range(1100)]]
        c = Caller(nw, m, [mh_encode(r) for r in nw.rows], twod=[mr_encode(r, k) for r in nw.rows] if k else None)
        nw.click('Answer now')
        end(nw)
        verify(nw, c, 2)
        nw.vm.send(nw.app, 'OpenFax', nw.app.g('hdrs')[0])
        v = nw.app.g('viewer')
        for i in range(2):
            nw.run(nw.vm.now + 600, lambda: v.g('st') is None)
            assert v.g('page') == i and bitmap(nw, v.g('img')) == refimg(nw.rows[i], 3, 4, 0, 0), (k, i)
            nw.vm.send(v, 'Turn', 1)
    return '1-D and 2-D, drawn right'


@sc
def twelve_pages():
    nw, m, c = start(pages=range(1, 13), lines=200)
    end(nw, 900)
    verify(nw, c, 12)
    return nw.log[-1][1]


@sc
def cut_off_in_the_first_page():
    nw, m, c = start(hangup_page=0)
    end(nw)
    h = nw.soups['FaxRx:DFX'].e[0]
    got = data(nw, 1, 0)
    assert not nw.uncaught and h.g('pages') == 1 and not h.g('ok') and list(h.g('bad')) == [1], dict(h)
    assert len(got) > 1000 and c.sending[0].startswith(got[:-20])
    return nw.log[-1][1]


def fill_store(nw):
    def full(me, e):
        raise NSThrow(Sym('evt.ex.fr.store'), -10001)
    nw.soups['FaxRxData:DFX'][Sym('Add')] = Native(full, 1)


@sc
def store_full_in_page_two():
    nw, m, c = start(pages=(1, 2), dense=True)
    nw.run(200, lambda: 'FaxRxData:DFX' in nw.soups and any(e.g('k') >= 65536 + 1024 for e in nw.soups['FaxRxData:DFX'].e))
    fill_store(nw)
    end(nw)
    nw.run(nw.vm.now + 2)
    h = nw.soups['FaxRx:DFX'].e
    assert not nw.uncaught and nw.app.g('ep') is None and nw.app.g('status').t == 'Out of memory', nw.uncaught
    assert len(h) == 1 and h[0].g('pages') == 1 and not h[0].g('ok') and data(nw, 1, 0) == c.sending[0], h
    return 'page 1 is kept'


@sc
def store_full_in_page_one():
    # Known issue (see the README): the part of the page already stored is not listed. It is cleared by the next call
    nw, m, c = start(dense=True)
    nw.run(60, lambda: 'FaxRxData:DFX' in nw.soups and len(nw.soups['FaxRxData:DFX'].e) >= 4)
    so = nw.soups['FaxRxData:DFX']
    add = so[Sym('Add')]
    fill_store(nw)
    end(nw)
    nw.run(nw.vm.now + 2)
    assert not nw.uncaught and nw.app.g('ep') is None and nw.app.g('status').t == 'Out of memory', nw.uncaught
    assert not nw.soups['FaxRx:DFX'].e and so.e
    so[Sym('Add')] = add
    c = Caller(nw, m, [mh_encode(pagerows(2, 100))])
    nw.click('Answer now')
    end(nw)
    verify(nw, c, 1)
    return 'stops cleanly, and the next call works'


@sc
def modem_without_class_1():
    nw, m, c = start(caller=False)
    cmd = m.cmd
    m.cmd = lambda x: m.say('ERROR') if 'FCLASS=1' in x else cmd(x)
    end(nw, 30)
    assert 'no Class 1 fax mode' in nw.log[-1][1] and nw.app.g('ep') is None, nw.log[-1]
    return nw.log[-1][1]


@sc
def two_faxes_then_delete_one():
    nw, m, c = start(lines=300)
    end(nw)
    nw.run(nw.vm.now + 2)
    first = c.sending[0]
    c2 = Caller(nw, m, [mh_encode(pagerows(2, 300))], ident='+44 131 496 0')
    nw.click('Answer now')
    end(nw)
    nw.run(nw.vm.now + 2)
    h = nw.soups['FaxRx:DFX'].e
    assert not nw.uncaught and len(h) == 2 and c2.done == 'complete', (nw.uncaught, h)
    assert data(nw, 1, 0) == first and data(nw, 2, 0) == c2.sending[0]
    nw.vm.send(nw.app, 'OpenFax', nw.app.g('hdrs')[0])
    v = nw.app.g('viewer')
    nw.run(nw.vm.now + 600, lambda: v.g('st') is None)
    nw.vm.send(v.kids[2], 'buttonClickScript')
    assert len(h) == 1 and h[0].g('from').t == '+441314960' and not data(nw, 1, 0) and data(nw, 2, 0) == c2.sending[0]
    return 'the other one is untouched'


@sc
def log_screen():
    nw, m, c = start(lines=300)
    end(nw)
    app = nw.app
    n = len(app.g('logv')) // 2
    nw.click('Log')
    seen = 0
    for _ in range((n + 13) // 14):
        nw.drawn.clear()
        nw.vm.send(app.g('vList'), 'viewDrawScript')
        seen += len(nw.drawn)
        nw.vm.send(app.g('vList'), 'viewClickScript', {0: 20, 1: 100})
    assert seen == n and app.g('logTop') == 0, (seen, n, app.g('logTop'))
    nw.click('Log')
    nw.drawn.clear()
    nw.vm.send(app.g('vList'), 'viewDrawScript')
    assert len(nw.drawn) == 1
    return f'{n} lines'


def go(n):
    t = time.time()
    try:
        return n, True, S[n](), time.time() - t
    except Exception as e:
        import traceback
        f = traceback.extract_tb(e.__traceback__)[-1]
        return n, False, f'{type(e).__name__}: {str(e)[:300]} ({os.path.basename(f.filename)}:{f.lineno})', time.time() - t


if __name__ == '__main__':
    todo = sys.argv[1:] or list(S)
    bad = 0
    with ProcessPoolExecutor() as ex:
        for n, ok, msg, t in ex.map(go, todo):
            print(f"{'PASS' if ok else 'FAIL'} {n:32} {t:5.1f}s  {msg}")
            bad += not ok
    sys.exit(bad)
