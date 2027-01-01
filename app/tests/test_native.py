"""The three C functions that run as ARM code on the Newton, compiled for the Mac and called directly.

    python3 test_native.py"""
import ctypes
import os
import random
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from fax import fcs, mh_encode
from mr import mr_encode, picture, want

END = b'\x10\x03\r\n'           # how the modem marks the end of a frame
RTC_LENGTH = 12                 # bytes that hold the six end-of-line codes at the end of a page


def escape(data):
    return data.replace(b'\x10', b'\x10\x10')


def page(seed, lines=120):
    r = random.Random(seed)
    rows = []
    for _ in range(lines):
        edges = sorted(r.sample(range(1, 1727), 2 * r.randint(0, 30)))
        rows.append(list(zip(edges[::2], edges[1::2])))
    return rows


class Native(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as d:
            lib = os.path.join(d, 'native.dylib')
            sources = [os.path.join(HERE, '..', 'src', f'{n}.c') for n in ('decode', 'frame', 'whole')]
            subprocess.run(['clang', '-O1', '-DHOST', '-shared', '-o', lib, *sources], check=True)
            cls.lib = ctypes.CDLL(lib)


class Frames(Native):
    """frame.c: 0 = more to come, 1 = complete, 2 = complete and undamaged"""

    def frame(self, data):
        return self.lib.host_frame(data, len(data))

    def test_good_frame(self):
        body = bytes([255, 0x13, 0x2F])
        self.assertEqual(self.frame(escape(body + fcs(body)) + END), 2)

    def test_damaged_frame(self):
        body = bytes([255, 0x13, 0x2F])
        self.assertEqual(self.frame(escape(body + fcs(body, good=False)) + END), 1)

    def test_every_single_bit_error_is_noticed(self):
        body = bytes([255, 0x13, 0x83, 0, 0x44, 0x70])
        whole = body + fcs(body)
        for bit in range(len(whole) * 8):
            hurt = bytearray(whole)
            hurt[bit // 8] ^= 1 << bit % 8
            self.assertEqual(self.frame(escape(bytes(hurt)) + END), 1, bit)

    def test_every_byte_value_survives_escaping(self):
        for v in range(256):
            body = bytes([255, 0x13, 0x83, v, v])
            self.assertEqual(self.frame(escape(body + fcs(body)) + END), 2, v)

    def test_incomplete_frame(self):
        body = bytes([255, 0x13, 0x83, 16, 3, 0x70])     # holds the two end bytes as data
        whole = escape(body + fcs(body)) + END
        for n in range(len(whole)):
            self.assertEqual(self.frame(whole[:n]), 0, n)

    def test_escaped_end_mark_is_data(self):
        self.assertEqual(self.frame(bytes([255, 0x13, 0x83, 0, 0, 16, 16, 3, 13, 10])), 0)

    def test_empty(self):
        self.assertEqual(self.frame(b''), 0)
        self.assertEqual(self.frame(END), 1)


class Whole(Native):
    """whole.c: does the page end the way a whole page must?"""

    def whole(self, before, rest):
        return self.lib.host_whole(before, len(before), rest, len(rest))

    def encodings(self):
        for seed in range(6):
            rows = page(seed)
            yield mh_encode(rows)
            yield mr_encode(rows, 2)
            yield mr_encode(rows, 4)
            yield mh_encode(rows, fill=96)              # fill bits before each end-of-line code

    def test_whole_pages(self):
        for data in self.encodings():
            self.assertEqual(self.whole(b'', escape(data)), 1)

    def test_broken_off_pages(self):
        r = random.Random(1)
        for data in self.encodings():
            for _ in range(50):
                part = data[:r.randrange(len(data) - RTC_LENGTH)]
                self.assertEqual(self.whole(b'', escape(part)), 0)

    def test_end_split_between_two_chunks(self):
        data = escape(mh_encode(page(3)))
        for k in range(1, 40):
            self.assertEqual(self.whole(data[:-k], data[-k:]), 1, k)

    def test_nothing_received(self):
        self.assertEqual(self.whole(b'', b''), 0)

    def test_zeros_and_ones_are_not_an_end(self):
        self.assertEqual(self.whole(b'', bytes(500)), 0)
        self.assertEqual(self.whole(b'', b'\xff' * 500), 0)

    def test_stops_at_the_modems_end_mark(self):
        rtc = mh_encode([])
        self.assertEqual(self.whole(b'', rtc), 1)
        self.assertEqual(self.whole(b'', b'\x10\x03' + rtc), 0)


class Decoder(unittest.TestCase):
    """decode.c, two-dimensional pages: mr.py checks ordinary pages, this checks the extremes"""

    VIEWS = ((3, 2, 0, 0), (1, 0, 640, 130), (1, 0, 0, 0), (1, 0, 1264, 0))

    def check(self, rows, data=None):
        for k in (1, 2, 4):
            for view in self.VIEWS:
                for chunk in (1024, 1):
                    got = picture(rows, *view, data=data or mr_encode(rows, k), chunk=chunk)[0]
                    self.assertEqual(got, want(rows, *view), (k, view, chunk))

    def test_blank_page(self):
        self.check([[]] * 300)

    def test_black_page(self):
        self.check([[(0, 1728)]] * 300)

    def test_first_and_last_dot(self):
        self.check([[(0, 1), (1727, 1728)]] * 300)

    def test_alternate_dots(self):
        self.check([[(x, x + 1) for x in range(y % 2, 1728, 2)] for y in range(60)])

    def test_every_run_length(self):
        self.check([[(0, n)] for n in range(1, 1729, 7)])

    def test_one_line(self):
        self.check([[(100, 200)]])

    def test_rubbish_ends(self):
        r = random.Random(2)
        for n in (0, 1, 2, 3, 100, 5000):
            for _ in range(20):
                picture([[]], 3, 2, 0, 0, data=bytes(r.randrange(256) for _ in range(n)))


if __name__ == '__main__':
    unittest.main()
