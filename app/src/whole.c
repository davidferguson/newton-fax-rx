/* Did this page arrive whole? A sender ends each page with six end-of-line codes in a row (RTC). If the
   signal breaks off, the modem ends the data just as it does after a whole page, and only the missing RTC
   gives it away. call kWhole with (last stored chunk or NIL, rest of the data)  returns 1 if two EOLs follow
   each other with nothing between them */
#include "native.h"
typedef struct {
    int dle, zeros, state;
} scan; /* state: 0 = ordinary data, 1 = at the bit after an EOL, 2 = nothing but zeros since an EOL */
static inline __attribute__((always_inline)) int look(scan *s, const u8 *p, int n) {
    int i, k, dle = s->dle, zeros = s->zeros, state = s->state, found = 0;
    for (i = 0; i < n && !found; i++) {
        u32 b = p[i];
        if (b == 16 && !dle) {
            dle = 1;
            continue;
        }
        if (dle && b == 3)
            break; /* the modem's end mark */
        dle = 0;
        for (k = 0; k < 8; k++, b >>= 1) {
            KEEP(k);
            if (!(b & 1)) {
                zeros++;
                if (state == 1)
                    state = 2;
                continue;
            }
            if (zeros >= 11) {
                if (state == 2) {
                    found = 1;
                    break;
                }
                state = 1;
            } else
                state = state == 1 ? 2 : 0; /* a 1 straight after an EOL: the 2-D tag */
            zeros = 0;
        }
    }
    s->dle = dle;
    s->zeros = zeros;
    s->state = state;
    return found;
}
#ifdef HOST
int host_whole(const u8 *a, int na, const u8 *b, int nb) {
    scan s = {0, 0, 0};
    return look(&s, a, na) || look(&s, b, nb);
}
#else
ENTRY(RefArg rcvr, RefArg before, RefArg rest) {
    scan s;
    u32 *d;
    s.dle = s.zeros = s.state = 0;
    if (ISPTR(before)) {
        d = object(before);
        if (look(&s, DATA(d), LENGTH(d)))
            return 4;
    }
    if (ISPTR(rest)) {
        d = object(rest);
        if (look(&s, DATA(d), LENGTH(d)))
            return 4;
    }
    return 0;
}
#endif
