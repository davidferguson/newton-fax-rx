"""Executes a compiled OS 1.x package: parses the real .pkg bytes and interprets the bytecode.
Objects that came from the package are read-only, as on the device."""
import struct, heapq


class NSThrow(Exception):
    def __init__(s, name, data=None):
        super().__init__(name, data)
        s.name = name
        s.data = data


def err(m):
    raise NSThrow('evt.ex.fr.intrp', m)


class Sym(str):
    def __eq__(s, o):
        return isinstance(o, Sym) and s.lower() == o.lower()

    def __ne__(s, o):
        return not s == o

    def __hash__(s):
        return hash(s.lower())


class Chr(int):
    pass


class Magic(int):
    pass


class Bin:
    def __init__(s, d, cls=None, ro=False):
        s.d = bytearray(d)
        s.cls = cls
        s.ro = ro


class Str:
    def __init__(s, t, ro=False):
        s.t = t
        s.ro = ro


class Arr(list):
    ro = False
    cls = Sym('Array')


class Frame(dict):
    ro = False

    def __hash__(s):
        return id(s)

    def __eq__(s, o):
        return s is o

    def g(s, k, d=None):
        return s.get(Sym(k), d)


class Native:
    def __init__(s, f, n):
        s.f = f
        s.n = n


class Fn:
    def __init__(s, code, lits, slots, nargs):
        s.code = code
        s.lits = lits
        s.slots = slots
        s.n = nargs


class Closure:
    def __init__(s, fn, env, me, impl):
        s.fn, s.env, s.me, s.impl = fn, env, me, impl


class Env:
    def __init__(s, names, vals, nxt):
        s.names, s.v, s.nxt = names, vals, nxt


def hostframe():
    hostcode()
    return lambda d: HC.host_frame(bytes(d.d), len(d.d))


def hostwhole():
    hostcode()
    g = lambda x: bytes(x.d) if x is not None else b''
    return lambda a, b: HC.host_whole(g(a), len(g(a)), g(b), len(g(b)))


def hostcode():
    """src/decode.c compiled for the Mac, standing in for the package's ARM code (the emulator runs the real thing)"""
    import ctypes as C, os, subprocess, tempfile
    global HC
    if 'HC' not in globals():
        with tempfile.TemporaryDirectory() as t:
            subprocess.run(['clang', '-O1', '-g', '-DHOST', '-shared', '-o', t + '/d.dylib', *(os.path.dirname(os.path.abspath(__file__)) + f'/../src/{f}.c' for f in ('decode', 'frame', 'whole'))], check=True)
            HC = C.CDLL(t + '/d.dylib')
    def f(st, d, bits, tab):
        for b in (st, bits):
            assert not b.ro, 'writes to a package object'
        assert len(st.d) in (80, 512) and len(bits.d) == 8208 and len(tab.d) == 2176
        u = C.c_ubyte
        s = (u * len(st.d)).from_buffer(st.d)
        return HC.host_decode(s, (u * max(1, len(d.d))).from_buffer_copy(bytes(d.d) or b'\0'), len(d.d), C.byref((u * 8208).from_buffer(bits.d), 16), (u * 2176).from_buffer_copy(tab.d))
    return f


