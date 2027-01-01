# Fax Rx
Receive faxes on an Apple Newton MessagePad running Newton OS 1.x

**This project was written with AI**, directed by me and tested on a real Newton. See [Use of AI](#use-of-ai) for what that means.

---

The early Newtons can send a fax, but they can't receive one. Newton OS 1.2, as found on the MessagePad 110, has everything needed to dial out and send a page, but nothing that will answer a call. Receiving only arrived with Newton OS 2.

**Fax Rx** is an app that adds it. Connect a fax modem to the Newton's serial port, tap **Answer now**, and the fax is received, stored and displayed on the Newton. It is software only, with no modification to the Newton needed.

<img src="docs/images/list.png" alt="The list of received faxes" width="240"> <img src="docs/images/page.png" alt="A received fax" width="240">

_Screenshots from the emulator, running the MessagePad 110's ROM_

This repository has three parts:

- **[app](app/)**: Fax Rx itself, the compiler that builds it, and its tests
- **[loader](loader/)**: a Python program that installs packages on a Newton OS 1.x MessagePad from a modern Mac, in place of Newton Connection
- **[fax-tester](fax-tester/)**: the fax testing tool. It sends faxes to the Newton, either over just a serial cable or as a real call using an Apple USB Modem

## Purpose

The MessagePad 110 has a serial port, and the fax modems it works with can receive as well as send. The only thing missing is the software, and this project provides it.

Testing it needed something to send the faxes, and a way of loading the app onto the Newton from an Apple silicon Mac. That's where the other two parts came from, and they should be useful for other Newton projects too.

## Features

- Receives at 2400, 4800, 7200 and 9600 bps
- Standard and fine resolution, and multiple page faxes
- One-dimensional (MH) and two-dimensional (MR) compression
- Falls back to a slower speed when the line is noisy
- Asks for a page to be sent again if it breaks off part way through
- Keeps what it has if the call drops
- Answers straight away, or waits for the phone to ring
- View pages on the Newton, and tap to zoom in

It does not put faxes in the In Box, print or forward them, or support error correction mode (ECM).

## Status

Tested on a real MessagePad 110 (Newton OS 1.2) with a Global Village TelePort Gold II modem, receiving faxes from an Apple USB Modem. One and two page faxes at up to 9600 bps were received in full, including one that was deliberately interrupted and had to be sent again.

**What has not been tested on real hardware:**

- Any MessagePad other than the 110
- Any modem on the Newton other than the TelePort Gold II
- A fax from anything other than the sender in this repository
- **Wait for ring** with a phone line that actually rings (it does work in the emulator)

If you try any of these, please let me know how it went.

## Installation

You will need:

- A MessagePad with Newton OS 1.x
- A fax modem with a serial port that supports **Class 1**, and its cable
- A Mac with a serial port. A USB serial adapter is fine
- A serial cable between the Mac and the Newton. See [the loader's README](loader/#the-cable) for which one
- Python 3.9 or later. The loader needs nothing else

To install Fax Rx:

1. Clone the repo:
   * `git clone https://github.com/davidferguson/newton-fax-rx.git`
   * `cd newton-fax-rx`
2. Connect the Newton to the Mac with the serial cable, and find the name of the serial port:
   * `ls /dev/cu.*`
3. Start the loader, using the name of your serial port:
   * `python3 loader/newtload.py /dev/cu.usbserial-XXXX app/build/FaxRx.pkg`
4. On the Newton, open **Extras**, tap **Connection**, choose **Serial**, and tap **Connect**
5. Fax Rx will appear in the Extras drawer

**To update from an older version**, remove it first, as the Newton refuses a package it already has. Go to Extras, Prefs, Memory, Remove Software, and choose `FaxRx:DFX`. Faxes you have already received are kept.

## Usage

1. Connect the modem to the Newton and turn it on
2. Open **Fax Rx** from the Extras drawer
3. Tap **Answer now** to answer a call that is already ringing, or **Wait for ring** to have it answer by itself
4. Once the fax has been received, tap it in the list to view it

When viewing a page, tap it to zoom in, and tap again to zoom back out. **Prev** and **Next** move between pages.

If something goes wrong, tap **Log** to see everything that was said to and by the modem, and when. Tap the log for its next page.

You can check whether a modem is suitable by connecting it to the Mac and running `python3 fax-tester/modemcheck.py /dev/cu.usbserial-XXXX`.

## Sending test faxes

See [the fax tester's README](fax-tester/). The quickest way to try Fax Rx doesn't need a modem at all: using the same serial cable as above, the Mac pretends to be the modem, the phone line and the other fax machine.

`python3 fax-tester/bench.py /dev/cu.usbserial-XXXX`

## Known issues

- If the Newton runs out of storage part way through a page, the piece of that page that was already saved isn't shown. The space is freed when the next call is answered. Earlier pages of the same fax are kept.
- A page with damaged lines in the middle, but that ends properly, is accepted without asking for it again.

## Contributing

Help is most welcome, particularly with testing on other Newtons and modems. If you find a bug, please open an issue with:

- the model of Newton, and its Newton OS version
- the modem
- what was sending the fax
- photos of all the pages of the **Log**

For changes to the code:

1. Create a branch for your change
2. Make the change, and add a test that fails without it
3. If you changed anything in `app/src` or `app/tools`, rebuild the package with `python3 app/tools/build.py` and commit the new `FaxRx.pkg` along with it. Increase the version number in `app/tools/build.py` if it is going to be released
4. Run the tests, and say in the pull request which groups ran
5. Say what has been tried on a real Newton, and what hasn't

[How it works](docs/how-it-works.md) explains the design, and has the list of Newton OS 1.2 quirks found along the way. It's worth a read before changing the app.

**Please don't commit Newton ROM images**, or attach them to an issue. They are Apple's copyright. `.gitignore` excludes `*.rom`, but do check.

### Setting up

Building the app needs Apple's command line tools (`xcode-select --install`), and nothing else. For the fax sender and all of the tests:

```bash
brew install libusb pkgconf spandsp libtiff
make -C fax-tester all testlibs
```

### Running the tests

```bash
python3 run_tests.py
```

This runs everything that your Mac has the parts for, and says what was skipped and why. It exits with an error if anything fails. To run only some of it, give the names of the groups, such as `python3 run_tests.py app loader`.

| Group | What it tests | Needs |
|---|---|---|
| `app` | The app's own bytecode, on a simulated Newton with a simulated modem and caller | |
| `loader` | The loader, against a simulated Newton on a virtual serial port | |
| `tester` | The fax tester's options, picture conversion and modem check | |
| `sound` | The fax sender's modem signals, received by [spandsp](https://github.com/freeswitch/spandsp), an independent fax implementation | spandsp, libtiff |
| `rom` | Everything together, with the app running on the real Newton ROM in an emulator | A MessagePad 110 ROM, the emulator |

The first four take about two minutes. The `rom` group takes considerably longer.

To run a single app test: `python3 app/tests/run.py one_page`

### What the tests cover

**Normal use**

- Every speed, both resolutions, both kinds of compression, and faxes of one, two, three and twelve pages
- Answering immediately, and waiting for a ring
- Viewing, zooming, moving between pages, deleting, and the log. Pages are compared with the original dot for dot
- Two faxes stored next to each other, and deleting one of them
- Installing one package or several
- Sending a page at every speed, and tone dialling

**Edge cases**

- _The line:_ noise, lost and damaged messages, a page that breaks off once, twice or every time, and the caller hanging up
- _The modem:_ switched off, no Class 1 support, and no 9600 bps support
- _The Newton:_ storage full, serial overrun, a refused serial buffer, a slow processor, no fax number set, stopping in the middle of a page, and quitting and reopening
- _The pages:_ entirely blank, entirely black, single dots, every length of line, damaged data, and random rubbish
- _The loader:_ damaged blocks, lost replies, repeated messages, every size of final block, packages already installed, no memory, disconnection, and files that are damaged or aren't packages
- _The fax tester:_ invalid options, emergency numbers (which it refuses to dial), missing files, and transparent pictures

**Not covered by automated tests:** real hardware. Before a release, please do these on a real Newton:

1. Install the package with the loader, and open the app
2. `python3 fax-tester/bench.py --pages 2 PORT`, then **Answer now**. Look at both pages
3. The same with `--2d`, with `--fine`, and with `--ring` (tap **Wait for ring** for this one)
4. If you have the modems, a real call with `fax-tester/faxsend.py`

### Emulator tests

The simulated Newton in the `app` tests is quick, but it only behaves the way we think a Newton does. Six serious faults only appeared once the app was run on the real ROM, so please run these tests too if you can. They need:

1. A ROM image from a MessagePad 110. This isn't included, and you'll need to dump it from your own. See [roms](roms/) for where to put it
2. The core of [Leibniz](https://github.com/pablomarx/Leibniz), Steve White's Newton emulator, with some fixes applied:

   ```bash
   git clone https://github.com/pablomarx/Leibniz /tmp/Leibniz
   git -C /tmp/Leibniz checkout b4334f1
   git -C /tmp/Leibniz apply "$PWD/app/emulator/leibniz.patch"
   sh app/emulator/build.sh /tmp/Leibniz
   ```

Then run `python3 run_tests.py rom`.

## Use of AI

**This project was written with AI.** The code, the tests and the documentation, including this README, were written by Claude (Anthropic's AI model), using Claude Code. I decided what it should do, provided the hardware, and ran the tests on the real Newton.

What that means in practice:

- Not every line of the code has been reviewed by a person, so treat it accordingly
- Claims about what works come from tests that were actually run. Where something has only been run in an emulator or a simulation, or not at all, it should say so
- Notes about the inside of the Newton ROM come from disassembling it, not from Apple documentation, and may contain mistakes

AI-assisted contributions are fine, but please say so in the pull request, and only submit what you have tested yourself.

## Thanks

- [Leibniz](https://github.com/pablomarx/Leibniz) by Steve White, the emulator used for testing
- [spandsp](https://github.com/freeswitch/spandsp) by Steve Underwood, the fax machine at the other end of the sender's tests
- [uamodem](https://github.com/rosorio/uamodem) and [D-Modem](https://github.com/D-Modem/D-Modem/pull/75), for how to talk to the Apple USB Modem
- UnixNPI and NewTen, for the sequence of messages used to install a package

## Licence

Fax Rx is Copyright (c) 2027 David Ferguson, and is licensed under the MIT License. Please see [LICENSE](LICENSE) for details.

**The exception is code from Leibniz, which may be under a different licence.** [`app/emulator/leibniz.patch`](app/emulator/leibniz.patch) contains parts of its source code, which is Copyright (c) Steve White, and the MIT License here doesn't cover those. Leibniz didn't state a licence when this was written, so check [its repository](https://github.com/pablomarx/Leibniz) before reusing them. It's only used for the emulator tests, and isn't part of the app, the loader or the fax tester.

This project has no affiliation with Apple. Newton and MessagePad are trademarks of Apple Inc.
