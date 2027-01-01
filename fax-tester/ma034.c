/* Apple USB Modem line driver, in user space with libusb. No kernel extension, no root.
 * The device is a bare line interface (Motorola SM56 USB chip + Silicon Labs Si3050/Si3018), not an AT modem.
 * Protocol facts: github.com/rosorio/uamodem NOTES.md (BSD-2, tried on hardware) and D-Modem pull request 75.
 *   interface 0  hook switch, notifications     1  line-chip registers     2-4  USB audio     5  firmware
 * update: never touched */
#include "ma034.h"
#include <libusb.h>
#include <pthread.h>
#include <mach/mach.h>
#include <mach/mach_time.h>
#include <mach/thread_policy.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#define RATE 8000
#define NPKT 4 /* 1 ms packets per transfer */
#define NXFER 8
#define EP_INT 0x81
static libusb_device_handle *h;
static struct libusb_transfer *cx[NXFER], *px[NXFER], *ix;
static pthread_t th;
static volatile int run, live;
static int verbose, ifin, ifout, epin, epout, maxin, claimed;
static ma034_audio cb;
static void *cbctx;
static int16_t fifo[4096];
static unsigned fi, fo; /* samples made by the callback, waiting to be sent */
static volatile int jack = -1, rings;
static long nrx, ntx, nbad;
static double offat;

