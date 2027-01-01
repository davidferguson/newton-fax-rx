# Fax tester

Sends faxes to a Newton running Fax Rx, to test it. There are two ways of doing this:

- **[bench.py](bench.py)** needs only a serial cable. The Mac pretends to be the modem, the phone line and the other fax machine
- **[faxsend.py](faxsend.py)** sends a real fax, from an Apple USB Modem (MA034) to the modem connected to the Newton

There are also two programs to check the modems first:

- **[modemcheck.py](modemcheck.py)** asks a serial modem whether it can receive faxes in the way Fax Rx needs
- **linetest** checks that the Apple USB Modem works

None of it needs a kernel extension, or to be run as root.

## With only a serial cable

Use [the same cable as the loader](../loader/#the-cable). Start the program, then tap **Answer now** in Fax Rx.

`python3 bench.py /dev/cu.usbserial-XXXX`

Options:

- `--pages N`: how many pages to send
- `--rate 96|72|48|24`: the speed, in hundreds of bits per second
- `--fine`: fine resolution
- `--2d`: two-dimensional compression
- `--ring`: ring first. Tap **Wait for ring** instead
- `-v`: show every byte from the Newton

The output includes lines such as `receiver armed -25 ms`. This is how long before the signal started the Newton was ready for it, so a negative number is good. Real modems have a delay of their own, so a positive number here will probably mean a failed call.

## With an Apple USB Modem

The Apple USB Modem isn't really a modem. It has no AT commands, and is only a phone line interface and a sound card, with the computer expected to do everything else. So `softfax.c` is a fax modem written in software (V.21, V.27ter and V.29, sending only), and `ma034.c` is the driver, using libusb.

1. Install the libraries and build:
   * `brew install libusb pkgconf`
   * `make`
2. Check the modem, with nothing plugged into its phone socket. It should end with `OK`:
   * `./linetest`
3. Check the Newton's modem, by connecting it to the Mac:
   * `python3 modemcheck.py --answer /dev/cu.usbserial-XXXX`
4. Connect the two modems together as described below
5. Send a page, then tap **Answer now** in Fax Rx:
   * `python3 faxsend.py --rate 24`
6. If that works, try it at full speed, then with your own pages:
   * `python3 faxsend.py --2d letter.pdf photo.png`

Each file is one page, and only the first page of a PDF is sent. Run `python3 faxsend.py --help` for all of the options. Some useful ones:

- `--record call.wav`: save the sound of the call
- `--break 2,0.3,500`: go silent for half a second, 30% of the way through page 2. This tests that the Newton asks for the page again
- `--gap 250`: pause for longer before each page than the standard allows. If this fixes a failing call, the Newton isn't ready in time
- `--check`: convert the pages and save them, without sending anything

macOS sees the modem as a sound device, and `faxsend.py` takes it over. Unplug the modem and plug it back in to return it to macOS.

## Connecting two modems

Two modems joined by a phone cable won't work by themselves. A phone line carries a current, and without one the Apple USB Modem can't hear anything. It needs at least 10 mA.

To provide it, cut **one** of the two middle wires of a phone cable, and connect a power supply and a resistor in series with the cut:

```
modem ---------------------------------- modem
modem ---- [ 27 V ] ---- [ 510 ohm ] ---- modem
```

This is what was used for the real calls: a bench power supply at 27 V limited to 40 mA, with a 180 ohm and a 330 ohm resistor in series. That gave 28 mA. It doesn't matter which of the two wires is cut, or which way round the supply goes. Three 9 V batteries in series should also work, but this hasn't been tried.

**Never connect this cable to a real phone line or a phone socket.** Label it, so that nobody does so later.

There's no ringing with this setup, so use **Answer now**. `faxsend.py` shows the current once both modems have picked up.

The phone ports on a broadband router may also work, with `--dial` to call one from the other. This hasn't been tried. `python3 faxsend.py --line` picks up for four seconds, and says whether there's a current and a dial tone, without dialling.

## Results on real hardware

With a MessagePad 110, a Global Village TelePort Gold II, and an Apple USB Modem on an M3 Mac:

| Call | Result |
|---|---|
| 1 page, 2400 bps | Received first time |
| 1 page, 9600 bps | Received first time, in 26 seconds |
| 2 pages, 2-D, 9600 bps, Fax Rx 4 | Page 2 was cut off, but accepted. Fixed in Fax Rx 5 |
| 2 pages, 2-D, 9600 bps, Fax Rx 5 | Received first time |
| 2 pages, 2-D, interrupted for half a second | Page 2 was asked for again and resent at 7200 bps. Received in full |

In the third call, the sound from the Mac had slipped by about 2 ms. The driver has since been made more robust, and it hasn't happened again, but the cause was never proven. `faxsend.py` reports any sound that goes missing.
