"""faxsend.py and modemcheck.py without a modem: options, pictures, and a scripted modem on a virtual serial port.

    python3 test_tools.py"""
import contextlib
import io
import os
import pty
import struct
import subprocess
import sys
import tempfile
import threading
import time
import tty
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(HERE, '..')
sys.path.insert(0, TOOLS)
import faxsend
import modemcheck


def png(path, w, h, dot, alpha=False):
    """dot(x, y) -> grey, or (grey, alpha)"""
    rows = b''
    for y in range(h):
        rows += b'\0' + b''.join(bytes(dot(x, y)) if alpha else bytes([dot(x, y)]) for x in range(w))
    chunk = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 4 if alpha else 0, 0, 0, 0)))
        f.write(chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))


class Options(unittest.TestCase):
    def send(self, *args, cwd=None):
        return subprocess.run([sys.executable, os.path.join(TOOLS, 'faxsend.py'), *args], capture_output=True, text=True, cwd=cwd)

    def test_help(self):
        r = self.send('--help')
        self.assertEqual((r.returncode, r.stderr), (0, ''))
        self.assertIn('--record', r.stdout)

    def test_bad_speed(self):
        for v in ('14400', '9600', '0', 'fast'):
            self.assertEqual(self.send('--rate', v, '--check').returncode, 2, v)

    def test_bad_number(self):
        for v in ('01234 567', '+44', 'abc', '1,2'):
            r = self.send('--dial', v, '--check')
            self.assertEqual(r.returncode, 2, v)
            self.assertIn('--dial takes only', r.stderr)

    def test_emergency_numbers_are_refused(self):
        for v in ('999', '112', '911', '101', '111', '18000'):
            r = self.send('--dial', v, '--check')
            self.assertEqual(r.returncode, 2, v)
            self.assertIn('emergency', r.stderr)

    def test_missing_file(self):
        r = self.send('no-such-file.png', '--check')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('cannot be read as a picture', r.stderr)

    def test_file_that_is_not_a_picture(self):
        r = self.send(os.path.abspath(__file__), '--check')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('cannot be read as a picture', r.stderr)

    def test_check_writes_each_page(self):
        with tempfile.TemporaryDirectory() as d:
            pages = [os.path.abspath(os.path.join(TOOLS, f'testpage{n}.png')) for n in (2, 3)]
            r = self.send('--check', *pages, cwd=d)
            self.assertEqual((r.returncode, r.stderr), (0, ''))
            for n in (1, 2):
                with open(os.path.join(d, f'page{n}.pbm'), 'rb') as f:
                    b = f.read()
                head, size, rest = b.split(b'\n', 2)
                w, h = map(int, size.split())
                self.assertEqual((head, w, len(rest)), (b'P4', 1728, 216 * h))