double ma034_now(void) {
    static double t0;
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    double x = t.tv_sec + t.tv_nsec / 1e9;
    if (!t0)
        t0 = x;
    return x - t0;
}
static int ctl(int rt, int rq, int val, int idx, void *d, int n) {
    return libusb_control_transfer(h, rt, rq, val, idx, d, n, 1000);
}
int ma034_cmd(int op, int a, int b) {
    uint8_t c[3] = {op, a, b};
    return ctl(0x21, 0, 0, 1, c, 3) < 0 ? -1 : 0;
}
int ma034_write(int r, int v) {
    return ma034_cmd(0, r, v);
}
int ma034_read(int reg) {
    uint8_t r[8];
    if (ma034_cmd(0x80, reg, 0))
        return -1;
    for (int i = 0; i < 20; i++) {
        usleep(5000);
        int n = ctl(0xa1, 1, 0, 1, r, 8);
        if (n > 0)
            return r[0];
    }
    return -1;
}
static void rx_cb(struct libusb_transfer *x) {
    if (x->status == LIBUSB_TRANSFER_COMPLETED) {
        int16_t in[NPKT * 32], out[NPKT * 32];
        int n = 0;
        for (int i = 0; i < x->num_iso_packets; i++) {
            struct libusb_iso_packet_descriptor *d = &x->iso_packet_desc[i];
            if (d->status != LIBUSB_TRANSFER_COMPLETED) {
                nbad++;
                memset(in + n, 0, RATE / 1000 * 2);
                n += RATE / 1000;
                continue;
            } /* keep time, or the sending side runs dry */
            int k = d->actual_length / 2;
            if (k > 32)
                k = 32;
            memcpy(in + n, x->buffer + i * maxin, k * 2);
            n += k;
        }
        nrx += n;
        if (n && cb) {
            memset(out, 0, sizeof out);
            cb(cbctx, in, out, n);
            for (int i = 0; i < n; i++)
                fifo[fi++ & 4095] = out[i];
        }
    }
    if (run && libusb_submit_transfer(x) == 0)
        return;
    live--;
}
static void fill(struct libusb_transfer *x) {
    int16_t *b = (int16_t *)x->buffer;
    int k = 0;
    for (int i = 0; i < x->num_iso_packets; i++) {
        x->iso_packet_desc[i].length = RATE / 1000 * 2;
        for (int j = 0; j < RATE / 1000; j++) {
            if (fo != fi) {
                b[k++] = fifo[fo++ & 4095];
            } else {
                b[k++] = 0;
                if (nrx > 800)
                    ntx++;
            }
        }
    } /* ntx counts gaps */
    x->length = k * 2;
}
static void tx_cb(struct libusb_transfer *x) {
    if (run) {
        fill(x);
        if (libusb_submit_transfer(x) == 0)
            return;
    }
    live--;
}
static void int_cb(struct libusb_transfer *x) {
    if (x->status == LIBUSB_TRANSFER_COMPLETED && x->actual_length >= 3) {
        uint8_t *b = x->buffer;
        if (b[1] == 0x29)
            jack = (b[2] == 4 || b[2] == 5) ? b[2] : jack;
        if (b[1] == 0x09)
            rings++;
        if (verbose && b[1] != 2) {
            printf("[%7.3f] modem says %02x %02x\n", ma034_now(), b[1], b[2]);
        }
    }
    if (run && libusb_submit_transfer(x) == 0)
        return;
    live--;
}
static void *loop(void *a) {
    struct timeval tv = {0, 50000};
    mach_timebase_info_data_t tb;
    mach_timebase_info(&tb);
    double ms = 1e6 * tb.denom / tb.numer; /* real-time, like an audio program: 1 ms of work every 4 ms */
    thread_time_constraint_policy_data_t pol = {4 * ms, 1 * ms, 3 * ms, 1};
    if (thread_policy_set(mach_thread_self(), THREAD_TIME_CONSTRAINT_POLICY, (thread_policy_t)&pol,
                          THREAD_TIME_CONSTRAINT_POLICY_COUNT))
        fprintf(stderr, "note: no real-time priority\n");
    while (run || live > 0)
        libusb_handle_events_timeout(NULL, &tv);
    return NULL;
}
int ma034_open(int v) {
    int r;
    verbose = v;
    libusb_init(NULL);
    ma034_now();
    if (!(h = libusb_open_device_with_vid_pid(NULL, 0x05ac, 0x1401))) {
        fprintf(stderr, "Apple USB Modem not found\n");
        return -1;
    }
    /* macOS's sound driver takes the audio interfaces as soon as the modem is configured. Configuring it
       again and claiming them at once gets there first; the sound driver gives up. Needs no root. Unplug and
       replug the modem to have it back as a sound device. */
    int got = 0;
    for (int try = 0; try < 15 && !got; try++) {
        libusb_set_configuration(h, 0);
        usleep(20000 * (try + 1));
        r = libusb_set_configuration(h, 1);
        claimed = 0;
        int ord[] = {3, 4, 0, 1, 2};
        for (int k = 0; k < 5; k++)
            if (!libusb_claim_interface(h, ord[k]))
                claimed |= 1 << ord[k];
        got = (claimed & 27) == 27;
        if (!got)
            for (int i = 0; i < 5; i++)
                if (claimed >> i & 1)
                    libusb_release_interface(h, i);
    }
    if (!got) {
        claimed = 0;
        fprintf(stderr, "another program is using the modem (is it selected as a sound device?)\n");
        return -1;
    }
    struct libusb_config_descriptor *c;
    if ((r = libusb_get_active_config_descriptor(libusb_get_device(h), &c))) {
        fprintf(stderr, "configuration: %s\n", libusb_error_name(r));
        return -1;
    }
    for (int i = 0; i < c->bNumInterfaces; i++)
        for (int a = 0; a < c->interface[i].num_altsetting; a++) {
            const struct libusb_interface_descriptor *d = &c->interface[i].altsetting[a];
            if (d->bInterfaceClass == 1 && d->bInterfaceSubClass == 2 && d->bAlternateSetting == 1 &&
                d->bNumEndpoints) {
                int e = d->endpoint[0].bEndpointAddress;
                if (e & 0x80) {
                    ifin = d->bInterfaceNumber;
                    epin = e;
                    maxin = d->endpoint[0].wMaxPacketSize & 0x7ff;
                } else {
                    ifout = d->bInterfaceNumber;
                    epout = e;
                }
            }
        }
    libusb_free_config_descriptor(c);
    if (!epin || !epout || maxin > 64) {
        fprintf(stderr, "audio endpoints not found\n");
        return -1;
    }
    for (int k = 0; k < 2; k++) {
        int f = k ? ifout : ifin, e = k ? epout : epin;
        uint8_t hz[3] = {RATE & 255, RATE >> 8, 0};
        if ((r = libusb_set_interface_alt_setting(h, f, 1))) {
            fprintf(stderr, "audio interface %d: %s\n", f, libusb_error_name(r));
            return -1;
        }
        if ((r = ctl(0x22, 1, 0x100, e, hz, 3)) < 0)
            fprintf(stderr, "set 8000 Hz on %02x: %s\n", e, libusb_error_name(r));
    }
    return 0;
}
int ma034_start(ma034_audio f, void *ctx) {
    int r;
    cb = f;
    cbctx = ctx;
    run = 1;
    ix = libusb_alloc_transfer(0);
    libusb_fill_interrupt_transfer(ix, h, EP_INT, malloc(64), 64, int_cb, NULL, 0);
    if (!libusb_submit_transfer(ix))
        live++;
    fi += RATE / 1000 *
          24; /* 24 ms of silence absorbs USB jitter (8 ms was not enough: a 2 ms gap ended a page) */
    for (int i = 0; i < NXFER; i++) {
        cx[i] = libusb_alloc_transfer(NPKT);
        libusb_fill_iso_transfer(cx[i], h, epin, calloc(NPKT, maxin), NPKT * maxin, NPKT, rx_cb, NULL, 0);
        libusb_set_iso_packet_lengths(cx[i], maxin);
        if ((r = libusb_submit_transfer(cx[i]))) {
            fprintf(stderr, "audio in: %s\n", libusb_error_name(r));
            return -1;
        }
        live++;
        px[i] = libusb_alloc_transfer(NPKT);
        libusb_fill_iso_transfer(px[i], h, epout, calloc(NPKT, 64), NPKT * 16, NPKT, tx_cb, NULL, 0);
        fill(px[i]);
        if ((r = libusb_submit_transfer(px[i]))) {
            fprintf(stderr, "audio out: %s\n", libusb_error_name(r));
            return -1;
        }
        live++;
    }
    return pthread_create(&th, NULL, loop, NULL);
}
int ma034_hook(int off) { /* hang-up is ignored for ~0.4 s after picking up; register 5 bit 0 is the truth */
    if (off) {
        ctl(0x21, 0x11, 1, 0, NULL, 0);
        offat = ma034_now();
        return 0;
    }
    while (offat && ma034_now() < offat + .6)
        usleep(20000);
    for (int i = 0; i < 10; i++) {
        ctl(0x21, 0x11, 0, 0, NULL, 0);
        usleep(80000);
        int v = ma034_read(5);
        if (v >= 0 && !(v & 1))
            return 0;
    }
    ma034_cmd(2, 5, 0xfe);
    int v = ma034_read(5);
    return v >= 0 && !(v & 1) ? 0 : -1;
}
int ma034_jack(void) {
    return jack;
}
int ma034_rings(void) {
    return rings;
}
void ma034_stats(long *r, long *t, long *b) {
    *r = nrx;
    *t = ntx;
    *b = nbad;
}
void ma034_close(void) {
    if (!h)
        return;
    if (run) {
        run = 0;
        for (int i = 0; i < NXFER; i++) {
            if (cx[i])
                libusb_cancel_transfer(cx[i]);
            if (px[i])
                libusb_cancel_transfer(px[i]);
        }
        libusb_cancel_transfer(ix);
        pthread_join(th, NULL);
    }
    if (claimed >> ifin & 1 && ifin)
        libusb_set_interface_alt_setting(h, ifin, 0);
    if (claimed >> ifout & 1 && ifout)
        libusb_set_interface_alt_setting(h, ifout, 0);
    for (int i = 0; i < 5; i++)
        if (claimed >> i & 1)
            libusb_release_interface(h, i);
    libusb_close(h);
    libusb_exit(NULL);
    h = NULL;
}
