/* ./linetest          check the Apple USB Modem on this Mac; nothing needs to be plugged into its phone jack
 * ./linetest line     also picks the line up for two seconds and reports voltage and current */
#include "ma034.h"
#include <math.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
static double ph;
static volatile int tone;
static int16_t rec[16000];
static volatile int nr = 16000;
static void audio(void *c, const int16_t *rx, int16_t *tx, int n) {
    for (int i = 0; i < n; i++) {
        if (nr < 16000)
            rec[nr++] = rx[i];
        if (tone) {
            tx[i] = 8000 * sin(ph);
            ph += 2 * M_PI * tone / 8000;
        }
    }
}
static double level(double f) {
    double s = 0, c = 0, m = 0;
    for (int i = 8000; i < 16000; i++)
        m += rec[i] / 8000.;
    for (int i = 8000; i < 16000; i++) {
        s += (rec[i] - m) * sin(2 * M_PI * f * i / 8000);
        c += (rec[i] - m) * cos(2 * M_PI * f * i / 8000);
    }
    return 2 * hypot(s, c) / 8000;
}
static void grab(void) {
    nr = 0;
    while (nr < 16000)
        usleep(10000);
}
int main(int ac, char **av) {
    setvbuf(stdout, NULL, _IONBF, 0);
    if (ma034_open(1) || ma034_start(audio, NULL))
        return 1;
    int bad = 0;
    double t = ma034_now();
    long a, g, b, a0, g0;
    usleep(500000);
    ma034_stats(&a0, &g0, &b);
    t = ma034_now();
    usleep(2000000);
    ma034_stats(&a, &g, &b);
    double hz = (a - a0) / (ma034_now() - t);
    printf("audio in: %.0f samples/s, %ld bad packets, %ld gaps in audio out\n", hz, b, g - g0);
    bad |= hz < 7900 || hz > 8100;
    int rev = ma034_read(11);
    printf("line chip: register 11 = %02x, link (reg 12) = %02x, off-hook (reg 5) = %02x\n", rev,
           ma034_read(12), ma034_read(5));
    bad |= rev < 0;
    int r10 = ma034_read(10);
    grab();
    tone = 1100;
    printf("1100 Hz sent, no loopback: %.0f heard\n", (grab(), level(1100)));
    ma034_write(10, r10 | 1);
    usleep(100000);
    grab();
    double on = level(1100), off = level(1500);
    ma034_write(10, r10);
    tone = 0;
    printf("1100 Hz sent, chip loopback: %.0f heard at 1100 Hz, %.0f at 1500 Hz\n", on, off);
    bad |= on < 1000 || off > on / 20;
    printf("line voltage (reg 29): %d V, jack state %d\n", (int8_t)ma034_read(29), ma034_jack());
    if (ac > 1 && !strcmp(av[1], "line")) {
        ma034_hook(1);
        sleep(2);
        printf("picked up: reg 5 = %02x, voltage %d V, current %.1f mA, jack state %d\n", ma034_read(5),
               (int8_t)ma034_read(29), 1.1 * ma034_read(28), ma034_jack());
        printf("hang up: %s\n", ma034_hook(0) ? "FAILED" : "ok");
    }
    ma034_close();
    puts(bad ? "PROBLEM" : "OK");
    return bad;
}
