# App

Fax Rx, the app that runs on the Newton. The built package is [build/FaxRx.pkg](build/FaxRx.pkg), and [the main README](../README.md#installation) has how to install it.

- `src`: the source code, in NewtonScript and C
- `tools`: the compiler. Run `python3 tools/build.py` to build the package
- `tests`: tests on a simulated Newton
- `emulator`: tests on the real ROM, in an emulator

See [how it works](../docs/how-it-works.md) for a description of each file.

## Versions

- **5**: notices pages that break off, and asks for them again
- **4**: two-dimensional compression
- **3**: quicker replies to the modem, and page numbers
- **2**: pages are drawn in seconds, not minutes
- **1**: first version
