"""Simulated Class 1 modem, phone line and T.30 calling fax."""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'tools'))
import t4
rev = lambda b: int(f'{b:08b}'[::-1], 2)


def mh_encode(rows, width=1728, fill=0):
    """rows: list of lists of black runs [(x0,x1)] -> LSB-first bytes"""
    out = []
    EOL = '0' * 11 + '1'
    def code(n, t):
        r = ''
        while n >= 64 + 1728:
            r += t[1728]
            n -= 1728
        if n >= 64:
            r += t[n // 64 * 64]
            n %= 64
        return r + t[n]
    for runs in rows:
        s = ''
        x = 0
        for a, b in runs:
            s += code(a - x, t4.WHITE) + code(b - a, t4.BLACK)
            x = b
        if x < width:
            s += code(width - x, t4.WHITE)
        out.append('0' * max(0, fill - len(s)) + EOL + s)
    bits = ''.join(out) + EOL * 6
    bits += '0' * (-len(bits) % 8)
    return bytes(int(bits[i:i + 8][::-1], 2) for i in range(0, len(bits), 8))


def fcs(f, good=True):
    c = 0xffff
    for b in f:
        c ^= b
        for _ in range(8):
            c = c >> 1 ^ 0x8408 if c & 1 else c >> 1
    return ((c ^ 0xffff) ^ (0 if good else 0x40)).to_bytes(2, 'little')


class Modem:
    """Class 1 DCE.  Line signals from the caller arrive through .sig()"""

    def __init__(s, nw, log=False, frm='3,24,48,72,96', arm=0.15):
        s.nw = nw
        s.buf = b''
        s.state = 'cmd'
        s.caller = None
        s.log = []
        s.frm = frm
        s.arm = arm
        s.txdata = b''
        s.busy = None
        s.v21 = None
        s.fast = None
        s.off = True

    def attach(s, cb):
        s.cb = cb

    def tx(s, b, dt=0.0):
        s.nw.at(dt, lambda: s.cb(b))

    def say(s, t, dt=0.01):
        s.log.append((round(s.nw.vm.now, 3), '<', t))
        s.tx(b'\r\n' + t.encode() + b'\r\n', dt)

    def rx(s, b):
        if s.state == 'txdata':
            s.txdata += b
            i = 0
            f = bytearray()
            while i < len(s.txdata):
                if s.txdata[i] == 16:
                    if i + 1 >= len(s.txdata):
                        return
                    if s.txdata[i + 1] == 3:
                        s.txdata = b''
                        s.txframes.append(bytes(f))
                        dt = (len(f) + 4) * 8 / 300
                        if s.txframes[-1][1] & 16:
                            s.state = 'busy'
                            fs = s.txframes
                            s.txframes = []
                            def done():
                                s.state = 'cmd'
                                s.say('OK')
                                s.caller.heard(fs)
                            s.nw.at(dt, done)
                        else:
                            s.say('CONNECT', dt)
                        return
                    f.append(s.txdata[i + 1])
                    i += 2
                else:
                    f.append(s.txdata[i])
                    i += 1
            return
        if s.state in ('frh', 'frm') and b:  # any character aborts
            s.log.append((round(s.nw.vm.now, 3), '>', 'abort'))
            s.state = 'cmd'
            s.say('OK')
            return
        s.buf += b
        while b'\r' in s.buf:
            l, s.buf = s.buf.split(b'\r', 1)
            s.cmd(l.replace(b'\x18', b'').decode().strip().upper())

    def cmd(s, c):
        if not c:
            return
        s.log.append((round(s.nw.vm.now, 3), '>', c))
        if c == 'ATA':
            if not s.caller:
                s.state = 'cmd'
                return s.say('NO CARRIER', 5)
            s.state = 'txdata'
            s.txframes = []
            s.caller.t0()
            return s.say('CONNECT', 4)
        if c == 'AT+FRM=?':
            s.say(s.frm)
            return s.say('OK', 0.02)
        if c.startswith('AT+FTS='):
            return s.say('OK', int(c[7:]) / 100)
        if c == 'AT+FTH=3':
            s.state = 'txdata'
            s.txframes = []
            s.txdata = b''
            return s.say('CONNECT', 1.0)
        if c == 'AT+FRH=3':
            s.state = 'frh'
            s.pump21()
            return
        if c.startswith('AT+FRM='):
            s.state = 'frm'
            s.rate = int(c[7:])
            s.armed = s.nw.vm.now
            if s.v21:
                s.state = 'cmd'
                s.say('+FCERROR')
            return
        if c == 'ATH' and s.caller:
            s.caller.over = True
        s.say('OK')

    # --- signals from the far end
    def frames(s, fs):  # V.21 burst; fs = [(bytes, good)]
        s.v21 = list(fs)
        if s.state == 'frm':
            s.state = 'cmd'
            s.say('+FCERROR')
        s.ready = s.nw.vm.now + 1.0
        s.pump21()

    def pump21(s):
        if s.state != 'frh' or not s.v21:
            return
        f, good = s.v21.pop(0)
        s.state = 'busy'
        dt = max(0, s.ready - s.nw.vm.now)
        s.tx(b'\r\nCONNECT\r\n', dt)
        body = f + fcs(f, good)
        esc = body.replace(b'\x10', b'\x10\x10') + b'\x10\x03'
        t = len(body) * 8 / 300
        s.tx(esc[:len(esc) // 2], dt + t / 2)
        s.tx(esc[len(esc) // 2:], dt + t)
        s.ready = s.nw.vm.now + dt + t
        def end():
            s.state = 'cmd'
            s.say('OK' if good else 'ERROR', 0.0)
            s.v21 = s.v21 or None
        s.nw.at(dt + t, end)

    def quiet(s):
        s.v21 = None

    def highspeed(s, rate, data, done):  # rate in units of 100 bit/s
        train = 0.25 if rate in (72, 96) else 0.95
        ok = {'v': False}
        s.v21 = None
        t0 = s.nw.vm.now
        def start():
            ok['v'] = s.state == 'frm' and s.rate == rate and s.armed <= t0 + s.arm
            s.log.append((round(t0, 3), 'LINE', f'{rate}00 signal, receiver {"armed %+.0f ms" % ((s.armed - t0) * 1000) if s.state == "frm" else s.state} -> {"ok" if ok["v"] else "MISSED"}'))
            if ok['v']:
                s.state = 'data'
                s.tx(b'\r\nCONNECT\r\n')
        s.nw.at(train, start)
        n = 32
        per = n * 8 / (rate * 100)
        def blk(i):
            if ok['v'] and s.state == 'data':
                s.cb(data[i:i + n].replace(b'\x10', b'\x10\x10'))
            if i + n < len(data):
                s.nw.at(per, lambda: blk(i + n))
            else:
                s.nw.at(per, end)
        def end():
            if ok['v'] and s.state == 'data':
                s.state = 'cmd'
                s.cb(b'\x10\x03\r\nNO CARRIER\r\n')
            done()
        s.nw.at(train + 0.02, lambda: blk(0))


class Caller:
    """T.30 transmitter.  pages = list of encoded byte strings"""

    def __init__(s, nw, modem, pages, rate=96, fine=False, ident='+1 555 0100', noisy=0, drop_mcf=0, badframes=0, hangup_page=None, eom=False, twod=None, breaks=None):
        s.nw, s.m, s.pages, s.rate, s.fine, s.ident, s.noisy, s.drop, s.badframes = nw, modem, pages, rate, fine, ident, noisy, drop_mcf, badframes
        # twod: the pages again, MR coded, used if the receiver offers it
        s.i = 0
        s.state = 'dis'
        s.over = False
        s.done = None
        s.tok = None
        s.tries = 0
        s.hang = hangup_page
        modem.caller = s
        s.events = []
        s.eom = eom
        s.breaks = list(breaks or [])
        s.twod = twod

    def t0(s):
        pass

    def later(s, dt, f):
        s.nw.at(dt, lambda: None if s.over else f())

    def burst(s, fs):
        if s.badframes and len(fs):
            s.badframes -= 1
            s.m.frames([(f, False) for f in fs])
        else:
            s.m.frames([(f, True) for f in fs])
        return 1.0 + sum(len(f) + 4 for f in fs) * 8 / 300

    def expect(s, st, resend):
        s.state = st
        tok = s.tok = object()
        def to():
            if s.tok is tok and not s.over:
                s.tries += 1
                if s.tries >= 3:
                    s.over = True
                    s.done = 'gave up in ' + st
                    s.dcn()
                else:
                    resend()
        s.nw.at(3.0, to)

    def dcn(s):
        s.m.frames([(bytes([255, 0x13, 0xFB]), True)])

    def heard(s, fs):
        s.tok = None
        f = fs[-1][2] & 0xfe
        s.events.append(f)
        if s.over:
            return
        if f == 0x80:  # DIS
            s.dis = fs[-1]
            assert s.dis[4] & 2, 'DIS lacks receive bit'
            if not s.dis[4] & 4 and s.rate > 48:
                s.rate = 48
            s.mr = bool(s.twod and s.dis[4] & 128)
            s.sending = s.twod if s.mr else s.pages
            if s.state in ('dis', 'dcs', 'eom'):
                s.tries = 0
                s.later(0.1, s.dcs)
        elif f == 0x84 and s.state == 'cfr':
            s.tries = 0
            s.later(0.1, s.page)
        elif f == 0x44 and s.state == 'cfr':
            s.rate = {96: 72, 72: 48, 48: 24, 24: 24}[s.rate]
            s.tries = 0
            s.later(0.1, s.dcs)
        elif f == 0x8C and s.state == 'mcf':
            if s.drop:
                s.drop -= 1
                return s.expect('mcf', s.post)
            s.tries = 0
            s.i += 1
            if s.i >= len(s.pages):
                s.done = 'complete'
                s.later(0.1, s.dcn)
                return
            if s.eom:
                s.state = 'eom'
                s.i_eom = s.i
                return
            s.later(0.1, s.page)
        elif f == 0x4C and s.state == 'mcf':
            s.later(0.1, s.dcs)

    def dcs(s):
        idb = bytes(rev(ord(c)) for c in s.ident.rjust(20)[::-1])
        r = {96: 4, 72: 12, 48: 8, 24: 0}[s.rate]
        t = s.burst([bytes([255, 3, 0x43]) + idb, bytes([255, 0x13, 0x83, 0, r | (64 if s.fine else 0) | (128 if s.mr else 0), 0x70])])
        n = int(s.rate * 100 * 1.5 / 8)
        tcf = bytes(n)
        if s.noisy:
            s.noisy -= 1
            tcf = b''.join(b'\x00' * 37 + b'\xa5' for _ in range(n // 38))
        s.later(t + 0.075, lambda: s.m.highspeed(s.rate, tcf, lambda: s.expect('cfr', s.dcs)))

    def page(s):
        d = s.sending[s.i]
        if s.hang == s.i:
            def cut():
                s.over = True
                s.done = 'cut off'
            return s.m.highspeed(s.rate, d[:len(d) // 2], cut)
        part = s.breaks.pop(0) if s.breaks and s.breaks[0][0] == s.i else None  # breaks: [(page, share)]: the signal is lost there, the sender does not notice
        # or the modem goes on with rubbish
        if part and len(part) > 2:
            d = d[:int(len(d) * part[1])] + b'\xff' * int(len(d) * (1 - part[1]))
            part = None
        if part:
            return s.m.highspeed(s.rate, d[:int(len(d) * part[1])], lambda: s.later(len(d) * (1 - part[1]) * 8 / (s.rate * 100) + .075, s.post))
        s.m.highspeed(s.rate, d, lambda: s.later(0.075, s.post))

    def post(s):
        last = s.i == len(s.pages) - 1
        t = s.burst([bytes([255, 0x13, 0x2F if last else 0x8F if s.eom else 0x4F])])
        s.nw.at(t, lambda: s.expect('mcf', s.post))
