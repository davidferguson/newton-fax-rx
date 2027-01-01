/* A whole fax call, live, through the real Apple modem with its chip looped back: both ends share the one
 * loop and hear everything. */
#include "../ma034.h"
#include "../softfax.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
typedef struct peer peer;
peer *peer_fax(const char *, int);
void peer_audio(peer *, int16_t *, int16_t *, int);
int peer_code(peer *);
void peer_close(peer *);
int peer_page(const char *, int, uint8_t *, int);
static fax *f;
static peer *p;
static volatile int go;
static double worst;
static void audio(void *c, const int16_t *rx, int16_t *tx, int n) {
    if (!go)
        return;
    double t = ma034_now();
    int16_t a[256], b[256], r[256];
    memcpy(r, rx, n * 2);
    fax_audio(f, rx, a, n);
    peer_audio(p, r, b, n);
    for (int i = 0; i < n; i++)
        tx[i] = (a[i] + b[i]) / 2;
    t = ma034_now() - t;
    if (t > worst)
        worst = t;
}
int main(int ac, char **av) { /* page.mh page.raw(rows of 1728 bytes) rate */
    static uint8_t d[1 << 20], want[4 << 20], got[4 << 20];
    FILE *x = fopen(av[1], "rb");
    int len = fread(d, 1, sizeof d, x);
    fclose(x);
    x = fopen(av[2], "rb");
    int wl = fread(want, 1, sizeof want, x);
    fclose(x);
    char tif[64];
    snprintf(tif, 64, "/tmp/hw%d.tif", getpid());
    setvbuf(stdout, NULL, _IONBF, 0);
    f = fax_new(d, &len, 1, atoi(av[3]), 0, "+1 555 0100", -9, 30);
    p = peer_fax(tif, 7);
    if (ma034_open(0) || ma034_start(audio, NULL))
        return 1;
    int r10 = ma034_read(10);
    ma034_write(10, r10 | 1);
    usleep(200000);
    go = 1;
    char e[200];
    double t = ma034_now();
    while (!fax_result(f) && ma034_now() - t < 55) {
        while (fax_event(f, e, 200))
            puts(e);
        usleep(20000);
    }
    while (fax_event(f, e, 200))
        puts(e);
    sleep(1);
    go = 0;
    ma034_write(10, r10);
    long a, g, b;
    ma034_stats(&a, &g, &b);
    ma034_close();
    peer_close(p);
    int h = peer_page(tif, 0, got, 2000), bad = 0;
    for (int i = 0; i < wl; i++)
        bad += want[i] != got[i];
    unlink(tif);
    int ok = fax_result(f) == 1 && !bad && h == wl / 1728;
    printf("%s: %d rows of %d, %d wrong dots, %ld bad packets, %ld gaps, slowest callback %.2f ms\n",
           ok ? "PASS" : "FAIL", h, wl / 1728, bad, b, g, worst * 1000);
    return !ok;
}
