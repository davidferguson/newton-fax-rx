"""newtload.py against a scripted Newton on a virtual serial port. Needs no ROM and no hardware.

    python3 test_newtload.py"""
import os
import pty
import struct
import sys
import tempfile
import threading
import time
import tty
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import newtload
from newtload import LA, LD, LR, LT, Gone, Link, Port, command, crc, frame, install


def package(size=1000, version=b'0', fill=None):
    """something with a good enough header to be sent"""
    body = fill or bytes(i * 7 & 255 for i in range(size))
    return b'package' + version + bytes(20) + struct.pack('>I', size) + body[32:size]


class Newton(threading.Thread):
    """the other end of the cable: does what the Connection app on a 1.x Newton does"""

    def __init__(self, fd, results=(), hurt=(), drop=(), repeat=False, leave_after=None, silent_after=None, name='Tester'):
        super().__init__(daemon=True)
        self.link = Link(self, lambda *a: None)
        self.fd = fd
        self.results = list(results)        # error codes for the packages, 0 when they run out
        self.hurt = set(hurt)               # numbers of the incoming data blocks to treat as damaged
        self.drop = set(drop)               # numbers of the incoming data blocks whose acknowledgement gets lost
        self.repeat = repeat                # send each message twice, as if our acknowledgement got lost
        self.leave_after = leave_after      # disconnect after this many blocks
        self.silent_after = silent_after    # stop answering after this many blocks
        self.name_ = name
        self.packages = []
        self.sizes = []
        self.blocks = 0
        self.last = None
        self.seq = 1
        self.stop = False
        self.problem = None

    # the two methods Link needs from a port
    def read(self, wait):
        end = time.monotonic() + wait
        while time.monotonic() < end and not self.stop:
            try:
                return os.read(self.fd, 4096)
            except BlockingIOError:
                time.sleep(.0005)
        return b''

    def write(self, b):
        while b:
            try:
                b = b[os.write(self.fd, b):]
            except BlockingIOError:
                time.sleep(.0005)

    def say(self, info):
        for _ in range(2 if self.repeat else 1):
            self.write(frame(bytes([LT, self.seq]), info))
        self.seq = self.seq + 1 & 255

    def data(self):
        """the next new block of data, acknowledged"""
        while not self.stop:
            f = self.link.frames(.2)
            if not f or f[0] != LT:
                continue
            seq = f[1][0]
            self.blocks += 1
            if self.leave_after is not None and self.blocks > self.leave_after:
                self.write(frame(bytes([LD, 1, 1, 255])))
                raise EOFError
            if self.silent_after is not None and self.blocks > self.silent_after:
                while not self.stop:                            # the bytes still go down the cable
                    self.read(.1)
                raise EOFError
            if self.blocks in self.hurt:
                continue
            if self.blocks not in self.drop:
                self.write(frame(bytes([LA, seq, 1])))
            if seq == self.last:
                continue
            if self.last is not None and seq != (self.last + 1 & 255):
                self.problem = f'block {seq} came after {self.last}'
            self.last = seq
            return f[2]
        raise EOFError

    def message(self):
        m = self.data()
        size = struct.unpack('>I', m[12:16])[0]
        assert m[:8] == b'newtdock', m[:16]
        name = m[8:12]
        m = m[16:]
        padded = size + 3 & ~3
        while len(m) < padded:
            b = self.data()
            self.sizes.append(len(b))
            m += b
        return name, m[:size]

    def run(self):
        try:
            self.write(b'\0\xffrubbish\x16\x10')            # line noise before the first frame
            while not self.stop:
                self.write(frame(bytes([LR, 2, 1, 6, 1, 0, 0, 0, 0, 255, 2, 1, 2, 3, 1, 1, 4, 2, 64, 0, 8, 1, 3])))
                f = self.link.frames(.5)
                if f and f[0] == LR:
                    break
            self.write(frame(bytes([LA, 0, 1])))
            self.say(command(b'rtdk', struct.pack('>I', 1)))
            assert self.message()[0] == b'dock'
            self.say(command(b'name', struct.pack('>I', 0) + (self.name_ + '\0').encode('utf-16-be')))
            assert self.message()[0] == b'stim'
            self.say(command(b'dres', struct.pack('>i', 0)))
            while True:
                name, d = self.message()
                if name == b'disc':
                    self.write(frame(bytes([LD, 1, 1, 255])))
                    return
                assert name == b'lpkg', name
                self.packages.append(d)
                self.say(command(b'dres', struct.pack('>i', self.results.pop(0) if self.results else 0)))
        except EOFError:
            pass
        except Exception as e:
            self.problem = repr(e)


