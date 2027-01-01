#!/usr/bin/env python3
"""Test Fax Rx on a real Newton with only a serial cable: this Mac plays the modem, the phone line and the fax machine.

    python3 bench.py [--rate 96] [--2d] [--fine] [--pages N] [--ring] [-v] /dev/cu.usbserial-XXXX

Start this, then tap "Answer now" in Fax Rx (with --ring: "Wait for ring"). The port runs at 19200 bps, as Fax Rx sets it."""
import argparse, heapq, itertools, os, sys, termios, time
H = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(H, '..', 'app', 'tests'), os.path.join(H, '..', 'loader')]
from fax import Modem, Caller, mh_encode
from newtload import Port
from mr import mr_encode
from faxsend import testpage


class Clock:
    """real time for the simulated modem"""

    def __init__(s):
        s.q = []
        s.c = itertools.count()
        s.vm = s
        s.z = time.monotonic()

    @property
    def now(s):
        return time.monotonic() - s.z

    def at(s, dt, f):
        heapq.heappush(s.q, (s.now + dt, next(s.c), f))


def main():
    if {'-h', '--help'} & set(sys.argv[1:]):
        sys.exit(print(__doc__))
    a = argparse.ArgumentParser(usage=__doc__, add_help=False)
    a.add_argument('port')
    a.add_argument('--rate', type=int, default=96)
    a.add_argument('--pages', type=int, default=1)
    a.add_argument('--wait', type=int, default=180)
    for x in ('--2d', '--fine', '--ring', '-v'):
        a.add_argument(x, action='store_true')
    o = a.parse_args()
    p = Port(o.port, termios.B19200)
    n = Clock()
    m = Modem(n)
    m.attach(p.write)
    page = testpage(o.fine)
    two = mr_encode(page, 4 if o.fine else 2) if vars(o)['2d'] else None
    c = Caller(n, m, [mh_encode(page)] * o.pages, rate=o.rate, fine=o.fine, twod=two and [two] * o.pages)
    print('Ready. Tap', '"Wait for ring"' if o.ring else '"Answer now"', 'in Fax Rx.', flush=True)
    shown = 0
    heard = False
    ring = 0
    while n.now < o.wait and not (c.over or c.done):
        b = p.read(min(.002, max(0, n.q[0][0] - n.now)) if n.q else .002)
        if b:
            if not heard:
                print('The Newton is talking.', flush=True)
                heard = True
            if o.v:
                print(f'{n.now:8.3f} N> {b!r}')
            m.rx(b)
        while n.q and n.q[0][0] <= n.now:
            heapq.heappop(n.q)[2]()
        if o.ring and heard and not c.events and m.state == 'cmd' and m.log and n.now - m.log[-1][0] > 3 and n.now > ring:
            m.say('RING')
            ring = n.now + 6
        for l in m.log[shown:]:
            print(f'{l[0]:8.2f} {"Newton" if l[1] == ">" else "modem " if l[1] == "<" else "line  "} {l[2]}', flush=True)
        shown = len(m.log)
    end = n.now + 2
    while n.now < end:
        m.rx(p.read(.01))
        while n.q and n.q[0][0] <= n.now:
            heapq.heappop(n.q)[2]()
    if two and c.done:
        print(f'Two-dimensional coding {"used" if c.mr else "NOT offered by the Newton"}: {len(c.sending[0])} bytes a page, one-dimensional {len(c.pages[0])}')
    print('Result:', c.done or ('nothing came from the Newton: check the cable' if not heard else 'not finished in time'))
    return 0 if c.done == 'complete' else 1


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit('\nStopped.')
