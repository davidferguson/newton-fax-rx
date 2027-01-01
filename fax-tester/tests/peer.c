/* spandsp's independent implementations at the far end: a whole fax machine, or a Class 1 modem for the
 * emulated Newton */
#include <spandsp.h>
#include <spandsp/expose.h>
#include <tiffio.h>
#include <stdlib.h>
#include <string.h>
typedef struct {
    fax_state_t *fx;
    t31_state_t *t31;
    int code;
    uint8_t out[1 << 18];
    int on;
    int offhook;
} peer;
static void end(t30_state_t *s, void *u, int c) {
    ((peer *)u)->code = c;
}
peer *peer_fax(const char *tif, int modems) {
    peer *p = calloc(1, sizeof *p);
    p->code = -1;
    p->fx = fax_init(NULL, FALSE);
    t30_state_t *t = fax_get_t30_state(p->fx);
    t30_set_rx_file(t, tif, -1);
    t30_set_supported_modems(t, modems & 255);
    t30_set_minimum_scan_line_time(t, 0);
    t30_set_ecm_capability(t, FALSE);
    t30_set_tx_ident(t, "TEST RX");
    t30_set_supported_compressions(t, T30_SUPPORT_T4_1D_COMPRESSION |
                                          (modems & 256 ? T30_SUPPORT_T4_2D_COMPRESSION : 0));
    t30_set_supported_resolutions(t, T30_SUPPORT_STANDARD_RESOLUTION | T30_SUPPORT_FINE_RESOLUTION |
                                         T30_SUPPORT_R8_RESOLUTION);
    t30_set_supported_image_sizes(t, T30_SUPPORT_215MM_WIDTH | T30_SUPPORT_A4_LENGTH |
                                         T30_SUPPORT_UNLIMITED_LENGTH);
    t30_set_phase_e_handler(t, end, p);
    fax_set_transmit_on_idle(p->fx, TRUE);
    return p;
}
static int attx(at_state_t *s, void *u, const uint8_t *b, size_t n) {
    peer *p = u;
    if (p->on + n < sizeof p->out) {
        memcpy(p->out + p->on, b, n);
        p->on += n;
    }
    return 0;
}
static int ctl(t31_state_t *s, void *u, int op, const char *num) {
    peer *p = u;
    if (op == AT_MODEM_CONTROL_ANSWER || op == AT_MODEM_CONTROL_OFFHOOK)
        p->offhook = op == AT_MODEM_CONTROL_ANSWER ? 2 : 1;
    if (op == AT_MODEM_CONTROL_HANGUP || op == AT_MODEM_CONTROL_ONHOOK)
        p->offhook = 0;
    return 0;
}
static int t38(t38_core_state_t *s, void *u, const uint8_t *b, int n, int c) {
    return 0;
}
peer *peer_modem(void) {
    peer *p = calloc(1, sizeof *p);
    p->t31 = t31_init(NULL, attx, p, ctl, p, t38, p);
    t31_set_mode(p->t31, FALSE);
    t31_set_transmit_on_idle(p->t31, TRUE);
    return p;
}
void peer_at(peer *p, const char *b, int n) {
    t31_at_rx(p->t31, b, n);
    if (p->offhook == 2) {
        p->offhook = 1;
        t31_call_event(p->t31, AT_CALL_EVENT_ANSWERED);
    }
}
int peer_out(peer *p, uint8_t *b) {
    int n = p->on;
    memcpy(b, p->out, n);
    p->on = 0;
    return n;
}
int peer_hook(peer *p) {
    return p->offhook;
}
void peer_audio(peer *p, int16_t *rx, int16_t *tx, int n) {
    memset(tx, 0, n * 2);
    if (p->fx) {
        fax_rx(p->fx, rx, n);
        fax_tx(p->fx, tx, n);
    } else {
        t31_rx(p->t31, rx, n);
        t31_tx(p->t31, tx, n);
    }
}
int peer_code(peer *p) {
    return p->code;
}
void peer_close(peer *p) {
    if (p->fx)
        fax_release(p->fx);
}
/* black=1 rows, 1 byte per pixel; returns rows */
int peer_page(const char *f, int page, uint8_t *o, int maxrows) {
    TIFFSetWarningHandler(NULL);
    TIFF *t = TIFFOpen(f, "r");
    if (!t || !TIFFSetDirectory(t, page))
        return -1;
    uint32_t w = 0, h = 0;
    uint16_t ph = 0;
    TIFFGetField(t, TIFFTAG_IMAGEWIDTH, &w);
    TIFFGetField(t, TIFFTAG_IMAGELENGTH, &h);
    TIFFGetFieldDefaulted(t, TIFFTAG_PHOTOMETRIC, &ph);
    if (w != 1728)
        return -2;
    uint8_t b[256];
    for (uint32_t y = 0; y < h && (int)y < maxrows; y++) {
        TIFFReadScanline(t, b, y, 0);
        for (int x = 0; x < 1728; x++)
            o[y * 1728 + x] = (b[x >> 3] >> (7 - (x & 7)) & 1) ^ (ph == 1);
    }
    TIFFClose(t);
    return h;
}
/* one step of the phone line: each end hears the other (loss), its own echo and noise */
typedef void (*end_fn)(void *, const int16_t *, int16_t *, int);
static unsigned long long rs = 88172645463325252ULL;
static double uni(void) {
    rs ^= rs << 13;
    rs ^= rs >> 7;
    rs ^= rs << 17;
    return (rs >> 11) / 9007199254740992.;
}
static int16_t clip(double v) {
    return v > 32767 ? 32767 : v < -32768 ? -32768 : (int16_t)v;
}
void peer_line(end_fn fa, void *f, peer *p, int16_t *a, int16_t *b, int n, double g, double echo,
               double noise) {
    int16_t ra[256], rb[256];
    for (int i = 0; i < n; i++) {
        double x = 0, y = 0;
        if (noise)
            for (int k = 0; k < 12; k++) {
                x += uni() - .5;
                y += uni() - .5;
            }
        ra[i] = clip(b[i] * g + a[i] * echo + x * noise);
        rb[i] = clip(a[i] * g + b[i] * echo + y * noise);
    }
    fa(f, ra, a, n);
    peer_audio(p, rb, b, n);
}