class Loader(unittest.TestCase):
    def load(self, *packages, names=None, **newton):
        master, slave = pty.openpty()
        tty.setraw(master)
        tty.setraw(slave)
        os.set_blocking(master, False)
        said = []
        n = self.newton = Newton(master, **newton)
        port = None
        with tempfile.TemporaryDirectory() as d:
            files = [os.path.join(d, f'{i}.pkg') for i in range(len(packages))]
            for f, p in zip(files, packages):
                with open(f, 'wb') as x:
                    x.write(p)
            try:
                port = Port(os.ttyname(slave))
                n.start()
                install(port, files, say=lambda *x: said.append(' '.join(x)))
            finally:
                n.stop = True
                n.join(2) if n.ident else None
                for fd in (master, slave, *([port.fd] if port else [])):
                    os.close(fd)
        self.assertIsNone(n.problem)
        return '\n'.join(said)

    def refuses(self, text, *packages, **newton):
        with self.assertRaises(Gone) as e:
            self.load(*packages, **newton)
        self.assertIn(text, str(e.exception))

    # --- normal use
    def test_one_package(self):
        p = package()
        said = self.load(p)
        self.assertEqual(self.newton.packages, [p])
        self.assertIn('Newton of Tester', said)
        self.assertIn('Done.', said)

    def test_several_packages(self):
        ps = [package(n) for n in (300, 1000, 5000)]
        self.load(*ps)
        self.assertEqual(self.newton.packages, ps)

    def test_the_real_package(self):
        with open(os.path.join(HERE, '..', '..', 'app', 'build', 'FaxRx.pkg'), 'rb') as f:
            p = f.read()
        self.load(p)
        self.assertEqual(self.newton.packages, [p])

    # --- sizes
    def test_every_padding(self):
        for n in range(256 * 3 - 2, 256 * 3 + 3):
            p = package(n)
            self.load(p)
            self.assertEqual(self.newton.packages, [p], n)
            self.assertTrue(all(x % 4 == 0 and x <= 256 for x in self.newton.sizes), self.newton.sizes)

    def test_block_numbers_wrap(self):
        p = package(256 * 300)
        self.load(p)
        self.assertEqual(self.newton.packages, [p])

    def test_bytes_that_need_escaping(self):
        p = package(2000, fill=b'\x10' * 1000 + b'\x10\x03\x16\x10\x02' * 200)
        self.load(p)
        self.assertEqual(self.newton.packages, [p])

    # --- a bad cable
    def test_damaged_blocks_are_sent_again(self):
        p = package(2000)
        self.load(p, hurt=(1, 3, 6))
        self.assertEqual(self.newton.packages, [p])

    def test_lost_acknowledgements(self):
        p = package(2000)
        self.load(p, drop=(2, 4, 7))
        self.assertEqual(self.newton.packages, [p])

    def test_messages_that_arrive_twice(self):
        ps = [package(300), package(400)]
        self.load(*ps, repeat=True)
        self.assertEqual(self.newton.packages, ps)

    # --- the Newton says no
    def test_already_installed(self):
        self.refuses('already on the Newton', package(), results=[-10410])

    def test_not_enough_memory(self):
        self.refuses('not enough free memory', package(), results=[-48210])

    def test_any_other_error(self):
        self.refuses('error -10401', package(), results=[-10401])

    def test_stops_at_the_first_refusal(self):
        self.refuses('already on the Newton', package(300), package(400), results=[-10410])
        self.assertEqual(len(self.newton.packages), 1)

    def test_newton_disconnects(self):
        self.refuses('ended the connection', package(5000), leave_after=8)

    def test_newton_goes_silent(self):
        self.addCleanup(setattr, newtload.time, 'monotonic', time.monotonic)
        real = time.monotonic
        newtload.time.monotonic = lambda: real() * 20           # 20 tries of a second each, in a hurry
        self.refuses('stopped answering', package(5000), silent_after=8)

    # --- files that must not be sent
    def test_not_a_package(self):
        self.refuses('not a Newton package', b'hello' * 100)

    def test_empty_file(self):
        self.refuses('not a Newton package', b'')

    def test_os2_package(self):
        self.refuses('Newton OS 2', package(version=b'1'))

    def test_truncated_package(self):
        self.refuses('damaged', package()[:-1])

    def test_one_bad_file_stops_everything(self):
        self.refuses('not a Newton package', package(), b'hello' * 100)
        self.assertEqual(self.newton.packages, [])


class Framing(unittest.TestCase):
    def test_crc(self):
        self.assertEqual(crc(b'123456789'), 0xBB3D)            # the published check value for CRC-16/ARC

    def test_frame(self):
        self.assertEqual(frame(b'\x05\x10', b'')[:8], b'\x16\x10\x02\x02\x05\x10\x10\x10')

    def test_no_such_port(self):
        with self.assertRaises(OSError):
            Port('/dev/cu.no-such-port')


if __name__ == '__main__':
    unittest.main()
