/* T.30 calling side with V.21 both ways, V.27ter and V.29 transmit. */
#include "softfax.h"
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define FS 8000
#define MS(x) ((long)(x) * FS / 1000)
#define NEV 256
enum { SILENCE, TONE, FSK, FAST, DTMF }; /* kinds of sending */
enum { WAIT_DIS, WAIT_CFR, WAIT_MCF, CLOSING, OVER };
typedef struct {
    int kind, hz, nbits, rate, len;
    long n;
    uint8_t *bits;
    const uint8_t *data;
} seg;
typedef struct {
    int re, im;
} pt;
struct fax {
    const uint8_t *data;
    uint8_t *own, *own2;
    int *len2, two, bpage, bms;
    double bshare;
    long bend;
    int *len, *off, pages, page, rate, fine, tries, state, result, gap;
    char ident[21];
    float amp;
    long now, deadline, giveup;
    seg q[16];
    int qh, qt;
    long sn;
    double ph;
    /* fast transmitter */
    int step, bitpos, tail, scr, rep, tr, abs;
    float sr[13], si[13];
    int sp;
    double cph;
    /* V.21 receiver */
    float ring[27];
    int rp;
    double osc1, osc2;
    float c[4][27], s4[4];
    float env, tot;
    float bitph;
    int last, ones, nb, cur, in, carrier;
    long lastcar, quiet;
    uint8_t fr[260];
    int fl;
    int replied;
    uint8_t reply, dis[8];
    int disn;
    float g1, g2, ge;
    int gn, ced, heard;
    char ev[NEV][120];
    volatile int eh, et;
    FILE *rec;
};
static float H[12 * 20 + 1];
static float Hroll = -1;
static void say(fax *f, const char *fmt, ...) {
    char b[100];
    va_list a;
    va_start(a, fmt);
    vsnprintf(b, sizeof b, fmt, a);
    va_end(a);
    if ((f->eh + 1) % NEV == f->et)
        return;
    snprintf(f->ev[f->eh], 120, "%7.2f  %s", (double)f->now / FS, b);
    f->eh = (f->eh + 1) % NEV;
}
static double rrc(double t, double a) {
    if (fabs(t) < 1e-9)
        return 1 - a + 4 * a / M_PI;
    if (fabs(fabs(4 * a * t) - 1) < 1e-9)
        return a / sqrt(2) * ((1 + 2 / M_PI) * sin(M_PI / 4 / a) + (1 - 2 / M_PI) * cos(M_PI / 4 / a));
    return (sin(M_PI * t * (1 - a)) + 4 * a * t * cos(M_PI * t * (1 + a))) /
           (M_PI * t * (1 - 16 * a * a * t * t));
}