def load(path):
    d = open(path, 'rb').read()
    w = lambda a: struct.unpack_from('>I', d, a)[0]
    assert d[:8] == b'package0' and w(28) == len(d)
    base = w(44)
    assert base % 8 == 0 and w(48) == 1 and d[52 + 12:52 + 16] == b'form'
    a = base
    memo = {}
    n = 0
    while a < len(d):  # structural walk of every object
        sz, fl = w(a) >> 8, w(a) & 255
        assert fl in (0x40, 0x41, 0x43) and sz >= 12 and a % 8 == 0 and w(a + 4) == 0, hex(a)
        a = (a + sz + 7) & ~7
        n += 1
    assert a == len(d)
    def ref(r):
        t = r & 3
        if t == 0:
            v = r >> 2
            return v - (1 << 30) if v >> 29 else v
        if t == 3:
            return Magic(r >> 2)
        if r == 2:
            return None
        if r == 0x1a:
            return True
        if t == 2:
            assert r & 15 == 6
            return Chr(r >> 4)
        return obj(r & ~3)
    def keys(m):
        return [ref(w(m + 16 + 4 * i)) for i in range((w(m) >> 8) // 4 - 4)]
    def obj(a):
        if a in memo:
            return memo[a]
        assert base <= a < len(d) and a % 8 == 0
        sz, fl = w(a) >> 8, w(a) & 3
        body = d[a + 12:a + sz]
        if fl == 0:
            if w(a + 8) == 0x55552:
                r = Sym(body[4:].split(b'\0')[0].decode('mac-roman'))
            else:
                c = ref(w(a + 8))
                r = Str(body.decode('utf-16-be')[:-1], True) if c == Sym('String') else Bin(body, c, True)
            memo[a] = r
            return r
        if fl == 1:
            r = memo[a] = Arr()
            r.extend(ref(w(a + 12 + 4 * i)) for i in range((sz - 12) // 4))
            r.cls = ref(w(a + 8))
            r.ro = True
            return r
        r = memo[a] = Frame()
        ks = keys(w(a + 8) & ~3)
        vs = [ref(w(a + 12 + 4 * i)) for i in range((sz - 12) // 4)]
        assert len(ks) == len(vs)
        r.update(zip(ks, vs))
        r.ro = True
        if r.g('class') == Sym('CodeBlock'):
            r = memo[a] = Fn(bytes(r.g('instructions').d), r.g('literals') or [], [k.lower() for k in list(r.g('argFrame'))[3:]], r.g('numArgs'))
        elif r.g('class') == Sym('BinCFunction'):
            assert list(r)[:3] == [Sym('class'), Sym('code'), Sym('numArgs')], 'the ROM takes numArgs by position'
            r = memo[a] = Native({4: hostcode, 1: hostframe, 2: hostwhole}[r.g('numArgs')](), r.g('numArgs'))
        return r
    # literal maps are read as arrays of symbols with a leading nil supermap
    root = obj(base)
    return root[0], n


class VM:
    def __init__(s, cost_us=20):
        s.globals = {}
        s.magic = {}
        s.now = 0.0
        s.cost = cost_us
        s.ops = 0
        s.depth = 0
        s.maxdepth = 0

    def r(s, o):
        return s.magic[int(o)] if isinstance(o, Magic) else o

    # --- lookup
    def proto(s, f, k):
        while f is not None:
            f = s.r(f)
            if k in f:
                return f
            f = f.get(Sym('_proto'))

    def full(s, f, k):
        o = f
        while o is not None:
            h = s.proto(o, k)
            if h is not None:
                return o, h
            o = s.r(o).g('_parent') if Sym('_parent') in s.r(o) else (s.proto(o, Sym('_parent')) or {}).get(Sym('_parent'))
        return None, None

    def send(s, rcv, name, *args, opt=False):
        name = Sym(name)
        o, h = s.full(rcv, name) if isinstance(s.r(rcv), Frame) else err(f'send {name} to {rcv!r}')
        if h is None or h[name] is None:
            if opt:
                return None
            err(f'undefined method {name}')
        return s.call(h[name], args, rcv, h)

    def call(s, f, args, me=None, impl=None):
        if isinstance(f, Native):
            if len(args) != f.n:
                err('native arg count')
            s.now += s.cost * 3e-6
            return f.f(me, *args) if me is not None else f.f(*args)
        env = None
        if isinstance(f, Closure):
            if me is None:
                me, impl = f.me, f.impl
            env = f.env
            f = f.fn
        if not isinstance(f, Fn):
            err(f'not a function: {f!r}')
        if len(args) != f.n:
            err(f'wrong arg count {len(args)} for {f.n}')
        s.depth += 1
        s.maxdepth = max(s.depth, s.maxdepth)
        try:
            return s.run(f, Env(f.slots, list(args) + [None] * (len(f.slots) - f.n), env), me, impl)
        finally:
            s.depth -= 1

    def aref(s, a, i):
        if isinstance(a, Str):
            return Chr(ord(a.t[i])) if 0 <= i < len(a.t) else err('string index')
        if not isinstance(a, Arr) or type(i) is not int or not 0 <= i < len(a):
            err(f'bad array access {a!r}[{i!r}]')
        return a[i]

    def freq(s, B, pop, push):
        if B in (0, 1, 7, 8, 9, 10, 11, 12, 13, 14, 15):
            b = pop()
            a = pop()
            if 10 <= B <= 13 and isinstance(a, Chr) and isinstance(b, Chr):
                a, b = int(a), int(b)
            if type(a) not in (int, float) or type(b) not in (int, float):
                err(f'not a number: {a!r} {b!r}')
            if B < 2 or B == 7:
                v = a + b if B == 0 else a - b if B == 1 else a * b
            elif B == 8:
                v = a / b
            elif B == 9:
                v = abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)
            elif B == 14:
                v = a & b
            elif B == 15:
                v = a | b
            else:
                v = {10: a < b, 11: a > b, 12: a >= b, 13: a <= b}[B] or None
            if type(v) is int and not -(1 << 29) <= v < 1 << 29:
                err('integer overflow')
            push(v)
        elif B == 2:
            i = pop()
            push(s.aref(pop(), i))
        elif B == 3:
            v = pop()
            i = pop()
            a = pop()
            s.aref(a, i)
            if a.ro:
                err('read only array')
            a[i] = v
            push(v)
        elif B in (4, 6):
            b = pop()
            a = pop()
            e = (a is b) or (type(a) is type(b) and isinstance(a, (int, float, Sym, Chr)) and a == b)
            push((e if B == 4 else not e) or None)
        elif B == 5:
            push(None if pop() is not None else True)
        elif B == 18:
            a = pop()
            push(len(a) if isinstance(a, (Arr, Frame)) else len(a.d) if isinstance(a, Bin) else 2 * len(a.t) + 2 if isinstance(a, Str) else err(f'length {a!r}'))
        elif B == 19:
            a = pop()
            if isinstance(a, Bin):
                push(Bin(a.d, a.cls))
            elif isinstance(a, Str):
                push(Str(a.t))
            elif isinstance(a, Arr):
                n = Arr(a)
                n.cls = a.cls
                push(n)
            else:
                push(Frame(a))
        elif B == 20:
            c = pop()
            o = pop()
            assert not o.ro
            o.cls = c
            push(o)
        elif B == 21:
            v = pop()
            a = pop()
            if not isinstance(a, Arr) or a.ro:
                err('AddArraySlot on read-only or non-array')
            a.append(v)
            push(v)
        elif B == 22:
            push(Str(''.join(s.text(x) for x in pop())))
        else:
            err(f'freq {B}')

    def text(s, x):
        if x is None:
            return ''
        if isinstance(x, Str):
            return x.t
        if isinstance(x, Chr):
            return chr(x)
        return str(x)

    def run(s, f, env, me, impl):
        c = f.code
        pc = 0
        st = []
        H = []
        push = st.append
        pop = st.pop
        L = f.lits
        while True:
            try:
                while True:
                    x = c[pc]
                    pc += 1
                    A = x >> 3
                    B = x & 7
                    s.ops += 1
                    s.now += s.cost * 1e-6
                    if B == 7:
                        B = c[pc] << 8 | c[pc + 1]
                        pc += 2
                    if A == 0:
                        if B == 0:
                            pop()
                        elif B == 1:
                            push(st[-1])
                        elif B == 2:
                            v = pop()
                            if st:
                                raise AssertionError(f'stack not empty at return: {st}')
                            return v
                        elif B == 3:
                            push(me)
                        elif B == 4:
                            push(Closure(pop(), env, me, impl))
                        elif B == 7:
                            H.pop()
                        else:
                            err('simple op')
                    elif A == 3:
                        push(L[B])
                    elif A == 4:
                        v = B - 65536 if B & 0x8000 else B
                        push(v >> 2 if v & 3 == 0 else None if v == 2 else True if v == 0x1a else Chr(v >> 4))
                    elif A == 5:
                        n = pop()
                        a = st[len(st) - B:]
                        del st[len(st) - B:]
                        g = s.globals.get(n.lower()) or err(f'undefined global function {n}')
                        push(s.call(g, a))
                    elif A == 6:
                        g = pop()
                        a = st[len(st) - B:]
                        del st[len(st) - B:]
                        push(s.call(g, a))
                    elif A in (7, 8):
                        n = pop()
                        o = pop()
                        a = st[len(st) - B:]
                        del st[len(st) - B:]
                        push(s.send(o, n, *a, opt=A == 8))
                    elif A in (9, 10):
                        n = pop()
                        a = st[len(st) - B:]
                        del st[len(st) - B:]
                        h = s.proto(s.r(impl).get(Sym('_proto')), n)
                        if h is None:
                            if A == 9:
                                err('no inherited method')
                            push(None)
                        else:
                            push(s.call(h[n], a, me, h))
                    elif A == 11:
                        pc = B
                    elif A == 12:
                        pc = B if pop() is not None else pc
                    elif A == 13:
                        pc = B if pop() is None else pc
                    elif A == 14:
                        n = L[B]
                        e = env
                        k = n.lower()
                        while e and k not in e.names:
                            e = e.nxt
                        if e:
                            push(e.v[e.names.index(k)])
                        else:
                            _, h = s.full(me, n) if me is not None else (None, None)
                            if h is not None:
                                push(h[n])
                            elif ('$' + k) in s.globals:
                                push(s.globals['$' + k])
                            else:
                                err(f'undefined variable {n}')
                    elif A == 15:
                        push(env.v[B - 3])
                    elif A == 16:
                        m = pop()
                        a = st[len(st) - B:]
                        del st[len(st) - B:]
                        push(Frame(zip(m[1:], a)))
                    elif A == 17:
                        k = pop()
                        a = st[len(st) - B:]
                        del st[len(st) - B:]
                        r = Arr(a)
                        r.cls = k
                        push(r)
                    elif A == 18:
                        p = pop()
                        o = s.r(pop())
                        if not isinstance(o, Frame):
                            err(f'path {p} of {o!r}')
                        h = s.proto(o, p)
                        push(h[p] if h is not None else None)
                    elif A == 19:
                        v = pop()
                        p = pop()
                        o = pop()
                        if not isinstance(o, Frame) or o.ro:
                            err(f'cannot set {p} on {o!r}'[:80])
                        o[p] = v
                        if B:
                            push(v)
                    elif A == 20:
                        env.v[B - 3] = pop()
                    elif A == 22:
                        env.v[B - 3] += st[-1]
                        push(env.v[B - 3])
                    elif A == 23:
                        l = pop()
                        v = pop()
                        i = pop()
                        if (v <= l) if i > 0 else (v >= l):
                            pc = B
                    elif A == 24:
                        s.freq(B, pop, push)
                    elif A == 25:
                        a = st[len(st) - 2 * B:]
                        del st[len(st) - 2 * B:]
                        H.append((len(st), list(zip(a[::2], a[1::2]))))
                    else:
                        err(f'opcode {A}')
            except NSThrow as e:
                while H:
                    n, hs = H[-1]
                    t = next((t for k, t in hs if e.name.startswith(k.lower())), None)
                    if t is not None:
                        break
                    H.pop()
                else:
                    raise
                s.last = e
                del st[n:]
                pc = t
                continue