class Pictures(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = os.path.join(d.name, 'p.png')

    def ink(self, rows):
        return sum(b - a for r in rows for a, b in r)

    def test_page_length(self):
        png(self.path, 1728, 800, lambda x, y: 255)
        self.assertAlmostEqual(len(faxsend.picture(self.path, False)), 383, delta=1)
        self.assertAlmostEqual(len(faxsend.picture(self.path, True)), 766, delta=1)

    def test_small_picture_fills_the_width(self):
        png(self.path, 108, 50, lambda x, y: 0 if x < 54 else 255)
        for r in faxsend.picture(self.path, True):
            self.assertEqual(len(r), 1)
            self.assertEqual(r[0][0], 0)
            self.assertAlmostEqual(r[0][1], 864, delta=16)

    def test_all_white_and_all_black(self):
        png(self.path, 1728, 100, lambda x, y: 255)
        self.assertEqual(self.ink(faxsend.picture(self.path, False)), 0)
        png(self.path, 1728, 100, lambda x, y: 0)
        self.assertTrue(all(r == [(0, 1728)] for r in faxsend.picture(self.path, False)))

    def test_the_right_way_up(self):
        png(self.path, 1728, 200, lambda x, y: 0 if y < 40 else 255)
        rows = faxsend.picture(self.path, False)
        self.assertTrue(rows[0] and not rows[-1])

    def test_thin_lines_are_kept(self):
        png(self.path, 1728, 400, lambda x, y: 0 if y % 50 == 25 else 255)
        rows = faxsend.picture(self.path, False)
        self.assertEqual(sum(1 for r in rows if r), 8)

    def test_clear_areas_are_paper(self):
        png(self.path, 1728, 100, lambda x, y: (0, 255) if x < 400 else (0, 0), alpha=True)
        self.assertTrue(all(r == [(0, 400)] for r in faxsend.picture(self.path, False)))

    def test_runs(self):
        self.assertEqual(faxsend.runs(bytes([1, 1, 0, 1])), [(0, 2), (3, 4)])
        self.assertEqual(faxsend.runs(bytes(8)), [])
        self.assertEqual(faxsend.runs(b''), [])

    def test_built_in_page(self):
        for fine in (False, True):
            page = faxsend.testpage(fine)
            self.assertTrue(all(0 <= a < b <= 1728 for r in page for a, b in r))


class Modem(threading.Thread):
    """a serial modem that answers from a list"""
    GOOD = {'AT': 'OK', 'ATE0Q0V1': 'OK', 'ATI0': '28800\r\nOK', 'ATI3': 'V1.0\r\nOK', 'ATI4': 'ERROR', 'AT+FCLASS=?': '0,1\r\nOK',
            'AT+FCLASS=1': 'OK', 'AT+FRM=?': '3,24,48,72,96\r\nOK', 'AT+FTM=?': '3,24,48\r\nOK', 'AT+FRH=?': '3\r\nOK', 'AT+FCLASS=0': 'OK',
            'ATH': 'OK', 'ATA': 'CONNECT'}

    def __init__(self, fd, echo=True, **change):
        super().__init__(daemon=True)
        self.fd = fd
        self.echo = echo
        self.replies = {**self.GOOD, **{k.replace('_', ''): v for k, v in change.items()}}
        self.stop = False
        self.heard = []

    def run(self):
        line = b''
        answered = False
        while not self.stop:
            try:
                b = os.read(self.fd, 1)
            except BlockingIOError:
                time.sleep(.001)
                continue
            if answered:                                        # a frame, which ends with DLE ETX
                line += b
                if line.endswith(b'\x10\x03'):
                    os.write(self.fd, b'\r\nOK\r\n')
                    answered = False
                    line = b''
                continue
            if b != b'\r':
                line = line + b if b != b'\x18' else b''
                continue
            c = line.decode('latin-1')
            line = b''
            self.heard.append(c)
            if self.echo:
                os.write(self.fd, c.encode('latin-1') + b'\r')
            if c == 'ATE0Q0V1':
                self.echo = False
            r = self.replies.get(c)
            if r:
                os.write(self.fd, b'\r\n' + r.replace('\r\n', '\r\n\r\n', 1).encode() + b'\r\n')
            answered = c == 'ATA' and r == 'CONNECT'


class ModemCheck(unittest.TestCase):
    def check(self, pick=False, replies=None, hurry=1):
        master, slave = pty.openpty()
        tty.setraw(master)
        tty.setraw(slave)
        os.set_blocking(master, False)
        m = self.modem = Modem(master)
        m.replies.update(replies or {})
        m.start()
        real = time.monotonic
        self.addCleanup(setattr, time, 'monotonic', real)
        time.monotonic = lambda: real() * hurry
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                code = modemcheck.main(os.ttyname(slave), pick)
        finally:
            time.monotonic = real
            m.stop = True
            m.join(2)
            os.close(master)
            os.close(slave)
        return code, out.getvalue()

    def test_good_modem(self):
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn('USABLE: it can receive faxes at 2400, 4800, 7200, 9600 bps', out)
        self.assertEqual(self.modem.heard[-1], 'AT+FCLASS=0')       # leaves it as it was

    def test_slow_modem_is_usable(self):
        code, out = self.check(replies={'AT+FRM=?': '3,24,48\r\nOK'})
        self.assertEqual(code, 0, out)
        self.assertIn('2400, 4800 bps', out)

    def test_speeds_fax_rx_cannot_use(self):
        code, out = self.check(replies={'AT+FRM=?': '121,145\r\nOK'})
        self.assertEqual(code, 1)
        self.assertIn('NOT USABLE', out)

    def test_no_class_1(self):
        code, out = self.check(replies={'AT+FCLASS=1': 'ERROR', 'AT+FRM=?': 'ERROR'})
        self.assertEqual(code, 1)
        self.assertIn('NOT USABLE', out)

    def test_modem_is_off(self):
        code, out = self.check(replies={k: None for k in Modem.GOOD}, hurry=10)
        self.assertEqual(code, 1)
        self.assertIn('No answer at 19200, 9600 or 2400', out)

    def test_answers_as_a_fax_machine(self):
        code, out = self.check(pick=True)
        self.assertEqual(code, 0, out)
        self.assertIn('sent a test frame', out)
        self.assertIn('ATH', self.modem.heard)                      # hangs up afterwards

    def test_never_answers(self):
        code, out = self.check(pick=True, replies={'ATA': None}, hurry=10)
        self.assertEqual(code, 1)
        self.assertIn('never said CONNECT', out)
        self.assertIn('NOT WORKING', out)
        self.assertIn('ATH', self.modem.heard)


if __name__ == '__main__':
    unittest.main()
