/* Looks at an HDLC frame as the modem passes it on: octets with DLE doubled, FCS included, then DLE ETX CR
   LF. call kFrame with (data)  returns 0: not complete yet, 1: complete, 2: complete and its FCS is right, so
   the modem's OK is certain */
#include "native.h"
static inline __attribute__((always_inline)) int frame(const u8 *p, int n) {
    int i, k, dle = 0;
    u32 crc = 0xffff;
    if (n < 4)
        return 0;
    for (i = 0; i < n - 4; i++) {
        u32 b = p[i];
        if (b == 16 && !dle) {
            dle = 1;
            continue;
        }
        dle = 0;
        crc ^= b;
        for (k = 0; k < 8; k++) {
            KEEP(k);
            crc = crc & 1 ? crc >> 1 ^ 0x8408 : crc >> 1;
        }
    }
    if (dle || p[n - 4] != 16 || p[n - 3] != 3)
        return 0; /* an even number of DLEs is data, not an end mark */
    return n >= 9 && crc == 0xf0b8 ? 2 : 1;
}
#ifdef HOST
int host_frame(const u8 *p, int n) {
    return frame(p, n);
}
#else
ENTRY(RefArg rcvr, RefArg data) {
    u32 *d;
    if (!ISPTR(data))
        return 0;
    d = object(data);
    return frame(DATA(d), LENGTH(d)) << 2;
}
#endif
