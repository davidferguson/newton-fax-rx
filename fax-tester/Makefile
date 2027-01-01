# make            the fax sender and the modem check (needs: brew install libusb pkgconf)
# make testlibs   what the tests need as well (needs: brew install spandsp libtiff)
# make hwloop     a test that uses the real Apple USB Modem

PREFIX ?= $(shell brew --prefix)
CFLAGS ?= -O2 -Wall

USB_CFLAGS = $(shell pkg-config --cflags libusb-1.0)
USB_LIBS = $(shell pkg-config --libs libusb-1.0)
DSP_CFLAGS = -I$(PREFIX)/include
DSP_LIBS = -L$(PREFIX)/lib -lspandsp -ltiff

.PHONY: all testlibs hwloop clean

all: linetest libfaxmodem.dylib

testlibs: tests/libpeer.dylib tests/libsoftfax.dylib

hwloop: tests/hwloop

linetest: linetest.c ma034.c ma034.h
	$(CC) $(CFLAGS) $(USB_CFLAGS) linetest.c ma034.c -o $@ $(USB_LIBS)

libfaxmodem.dylib: softfax.c softfax.h ma034.c ma034.h
	$(CC) $(CFLAGS) $(USB_CFLAGS) -shared softfax.c ma034.c -o $@ $(USB_LIBS)

tests/libpeer.dylib: tests/peer.c
	$(CC) $(CFLAGS) $(DSP_CFLAGS) -shared tests/peer.c -o $@ $(DSP_LIBS)

tests/libsoftfax.dylib: softfax.c softfax.h
	$(CC) $(CFLAGS) -shared softfax.c -o $@

tests/hwloop: tests/hwloop.c tests/peer.c ma034.c softfax.c
	$(CC) $(CFLAGS) $(USB_CFLAGS) $(DSP_CFLAGS) $^ -o $@ $(USB_LIBS) $(DSP_LIBS)

clean:
	rm -rf linetest libfaxmodem.dylib tests/libpeer.dylib tests/libsoftfax.dylib tests/hwloop *.dSYM tests/*.dSYM
