/* T.4 one-dimensional decoder, run by the Newton's own ARM610 as a 'BinCFunction.
   Called from NewtonScript as  call kDecode with (state, data, bits, tables). */
#include "native.h"
#ifdef HOST
#define W(x) __builtin_bswap32(x)
#else
#define W(x) (x)
#endif

/* state: big-endian words, the first five set from NewtonScript (StuffLong), the rest zero at the start of a
   page. For two-dimensional pages two scan lines follow, one bit per dot: the one being built and the one
   above it. */
enum {
    SH,
    YSH,
    OX,
    OY,
    TWOD,
    ACC,
    NB,
    DLE,
    END,
    X,
    BLACK,
    LINE,
    MODE,
    EOLS,
    LAST,
    LASTN,
    TWO,
    RUNS,
    LOST,
    WHICH,
    NSTATE
};
enum {
    CODES,
    HUNT,
    ZEROS,
    TAG
}; /* MODE: reading codes, looking for an EOL, inside an EOL's zeros, at the bit after an EOL (2-D pages) */
#define ROWB 32
#define WD 232
#define HT 256
#define DOTS 1728
#define LINEB (DOTS / 8)
#define INL static inline __attribute__((always_inline))

INL void fill(u8 *row, int a, int z) { /* dots a to z inclusive */
    u8 *q = row + (a >> 3), *r = row + (z >> 3);
    int k = 1, l = 255 >> (a & 7), m = 0xff00 >> ((z & 7) + 1);
    if (q == r) {
        *q |= l & m;
        return;
    }
    *q |= l;
    for (; KEEP(k), q + k < r; k++)
        q[k] = 255;
    *r |= m;
}
INL int next(const u8 *l, int p, int black) { /* first dot of this colour at or after p */
    int flip = black ? 0 : 255;
    while (p < DOTS) {
        int v = (l[p >> 3] ^ flip) & (255 >> (p & 7));
        if (v) {
            p &= ~7;
            while (!(v & 128)) {
                v <<= 1;
                p++;
            }
            return p;
        }
        p = (p | 7) + 1;
    }
    return DOTS;
}

/* data: compressed bytes as the modem sent them (DLE escaped), or an empty binary to say that there are no
   more. Returns line * 2, plus 1 when the page or the window is finished. */
