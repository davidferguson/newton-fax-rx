# Loader

Installs packages on a Newton OS 1.x MessagePad over a serial cable. It does the job of Newton Connection, but works on a modern Mac, and only needs Python.

## Usage

`python3 newtload.py [-v] PORT App.pkg [More.pkg ...]`

1. Start the loader
2. On the Newton, open **Extras**, tap **Connection**, choose **Serial**, and tap **Connect**

`-v` shows everything that's sent and received.

Only packages for Newton OS 1.x will work. Packages in the newer Newton OS 2 format are refused before anything is sent.

It was tested on a real MessagePad 110, where a 42 KB package took 14 seconds, and against the Connection app in the 110's ROM in an emulator.

## The cable

If the Mac's serial port has a round mini DIN-8 socket (such as a Keyspan USA-28X), use an ordinary Mac serial cable of the crossed kind. Printer cables and the cable that came with the Newton are both this.

If it has a DB9 (DE-9) plug, connect:

| Newton mini DIN-8 | DB9 |
|---|---|
| 3 (TxD-) | 2 (RxD) |
| 5 (RxD-) | 3 (TxD) |
| 4 (GND) and 8 (RxD+) | 5 (GND) |

Leave the other pins unconnected. **The DB9 wiring comes from Apple's documentation, and hasn't been tried.** The mini DIN-8 cable has.

## Errors

- **This package is already on the Newton**: remove it there first, in Extras, Prefs, Memory, Remove Software
- **The Newton stopped answering**: check the cable, and that the Newton hasn't gone to sleep
- **The Newton refused: error -48210**: there isn't enough free memory
