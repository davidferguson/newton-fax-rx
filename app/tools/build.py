#!/usr/bin/env python3
import os, sys, struct, subprocess, tempfile
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)
import nsc, t4
from nsc import *


def arm(name):
    """compiles src/NAME.c with Apple's clang and returns its code, entry point first"""
    with tempfile.TemporaryDirectory() as t:
        subprocess.run(['/usr/bin/clang', '--target=armebv4-none-eabi', '-O2', '-Wall', '-Wno-unused-parameter', '-ffreestanding', '-fno-builtin', '-fno-unroll-loops', '-fno-jump-tables', 
                        '-fno-asynchronous-unwind-tables', '-mno-unaligned-access', '-c', f'{here}/../src/{name}.c', '-o', t + '/d.o'], check=True)
        o = open(t + '/d.o', 'rb').read()
    w = lambda a: struct.unpack_from('>I', o, a)[0]
    h = lambda a: struct.unpack_from('>H', o, a)[0]
    S = [struct.unpack_from('>10I', o, w(32) + 40 * i) for i in range(h(48))]
    names = S[h(50)][4]
    S = {o[names + x[0]:].split(b'\0')[0].decode(): x for x in S}
    code = b''
    for n, x in S.items():
        if x[1] in (4, 9) and n.startswith(('.rel.text', '.rela.text')):
            raise SystemExit(f'{name}.c: {n}: code is not self-contained')
        if x[2] & 2 and x[5] and n != '.text.entry' and not n.startswith('.ARM'):
            raise SystemExit(f'decode.c: unexpected section {n}')
    x = S['.text.entry']
    code = o[x[4]:x[4] + x[5]]
    for i in range(0, len(code), 4):  # the 110's ARM610 is ARMv3
        v = int.from_bytes(code[i:i + 4], 'big')
        if v & 0x0e000090 == 0x90 and v & 0x60 or v & 0x0f8000f0 == 0x00800090 or v & 0x0fffffd0 == 0x012fff10:
            raise SystemExit(f'{name}.c: {v:08x} at {i:x} is not an ARMv3 instruction')
        if v & 0x0c000000 == 0x04000000 and v >> 28 < 15 and v >> 16 & 15 != 13 and (not v >> 24 & 1 or v >> 21 & 1):
            raise SystemExit(f'{name}.c: {v:08x} at {i:x} moves its pointer, see KEEP')
    return code


def tables(c):
    b = lambda n, d, cls = 'tbl': c.consts.__setitem__(Sym(n), NSBin(d, Sym(cls)))
    b('kTables', t4.table(t4.WHITE, 9) + t4.table(t4.BLACK, 6) + t4.table(t4.BLACK, 9, '0000'))
    b('kState0', bytes(80))
    b('kState2', bytes(80 + 2 * 216))
    b('kNoData', b'')
    for n, f, args in (('kDecode', 'decode', 4), ('kFrame', 'frame', 1), ('kWhole', 'whole', 2)):
        code = arm(f)
        print(f'{f}.c: {len(code)} bytes of ARM code')
        c.consts[Sym(n)] = Frame([('class', Sym('BinCFunction')), ('code', NSBin(code, Sym('code'))), ('numArgs', args), ('offset', 0)])  # the ROM (1C3228) takes numArgs by position, the third slot
    b('kZeros', bytes(256))
    c.consts[Sym('kTail')] = Arr(list(b'NO CARRIER\r\n'[::-1]))


def icon():
    art = '''................................
.....####################.......
.....#..................#.......
.....#..##############..#.......
.....#..................#.......
.....#..##########......#.......
.....#..................#.......
.....#..##############..#.......
.....#..................#.......
..############################..
..#..........................#..
..#..####..................#.#..
..#..####......###########...#..
..#............###########...#..
..#..#.#.#.....###########...#..
..#..#.#.#...................#..
..############################..
.....#..................#.......
.....#........##........#.......
.....#........##........#.......
.....#......######......#.......
.....#.......####.......#.......
.....#........##........#.......
.....####################.......'''.split()
    d = b''.join(int(''.join('1' if x == '#' else '0' for x in l), 2).to_bytes(4, 'big') for l in art)
    return Frame([('bits', NSBin(struct.pack('>IHHHHHH', 0, 4, 0, 0, 0, len(art), 32) + d, Sym('bits'))), 
                  ('bounds', Frame([('left', 0), ('top', 0), ('right', 32), ('bottom', len(art))]))])


def build(src, out):
    c = Compiler()
    tables(c)
    k = c.program(open(src, encoding='utf-8').read())
    g = lambda n: k[Sym(n)]
    part = Frame([('app', Sym(g('kAppSymbol'))), ('text', g('kAppName')), ('icon', icon()), ('theForm', g('kTheForm'))])
    pkg = nsc.package(g('kPackageName').t, 5, '2026', part)
    open(out, 'wb').write(pkg)
    # lint: messages must exist in the app or in the 1.2 ROM with that many arguments
    slots = {}
    def walk(v, seen=set()):
        if isinstance(v, (Frame, Arr, Func)):
            if id(v) in seen:
                return
            seen.add(id(v))
            if isinstance(v, Frame):
                for n, x in v.slots.items():
                    if isinstance(x, Func):
                        slots.setdefault(n.lower(), set()).add(len(x.args))
                    walk(x)
            elif isinstance(v, Arr):
                [walk(x) for x in v.items]
            else:
                [walk(x) for x in v.lits]
    walk(part)
    bad = 0
    for n, na in sorted(c.sent):
        ok = na in slots.get(n.lower(), ()) or na in nsc.API['methods'].get(n.lower(), ())
        if not ok:
            print('UNKNOWN MESSAGE', n, na, slots.get(n.lower()), nsc.API['methods'].get(n.lower()))
            bad += 1
    print(f'{out}: {len(pkg)} bytes, {c.nfunc} functions; free variables: {" ".join(sorted(c.freevars, key=str.lower))}')
    return bad


if __name__ == '__main__':
    r = os.path.dirname(here)
    sys.exit(1 if build(r + '/src/FaxRx.ns', r + '/build/FaxRx.pkg') else 0)
