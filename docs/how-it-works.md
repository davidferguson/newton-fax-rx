# How it works

This describes how Fax Rx works, and what was found out about Newton OS 1.2 along the way. Addresses are offsets into the MessagePad 110 v1.2 ROM.

## Why the 110 can't receive

Sending a fax on the 110 is a print job. The fax slip picks a print driver (`TFaxDriver`, 13C128), which uses the Fax Tool (79F00-7D300) to run the call, which in turn uses the "Class One Modem" tool (43800-47C30) to talk to the modem.

The Fax Tool never asks the modem to receive a page, and refuses with error -16006 if it is asked to. The modem tool underneath does contain code to receive (46E60), but it's never used, and there was no practical way to get at it from NewtonScript.

The MessagePad 130 has a receiver in its ROM, but that relies on parts of Newton OS 2 that aren't in 1.2. Moving it across wasn't practical.

## What Fax Rx does instead

It opens the serial port as a plain endpoint (`protoEndpoint`, at 19200 bps), and does everything above that itself:

1. It sets up the modem using Class 1 commands (`AT+FCLASS=1`). In Class 1 the modem only deals with the signals, and the computer runs the call
2. It answers, and runs the receiving side of T.30, the protocol that two fax machines use to agree on a speed and confirm each page
3. It stores the compressed page as it arrives, in pieces of about 1 KB
4. It only decompresses a page when it's viewed

It tells the caller that it supports only what it can receive, so the caller falls back to that.

### Timing

After some messages, the receiver has to be ready for the next signal within a fraction of a second, which is hard for NewtonScript on a 20 MHz processor. So Fax Rx:

- works out the next command while a message is still arriving
- checks the message itself (`frame.c`), and if it's undamaged, sends the command without waiting for the modem to say so
- before a page, sends the command at the first byte from the modem, and not after the whole reply

On the real 110 this makes it ready about 25 ms before the line test, and 37 ms before each page.

### Pages that break off

If the signal is lost, the modem ends the page in just the same way as if it had finished. The difference is that a whole page ends with six end-of-line codes. `whole.c` looks for these. If they're missing, Fax Rx waits for the sender to finish, then asks for the page again, up to twice. If it never gets a whole one it keeps the longest, and marks it as incomplete.

### Native code

The first version decompressed pages in NewtonScript, and took minutes for each one. `decode.c` does the same in about 3 KB of ARM code, in a few seconds.

Newton OS 1.2 can run native code from a package, using this frame with `call f with (...)`:

`{class: 'BinCFunction, code: <binary>, numArgs: n, offset: 0}`

- `numArgs` must be the third slot, as it's read by position. The others are looked up by name
- `r0` is the receiver. `r1` to `r3`, and then the stack, are the arguments. Each is a pointer to a pointer to a Ref
- An object's data starts at Ref - 1 + 12. If bit 5 of its first word is set, the object has moved, and word 2 is its new Ref
- The processor is an ARM610, which is ARMv3: no 16-bit loads, no long multiplies, and no BX. `build.py` uses Apple's clang, and rejects any instruction that the 110 doesn't have

## Newton OS 1.2 quirks

These only showed up on the real ROM, in the emulator.

| What the ROM does | What happened |
|---|---|
| An input spec that's present at `Instantiate` posts a receive that never completes | No reply from the modem ever arrived |
| A receive buffer of 4096 bytes is refused (-10007). 3072 is fine | Fell back to 256 bytes, and lost data |
| `Abort` never returns if it's called from a tap handler | Stop froze the app |
| Bytes that arrive together with the end of a 512 byte block don't trigger `partialScript` | About 1 page in 34 was never confirmed |
| `protoFloater` views don't get taps by default | Zoom did nothing |
| Closing the port reports error -16005 | An error was shown after a good call |

## Files

- `app/src/FaxRx.ns`: the app, in NewtonScript
- `app/src/decode.c`, `frame.c`, `whole.c`: the native code, described above
- `app/tools/build.py`: builds the package, using a small NewtonScript compiler (`nsc.py`). It stops if the app uses a function that Newton OS 1.2 doesn't have, or with the wrong number of arguments. The list of these is in `rom110_api.json`, which was extracted from the ROM
- `app/tests/`: a NewtonScript interpreter (`nsvm.py`), a simulated Newton (`newton.py`), and a simulated modem and caller (`fax.py`). `run.py` has the tests. `trace.py` prints everything said during one call
- `app/emulator/`: runs the app on the real ROM. `calls.py` has the tests, and `draw.py` times how long a page takes to appear

`leibniz.patch` fixes three things in the emulator: how memory faults are reported, memory permissions for parts of a page, and the serial port's clock. Without the first two packages don't load properly, and without the third the serial port runs at about 1/11 of its speed.
