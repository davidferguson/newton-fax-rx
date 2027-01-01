"""python3 dial.py : our tone dialling, read back by spandsp's detector, then a whole call after dialling"""
import ctypes as C, sys, tempfile, os
from dsp import *
D = C.CDLL(os.environ.get('HOMEBREW_PREFIX', '/opt/homebrew') + '/lib/libspandsp.dylib')
D.dtmf_rx_init.restype = C.c_void_p
D.dtmf_rx_init.argtypes = [C.c_void_p] * 3
D.dtmf_rx.argtypes = [C.c_void_p, C.c_void_p, C.c_int]
D.dtmf_rx_get.argtypes = [C.c_void_p, C.c_char_p, C.c_int]
n = '1234567890*#5566'
f = sender([rows(5, 150)], 24)
S.fax_dial(f, n.encode(), 2000)
d = D.dtmf_rx_init(None, None, None)
rx = (C.c_int16 * 160)()
tx = (C.c_int16 * 160)()
for _ in range(50 * 8):
    S.fax_audio(f, rx, tx, 160)
    D.dtmf_rx(d, tx, 160)
b = C.create_string_buffer(64)
D.dtmf_rx_get(d, b, 63)
ok = b.value.decode() == n
print('PASS' if ok else 'FAIL', 'digits', b.value.decode())
t = tempfile.mktemp('.tif')
f = sender([rows(5, 150)], 24, wait=60)
S.fax_dial(f, b'**2', 2000)
q = C.c_void_p(P.peer_fax(t.encode(), 7))
ln = Line(6, 0, echo=.3)
k = 0
while not S.fax_result(f) and k < 200 * 100:
    ln.step(f, q)
    k += 1
ok2 = S.fax_result(f) == 1
print('PASS' if ok2 else 'FAIL', 'call after dialling')
P.peer_close(q)
if os.path.exists(t):
    os.remove(t)
sys.exit(not (ok and ok2))