/* ---- sending ---- */
static void push(fax *f, seg s) {
    f->q[f->qt++ & 15] = s;
}
static void silence(fax *f, int ms) {
    push(f, (seg){.kind = SILENCE, .n = MS(ms)});
}
static void frames(fax *f, const uint8_t (*fr)[32], const int *n,
                   int count) { /* 1 s of flags, then the frames, at 300 bps */
    uint8_t *b = malloc(8000);
    int k = 0;
#define FLAG                                                                                                 \
    for (int i = 0; i < 8; i++)                                                                              \
    b[k++] = 0x7E >> i & 1
    for (int i = 0; i < 38; i++) {
        FLAG;
    }
    for (int m = 0; m < count; m++) {
        unsigned c = 0xFFFF;
        int ones = 0;
        uint8_t d[40];
        memcpy(d, fr[m], n[m]);
        for (int i = 0; i < n[m]; i++) {
            c ^= d[i];
            for (int j = 0; j < 8; j++)
                c = c & 1 ? c >> 1 ^ 0x8408 : c >> 1;
        }
        c ^= 0xFFFF;
        d[n[m]] = c;
        d[n[m] + 1] = c >> 8;
        for (int i = 0; i < (n[m] + 2) * 8; i++) {
            int v = d[i / 8] >> (i & 7) & 1;
            b[k++] = v;
            ones = v ? ones + 1 : 0;
            if (ones == 5) {
                b[k++] = 0;
                ones = 0;
            }
        }
        FLAG;
    }
    FLAG;
    push(f, (seg){.kind = FSK, .bits = b, .nbits = k, .n = (long)k * FS / 300});
}
static void fast(fax *f, const uint8_t *d, int len) {
    push(f, (seg){.kind = FAST, .rate = f->rate, .data = d, .len = len, .n = 1L << 40});
}
static int scramble(fax *f, int v29, int in) {
    int o;
    if (v29) {
        o = (in ^ f->scr >> 17 ^ f->scr >> 22) & 1;
        f->scr = f->scr << 1 | o;
        return o;
    }                                         /* 1 + x^-18 + x^-23 */
    o = (in ^ f->scr >> 5 ^ f->scr >> 6) & 1; /* 1 + x^-6 + x^-7, with V.27ter's guard against repeats */
    if (f->rep >= 33) {
        o ^= 1;
        f->rep = 0;
    } else if (((f->scr >> 7 ^ o) & (f->scr >> 8 ^ o) & (f->scr >> 11 ^ o)) & 1)
        f->rep = 0;
    else
        f->rep++;
    f->scr = f->scr << 1 | o;
    return o;
}
static int databit(fax *f, seg *s) {
    if (f->bitpos < s->len * 8) {
        int b = s->data[f->bitpos >> 3] >> (f->bitpos & 7) & 1;
        f->bitpos++;
        return b;
    }
    f->tail++;
    return 1;
}
static const pt P8[8] = {{1, 0},  {1, 1},   {0, 1},  {-1, 1},
                         {-1, 0}, {-1, -1}, {0, -1}, {1, -1}}; /* eighths of a turn */
