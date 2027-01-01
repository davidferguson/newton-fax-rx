#!/usr/bin/env python3
"""Ask a modem on a serial port whether it can do what Fax Rx needs. Nothing is dialled and the phone jack may be empty.

    python3 modemcheck.py [--answer] PORT

--answer also makes it pick up as a fax machine would and shows what it says for 40 s. The phone jack may be empty."""
import os, re, sys, termios, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'loader'))
from newtload import Port
ASK = (('ATI0', 'model code'), ('ATI3', 'firmware'), ('ATI4', 'description'), ('AT+FCLASS=?', 'fax classes'), ('AT+FCLASS=1', 'class 1 on'), ('AT+FRM=?', 'fax receive speeds'), ('AT+FTM=?', 'fax send speeds'), ('AT+FRH=?', 'frame receive'), ('AT+FCLASS=0', 'class 1 off'))


def ask(p, c, wait=3):
    while p.read(.05):
        pass
    p.write(c.encode() + b'\r')
    b = b''
    end = time.monotonic() + wait
    while time.monotonic() < end and not re.search(rb'(OK|ERROR)\r\n$', b):
        b += p.read(.05)
    return [l for l in re.sub(rb'[^\x20-\x7e\r\n]', b'?', b).decode().replace('\r', '\n').split('\n') if l.strip() and l.strip() != c]


def answer(p):
    print('Picking up (ATA). What the modem says, with times:')
    ask(p, 'AT+FCLASS=1')
    p.write(b'ATA\r')
    t = time.monotonic()
    b = b''
    said = good = False
    while time.monotonic() - t < 40:
        d = p.read(.02)
        if d:
            b += d
            continue
        if b:
            print(f'  {time.monotonic() - t:6.2f} s  {b!r}', flush=True)
            said = said or b'CONNECT' in b
            b = b''
        if said:
            break
    if said:  # one frame, to see it sent: DIS
        p.write(bytes((255, 19, 128, 0, 206, 112, 16, 3)))
        t = time.monotonic()
        print('  sent a test frame')
        b = b''
        while time.monotonic() - t < 5:
            b += p.read(.05)
        print(f'  answer: {b!r}')
        good = b'OK' in b
    else:
        print('  It never said CONNECT.')
    p.write(b'\x18')
    time.sleep(.5)
    ask(p, 'ATH')
    ask(p, 'AT+FCLASS=0')
    return good


def main(port, pick=False):
    for speed in (19200, 9600, 2400):
        p = Port(os.path.expanduser(port), getattr(termios, f'B{speed}'))
        for c in ('AT', 'AT', 'ATE0Q0V1'):
            r = ask(p, c, 1.5)
        if 'OK' in r:
            break
        if r:
            print(f'{speed} bps: unclear reply {r}')
        os.close(p.fd)
    else:
        print('No answer at 19200, 9600 or 2400 bps: check the power, the cable and the port.')
        return 1
    print(f'The modem answers at {speed} bps.')
    got = {}
    for c, what in ASK:
        r = ask(p, c)
        got[c] = r
        print(f'  {what:20} {c:13} {" / ".join(r) or "no reply"}')
    ok = got['AT+FCLASS=1'][-1:] == ['OK']
    sp = {int(x) for x in re.findall(r'\d+', ' '.join(got['AT+FRM=?']))} if ok else set()
    if speed != 19200:
        print('Fax Rx talks at 19200 bps, and this modem did not answer there.')
        ok = False
    if not ok or not sp & {24, 48, 72, 96}:
        print('NOT USABLE for receiving with Fax Rx.')
        return 1
    if pick and not answer(p):
        print('NOT WORKING: it lists fax speeds but did not answer as a fax machine. Check its power supply first.')
        return 1
    print('USABLE: it can receive faxes at', ', '.join(str(x * 100) for x in sorted(sp & {24, 48, 72, 96})), 'bps.')
    return 0


if __name__ == '__main__':
    a = sys.argv[1:]
    pick = '--answer' in a
    a = [x for x in a if x != '--answer']
    if len(a) != 1 or '-h' in a:
        sys.exit(__doc__)
    try:
        sys.exit(main(a[0], pick))
    except (OSError, termios.error) as e:
        sys.exit(f'Serial port: {e.args[-1]}')