INL int decode(int *st, const u8 *p, int n, u8 *bits, const u8 *tab) {
    u32 acc = W(st[ACC]), last = W(st[LAST]);
    int nb = W(st[NB]), x = W(st[X]), black = W(st[BLACK]), line = W(st[LINE]), mode = W(st[MODE]);
    int dle = W(st[DLE]), end = W(st[END]), eols = W(st[EOLS]), lastn = W(st[LASTN]);
    int two = W(st[TWO]), runs = W(st[RUNS]), lost = W(st[LOST]),
        which = W(st[WHICH]); /* this line is 2-D; runs left of a horizontal code; no good line above */
    const int sh = W(st[SH]), ysh = W(st[YSH]), ox = W(st[OX]), oy = W(st[OY]), twod = W(st[TWOD]);
    u8 *both = (u8 *)(st + NSTATE), *cur = both + which * LINEB, *ref = both + (1 - which) * LINEB;
    int i = 0, fin = 0;
    u8 *row;
    if (n == 0)
        end = 1;
newline:
    row = 0;
    if (line >= oy) {
        int r = line - oy;
        if (r >> ysh >= HT) {
            fin = 1;
            goto out;
        }
        if (!(r & ((1 << ysh) - 1)))
            row = bits + (r >> ysh) * ROWB;
    }
    for (;;) {
        int to, paint;
        while (nb <= 24 && i < n) {
            u32 b = p[i];
            i++;
            KEEP(i);
            if (dle) {
                dle = 0;
                if (b == 3) {
                    end = 1;
                    i = n;
                    break;
                }
            } else if (b == 16) {
                dle = 1;
                continue;
            }
            acc |= b << nb;
            nb += 8;
        }
        if (nb < 13) {
            if (!end)
                goto out; /* wait for more */
            if (nb <= 0) {
                fin = 1;
                goto out;
            }
        }
        if (mode == HUNT) {
            while (nb >= 11 && (acc & 2047)) {
                acc >>= 1;
                nb--;
            }
            if (nb >= 11)
                mode = ZEROS;
            else if (end) {
                fin = 1;
                goto out;
            }
            continue;
        }
        if (mode == ZEROS) {
            if (!acc) {
                nb = 0;
                continue;
            }
            while (!(acc & 1)) {
                acc >>= 1;
                nb--;
            }
            acc >>= 1;
            nb--;
            mode = twod ? TAG : CODES;
            black = 0;
            lastn = 0;
            runs = 0;
            if (x > 0) {
                if (twod) {
                    int k, *c;
                    if (x != DOTS)
                        lost = 1; /* damaged, so the lines built on it are too */
                    which ^= 1;
                    cur = both + which * LINEB;
                    ref = both + (1 - which) * LINEB;
                    for (c = (int *)cur, k = 0; k < LINEB / 4; k++) {
                        KEEP(k);
                        c[k] = 0;
                    }
                }
                x = 0;
                eols = 0;
                line++;
                goto newline;
            }
            if (++eols >= 4) {
                fin = 1;
                goto out;
            }
            continue;
        }
        if (mode == TAG) {
            two = !(acc & 1);
            acc >>= 1;
            nb--;
            mode = CODES;
            if (!two)
                lost = 0;
            else if (lost) {
                x = 1;
                mode = HUNT;
            }
            continue;
        }
        if (!(acc & 2047)) {
            mode = ZEROS;
            continue;
        }
        if (two && !runs) {
            int z = 0, b1, b2;
            if (x >= DOTS) {
                mode = HUNT;
                continue;
            }
            while (!(acc >> z & 1))
                z++;
            if (z == 2) {
                runs = 2;
                acc >>= 3;
                nb -= 3;
                continue;
            } /* horizontal: two run lengths follow */
            if (z > 5)
                goto damaged;
            b1 = x == 0 && !black ? 0 : x + 1;
            if (b1 > 0 && b1 <= DOTS && (ref[(b1 - 1) >> 3] >> (7 - ((b1 - 1) & 7)) & 1) != black)
                b1 = next(ref, b1, black);
            b1 = next(ref, b1, !black);
            if (z == 3) {
                b2 = next(ref, b1, black);
                to = b2;
                paint = black;
                z = 4;
            } /* pass */
            else {
                int d = z == 0   ? 0
                        : z == 1 ? 1
                                 : z - 2,
                    right = acc >> (z + 1) & 1; /* vertical: 0, or 1 to 3 to one side */
                to = right ? b1 + d : b1 - d;
                paint = black;
                black = !black;
                z = z == 0 ? 1 : z + 2;
            }
            if (z > nb) {
                fin = 1;
                goto out;
            }
            if (to < x || to > DOTS)
                goto damaged;
            acc >>= z;
            nb -= z;
            lastn = 0;
        } else {
            const u8 *t;
            u32 v;
            int len, run;
            if (!black)
                t = tab + (acc & 511) * 2;
            else if (acc & 15)
                t = tab + 1024 + (acc & 63) * 2;
            else
                t = tab + 1152 + (acc >> 4 & 511) * 2;
            v = t[0] << 8 | t[1];
            if (!v)
                goto damaged;
            len = v & 15;
            run = v >> 4;
            if (len > nb) {
                fin = 1;
                goto out;
            } /* only possible at the very end */
            last = acc;
            lastn = len;
            acc >>= len;
            nb -= len;
            to = x + run;
            paint = black;
            if (to > (twod ? DOTS : 4000)) {
                if (twod)
                    lost = 1;
                x = to;
                mode = HUNT;
                continue;
            }
            if (run < 64) {
                black = !black;
                if (runs)
                    runs--;
            }
        }
        if (paint && to > x) {
            if (twod)
                fill(cur, x, to - 1);
            if (row) {
                int a = (x - ox) >> sh, z = (to - 1 - ox) >> sh;
                if (a < 0)
                    a = 0;
                if (z >= WD)
                    z = WD - 1;
                if (a <= z)
                    fill(row, a, z);
            }
        }
        x = to;
        continue;
    damaged:
        {
            /* Perhaps the code before this one was damaged, and took the first zeros of an EOL with it */
            int z = 0, k;
            while (z < lastn && !(last >> (lastn - 1 - z) & 1))
                z++;
            for (k = 0; k < nb && !(acc >> k & 1); k++)
                z++;
            if (x == 0 || x == DOTS)
                x = 1; /* still counts as a line, but not as a good one */
            mode = z >= 11 ? ZEROS : HUNT;
            runs = 0;
        }
    }
out:
    st[ACC] = W(acc);
    st[LAST] = W(last);
    st[NB] = W(nb);
    st[X] = W(x);
    st[BLACK] = W(black);
    st[LINE] = W(line);
    st[MODE] = W(mode);
    st[DLE] = W(dle);
    st[END] = W(end);
    st[EOLS] = W(eols);
    st[LASTN] = W(lastn);
    st[TWO] = W(two);
    st[RUNS] = W(runs);
    st[LOST] = W(lost);
    st[WHICH] = W(which);
    return line << 1 | fin;
}
#ifdef HOST
int host_decode(int *st, const u8 *p, int n, u8 *bits, const u8 *tab) {
    return decode(st, p, n, bits, tab);
}
#else
ENTRY(RefArg rcvr, RefArg state, RefArg data, RefArg bits, RefArg tables) {
    if ((**state & 3) != 1 || (**data & 3) != 1 || (**bits & 3) != 1 || (**tables & 3) != 1)
        return 2; /* nil */
    u32 *s = object(state), *d = object(data), *b = object(bits), *t = object(tables);
    if (*s >> 8 < 12 + NSTATE * 4 || (s[3 + TWOD] && *s >> 8 < 12 + NSTATE * 4 + 2 * LINEB) ||
        *b >> 8 < 12 + 16 + ROWB * HT || *t >> 8 < 12 + 2176)
        return 2;
    return decode((int *)(s + 3), (u8 *)(d + 3), (*d >> 8) - 12, (u8 *)(b + 3) + 16, (u8 *)(t + 3)) << 2;
}
#endif
