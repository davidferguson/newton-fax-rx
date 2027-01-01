#!/usr/bin/env python3
"""Run the tests.

    python3 run_tests.py            everything this Mac has the parts for
    python3 run_tests.py app rom    only these groups: app, loader, tester, sound, rom

Groups that need something that is not installed are skipped, and the reason is printed."""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
BREW = os.environ.get('HOMEBREW_PREFIX', '/opt/homebrew')
ROM = os.environ.get('NEWTON_ROM') or os.path.join(HERE, 'roms', 'MessagePad 110 v1.2.rom')

NEEDS = {
    'libtiff': (f'{BREW}/lib/libtiff.dylib', 'brew install libtiff'),
    'spandsp': (f'{BREW}/lib/libspandsp.dylib', 'brew install spandsp'),
    'test libraries': (f'{HERE}/fax-tester/tests/libpeer.dylib', 'make -C fax-tester testlibs'),
    'emulator': (f'{HERE}/app/emulator/libemu.dylib', 'see "Emulator tests" in the README'),
    'ROM': (ROM, 'see roms/README.md'),
}
SOUND = ('spandsp', 'libtiff', 'test libraries')
EMULATOR = ('emulator', 'ROM')
VIEWS = ('view 4', 'ring 4', 'stop 4', 'noisy 4', 'full 4', 'zoom 4', 'scroll 4', 'quit 4', '2d 4', 'fullview 4', 'two 4', 'broken 4')

TESTS = {
    'app': [
        ('app/tests/run.py', ()),
        ('app/tests/test_native.py', ()),
        ('app/tests/mr.py', ('libtiff',)),
    ],
    'loader': [('loader/tests/test_newtload.py', ())],
    'tester': [('fax-tester/tests/test_tools.py', ())],
    'sound': [
        ('fax-tester/tests/dsp.py', SOUND),
        ('fax-tester/tests/dial.py', SOUND),
    ],
    'rom': [
        *((f'app/emulator/calls.py {v}', EMULATOR) for v in VIEWS),
        ('loader/tests/rom_install.py clean', EMULATOR),
        ('loader/tests/rom_install.py noisy', EMULATOR),
        ('loader/tests/rom_install.py bad', EMULATOR),
        ('fax-tester/tests/call_rom.py one:4 two:3 fine:4', EMULATOR + SOUND),
        ('fax-tester/tests/call_rom.py slow:4 v27:4 noisy:2', EMULATOR + SOUND),
        ('fax-tester/tests/call_rom.py broken:3 broken1:3', EMULATOR + SOUND),
        ('fax-tester/tests/bench_rom.py', EMULATOR),
        ('fax-tester/tests/bench_rom.py ring', EMULATOR),
    ],
}


def main():
    groups = sys.argv[1:] or list(TESTS)
    if not set(groups) <= set(TESTS):
        sys.exit(__doc__)
    missing = {n for n, (path, _) in NEEDS.items() if not os.path.exists(path)}
    failed = []
    skipped = set()
    passed = 0
    for group in groups:
        for command, needs in TESTS[group]:
            lacks = missing & set(needs)
            if lacks:
                skipped |= lacks
                print(f'skip  {command}')
                continue
            start = time.time()
            script, *args = command.split()
            r = subprocess.run([sys.executable, os.path.join(HERE, script), *args], capture_output=True, text=True)
            ok = r.returncode == 0
            print(f'{"ok  " if ok else "FAIL"}  {command}  ({time.time() - start:.0f} s)', flush=True)
            if ok:
                passed += 1
            else:
                failed.append(command)
                print('\n'.join('      ' + line for line in (r.stdout + r.stderr).splitlines()[-25:]))
    print(f'\n{passed} passed, {len(failed)} failed')
    for n in sorted(skipped):
        print(f'Some tests were skipped, they need the {n}: {NEEDS[n][1]}')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
