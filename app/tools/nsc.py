#!/usr/bin/env python3
"""nsc - a small NewtonScript compiler + package writer for Newton OS 1.x.

Emits 'CodeBlock functions in the exact layout used by the MessagePad 110 (1.2) ROM
and a "package0" file.  Every global function call is checked (name + argument count)
against tools/rom110_api.json, which was extracted from the 1.2 ROM.

Source file = a list of   constant name := <expr>;   definitions; the package is built
from the constants kAppSymbol, kAppName, kPackageName and kTheForm.
"""
import re, struct, sys, json, os


class NSError(Exception):
    pass


# ---------------------------------------------------------------- object model
class Sym(str):
    """NewtonScript symbol (case-insensitive identity, case-preserving)"""

    def __eq__(s, o):
        return isinstance(o, Sym) and s.lower() == o.lower()

    def __ne__(s, o):
        return not s == o

    def __hash__(s):
        return hash(('sym', s.lower()))


class Char(int):
    pass


class Magic(int):
    pass


class NSBin:
    def __init__(s, data, cls):
        s.data = bytearray(data)
        s.cls = cls


class NSStr:
    def __init__(s, t):
        s.t = t


class Arr:
    def __init__(s, items, cls=Sym('Array')):
        s.items = items
        s.cls = cls


class Frame:
    def __init__(s, slots=()):
        s.slots = {}
        [s.set(k, v) for k, v in slots]

    def set(s, k, v):
        s.slots[Sym(k)] = v

    def get(s, k, d=None):
        return s.slots.get(Sym(k), d)


class Func:
    def __init__(s, code, lits, args, locs, name=''):
        s.code, s.lits, s.args, s.locs, s.name = code, lits, args, locs, name


# ---------------------------------------------------------------- lexer
TOK = re.compile(r'''
 (?P<ws>\s+|//[^\n]*|/\*.*?\*/)
|(?P<real>\d+\.\d+) |(?P<hex>0x[0-9a-fA-F]+) |(?P<int>\d+)
|(?P<str>"(?:\\.|[^"\\])*")
|(?P<chr>\$(?:\\[0-9a-fA-F]{2}|\\.|.))
|(?P<qsym>\|[^|]*\|)
|(?P<id>[A-Za-z_][A-Za-z0-9_]*)
|(?P<op>:=|:\?|<>|<=|>=|<<|>>|&&|[-+*/=<>&.,;:(){}\[\]'@])''', re.X | re.S)
KW = set('begin end if then else while do for to by loop break return try onexception func local nil true '
         'not and or mod div inherited exists constant repeat until self call with foreach in'.split())


def lex(src):
    pos = 0
    out = []
    line = 1
    while pos < len(src):
        m = TOK.match(src, pos)
        if not m:
            raise NSError(f'line {line}: bad character {src[pos]!r}')
        k = m.lastgroup
        t = m.group()
        if k != 'ws':
            if k == 'id' and t.lower() in KW:
                k, t = 'kw', t.lower()
            if k == 'qsym':
                k, t = 'id', t[1:-1]
            out.append((k, t, line))
        line += t.count('\n') if k in ('ws', 'str') else 0
        pos = m.end()
    return out + [('eof', '', line)]


ESC = {'n': '\r', 't': '\t', '\\': '\\', '"': '"'}  # Newton newline is CR


def unesc(t):
    return re.sub(r'\\(.)', lambda m: ESC.get(m.group(1), m.group(1)), t)


