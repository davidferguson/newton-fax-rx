"""python3 bench_rom.py [ring] : the real ../bench.py, over a virtual serial port in real time, with Fax Rx on the emulated 110"""
import dsp, pty, subprocess, tty
from dsp import *
sys.path.insert(0, H + '/../../app/emulator')
from newton110 import *
signal.alarm(400)
ring = 'ring' in sys.argv
e = booted()
e.l.em_speed(4)
e.l.em_own()
m, sl = pty.openpty()
tty.setraw(m)
tty.setraw(sl)
os.set_blocking(m, False)
buf = C.create_string_buffer(65536)
p = subprocess.Popen([sys.executable, H + '/../bench.py', '--wait', '50', os.ttyname(sl)] + ['--ring'] * ring, stderr=subprocess.STDOUT)
time.sleep(.5)
q = b''
nxt = 0
t0 = time.monotonic()
e0 = e.t
late = 0
down = [(.5, 1), (.62, 0)]
x = 122 if ring else 40
while p.poll() is None:
    now = time.monotonic() - t0
    late = max(late, now - (e.t - e0))
    if e.t - e0 > now:
        time.sleep(.0005)
        continue
    e.run(.001)
    n = e.l.em_tx(buf)
    if n:
        os.write(m, buf.raw[:n])
    try:
        q += os.read(m, 4096)
    except BlockingIOError:
        pass
    while q and e.t >= nxt and e.l.em_rx(q[0]) == 0:
        q = q[1:]
        nxt = max(nxt + 10 / 19200, e.t - .002)
    if down and e.t - e0 > down[0][0]:
        e.l.em_down(75, 239 - x) if down.pop(0)[1] else e.l.em_up()
print(f'emulator at most {late * 1000:.0f} ms behind real time', flush=True)
e.run(3)
e.shot('../../fax-tester/tests/bench' + ('-ring' if ring else ''))
ring or (e.l.em_speed(12), e.tap(80, 106), e.run(25), e.shot('../../fax-tester/tests/testpage'))
sys.exit(p.returncode)
