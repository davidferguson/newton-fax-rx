"""T.4 two-dimensional (MR) encoder, and a check of src/decode.c with pages encoded by libtiff as well: python3 mr.py"""
import ctypes as C, os, random, sys, tempfile
H = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [H, H + '/../tools']
import t4
W = 1728
EOL = '0' * 11 + '1'
V = {0: '1', 1: '011', 2: '000011', 3: '0000011', -1: '010', -2: '000010', -3: '0000010'}


def code(n, t):
    r = ''
    while n >= 64 + W:
        r += t[W]
        n -= W
    return r + (t[n // 64 * 64] if n >= 64 else '') + t[n % 64]


def one(runs):
    s = ''
    x = 0
    for a, b in runs:
        s += code(a - x, t4.WHITE) + code(b - a, t4.BLACK)
        x = b
    return s + (code(W - x, t4.WHITE) if x < W else '')


def two(runs, above):
    # changes: even index = white to black
    c = [x for r in runs for x in r]
    u = [x for r in above for x in r]
    a0 = -1
    k = 0
    s = ''
    while a0 < W:
        a1 = c[k] if k < len(c) else W
        j = next((i for i in range(k & 1, len(u), 2) if u[i] > a0), None)
        b1 = u[j] if j is not None else W
        b2 = u[j + 1] if j is not None and j + 1 < len(u) else W
        if b2 < a1:
            s += '0001'
            a0 = b2
        elif abs(a1 - b1) <= 3:
            s += V[a1 - b1]
            a0 = a1
            k += 1
        else:
            a2 = c[k + 1] if k + 1 < len(c) else W
            t = (t4.WHITE, t4.BLACK)
            s += '001' + code(a1 - max(a0, 0), t[k & 1]) + code(a2 - a1, t[1 - (k & 1)])
            a0 = a2
            k += 2
    return s


def norm(runs):  # touching or empty runs joined, as the eye sees them
    o = []
    for a, b in runs:
        if a >= b:
            continue
        if o and o[-1][1] >= a:
            o[-1] = (o[-1][0], max(b, o[-1][1]))
        else:
            o.append((a, b))
    return o


def mr_encode(rows, k=4):
    bits = []
    above = None
    for y, r in enumerate(rows):
        r = norm(r)
        bits.append(EOL + ('1' + one(r) if y % k == 0 else '0' + two(r, above)))
        above = r
    b = ''.join(bits) + (EOL + '1') * 6
    b += '0' * (-len(b) % 8)
    return bytes(int(b[i:i + 8][::-1], 2) for i in range(0, len(b), 8))


def libtiff(rows, fine=1):
    """the same page encoded by libtiff (G3, two-dimensional), LSB first"""
    L = C.CDLL(os.environ.get('HOMEBREW_PREFIX', '/opt/homebrew') + '/lib/libtiff.dylib')
    L.TIFFOpen.restype = C.c_void_p
    f = tempfile.mktemp('.tif')
    t = C.c_void_p(L.TIFFOpen(f.encode(), b'w'))
    # variadic arguments go on the stack on arm64
    def tag(n, v):
        L.TIFFSetField(t, C.c_uint(n), *([C.c_void_p()] * 6), v)
    for n, v in ((256, W), (257, len(rows)), (258, 1), (277, 1), (278, len(rows)), (259, 3), (262, 0), (266, 2), (292, 1)):
        tag(n, C.c_uint64(v))
    for y, r in enumerate(rows):
        v = sum(((1 << (b - a)) - 1) << (W - b) for a, b in norm(r))
        assert L.TIFFWriteScanline(t, v.to_bytes(216, 'big'), C.c_uint32(y), C.c_uint16(0)) == 1
    L.TIFFClose(t)
    d = open(f, 'rb').read()
    os.remove(f)
    e = '<' if d[:2] == b'II' else '>'
    import struct
    o = struct.unpack(e + 'I', d[4:8])[0]
    T = {}
    for i in range(struct.unpack(e + 'H', d[o:o + 2])[0]):
        g, ty, n, v = struct.unpack(e + 'HHI4s', d[o + 2 + 12 * i:o + 14 + 12 * i])
        T[g] = struct.unpack(e + ('H2x' if ty == 3 else 'I'), v)[0]
    return d[T[273]:T[273] + T[279]]


def page(kind, seed, lines=300):
    r = random.Random(seed)
    o = []
    g = []
    for y in range(lines):
        if kind == 'noise':
            g = sorted(r.sample(range(0, W + 1), 2 * r.randint(0, 60)))
        elif kind == 'text':
            if y % 24 == 0:
                L = [(x + r.randint(0, 6), r.randint(2, 20), r.choice((-.5, 0, 0, .5))) for x in range(100, 1600, 28) if r.random() < .8]
            g = [] if y % 24 > 17 else sorted(v for x, w, k in L for v in (x + int(k * (y % 24)), x + int(k * (y % 24)) + w))
        elif kind == 'edges':
            g = r.choice(([], [0, W], [0, 1], [W - 1, W], [0, 5, 7, W], [0, 1, 2, 3, 4, 5], list(range(0, W, 2)) if r.random() < .2 else [3, 9], [0, W - 1]))
        o.append(list(zip(g[::2], g[1::2])))
    return o


def picture(rows, sh, ys, ox, oy, two=1, chunk=1024, data=None, k=4):
    """decode with src/decode.c as the app does"""
    import nsvm
    nsvm.hostcode()
    D = nsvm.HC.host_decode
    d = (data or mr_encode(rows, k)).replace(b'\x10', b'\x10\x10') + b'\x10\x03\r\n'
    u = C.c_ubyte
    st = (u * 512)()
    for i, v in enumerate((sh, ys, ox, oy, two)):
        st[4 * i + 2] = v >> 8
        st[4 * i + 3] = v & 255
    bits = (u * 8192)()
    tab = t4.table(t4.WHITE, 9) + t4.table(t4.BLACK, 6) + t4.table(t4.BLACK, 9, '0000')
    r = 0
    for i in list(range(0, len(d), chunk)) + [None]:
        b = b'' if i is None else d[i:i + chunk]
        r = D(st, b or b'\0', len(b), bits, tab)
        if r & 1:
            break
    return bytes(bits), r >> 1


def want(rows, sh, ysh, ox, oy):
    o = bytearray(8192)
    for y in range(256):
        s = oy + (y << ysh)
        for a, b in rows[s] if s < len(rows) else ():
            for x in range(max(0, (a - ox) >> sh), min(231, (b - 1 - ox) >> sh) + 1):
                if b > a:
                    o[y * 32 + x // 8] |= 128 >> x % 8
    return bytes(o)


if __name__ == '__main__':
    bad = 0
    for kind in ('noise', 'text', 'edges'):
        for seed in range(4):
            rows = page(kind, seed)
            ok = 0
            n = 0
            T = libtiff(rows)
            M = mr_encode(rows, 4)
            for data in (M, mr_encode(rows, 2), T):
                for v in ((3, 2, 0, 0), (1, 0, 640, 130), (3, 0, 0, 0), (1, 1, 1264, 40)):
                    for c in (1024, 7):
                        n += 1
                        g = picture(rows, *v, data=data, chunk=c)
                        ok += g[0] == want(rows, *v)
            bad += ok != n
            print('PASS' if ok == n else 'FAIL', kind, seed, f'{ok} of {n} pictures right; bytes: 2-D {len(M)}, libtiff {len(T)}', flush=True)
    # damage: must end, and recover by the next 1-D line
    r = random.Random(3)
    rows = page('text', 9)
    base = mr_encode(rows)
    worst = 999
    for t in range(400):
        d = bytearray(base)
        for _ in range(3):
            d[r.randrange(len(d))] ^= 1 << r.randrange(8)
        g, ln = picture(rows, 3, 0, 0, 0, data=bytes(d))
        w = want(rows, 3, 0, 0, 0)
        L = [w[i:i + 32] for i in range(0, 8192, 32)]
        good = sum(g[32 * y:32 * y + 32] in L[max(0, y - 3):y + 4] for y in range(256))
        worst = min(worst, good)
    print('PASS' if worst > 220 else 'FAIL', f'400 damaged pages (3 wrong bits each): at least {worst} of 256 lines right')
    sys.exit(bool(bad or worst <= 220))