# ---------------------------------------------------------------- parser -> tuples
class P:
    def __init__(s, toks):
        s.t = toks
        s.i = 0

    def pk(s, n=0):
        return s.t[min(s.i + n, len(s.t) - 1)]

    def nx(s):
        s.i += 1
        return s.t[s.i - 1]

    def isv(s, *v):
        k = s.pk()
        return k[0] in ('op', 'kw') and k[1] in v

    def ac(s, *v):
        if s.isv(*v):
            return s.nx()[1]

    def ex(s, v):
        if not s.isv(v):
            raise NSError(f"line {s.pk()[2]}: expected '{v}', got '{s.pk()[1]}'")
        return s.nx()

    def ident(s):
        k = s.nx()
        if k[0] != 'id':
            raise NSError(f"line {k[2]}: expected identifier, got '{k[1]}'")
        return k[1]

    def seq(s, *stop):
        r = []
        while not s.isv(*stop):
            if s.ac(';'):
                continue
            r.append(s.expr())
            if not s.isv(*stop):
                s.ex(';')
        return ('seq', r)

    def expr(s):
        k, v, ln = s.pk()
        if k == 'kw':
            if v == 'begin':
                s.nx()
                r = s.seq('end')
                s.ex('end')
                return r
            if v == 'if':
                s.nx()
                c = s.expr()
                s.ex('then')
                a = s.expr()
                b = None
                if s.isv(';') and s.pk(1)[:2] == ('kw', 'else'):
                    s.nx()
                if s.ac('else'):
                    b = s.expr()
                return ('if', c, a, b)
            if v == 'while':
                s.nx()
                c = s.expr()
                s.ex('do')
                return ('while', c, s.expr())
            if v == 'loop':
                s.nx()
                return ('loop', s.expr())
            if v == 'repeat':
                s.nx()
                b = s.seq('until')
                s.ex('until')
                return ('repeat', b, s.expr())
            if v == 'for':
                s.nx()
                n = s.ident()
                s.ex(':=')
                a = s.expr()
                s.ex('to')
                b = s.expr()
                c = s.expr() if s.ac('by') else ('const', 1)
                s.ex('do')
                return ('for', n, a, b, c, s.expr())
            if v == 'break':
                s.nx()
                return ('break',)
            if v == 'return':
                s.nx()
                return ('return', None if s.isv(';', 'end', 'else', 'until') else s.expr())
            if v == 'local':
                s.nx()
                r = []
                while True:
                    n = s.ident()
                    r.append((n, s.expr() if s.ac(':=') else None))
                    if not s.ac(','):
                        return ('local', r)
            if v == 'try':
                s.nx()
                b = s.seq('onexception')
                hs = []
                while s.ac('onexception'):
                    n = s.ident()
                    s.ex('do')
                    hs.append((Sym(n), s.expr()))
                    if s.isv(';') and s.pk(1)[:2] == ('kw', 'onexception'):
                        s.nx()
                return ('try', b, hs)
        l = s.lor()
        if s.ac(':='):
            if l[0] not in ('var', 'path', 'aref'):
                raise NSError(f'line {ln}: bad assignment target')
            return ('set', l, s.expr())
        return l

    def lor(s):
        l = s.land_()
        while s.isv('and', 'or'):
            o = s.nx()[1]
            l = (o, l, s.land_())
        return l

    def land_(s):
        if s.ac('not'):
            return ('not', s.land_())
        l = s.cat()
        while s.isv('<', '<=', '>', '>=', '=', '<>'):
            o = s.nx()[1]
            l = ('bin', o, l, s.cat())
        return l

    def cat(s):
        l = s.add()
        parts = [l]
        while s.isv('&', '&&'):
            if s.nx()[1] == '&&':
                parts.append(('const', NSStr(' ')))
            parts.append(s.add())
        return ('strcat', parts) if len(parts) > 1 else l

    def add(s):
        l = s.mul()
        while s.isv('+', '-'):
            o = s.nx()[1]
            l = ('bin', o, l, s.mul())
        return l

    def mul(s):
        l = s.shf()
        while s.isv('*', '/', 'div', 'mod'):
            o = s.nx()[1]
            l = ('bin', o, l, s.shf())
        return l

    def shf(s):
        l = s.un()
        while s.isv('<<', '>>'):
            o = s.nx()[1]
            l = ('bin', o, l, s.un())
        return l

    def un(s):
        if s.ac('-'):
            e = s.un()
            return ('const', -e[1]) if e[0] == 'const' and type(e[1]) is int else ('bin', '-', ('const', 0), e)
        return s.post(s.prim())

    def args(s, close=')'):
        r = []
        while not s.isv(close):
            r.append(s.expr())
            if not s.ac(','):
                break
        s.ex(close)
        return r

    def post(s, e):
        while True:
            if s.ac('.'):
                if s.ac('('):
                    p = s.expr()
                    s.ex(')')
                    e = ('path', e, p)
                else:
                    e = ('path', e, ('const', Sym(s.ident())))
            elif s.isv('[') :
                s.nx()
                i = s.expr()
                s.ex(']')
                e = ('aref', e, i)
            elif s.isv(':', ':?') and s.pk(1)[0] == 'id' and s.pk(2)[1] == '(':
                o = s.nx()[1]
                n = s.ident()
                s.ex('(')
                e = ('send', e, Sym(n), s.args(), o == ':?')
            elif s.ac('exists'):
                e = ('exists', e)
            else:
                return e

    def prim(s):
        k, v, ln = s.nx()
        if k == 'int':
            return ('const', int(v))
        if k == 'hex':
            return ('const', int(v, 16))
        if k == 'str':
            return ('const', NSStr(unesc(v[1:-1])))
        if k == 'chr':
            b = v[1:]
            if re.fullmatch(r'\\[0-9a-fA-F]{2}', b):
                return ('const', Char(int(b[1:], 16)))
            return ('const', Char(ord(ESC.get(b[1], b[1]) if b[0] == '\\' else b)))
        if k == 'op':
            if v == '(':
                e = s.seq(')')
                s.ex(')')
                return e if len(e[1]) != 1 else e[1][0]
            if v == "'":
                if s.isv('{', '['):
                    return ('quoted', s.prim())
                return ('const', Sym(s.nx()[1]))
            if v == '@':
                return ('const', Magic(int(s.nx()[1])))
            if v == '[':
                c = Sym('Array')
                if s.pk()[0] == 'id' and s.pk(1)[1] == ':' and s.pk(2)[1] != '(' and s.pk(3)[1] != '(':
                    c = Sym(s.nx()[1])
                    s.nx()
                return ('array', c, s.args(']'))
            if v == '{':
                r = []
                while not s.isv('}'):
                    n = s.nx()[1]
                    s.ex(':')
                    r.append((Sym(n), s.expr()))
                    if not s.ac(','):
                        break
                s.ex('}')
                return ('frame', r)
            if v in (':', ':?'):
                n = s.ident()
                s.ex('(')
                return ('send', ('self',), Sym(n), s.args(), v == ':?')
        if k == 'kw':
            if v == 'nil':
                return ('const', None)
            if v == 'true':
                return ('const', True)
            if v == 'self':
                return ('self',)
            if v == 'func':
                s.ex('(')
                a = []
                while not s.isv(')'):
                    a.append(s.ident())
                    if not s.ac(','):
                        break
                s.ex(')')
                return ('func', a, s.expr(), ln)
            if v == 'inherited':
                o = s.nx()[1]
                n = s.ident()
                s.ex('(')
                return ('inherited', Sym(n), s.args(), o == ':?')
            if v == 'call':
                f = s.expr()
                s.ex('with')
                s.ex('(')
                return ('invoke', f, s.args())
            if v in ('begin', 'if', 'mod'):
                s.i -= 1
                return s.expr()
        if k == 'id':
            if s.isv('('):
                s.nx()
                return ('call', Sym(v), s.args(), ln)
            return ('var', Sym(v))
        raise NSError(f"line {ln}: unexpected '{v}'")


