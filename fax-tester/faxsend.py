#!/usr/bin/env python3
"""Send a fax from this Mac through the Apple USB Modem (MA034). No driver, no root.

    python3 faxsend.py [options] [picture-or-PDF ...]      without a file: a test page

  --rate 96|72|48|24   top speed in units of 100 bps (96)      --fine        200 x 200 dpi instead of 200 x 100
  --gap MS             silence before fast signals (75)        --level DB    sending level, dBm0 (-12)
  --wait S             how long to call before giving up (90)  --record F    save both directions as F (16-bit stereo, 8000 Hz WAV)
  --2d                 use two-dimensional coding (fewer bytes) if the receiver accepts it
  --break PAGE,SHARE,MS  test: go silent once, e.g. 2,0.3,500 = on page 2, 30% of the way, for half a second
  --dial DIGITS        tone-dial first, for example the other port's internal number (0-9 * #)
  --line               only test the line: pick up for 4 s, show current and dial tone, hang up. Dials nothing.
  --check              prepare the pages, save them as PBM pictures in the current folder, and stop

Each file is one page (the first page of a PDF). Start this, then tap "Answer now" in Fax Rx."""
import argparse, ctypes as C, math, os, re, struct, subprocess, sys, tempfile, time, wave
H = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(H, '..', 'app', 'tests'))
from fax import mh_encode
from mr import mr_encode
W = 1728
FONT = dict(N='84C4A4948C8484', E='FC8080F88080FC', W='84848484B4CC84', T='FC303030303030', O='78848484848478', F='FC8080F8808080', A='30488484FC8484', X='84844830488484', S='7C80807804 04F8'.replace(' ', ''))


def runs(row):
    """bytes of 0/1 -> [(start, end)] of black"""
    o = []
    x = row.find(1)
    while x >= 0:
        e = row.find(0, x)
        e = len(row) if e < 0 else e
        o.append((x, e))
        x = row.find(1, e)
    return o


def testpage(fine):
    k = 2 if fine else 1
    page = []
    def bar(n, *r):
        b = bytearray(W)
        for x, e in r:
            b[x:e] = b'\1' * (e - x)
        page.extend([runs(bytes(b))] * (n * k))
    bar(20)
    bar(6, (40, 1688))
    bar(20)
    for word in ('NEWTON', 'FAX TEST'):
        for r in range(7):
            row = []
            for i, c in enumerate(word):
                if c != ' ':
                    v = int(FONT[c][2 * r:2 * r + 2], 16)
                    row += [(80 + i * 190 + b * 26, 80 + i * 190 + b * 26 + 26) for b in range(6) if v >> (7 - b) & 1]
            bar(13, *row)
        bar(30)
    for n in (64, 32, 16, 8, 4):
        bar(24, *[(x, x + n) for x in range(80, 1640, 2 * n)])
        bar(8)
    for y in range(120):
        bar(1, (80 + y * 12, 110 + y * 12), (1618 - y * 12, 1648 - y * 12)) if y * 12 < 1500 else None
    bar(20)
    bar(6, (40, 1688))
    bar(20)
    return page