static void symbol(fax *f, seg *s, float *re, float *im) { /* next point; *re,*im about unit average power */
    int k = f->step++, v29 = s->rate >= 72;
    *re = *im = 0;
    if (v29) {
        float amp;
        static const int turn[8] = {1, 0, 2, 3, 6, 7, 5, 4}; /* Q2Q3Q4, first bit sent is the high one */
        const float scale = s->rate == 96 ? 1 / 3.674f : 1 / 2.345f;
        int a, big;
        if (k < 48)
            return;
        if (k < 176) {
            a = k & 1 ? 7 : 4;
            big = s->rate == 96;
            amp = (a & 1) ? (big ? 3 : 1) : 3;
            *re = P8[a].re * amp * scale;
            *im = P8[a].im * amp * scale;
            return;
        } /* A B A B */
        if (k < 560) {
            if (k == 176)
                f->tr = 0x2A;
            int b = f->tr & 1;
            f->tr = f->tr >> 1 | ((b ^ f->tr >> 1) & 1) << 6;
            a = b ? 3 : 0;
            big = s->rate == 96;
            amp = (a & 1) ? (big ? 3 : 1) : 3; /* C or D */
            *re = P8[a].re * amp * scale;
            *im = P8[a].im * amp * scale;
            if (k == 559) {
                f->scr = 0;
                f->abs = 0;
            }
            return;
        }
        int q1 = 0, q = 0;
#define NEXT scramble(f, 1, k < 608 ? 1 : databit(f, s))
        if (s->rate == 96)
            q1 = NEXT;
        q = NEXT << 2;
        q |= NEXT << 1;
        q |= NEXT;
        f->abs = (f->abs + turn[q]) & 7;
        amp = (f->abs & 1) ? (q1 ? 3 : 1) : (q1 ? 5 : 3);
        *re = P8[f->abs].re * amp * scale;
        *im = P8[f->abs].im * amp * scale;
        return;
    }
    int baud = s->rate == 48 ? 1600 : 1200;
    int s1 = baud * 190 / 1000, s2 = s1 + baud * 22 / 1000, s3 = s2 + 50, s4 = s3 + 1074, s5 = s4 + 8;
    float r = 0;
    static const int t8[8] = {1, 0, 2, 3, 6, 7, 5, 4}, t4[4] = {0, 2, 6, 4};
    if (k < s1) {
        *re = 1;
        if (k == s1 - 1) {
            f->scr = 0x3C;
            f->rep = 0;
            f->abs = 0;
        }
        return;
    }
    if (k < s2)
        return;
    if (k < s3)
        f->abs = (f->abs + 4) & 7;
    else if (k < s4) {
        int b = scramble(f, 0, 1);
        scramble(f, 0, 1);
        scramble(f, 0, 1);
        f->abs = (f->abs + 4 * b) & 7;
    } else {
        int q = 0;
        for (int i = 0; i < (s->rate == 48 ? 3 : 2); i++)
            q = q << 1 | scramble(f, 0, k < s5 ? 1 : databit(f, s));
        f->abs = (f->abs + (s->rate == 48 ? t8[q] : t4[q])) & 7;
    }
    r = (f->abs & 1) ? (float)M_SQRT1_2 : 1;
    *re = P8[f->abs].re * r;
    *im = P8[f->abs].im * r;
}
static float fastsample(fax *f, seg *s) {
    int v29 = s->rate >= 72, baud = v29 ? 2400 : s->rate == 48 ? 1600 : 1200;
    float roll = v29 ? .25f : .5f;
    long n = f->sn;
    if (Hroll != roll) {
        for (int i = 0; i <= 240; i++)
            H[i] = rrc((i - 120) / 20., roll);
        Hroll = roll;
    }
    if (n == 0) {
        f->step = f->bitpos = f->tail = 0;
        memset(f->sr, 0, sizeof f->sr);
        memset(f->si, 0, sizeof f->si);
        f->cph = 0;
    }
    long p = n * baud;
    if (n == 0 || p / FS != (p - baud) / FS) {
        float a, b;
        f->sp = (f->sp + 1) % 13;
        symbol(f, s, &a, &b);
        if (f->tail > baud / 1200 * 12 + 24)
            a = b = 0;
        f->sr[f->sp] = a;
        f->si[f->sp] = b;
    }
    if (f->tail > baud / 1200 * 12 + 24 + 40)
        s->n = n; /* all data out, filter run down */
    int fr = (int)(p % FS * 20 / FS);
    float a = 0, b = 0;
    for (int k = 0; k < 12; k++) {
        float h = H[fr + k * 20];
        int i = (f->sp - k + 13) % 13;
        a += f->sr[i] * h;
        b += f->si[i] * h;
    }
    f->cph += 2 * M_PI * (v29 ? 1700 : 1800) / FS;
    return (a * cosf(f->cph) - b * sinf(f->cph));
}
static float send1(fax *f) {
    while (f->qh != f->qt) {
        seg *s = &f->q[f->qh & 15];
        float v = 0;
        if (f->sn >= s->n) {
            if (s->bits) {
                free(s->bits);
                s->bits = NULL;
            }
            f->qh++;
            f->sn = 0;
            continue;
        }
        if (s->kind == TONE) {
            v = sin(f->ph);
            f->ph += 2 * M_PI * s->hz / FS;
        } else if (s->kind == FSK) {
            int i = f->sn * 300 / FS;
            v = sin(f->ph);
            f->ph += 2 * M_PI * (s->bits[i < s->nbits ? i : s->nbits - 1] ? 1650 : 1850) / FS;
        } else if (s->kind == FAST)
            v = fastsample(f, s);
        else if (s->kind == DTMF) {
            static const int lo[4] = {697, 770, 852, 941}, hi[3] = {1209, 1336, 1477};
            const char *k = "123456789*0#",
                       *c = strchr(k, s->data[f->sn / MS(200)]); /* 0.1 s on, 0.1 s off */
            if (c && f->sn % MS(200) < MS(100))
                v = .5 * sin(2 * M_PI * lo[(c - k) / 3] * f->sn / FS) +
                    .5 * sin(2 * M_PI * hi[(c - k) % 3] * f->sn / FS);
        }
        f->sn++;
        return v;
    }
    return 0;
}
static int busy(fax *f) {
    return f->qh != f->qt;
}