# ---------------------------------------------------------------- code generator
FREQ = {'+': 0, '-': 1, 'aref': 2, 'setaref': 3, '=': 4, 'not': 5, '<>': 6, '*': 7, '/': 8, 'div': 9, 
        '<': 10, '>': 11, '>=': 12, '<=': 13}
FREQF = {'band': (14, 2), 'bor': (15, 2), 'bnot': (16, 1), 'length': (18, 1), 'clone': (19, 1), 'setclass': (20, 2), 
         'addarrayslot': (21, 2), 'stringer': (22, 1), 'haspath': (23, 2), 'classof': (24, 1)}
API = json.load(open(os.path.join(os.path.dirname(__file__), 'rom110_api.json')))


class CG:
    def __init__(s, comp, args, parent):
        s.c = comp
        s.parent = parent
        s.args = [Sym(a) for a in args]
        s.locs = []
        s.b = bytearray()
        s.lits = []
        s.brk = []

    def slot(s, n):
        a = s.args + s.locs
        return 3 + a.index(n) if n in a else None

    def newloc(s, n):
        n = Sym(n)
        if s.slot(n) is None:
            s.locs.append(n)
        return s.slot(n)

    def lit(s, v):
        for i, x in enumerate(s.lits):
            if x is v or (type(x) is type(v) and isinstance(v, (Sym, Magic)) and x == v):
                return i
        s.lits.append(v)
        return len(s.lits) - 1

    def op(s, a, b=0, wide=False):
        b &= 0xffff
        if b < 7 and not wide:
            s.b.append(a << 3 | b)
        else:
            s.b += bytes([a << 3 | 7, b >> 8, b & 255])

    def jmp(s, a, t=None):
        s.op(a, t or 0, True)
        return len(s.b) - 2

    def fix(s, p):
        s.b[p:p + 2] = struct.pack('>H', len(s.b))

    def const(s, v):
        if v is None:
            s.op(4, 2)
        elif v is True:
            s.op(4, 0x1a)
        elif type(v) is int and -8192 <= v <= 8191:
            s.op(4, v << 2)
        else:
            s.op(3, s.lit(v))

    def scan(s, e):
        """declare locals up front (NewtonScript locals are function-scoped)"""
        if isinstance(e, tuple):
            if e and e[0] == 'func':
                return
            if e and e[0] == 'local':
                [s.newloc(n) for n, _ in e[1]]
            if e and e[0] == 'for':
                s.newloc(e[1])
                s.newloc(e[1] + '|limit')
                s.newloc(e[1] + '|incr')
            for x in e:
                s.scan(x)
        elif isinstance(e, list):
            [s.scan(x) for x in e]

    def ex(s, e, want=True):
        k = e[0]
        pushed = True
        if k == 'const':
            s.const(e[1])
        elif k == 'self':
            s.op(0, 3)
        elif k == 'var':
            i = s.slot(e[1])
            if i is not None:
                s.op(15, i)
            elif e[1] in s.c.consts:
                s.ex(('lit', s.c.consts[e[1]]))
            else:
                s.c.freevars.add(e[1])
                s.op(14, s.lit(e[1]))
        elif k == 'lit':
            s.const(e[1])
        elif k == 'quoted':
            s.const(s.c.fold(e[1]))
        elif k == 'func':
            s.op(3, s.lit(s.c.func(e, s)))
            s.op(0, 4)
        elif k == 'seq':
            if not e[1]:
                s.const(None)
            for i, x in enumerate(e[1]):
                s.ex(x, want and i == len(e[1]) - 1)
            if e[1]:
                return
        elif k == 'local':
            for n, v in e[1]:
                if v is not None:
                    s.ex(v)
                    s.op(20, s.slot(Sym(n)))
            pushed = False
        elif k == 'set':
            t, v = e[1], e[2]
            if t[0] == 'var':
                s.ex(v)
                if want:
                    s.op(0, 1)
                i = s.slot(t[1])
                if i is not None:
                    s.op(20, i)
                else:
                    s.c.assigned.add(t[1])
                    s.op(21, s.lit(t[1]))
                return
            if t[0] == 'path':
                s.ex(t[1])
                s.ex(t[2])
                s.ex(v)
                s.op(19, 1 if want else 0)
                return
            s.ex(t[1])
            s.ex(t[2])
            s.ex(v)
            s.op(24, FREQ['setaref'])
        elif k == 'if':
            s.ex(e[1])
            a = s.jmp(13)
            s.ex(e[2], want)
            if e[3] is None and not want:
                s.fix(a)
                return
            b = s.jmp(11)
            s.fix(a)
            if e[3] is None:
                s.const(None)
            else:
                s.ex(e[3], want)
            s.fix(b)
            return
        elif k in ('and', 'or'):
            s.ex(e[1])
            a = s.jmp(13 if k == 'and' else 12)
            s.ex(e[2])
            b = s.jmp(11)
            s.fix(a)
            s.const(None if k == 'and' else True)
            s.fix(b)
        elif k in ('while', 'loop', 'repeat'):
            s.brk.append([])
            top = len(s.b)
            if k == 'while':
                s.ex(e[1])
                out = s.jmp(13)
                s.ex(e[2], False)
                s.jmp(11, top)
                s.fix(out)
            elif k == 'loop':
                s.ex(e[1], False)
                s.jmp(11, top)
            else:
                s.ex(e[1], False)
                s.ex(e[2])
                s.jmp(13, top)
            [s.fix(p) for p in s.brk.pop()]
            pushed = False
        elif k == 'for':
            i, l, c = (s.slot(Sym(e[1] + x)) for x in ('', '|limit', '|incr'))
            s.ex(e[2])
            s.op(20, i)
            s.ex(e[3])
            s.op(20, l)
            s.ex(e[4])
            s.op(20, c)
            s.brk.append([])
            s.op(15, c)
            s.op(15, i)
            t = s.jmp(11)
            top = len(s.b)
            s.ex(e[5], False)
            s.op(15, c)
            s.op(22, i)
            s.fix(t)
            s.op(15, l)
            s.jmp(23, top)
            [s.fix(p) for p in s.brk.pop()]
            pushed = False
        elif k == 'break':
            s.brk[-1].append(s.jmp(11))
            return
        elif k == 'return':
            s.const(None) if e[1] is None else s.ex(e[1])
            s.op(0, 2)
            return
        elif k == 'not':
            s.ex(e[1])
            s.op(24, FREQ['not'])
        elif k == 'bin':
            s.ex(e[2])
            s.ex(e[3])
            if e[1] in FREQ:
                s.op(24, FREQ[e[1]])
            else:
                s.op(3, s.lit(Sym(e[1])))
                s.op(5, 2)
        elif k == 'strcat':
            [s.ex(x) for x in e[1]]
            s.op(3, s.lit(Sym('Array')))
            s.op(17, len(e[1]))
            s.op(24, 22)
        elif k == 'path':
            s.ex(e[1])
            s.ex(e[2])
            s.op(18, 1)
        elif k == 'aref':
            s.ex(e[1])
            s.ex(e[2])
            s.op(24, FREQ['aref'])
        elif k == 'exists':
            if e[1][0] == 'path':
                s.ex(e[1][1])
                s.ex(e[1][2])
                s.op(24, 23)
            else:
                raise NSError('exists needs a path')
        elif k == 'array':
            [s.ex(x) for x in e[2]]
            s.op(3, s.lit(e[1]))
            s.op(17, len(e[2]))
        elif k == 'frame':
            [s.ex(v) for _, v in e[1]]
            s.op(3, s.lit(('MAP', tuple(n for n, _ in e[1]))))
            s.op(16, len(e[1]))
        elif k == 'send':
            [s.ex(a) for a in e[3]]
            s.ex(e[1])
            s.op(3, s.lit(e[2]))
            s.op(8 if e[4] else 7, len(e[3]))
            s.c.sent.add((e[2], len(e[3])))
        elif k == 'inherited':
            [s.ex(a) for a in e[2]]
            s.op(3, s.lit(e[1]))
            s.op(10 if e[3] else 9, len(e[2]))
        elif k == 'invoke':
            [s.ex(a) for a in e[2]]
            s.ex(e[1])
            s.op(6, len(e[2]))
        elif k == 'call':
            n = e[1].lower()
            na = len(e[2])
            d = API['funcs'].get(n)
            if n in FREQF:
                if FREQF[n][1] != na:
                    raise NSError(f'line {e[3]}: {e[1]} takes {FREQF[n][1]} args')
                [s.ex(a) for a in e[2]]
                s.op(24, FREQF[n][0])
            else:
                if d is None:
                    raise NSError(f"line {e[3]}: '{e[1]}' is not a global function in the 1.2 ROM")
                if d[1] != na:
                    raise NSError(f'line {e[3]}: {e[1]} takes {d[1]} args in the 1.2 ROM, got {na}')
                [s.ex(a) for a in e[2]]
                s.op(3, s.lit(Sym(d[0])))
                s.op(5, na)
        elif k == 'try':
            return s.gentry(e, want)
        else:
            raise NSError('cannot compile ' + k)
        if want and not pushed:
            s.const(None)
        elif not want and pushed:
            s.op(0, 0)

    def gentry(s, e, want):
        ps = []
        for n, _ in e[2]:
            s.op(3, s.lit(n))
            s.op(4, 0, True)
            ps.append(len(s.b) - 2)
        s.op(25, len(e[2]))
        s.ex(e[1], want)
        s.op(0, 7, True)
        outs = [s.jmp(11)]
        for p, (n, h) in zip(ps, e[2]):
            if len(s.b) > 8191:
                raise NSError('function too long for try')
            s.b[p:p + 2] = struct.pack('>H', len(s.b) << 2)
            s.ex(h, want)
            s.op(0, 7, True)
            outs.append(s.jmp(11))
        [s.fix(o) for o in outs]