def picture(path, fine):
    with tempfile.TemporaryDirectory() as d:
        b = os.path.join(d, 'p.bmp')
        r = subprocess.run(['sips', '-s', 'format', 'bmp', '--resampleWidth', str(W), os.path.abspath(path), '--out', b], capture_output=True, text=True)
        if r.returncode or not os.path.exists(b):
            sys.exit(f'{path}: cannot be read as a picture. {r.stderr.strip()}')
        with open(b, 'rb') as f:
            d = f.read()
    off, = struct.unpack('<I', d[10:14])
    w, h = struct.unpack('<ii', d[18:26])
    bits, = struct.unpack('<H', d[28:30])
    px = bits // 8
    stride = (w * px + 3) & ~3
    if px not in (3, 4):
        sys.exit(f'{path}: unexpected picture format ({bits} bits)')
    dark = bytes(1 if v < 140 else 0 for v in range(256))
    up = h > 0
    h = abs(h)
    # clear areas of a PDF are paper, not ink
    ink = bytes([0] * 128 + [1] * 128)
    alpha = px == 4 and any(d[off + 3::4])
    def row(y):
        y = h - 1 - y if up else y
        l = d[off + y * stride:off + y * stride + w * px]
        if alpha:
            return (int.from_bytes(l[1::4].translate(dark), 'big') & int.from_bytes(l[3::4].translate(ink), 'big')).to_bytes(w, 'big')
        if px == 4:
            return l[1::4].translate(dark)
        return l[1::3].translate(dark)
    step = 8.04 / (7.7 if fine else 3.85)
    out = []
    for i in range(int(h / step)):
        v = 0
        # keeps thin lines
        for y in range(int(i * step), max(int(i * step) + 1, int((i + 1) * step))):
            v |= int.from_bytes(row(y), 'big')
        out.append(runs(v.to_bytes(w, 'big')))
    return out


def level(x, hz):
    """share of the sound's power at one frequency"""
    e = sum(v * v for v in x)
    c = 2 * math.cos(2 * math.pi * hz / 8000)
    a = b = 0
    for v in x:
        a, b = v + c * a - b, a
    return 2 * (a * a + b * b - c * a * b) / len(x) / e if e else 0


def linecheck(L):
    got = []
    CB = C.CFUNCTYPE(None, C.c_void_p, C.POINTER(C.c_int16), C.POINTER(C.c_int16), C.c_int)
    def audio(_, rx, tx, n):
        got.extend(rx[:n])
        C.memset(tx, 0, 2 * n)
    cb = CB(audio)
    if L.ma034_open(0):
        return 1
    try:
        idle = C.c_int8(L.ma034_read(29)).value
        L.ma034_hook(1)
        time.sleep(.6)
        if L.ma034_start(C.cast(cb, C.c_void_p), None):
            return 1
        time.sleep(4)
        ma = max(0, L.ma034_read(28)) * 1.1
        v = C.c_int8(L.ma034_read(29)).value
    finally:
        if L.ma034_hook(0):
            print('WARNING: the modem did not hang up. Unplug it.')
        L.ma034_close()
    x = got[-16000:]
    m = sum(x) / max(1, len(x))
    x = [i - m for i in x]
    rms = math.sqrt(sum(i * i for i in x) / max(1, len(x)))
    print(f'Hung up: {idle} V. Picked up: {v} V, {ma:.0f} mA. Sound level {rms:.0f}.')
    tone = level(x, 350) + level(x, 440)
    print('Dial tone: ' + ('yes' if rms > 30 and tone > .6 else 'no'))
    print('LINE OK: enough current for this modem.' if ma >= 10 else 'NOT ENOUGH CURRENT: this modem needs about 10 mA.')
    return ma < 10


