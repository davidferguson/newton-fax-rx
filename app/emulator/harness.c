#include "newton.h"
#include "lcd.h"
#include <string.h>
#include <stdlib.h>
static unsigned char fb[336 * 320];
static int fw, fh;
static long flips;
void newton_display_open(int w, int h) {
}
void newton_display_set_framebuffer(const char *d, int w, int h) {
    fw = w;
    fh = h;
    memcpy(fb, d, w * h);
    flips++;
}
static newton_t *N;
static int txn;
static unsigned char tx[65536];
static int slow = 1, acc;
static unsigned long long T;
static uint32_t last;
static char logbuf[4096];
static void panic(newton_t *c, const char *m) {
    printf("PANIC %s\n", m);
    fflush(stdout);
}
static void dbg(newton_t *c, const char *m) {
    printf("DEBUGSTR %s\n", m);
    fflush(stdout);
}
static void out(void *e, unsigned char v) {
    e8530_t *s = runt_get_scc(N->runt);
    while (!e8530_out_empty(s, 0)) {
        unsigned char b = e8530_send(s, 0);
        if (txn < 65536)
            tx[txn++] = b;
    }
}
static void inp(void *e, unsigned char v) {
}
int em_new(const char *rom, int logging) {
    N = newton_new();
    FILE *f = logging ? stdout : fopen("/dev/null", "w");
    newton_set_logfile(N, f);
    if (newton_load_rom(N, rom) == -1)
        return -1;
    newton_set_log_flags(N, NewtonLogAll, 0);
    runt_set_log_flags(N->runt, RuntLogAll, 0);
    newton_set_system_panic(N, panic);
    newton_set_debugstr(N, dbg);
    return 0;
}
static unsigned char wm[1 << 20];
static unsigned char cov[1 << 20];
void em_cov(unsigned char *o) {
    memcpy(o, cov, 1 << 20);
    memset(cov, 0, 1 << 20);
}
static unsigned hits[4096][20];
static int nh;
void em_watch(unsigned a) {
    wm[a >> 2] = 1;
}
int em_hits(unsigned *o) {
    int n = nh;
    memcpy(o, hits, n * 80);
    nh = 0;
    return n;
}
/* speed: instructions executed per 2 runt ticks */
void em_speed(int n) {
    slow = n;
}
unsigned long long em_time(void) {
    return T;
}
long long em_run(unsigned long long ticks, int stoptx) {
    unsigned long long end = T + ticks;
    long long n = 0;
    int awake = N->runt->armAwake;
    while (T < end && !(stoptx && nh)) {
        if (!N->runt->runtAwake)
            return -1;
        if (awake)
            for (int i = 0; i < slow && N->runt->armAwake; i++) {
                unsigned pc = arm_get_pc(N->arm);
                if (pc < 0x400000)
                    cov[pc >> 2] = 1;
                if (pc < 0x400000 && wm[pc >> 2] && nh < 4096) {
                    for (int k = 0; k < 16; k++)
                        hits[nh][k] = N->arm->reg[k];
                    hits[nh][16] = pc;
                    hits[nh][17] = T / 3686;
                    nh++;
                }
                arm_execute(N->arm);
                n++;
            }
        uint32_t a = N->runt->ticks;
        awake = runt_step(N->runt);
        T += (uint32_t)(N->runt->ticks - a);
    }
    return n;
}
int em_tx(unsigned char *o) {
    int n = txn;
    memcpy(o, tx, n);
    txn = 0;
    return n;
}
void em_own(void) {
    e8530_t *s = runt_get_scc(N->runt);
    e8530_set_out_fct(s, 0, N, out);
    e8530_set_inp_fct(s, 0, N, inp);
}
int em_rx(int b) {
    return e8530_receive(runt_get_scc(N->runt), 0, b);
}
int em_rxfill(void) {
    e8530_chn_t *c = &runt_get_scc(N->runt)->chn[0];
    return (c->rx_i - c->rx_j + E8530_BUF_MAX) % E8530_BUF_MAX;
}
long em_bps(void) {
    return runt_get_scc(N->runt)->chn[0].bps;
}
int em_fb(unsigned char *o, int *w, int *h) {
    memcpy(o, fb, fw * fh);
    *w = fw;
    *h = fh;
    return flips;
}
void em_down(int x, int y) {
    runt_touch_down(N->runt, x, y);
}
void em_up(void) {
    runt_touch_up(N->runt);
}
void em_power(void) {
    runt_switch_toggle(N->runt, RuntSwitchPower);
}
int em_awake(void) {
    return N->runt->runtAwake;
}
int em_pkg(const char *p) {
    return docker_install_package_at_path(N->docker, p);
}
unsigned em_r32(unsigned a) {
    return newton_get_mem32(N, a);
}
unsigned em_pc(void) {
    return arm_get_pc(N->arm);
}
#include <time.h>
time_t emclock(time_t *p) {
    return 1000000000 + T / 3686400;
}
void newton_mem_hexdump(newton_t *c, uint32_t a, uint32_t l) {
}
long em_pkgpos(void) {
    return N->docker->packageFile ? ftell(N->docker->packageFile) : -1;
}
int em_pkgseq(void) {
    return N->docker->packageSeqNo;
}
#include "internal.h"
unsigned em_l1(unsigned va) {
    arm_copr15_t *m = arm_get_mmu(N->arm);
    return N->arm->get_uint32(N->arm->mem_ext, (m->reg[2] & 0xffffc000) | (va >> 18 & 0x3ffc));
}
unsigned em_c(int r) {
    return arm_get_mmu(N->arm)->reg[r];
}