class Compiler:
    def __init__(s):
        s.consts = {}
        s.freevars = set()
        s.assigned = set()
        s.sent = set()
        s.nfunc = 0

    def func(s, e, parent=None, name=''):
        g = CG(s, e[1], parent)
        g.scan(e[2])
        g.ex(e[2])
        g.op(0, 2)
        s.nfunc += 1
        if len(g.b) > 65535:
            raise NSError('function too long')
        return Func(bytes(g.b), g.lits, g.args, g.locs, name)

    def fold(s, e):
        k = e[0]
        if k in ('const', 'lit'):
            return e[1]
        if k == 'quoted':
            return s.fold(e[1])
        if k == 'var':
            if e[1] in s.consts:
                return s.consts[e[1]]
            raise NSError(f'{e[1]} is not a constant')
        if k == 'array':
            return Arr([s.fold(x) for x in e[2]], e[1])
        if k == 'frame':
            return Frame([(n, s.func(v, name=n) if v[0] == 'func' else s.fold(v)) for n, v in e[1]])
        if k == 'func':
            return s.func(e)
        if k == 'bin' and e[1] in '+-*':
            a, b = s.fold(e[2]), s.fold(e[3])
            return {'+': a + b, '-': a - b, '*': a * b}[e[1]] if type(a) is int else None
        raise NSError('not a constant expression: ' + k)

    def program(s, src):
        p = P(lex(src))
        while p.pk()[0] != 'eof':
            if p.ac(';'):
                continue
            p.ex('constant')
            n = p.ident()
            p.ex(':=')
            s.consts[Sym(n)] = s.fold(p.expr())
            p.ex(';')
        return s.consts