/* ---- T.30 ---- */
static uint8_t rev(int b) {
    int r = 0;
    for (int i = 0; i < 8; i++)
        r |= (b >> i & 1) << (7 - i);
    return r;
}
static uint8_t zeros[1800];
static void expect(fax *f, int st) {
    f->state = st;
    f->deadline = 0;
} /* the clock starts when sending ends */
static int gap(fax *f) {
    return f->gap + 150 * (f->tries > 3 ? 3 : f->tries);
}                             /* a slow receiver gets longer to be ready each time it misses */
static void command(fax *f) { /* who we are, settings, training test */
    uint8_t fr[2][32] = {{255, 3, 0x43}, {255, 0x13, 0x83, 0, 0, 0x70}};
    int n[2] = {23, 6}, l = strlen(f->ident);
    for (int i = 0; i < 20; i++)
        fr[0][3 + i] = rev(i < l ? f->ident[l - 1 - i] : ' ');
    fr[1][4] = 2 |
               (f->rate == 96   ? 4
                : f->rate == 72 ? 12
                : f->rate == 48 ? 8
                                : 0) |
               (f->fine ? 64 : 0) | (f->two ? 128 : 0);
    say(f, "sending settings and a %d00 bps test, after a gap of %d ms", f->rate, gap(f));
    silence(f, 80);
    frames(f, fr, n, 2);
    silence(f, gap(f));
    fast(f, zeros, f->rate * 100 * 3 / 2 / 8);
    expect(f, WAIT_CFR);
}
static void post(fax *f, int wait) {
    uint8_t fr[1][32] = {{255, 0x13, 0}};
    int n = 3;
    fr[0][2] = f->page == f->pages - 1 ? 0x2F : 0x4F;
    silence(f, wait);
    frames(f, fr, &n, 1);
    expect(f, WAIT_MCF);
}
static void sendpage(fax *f) {
    say(f, "sending page %d, %d bytes, about %d s", f->page + 1, f->len[f->page],
        f->len[f->page] * 8 / (f->rate * 100) + 1);
    silence(f, gap(f));
    fast(f, f->data + f->off[f->page], f->len[f->page]);
    post(f, 75);
}
static void finish(fax *f, int ok, const char *why) {
    uint8_t fr[1][32] = {{255, 0x13, 0xFB}};
    int n = 3;
    say(f, "%s", why);
    f->result = 0;
    f->tries = ok;
    silence(f, 80);
    frames(f, fr, &n, 1);
    silence(f, 200);
    f->state = CLOSING;
}
static const char *name(int c) {
    switch (c) {
    case 0x80:
        return "its abilities (DIS)";
    case 0x84:
        return "ready for the page (CFR)";
    case 0x44:
        return "test failed, slower please (FTT)";
    case 0x8C:
        return "page received (MCF)";
    case 0x4C:
        return "page bad (RTN)";
    case 0xCC:
        return "page received, retrain (RTP)";
    case 0xFA:
        return "disconnect (DCN)";
    case 0x40:
        return "its number (CSI)";
    case 0x20:
        return "non-standard (NSF)";
    case 0x1A:
        return "repeat please (CRP)";
    }
    return "something unknown";
}
static void slower(fax *f) {
    f->rate = f->rate == 96 ? 72 : f->rate == 72 ? 48 : 24;
}
static void act(fax *f, int c) {
    if (c == 0xFA) {
        f->result = -1;
        f->state = OVER;
        say(f, "the other side hung up");
        return;
    }
    if (c == 0x80 && f->state != CLOSING) { /* DIS: also means it missed our last command */
        if (f->state == WAIT_MCF) {
            finish(f, -1, "the receiver started over");
            return;
        }
        if (f->disn < 3 || !(f->dis[1] & 2)) {
            finish(f, -1, "the other side cannot receive faxes");
            return;
        }
        int r = f->dis[1] >> 2 & 15; /* bits 11-14: 0 2400, 2 to 4800, 1 V.29 only, 3 both */
        if (!(r & 1) && f->rate > 48)
            f->rate = r & 2 ? 48 : 24;
        if (r == 0)
            f->rate = 24;
        if (f->fine && !(f->dis[1] & 64)) {
            finish(f, -1, "the other side has no fine resolution");
            return;
        }
        if (f->own2 && !f->two) {
            if (f->dis[1] & 128) {
                int t = 0;
                f->two = 1;
                f->data = f->own2;
                for (int i = 0; i < f->pages; i++) {
                    f->len[i] = f->len2[i];
                    f->off[i] = t;
                    t += f->len[i];
                }
                say(f, "receiver accepts two-dimensional coding: using it");
            } else
                say(f, "receiver does not accept two-dimensional coding");
        }
        if ((f->dis[2] >> 4 & 7) != 7)
            say(f, "note: the receiver asks for slow lines, which are not padded");
        if (f->state == WAIT_CFR && ++f->tries >= 5) {
            finish(f, -1, "gave up: settings never accepted");
            return;
        }
        command(f);
        return;
    }
    if (f->state == WAIT_CFR) {
        if (c == 0x84) {
            f->tries = 0;
            sendpage(f);
        } else if (c == 0x44) {
            if (f->rate == 24 && ++f->tries > 3) {
                finish(f, -1, "gave up: the line is too poor");
                return;
            }
            slower(f);
            command(f);
        } else if (c == 0x1A)
            command(f);
        return;
    }
    if (f->state == WAIT_MCF) {
        if (c == 0x8C || c == 0xCC) {
            f->tries = 0;
            f->page++;
            if (f->page == f->pages)
                finish(f, 1, "all pages confirmed");
            else if (c == 0x8C)
                sendpage(f);
            else
                command(f);
        } else if (c == 0x4C) {
            if (++f->tries > 2) {
                finish(f, -1, "gave up: page refused");
                return;
            }
            slower(f);
            command(f);
        } else if (c == 0x1A)
            post(f, 80);
    }
}
static void timeout(fax *f) {
    if (f->state == WAIT_DIS)
        return;
    if (++f->tries >= 3) {
        finish(f, -1,
               f->state == WAIT_CFR ? "gave up: no answer to the settings"
                                    : "gave up: no answer after the page");
        return;
    }
    say(f, "no answer, trying again");
    if (f->state == WAIT_CFR)
        command(f);
    else
        post(f, 0);
}

