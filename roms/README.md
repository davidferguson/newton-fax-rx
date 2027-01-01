# ROM images

The emulator tests need the ROM from a MessagePad 110 with Newton OS 1.2. It is Apple's copyright, so it is **not included here, and must not be committed**. Everything in this directory except for this file is ignored by git.

Dump the ROM from your own MessagePad, and save it in this directory as:

`MessagePad 110 v1.2.rom`

Alternatively, set the `NEWTON_ROM` environment variable to the path of the file.

The tests tap on fixed places on the screen and watch addresses in the ROM, so they only work with this exact version. To check you have the same one:

- Size: 4,194,304 bytes
- SHA-256: `5fe5d71336fb0480010ac64012dcd5367480d9bbd629b97d06385211992a87e4`
