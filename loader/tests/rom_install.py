"""python3 rom_install.py [clean|noisy|bad] [App.pkg] : the real newtload.py, over a virtual serial port, into the 110 ROM's own Connection app (emulated)
WIRE=portA,portB in the environment: through two real serial ports joined by a cable instead; newtload.py on A, the emulated Newton on B"""
import os, pty, random, subprocess, sys, time, tty
H = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, H + '/../../app/emulator')
from newton110 import *
mode = sys.argv[1] if len(sys.argv) > 1 else 'clean'
pk = os.path.abspath(sys.argv[2] if len(sys.argv) > 2 else PK)
R = random.Random(1)
wire = os.environ.get('WIRE')
if wire:
    sys.path.insert(0, H + '/..')
    from newtload import Port
    near, far = wire.split(',')
    farport = Port(far)
    m = farport.fd
else:
    m, sl = pty.openpty()
    tty.setraw(m)
    tty.setraw(sl)
    os.set_blocking(m, False)
    near = os.ttyname(sl)
e = ready()
e.l.em_speed(4)
e.run(12)
e.l.em_own()
buf = C.create_string_buffer(65536)
src = pk
if mode == 'bad':
    src = f'/tmp/bad{os.getpid()}.pkg'
    open(src, 'wb').write(open(pk, 'rb').read()[:-100])
p = subprocess.Popen([sys.executable, H + '/../newtload.py', near, src], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
q = []
nxt = 0
sent = hurt = 0


def go(sec, until=lambda: False):
    global q, nxt, sent, hurt
    end = e.t + sec
    while e.t < end and not until():
        t0 = time.monotonic()
        e.run(.002)
        n = e.l.em_tx(buf)
        if n:
            os.write(m, buf.raw[:n])
        try:
            q += os.read(m, 4096)
        except BlockingIOError:
            pass
        while q and e.t >= nxt:
            b = q.pop(0)
            sent += 1
            if mode == 'noisy' and R.random() < 1 / 6000:
                b ^= 1 << R.randrange(8)
                hurt += 1
            if e.l.em_rx(b):
                print('overrun')
            nxt = max(nxt + 10 / 38400, e.t - .002)


def tap(x, y, after=.6, hold=.12):
    e.l.em_down(y, 239 - x)
    go(hold)
    e.l.em_up()
    go(after)


if mode != 'bad':
    tap(90, 345, 6)
    tap(118, 222, 8)
    tap(48, 155)
    tap(173, 208, 1)
go(400, lambda: p.poll() is not None)
print(p.stdout.read().strip())
print('exit', p.returncode, 'bytes to Newton', sent, 'damaged', hurt, 'emulated time', round(e.t))
if mode == 'bad':
    os.remove(src)
    sys.exit(p.returncode != 1)
go(8)
tap(90, 345, 4)
e.shot('../../loader/tests/loaded-' + mode)
tap(24, 262, 8)
e.shot('../../loader/tests/open-' + mode)
sys.exit(p.returncode)