def main():
    if {'-h', '--help'} & set(sys.argv[1:]):
        sys.exit(print(__doc__))
    a = argparse.ArgumentParser(usage=__doc__.replace('%', '%%'), add_help=False)
    for n, t, d in (('rate', int, 96), ('gap', int, 75), ('level', float, -12), ('wait', int, 90), ('record', str, None), ('dial', str, ''), ('break', str, '')):
        a.add_argument('--' + n, type=t, default=d)
    a.add_argument('--2d', dest='twod', action='store_true')
    a.add_argument('--line', action='store_true')
    a.add_argument('--fine', action='store_true')
    a.add_argument('--check', action='store_true')
    a.add_argument('files', nargs='*')
    o = a.parse_args()
    if o.rate not in (96, 72, 48, 24):
        a.error('--rate must be 96, 72, 48 or 24')
    if re.search('[^0-9*#]', o.dial):
        a.error('--dial takes only 0-9 * #')
    if re.fullmatch('(999|112|911|18000|101|111)', o.dial):
        a.error('that is an emergency or public service number')
    pages = [] if o.line else [picture(f, o.fine) for f in o.files] or [testpage(o.fine)]
    if o.check:
        for i, p in enumerate(pages):
            rows = b''
            for r in p:
                v = sum(((1 << (b - a)) - 1) << (W - b) for a, b in r)
                rows += v.to_bytes(W // 8, 'big')
            open(f'page{i + 1}.pbm', 'wb').write(b'P4\n%d %d\n' % (W, len(p)) + rows)
            print(f'page{i + 1}.pbm: {len(p)} lines')
        return 0
    lib = os.path.join(H, 'libfaxmodem.dylib')
    if not os.path.exists(lib):
        sys.exit('Run "make" in this folder first (needs: brew install libusb pkgconf).')
    L = C.CDLL(lib)
    L.fax_new.restype = C.c_void_p
    L.fax_new.argtypes = [C.c_char_p, C.c_void_p, C.c_int, C.c_int, C.c_int, C.c_char_p, C.c_double, C.c_int]
    if o.line:
        return linecheck(L)
    enc = [mh_encode(p) for p in pages]
    f = C.c_void_p(L.fax_new(b''.join(enc), (C.c_int * len(enc))(*map(len, enc)), len(enc), o.rate, o.fine, b'MAC', o.level, o.wait))
    L.fax_gap(f, o.gap)
    if o.twod:
        two = [mr_encode(p, 4 if o.fine else 2) for p in pages]
        L.fax_2d(f, b''.join(two), (C.c_int * len(two))(*map(len, two)))
        print('Bytes a page, one- and two-dimensional:', ', '.join(f'{len(x)} -> {len(y)}' for x, y in zip(enc, two)))
    if vars(o)['break']:
        n, share, ms = vars(o)['break'].split(',')
        L.fax_break(f, int(n) - 1, C.c_double(float(share)), int(ms))
    if o.dial:
        L.fax_dial(f, o.dial.encode(), 2000)
    raw = o.record + '.raw' if o.record else None
    if raw and L.fax_record(f, raw.encode()):
        sys.exit(f'cannot write {raw}')
    if L.ma034_open(0):
        return 1
    b = C.create_string_buffer(200)
    def log():
        while L.fax_event(f, b, 200):
            print(b.value.decode(), flush=True)
    try:
        L.ma034_hook(1)
        time.sleep(.6)
        if L.ma034_start(C.cast(L.fax_audio, C.c_void_p), f):
            return 1
        print('Calling. Tap "Answer now" on the Newton.')
        ma = 0
        t = time.monotonic()
        while not L.fax_result(f):
            log()
            time.sleep(.05)
            if ma < 5 and time.monotonic() > t:  # current flows only once both modems have picked up
                ma = max(0, L.ma034_read(28)) * 1.1
                t = time.monotonic() + 1
                if ma >= 5:
                    print(f'         Both ends are on the line: {ma:.0f} mA, {C.c_int8(L.ma034_read(29)).value} V', flush=True)
        log()
        if ma < 5:
            print('No current ever flowed in the line: the two modems were not both picked up, or the line has no battery (see README, "The line").')
    except KeyboardInterrupt:
        print('\nStopped.')
    finally:
        if L.ma034_hook(0):
            print('WARNING: the modem did not hang up. Unplug it.')
        st = [C.c_long() for _ in range(3)]
        L.ma034_stats(*map(C.byref, st))
        print(f'Sound: {st[1].value} samples missing when sending, {st[2].value} bad packets.')
        L.ma034_close()
        n = L.fax_sent(f)
        ok = L.fax_result(f) == 1
        L.fax_free(f)
        if raw:
            with wave.open(o.record, 'wb') as w:
                w.setnchannels(2)
                w.setsampwidth(2)
                w.setframerate(8000)
                w.writeframes(open(raw, 'rb').read())
            os.remove(raw)
            print('Recording:', o.record, '(left: heard, right: sent)')
    print(f'{n} of {len(pages)} pages confirmed by the Newton.')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