/* ---- hearing: V.21 channel 2, HDLC ---- */
static void gotframe(fax *f) {
    unsigned c = 0xFFFF;
    for (int i = 0; i < f->fl; i++) {
        c ^= f->fr[i];
        for (int j = 0; j < 8; j++)
            c = c & 1 ? c >> 1 ^ 0x8408 : c >> 1;
    }
    if (f->fl < 5)
        return;
    if (c != 0xF0B8) {
        say(f, "damaged frame");
        return;
    }
    int k = f->fr[2] & 0xFE;
    if (f->fr[0] != 255)
        return;
    if (k == 0x80) {
        f->disn = f->fl - 5;
        memcpy(f->dis, f->fr + 3, f->disn < 8 ? f->disn : 8);
    }
    say(f, "receiver says: %s", name(k));
    if (f->fr[1] & 0x10) {
        f->replied = 1;
        f->reply = k;
    }
}
static void rxbit(fax *f, int b) {
    if (b) {
        f->ones++;
        if (f->ones > 6)
            f->in = 0;
    } else {
        if (f->ones == 5) {
            f->ones = 0;
            return;
        }
        if (f->ones == 6) {
            if (f->in && f->nb == 7)
                gotframe(f);
            f->in = 1;
            f->fl = f->nb = 0;
            f->cur = 0;
            f->ones = 0;
            return;
        }
        f->ones = 0;
    }
    if (f->in) {
        f->cur |= b << f->nb;
        if (++f->nb == 8) {
            if (f->fl < 260)
                f->fr[f->fl++] = f->cur;
            else
                f->in = 0;
            f->nb = f->cur = 0;
        }
    }
}
static void hear(fax *f, float x) {
    static const double w1 = 2 * M_PI * 1650 / FS, w2 = 2 * M_PI * 1850 / FS;
    int p = f->rp;
    float v[4] = {x * cosf(f->osc1), x * sinf(f->osc1), x * cosf(f->osc2), x * sinf(f->osc2)};
    f->osc1 = fmod(f->osc1 + w1, 2 * M_PI);
    f->osc2 = fmod(f->osc2 + w2, 2 * M_PI);
    f->tot += x * x - f->ring[p];
    f->ring[p] = x * x;
    for (int i = 0; i < 4; i++) {
        f->s4[i] += v[i] - f->c[i][p];
        f->c[i][p] = v[i];
    }
    if ((f->rp = (p + 1) % 27) == 0) {
        f->tot = 0;
        memset(f->s4, 0, sizeof f->s4);
        for (int k = 0; k < 27; k++) {
            f->tot += f->ring[k];
            for (int i = 0; i < 4; i++)
                f->s4[i] += f->c[i][k];
        }
    } /* no rounding drift */
    float m = f->s4[0] * f->s4[0] + f->s4[1] * f->s4[1], s = f->s4[2] * f->s4[2] + f->s4[3] * f->s4[3],
          all = f->tot * 27 / 2 + 1e-9f;
    int on = f->tot / 27 > 100 && (m + s) > .55f * all;
    f->env += ((on ? 1 : 0) - f->env) / 80;
    if (f->env > .6f) {
        f->carrier = 1;
        f->lastcar = f->now;
    } else if (f->env < .25f)
        f->carrier = 0;
    int b = m > s;
    if (b != f->last) {
        f->last = b;
        f->bitph += (f->bitph < .5f ? -f->bitph : 1 - f->bitph) * .35f;
    }
    f->bitph += 300.f / FS;
    if (f->bitph >= 1)
        f->bitph -= 1;
    if (f->bitph >= .5f && f->bitph < .5f + 300.f / FS && f->carrier)
        rxbit(f, b);
    /* answer tone, and whether the line is alive at all */
    float g = x + 2 * cosf(2 * M_PI * 2100 / FS) * f->g1 - f->g2;
    f->g2 = f->g1;
    f->g1 = g;
    f->ge += x * x;
    if (++f->gn == 400) {
        float pw = f->g1 * f->g1 + f->g2 * f->g2 - 2 * cosf(2 * M_PI * 2100 / FS) * f->g1 * f->g2,
              e = f->ge / 400;
        if (!f->heard && e > 400 && !busy(f)) {
            f->heard = 1;
            say(f, "line has sound, level %.0f", sqrt(e));
        }
        if (e > 100 && 2 * pw / 400 / f->ge > .7f) {
            if (++f->ced == 10)
                say(f, "answer tone heard, level %.0f", sqrt(e));
        } else
            f->ced = 0;
        f->g1 = f->g2 = f->ge = 0;
        f->gn = 0;
    }
}

