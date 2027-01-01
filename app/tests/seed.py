"""seed.py APPDIR OUT.pkg PAGE.bin : the app with one stored fax already in it
The page is read once before it is stored: in the emulator, a copy interrupted by package page faults comes out damaged."""
import sys, os
A, out, pg = sys.argv[1:4]
sys.path.insert(0, A+'/tools')
import build, nsc
from nsc import *
d = open(pg, 'rb').read().replace(b'\x10', b'\x10\x10')+b'\x10\x03\r\nNO CARRIER\r\n'
t0 = build.tables


def tables(c):
    t0(c)
    c.consts[Sym('kSeed')] = Arr([NSBin(d[i:i+1024], Sym('faxdata')) for i in range(0, len(d), 1024)])


build.tables = tables
s = open(A+'/src/FaxRx.ns').read()
a = "		:OpenSoups();\n"
assert s.count(a) == 1
s = s.replace(a, a+"		if not Query(hs, {type: 'index, indexPath: 'n}):Entry() then begin local i, j; for i := 0 to Length(kSeed) - 1 do begin for j := 0 to Length(kSeed[i]) - 1 by 64 do ExtractByte(kSeed[i], j); ds:Add({k: :KeyOf(1, 0, i), d: Clone(kSeed[i])}) end; hs:Add({n: 1, time: Time(), from: \"seed\", pages: 1, fine: nil, rate: 9600, ok: true, bytes: 0}) end;\n")
src = out+'.ns'
open(src, 'w').write(s)
sys.exit(build.build(src, out))
