"""Mock Newton OS 1.2 environment around the VM: globals, soups, views, serial endpoint."""
import sys, os, heapq, itertools
sys.path.insert(0, os.path.dirname(__file__))
from nsvm import *


class Newton:
    def __init__(s, pkg, cost_us=20):
        s.vm = vm = VM(cost_us)
        s.part, s.nobj = load(pkg)
        s.q = []
        s.c = itertools.count()
        s.soups = {}
        s.eps = []
        s.drawn = []
        s.idle = {}
        s.uncaught = []
        s.tapping = False
        s.lost = 0
        s.log = []
        s.refuse = None
        G = vm.globals
        def fn(name, n):
            return lambda f: G.__setitem__(name.lower(), Native(f, n)) or f
        num = lambda x: x
        fn('Min', 2)(min)
        fn('Max', 2)(max)
        fn('mod', 2)(lambda a, b: a % b)
        def sh(v):
            v &= 0x3fffffff
            return v - (1 << 30) if v >> 29 else v
        fn('<<', 2)(lambda a, b: sh(a << b))
        fn('>>', 2)(lambda a, b: a >> b)
        fn('CHR', 1)(lambda n: Chr(n))
        fn('ORD', 1)(lambda c: int(c))
        fn('StrLen', 1)(lambda t: len(t.t))
        fn('StrEqual', 2)(lambda a, b: True if a.t.lower() == b.t.lower() else None)
        fn('StrPos', 3)(lambda a, b, i: (lambda k: None if k < 0 else k)(a.t.lower().find(b.t.lower(), i)))
        fn('NumberStr', 1)(lambda n: Str(str(n)))
        fn('ShortDate', 1)(lambda t: Str('1/1/27'))
        fn('HourMinute', 1)(lambda t: Str('12:00'))
        fn('Ticks', 0)(lambda: int(vm.now * 60))
        fn('Time', 0)(lambda: 48000000)
        def chk(b, i, n=1):
            if not isinstance(b, Bin) or type(i) is not int or not 0 <= i <= len(b.d) - n:
                err(f'-48210 index {i}')
        @fn('ExtractByte', 2)
        def _(b, i):
            chk(b, i)
            return b.d[i]
        @fn('ExtractWord', 2)
        def _(b, i):
            chk(b, i, 2)
            return int.from_bytes(b.d[i:i + 2], 'big', signed=True)
        @fn('ExtractXLong', 2)  # ROM 194818: unsigned >> 3, never overflows
        def _(b, i):
            chk(b, i, 4)
            return int.from_bytes(b.d[i:i + 4], 'big') >> 3
        @fn('ExtractLong', 2)  # ROM 194658: throws unless the value fits 30 bits
        def _(b, i):
            chk(b, i, 4)
            v = int.from_bytes(b.d[i:i + 4], 'big', signed=True)
            return v if -(1 << 29) <= v < 1 << 29 else err('-48207 overflow')
        @fn('StuffByte', 3)
        def _(b, i, v):
            chk(b, i)
            if b.ro:
                err('-48214 read only')
            b.d[i] = v & 255
        @fn('StuffLong', 3)
        def _(b, i, v):
            chk(b, i, 4)
            if b.ro:
                err('-48214 read only')
            b.d[i:i + 4] = (v & 0xffffffff).to_bytes(4, 'big')
        @fn('BinaryMunger', 6)
        def _(a, i, n, b, j, m):
            if a.ro:
                err('read only')
            a.d[i:len(a.d) if n is None else i + n] = b.d[j:len(b.d) if m is None else j + m]
            return a
        @fn('ArrayRemoveCount', 3)
        def _(a, i, n):
            if a.ro:
                err('read only')
            del a[i:i + n]
        fn('GetAppParams', 0)(lambda: Frame({Sym('appAreaLeft'): 0, Sym('appAreaTop'): 0, Sym('appAreaWidth'): 240, Sym('appAreaHeight'): 320}))
        fn('RelBounds', 4)(lambda l, t, w, h: Frame({Sym('left'): l, Sym('top'): t, Sym('right'): l + w, Sym('bottom'): t + h}))
        fn('GetPoint', 2)(lambda k, u: u[k])
        fn('MakeText', 5)(lambda t, *r: ('text', t.t))
        @fn('SetValue', 3)
        def _(v, k, x):
            v[k] = x
            if v is s.app.g('vStat'):
                s.log.append((round(vm.now, 2), x.t))
        fn('AddDelayedAction', 3)(lambda f, a, ms: s.at(ms / 1000, lambda: vm.call(f, list(a))) and None)
        fn('BuildContext', 1)(lambda t: s.view(t, None, False))
        G['$userconfiguration'] = Frame({Sym('faxPhone'): Str('+44 20 7946 0123')})
        # ---- soups
        class Soup(Frame):
            pass
        def mksoup(name, key):
            so = Soup()
            so.e = []
            so.key = key
            @(lambda f: so.__setitem__(Sym('Add'), Native(f, 1)))
            def add(me, e):
                vm.now += 0.05  # assumed cost of a store write
                f = Frame(e)
                f.soup = so
                so.e.append(f)
                so.e.sort(key=lambda x: x.get(so.key))
                return f
            return so
        @fn('Query', 2)
        def _(so, spec):
            assert spec.g('indexPath') == so.key
            k0 = spec.g('startKey')
            c = Frame()
            c.cur = next((e for e in so.e if k0 is None or e[so.key] >= k0), None)
            def nxt(me):
                k = c.cur[so.key] if c.cur else None
                c.cur = None if k is None else next((e for e in so.e if e[so.key] > k), None)
                return c.cur
            c[Sym('Entry')] = Native(lambda me: c.cur, 0)
            c[Sym('Next')] = Native(nxt, 0)
            return c
        fn('EntryRemoveFromSoup', 1)(lambda e: e.soup.e.remove(e))
        store = Frame()
        store[Sym('HasSoup')] = Native(lambda me, n: True if n.t in s.soups else None, 1)
        store[Sym('GetSoup')] = Native(lambda me, n: s.soups[n.t], 1)
        def cs(me, n, idx):
            s.soups[n.t] = mksoup(n.t, idx[0].g('path'))
            return s.soups[n.t]
        store[Sym('CreateSoup')] = Native(cs, 2)
        fn('GetDefaultStore', 0)(lambda: store)
        # ---- views
        V = Frame({Sym('viewClass'): 74})
        s.V = V
        def m(name, n):
            return lambda f: V.__setitem__(Sym(name), Native(f, n))
        m('Dirty', 0)(lambda me: s.dirty(me))
        m('SetupIdle', 1)(lambda me, ms: s.setidle(me, ms))
        m('GlobalBox', 0)(lambda me: Frame(s.vm.proto(me, Sym('viewBounds'))[Sym('viewBounds')]))
        m('DrawShape', 2)(lambda me, a, b: s.drawn.append(a))
        m('CopyBits', 4)(lambda me, b, x, y, md: s.drawn.append(('bits', b)))
        m('Hide', 0)(lambda me: setattr(me, 'hidden', True))
        m('Show', 0)(lambda me: setattr(me, 'hidden', False))
        m('Open', 0)(lambda me: s.open(me))
        m('Close', 0)(lambda me: s.close(me))
        for i, d in ((157, {'declareSelf': Sym('base')}), (179, {'declareSelf': Sym('base')}), (218, {}), (226, {})):
            f = Frame({Sym(k): v for k, v in d.items()})
            f[Sym('_proto')] = V
            vm.magic[i] = f
        # ---- endpoint, following the 1.2 ROM routines at 4A2FC, 4A970, 4AB40, 4B050
        E = Frame()
        vm.magic[174] = E
        def e(name, n):
            return lambda f: E.__setitem__(Sym(name), Native(f, n))
        e('Instantiate', 2)(lambda me, f, o: s.inst(me))
        e('Connect', 2)(lambda me, a, o: s.setspec(me.x, me.g('nextInputSpec')))
        e('SetInputSpec', 1)(lambda me, sp: s.setspec(me.x, sp))
        e('FlushInput', 0)(lambda me: s.flush(me.x))
        e('Abort', 0)(lambda me: s.abort(me.x))
        e('Disconnect', 0)(lambda me: None)
        e('Dispose', 0)(lambda me: setattr(me.x, 'dead', True))
        @e('Output', 2)
        def _(me, d, o):
            def b(d):
                if isinstance(d, Str):
                    return d.t.encode('mac-roman')
                if isinstance(d, Arr):
                    return b''.join(map(b, d))
                if isinstance(d, Bin):
                    return bytes(d.d)
                return bytes([d & 255])
            s.modem.rx(b(d))
        s.app = None

    # ---- event loop
    def at(s, dt, f):
        heapq.heappush(s.q, (s.vm.now + dt, next(s.c), f))
        return True

    def step(s):
        t, _, f = heapq.heappop(s.q)
        s.vm.now = max(s.vm.now, t)
        try:
            f()
        except NSThrow as x:
            s.uncaught.append((round(s.vm.now, 2), x.args))
            raise

    def run(s, until, cond=None):
        while s.q and s.q[0][0] <= until and not (cond and cond()):
            s.step()

    # ---- views
    def view(s, tpl, parent, setup=True):
        v = Frame({Sym('_proto'): tpl, Sym('_parent'): parent})
        if setup:
            s.open(v)
        return v

    def sys(s, v, n):  # system scripts: proto chain only
        h = s.vm.proto(v, Sym(n))
        return s.vm.call(h[Sym(n)], [], v, h) if h else None

    def open(s, v):
        vm = s.vm
        ds = vm.proto(v, Sym('declareSelf'))
        if ds:
            v[ds[Sym('declareSelf')]] = v
        s.sys(v, 'viewSetupFormScript')
        ch = vm.proto(v, Sym('stepChildren'))
        v.kids = [s.view(c, v) for c in (ch[Sym('stepChildren')] if ch else [])]
        s.sys(v, 'viewSetupDoneScript')
        v.open = True
        return True

    def close(s, v):
        v.open = False
        s.sys(v, 'viewQuitScript')
        s.idle.pop(id(v), None)
        return True

    def dirty(s, v):
        pass

    def setidle(s, v, ms):
        tok = s.idle[id(v)] = object()
        def fire():
            if s.idle.get(id(v)) is not tok:
                return
            r = s.sys(v, 'viewIdleScript')
            if s.idle.get(id(v)) is tok and r:
                s.setidle(v, r)
        if ms:
            s.at(ms / 1000, fire)

    def launch(s):
        s.app = Frame({Sym('_proto'): s.part.g('theForm'), Sym('_parent'): None})
        s.open(s.app)
        return s.app

    def click(s, text):
        k = next(k for k in s.app.kids if s.vm.r(s.vm.proto(k, Sym('text')) or {}).get(Sym('text')) and s.vm.proto(k, Sym('text'))[Sym('text')].t == text)
        s.tapping = True
        s.vm.send(k, 'buttonClickScript')
        s.tapping = False

    # ---- endpoint
    class X:
        pass

    def inst(s, me):
        # receive posted too early never completes
        x = me.x = s.X()
        x.me = me
        x.fifo = bytearray()
        x.buf = bytearray()
        x.spec = None
        x.dead = False
        x.fresh = False
        x.sched = False
        s.ep = x
        x.stuck = me.g('nextInputSpec') is not None
        x.cap = 1024
        s.modem.attach(s.arrive)
        cfg = [s.vm.r(o) for o in me.g('configOptions')]
        L = [o.g('label').t for o in cfg]
        assert L[0] == 'aser' and 'siop' in L
        x.fifocap = 0x100  # ROM default receive buffer
        if 'sbuf' in L:
            if s.refuse:
                x.dead = True
                return s.refuse
            x.fifocap = int.from_bytes(bytes(cfg[L.index('sbuf')].g('data')[4:8]), 'big')
            # as the ROM does
            if x.fifocap >= 4096:
                x.dead = True
                return -10007
        return None

    def arrive(s, b):  # called at line time, even while the VM is busy
        x = s.ep
        if x.dead:
            return
        x.fifo += b
        if len(x.fifo) > x.fifocap:  # ROM 29B9C: -18003, and the posted receive is gone
            s.lost += len(x.fifo) - x.fifocap
            del x.fifo[x.fifocap:]
            if x.spec is not None:
                x.spec = None
                s.error(x, -18003)
        if not x.sched:
            x.sched = True
            s.at(0.002, s.pump)

    def abort(s, x):
        assert x.dead or not s.tapping, 'Abort inside a tap handler freezes a real 110'
        s.error(x, -16005)

    def error(s, x, n):  # delivered to the app later, even after Dispose
        s.at(0.002, lambda: s.vm.send(x.me, 'exceptionHandler', Frame({Sym('name'): Sym('evt.ex.comm'), Sym('data'): n})))

    def pump(s):  # app task: runs only when the VM is free
        x = s.ep
        x.sched = False
        if x.dead or x.stuck or x.spec is None or not x.fifo:
            return
        n = min(512, len(x.fifo))
        d = bytes(x.fifo[:n])
        del x.fifo[:n]
        x.fresh = True  # only here: bytes that follow a completed block
        cap = x.spec.g('discardAfter', 1024) + 64  # in the same delivery do not count as new (ROM 4AE28)
        for b in d:
            x.buf.append(b)
            if len(x.buf) >= cap:
                s.lost += 64
                del x.buf[:64]
            if x.spec is not None and (b == x.spec.g('endCharacter') or len(x.buf) == x.spec.g('byteCount')):
                s.check(x)
        if x.fifo and not x.sched:
            x.sched = True
            s.at(0.001, s.pump)

    # ROM clears only the endpoint's own buffer
    def flush(s, x):
        x.buf.clear()

    def setspec(s, x, sp):
        x.spec = s.vm.r(sp) if sp is not None else None
        if x.spec is None:
            return None
        x.fresh = len(x.buf) > 0
        s.check(x)
        pf = x.spec and x.spec.g('partialFrequency')
        if x.spec and pf:
            s.partial(x, x.spec, pf)
        if x.fifo and not x.sched:
            x.sched = True
            s.at(0.001, s.pump)

    def check(s, x):
        sp = x.spec
        n = 0
        ec = sp.g('endCharacter')
        if ec is not None and ec in x.buf:
            n = x.buf.index(ec) + 1
        elif sp.g('byteCount') and len(x.buf) >= sp.g('byteCount'):
            n = sp.g('byteCount')
        if not n:
            return
        da = sp.g('discardAfter', 1024)
        d = Bin(x.buf[:n][-da:])
        del x.buf[:n]
        x.spec = None
        s.vm.send(sp, 'inputScript', x.me, d)
        if not x.dead:
            s.setspec(x, x.me.g('nextInputSpec'))

    def partial(s, x, sp, ms):
        def fire():
            if x.dead or x.spec is not sp or x.tok is not tok:
                return
            if x.fresh and x.buf:
                x.fresh = False
                s.vm.send(sp, 'partialScript', x.me, Bin(x.buf))
            if x.spec is sp:
                s.at(ms / 1000, fire)
        tok = x.tok = object()
        s.at(ms / 1000, fire)