void fax_audio(void *ctx, const int16_t *rx, int16_t *tx, int n) {
    fax *f = ctx;
    for (int i = 0; i < n; i++, f->now++) {
        int was = busy(f);
        float o = f->state == OVER ? 0 : send1(f) * f->amp;
        if (f->bms && busy(f) && f->page == f->bpage && f->q[f->qh & 15].kind == FAST &&
            f->q[f->qh & 15].data == f->data + f->off[f->page] &&
            f->bitpos >= f->bshare * f->len[f->page] * 8) {
            f->bend = f->now + MS(f->bms);
            say(f, "TEST: silence for %d ms", f->bms);
            f->bms = 0;
        }
        if (f->now < f->bend)
            o = 0;
        tx[i] = o > 32767 ? 32767 : o < -32767 ? -32767 : o;
        if (f->state == OVER)
            goto rec;
        /* deaf while sending, and for a moment after: line interfaces return an echo. While calling (1100 Hz)
         * we keep listening. */
        if (busy(f) && f->state != WAIT_DIS) {
            f->quiet = f->now + MS(70);
            f->carrier = 0;
            f->env = 0;
            f->in = f->replied = 0;
        } else if (f->now > f->quiet && !(busy(f) && f->q[f->qh & 15].kind == DTMF))
            hear(f, rx[i]);
        if (was && !busy(f)) {
            if (f->state == CLOSING) {
                f->result = f->tries;
                f->state = OVER;
                continue;
            }
            if (f->state != WAIT_DIS)
                f->deadline = f->now + MS(3000);
        }
        if (f->state == WAIT_DIS) {
            if (!busy(f) && !f->carrier && !f->ced && !f->replied) {
                push(f, (seg){.kind = TONE, .hz = 1100, .n = MS(500)});
                silence(f, 3000);
            } /* calling tone */
            if ((f->carrier || f->ced > 3) && busy(f)) {
                f->qh = f->qt;
                f->sn = 0;
            }
            if (f->now > f->giveup && !f->carrier) {
                say(f, "no fax machine answered");
                f->result = -1;
                f->state = OVER;
            }
        }
        if (!busy(f)) {
            if (f->replied && (!f->carrier || f->now - f->lastcar > MS(20))) {
                f->replied = 0;
                f->in = 0;
                act(f, f->reply);
            } else if (f->deadline && f->now > f->deadline && !f->carrier && f->state != WAIT_DIS) {
                f->deadline = 0;
                timeout(f);
            }
        }
    rec:
        if (f->rec) {
            int16_t s[2] = {rx[i], tx[i]};
            fwrite(s, 2, 2, f->rec);
        }
    }
}
fax *fax_new(const uint8_t *d, const int *len, int pages, int rate, int fine, const char *ident, double dbm0,
             int wait) {
    fax *f = calloc(1, sizeof *f);
    int t = 0;
    f->len = malloc(pages * sizeof(int));
    f->off = malloc(pages * sizeof(int));
    for (int i = 0; i < pages; i++) {
        f->len[i] = len[i];
        f->off[i] = t;
        t += len[i];
    }
    f->own = malloc(t);
    memcpy(f->own, d, t);
    f->data = f->own;
    f->pages = pages;
    f->rate = rate;
    f->fine = fine;
    snprintf(f->ident, 21, "%s", ident);
    f->amp = 32767 * pow(10, (dbm0 - 3.14) / 20);
    f->giveup = (long)wait * FS;
    f->state = WAIT_DIS;
    f->gap = 75;
    return f;
}
void fax_2d(fax *f, const uint8_t *d, const int *len) {
    int t = 0;
    f->len2 = malloc(f->pages * sizeof(int));
    for (int i = 0; i < f->pages; i++)
        t += f->len2[i] = len[i];
    f->own2 = malloc(t);
    memcpy(f->own2, d, t);
}
void fax_break(fax *f, int page, double share, int ms) {
    f->bpage = page;
    f->bshare = share;
    f->bms = ms;
}
void fax_dial(fax *f, const char *d, int lead) {
    int n = strlen(d);
    uint8_t *b = malloc(n + 1);
    memcpy(b, d, n + 1);
    silence(f, lead);
    push(f, (seg){.kind = DTMF, .bits = b, .data = b, .n = (long)n * MS(200)});
    silence(f, 1500);
}
void fax_gap(fax *f, int ms) {
    f->gap = ms;
}
int fax_event(fax *f, char *b, int n) {
    if (f->et == f->eh)
        return 0;
    snprintf(b, n, "%s", f->ev[f->et]);
    f->et = (f->et + 1) % NEV;
    return 1;
}
int fax_result(fax *f) {
    return f->result;
}
int fax_sent(fax *f) {
    return f->page;
}
int fax_record(fax *f, const char *p) {
    if (!(f->rec = fopen(p, "wb")))
        return -1;
    setvbuf(f->rec, NULL, _IOFBF, 120 << 20); /* 1 hour: no disk writes from the USB thread */
    return 0;
}
void fax_free(fax *f) {
    if (f->rec)
        fclose(f->rec);
    while (f->qh != f->qt)
        free(f->q[f->qh++ & 15].bits);
    free(f->own);
    free(f->own2);
    free(f->len2);
    free(f->len);
    free(f->off);
    free(f);
}