# ---------------------------------------------------------------- package writer
def symhash(n):
    return (sum(ord(c.upper()) for c in n) * 0x9E3779B9) & 0xffffffff


class Pkg:
    """Lays out one NOS part.  8-byte object alignment, as OS 1.x requires."""

    def __init__(s, base):
        s.base = base
        s.buf = bytearray()
        s.memo = {}
        s.maps = {}
        s.keep = []

    def alloc(s, size, flags):
        while len(s.buf) % 8:
            s.buf.append(0xBF)
        o = len(s.buf)
        s.buf += struct.pack('>II', size << 8 | flags, 0) + bytes(size - 8)
        return o

    def ptr(s, o):
        return (s.base + o) | 1

    def w(s, o, v):
        s.buf[o:o + 4] = struct.pack('>I', v & 0xffffffff)

    def binary(s, clsref, data):
        o = s.alloc(12 + len(data), 0x40)
        s.w(o + 8, clsref)
        s.buf[o + 12:o + 12 + len(data)] = data
        return s.ptr(o)

    def symbol(s, n):
        k = ('sym', n.lower())
        if k not in s.memo:
            s.memo[k] = s.binary(0x55552, struct.pack('>I', symhash(n)) + n.encode('mac-roman') + b'\0')
        return s.memo[k]

    def array(s, clsref, n):
        o = s.alloc(12 + 4 * n, 0x41)
        s.w(o + 8, clsref)
        return o

    def map(s, names):
        k = tuple(n.lower() for n in names)
        if k not in s.maps:
            flags = 2 | (4 if '_proto' in k else 0)  # shared | proto, as in ROM
            o = s.array(flags << 2, len(names) + 1)
            s.maps[k] = s.ptr(o)
            s.w(o + 12, 2)
            for i, n in enumerate(names):
                s.w(o + 16 + 4 * i, s.symbol(n))
        return s.maps[k]

    def ref(s, v):
        if v is None:
            return 2
        if v is True:
            return 0x1a
        if isinstance(v, Char):
            return int(v) << 4 | 6
        if isinstance(v, Magic):
            return int(v) << 2 | 3
        if isinstance(v, Sym):
            return s.symbol(v)
        if type(v) is int:
            if not -(1 << 29) <= v < 1 << 29:
                raise NSError('integer out of range')
            return (v << 2) & 0xffffffff
        if isinstance(v, tuple) and v[0] == 'MAP':
            return s.map(v[1])
        if id(v) in s.memo:
            return s.memo[id(v)]
        s.keep.append(v)
        if isinstance(v, NSStr):
            r = s.memo[id(v)] = s.binary(s.symbol('String'), v.t.encode('utf-16-be') + b'\0\0')
            return r
        if isinstance(v, NSBin):
            r = s.memo[id(v)] = s.binary(s.symbol(v.cls), bytes(v.data))
            return r
        if isinstance(v, Arr):
            o = s.array(2, len(v.items))
            s.memo[id(v)] = s.ptr(o)
            s.w(o + 8, s.symbol(v.cls))
            for i, x in enumerate(v.items):
                s.w(o + 12 + 4 * i, s.ref(x))
            return s.ptr(o)
        if isinstance(v, Func):
            av = Frame([('_nextArgFrame', None), ('_parent', None), ('_implementor', None)] + [(a, None) for a in v.args + v.locs])
            lits = Arr(v.lits, Sym('literals')) if v.lits else None
            fr = Frame([('class', Sym('CodeBlock')), ('instructions', NSBin(v.code, Sym('instructions'))), 
                        ('literals', lits), ('argFrame', av), ('numArgs', len(v.args))])
            s.keep.append(fr)
            r = s.memo[id(v)] = s.ref(fr)
            return r
        if isinstance(v, Frame):
            o = s.alloc(12 + 4 * len(v.slots), 0x43)
            s.memo[id(v)] = s.ptr(o)
            s.w(o + 8, s.map(tuple(v.slots)))
            for i, x in enumerate(v.slots.values()):
                s.w(o + 12 + 4 * i, s.ref(x))
            return s.ptr(o)
        raise NSError('cannot store %r' % (v,))


def package(name, version, copyright, partframe):
    nm = name.encode('utf-16-be') + b'\0\0'
    cr = copyright.encode('utf-16-be') + b'\0\0'
    info = b'Built with nsc.py (FaxRx project)'
    var = cr + nm + info
    dirsize = (52 + 32 + len(var) + 7) & ~7
    p = Pkg(dirsize)
    o = p.array(2, 1)
    p.w(o + 12, p.ref(partframe))
    while len(p.buf) % 8:
        p.buf.append(0xBF)
    total = dirsize + len(p.buf)
    hdr = b'package0' + b'xxxx' + struct.pack('>II', 0, version) + struct.pack('>HHHH', 0, len(cr), len(cr), len(nm)) \
        + struct.pack('>IIIIII', total, 0, 0, 0, dirsize, 1)
    assert len(hdr) == 52
    part = struct.pack('>III4sIIHHI', 0, len(p.buf), len(p.buf), b'form', 0, 0x81, len(cr) + len(nm), len(info), 0)
    assert len(part) == 32
    d = hdr + part + var
    return d + bytes(dirsize - len(d)) + bytes(p.buf)
