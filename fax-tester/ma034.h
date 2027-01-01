/* Apple USB Modem (MA034, 05ac:1401) as a phone line: hook switch, line readings, 8000 Hz audio both ways. */
#ifndef MA034_H
#define MA034_H
#include <stdint.h>
/* called every few ms from the USB thread: n samples heard, n samples to send */
typedef void (*ma034_audio)(void *ctx, const int16_t *rx, int16_t *tx, int n);
int ma034_open(int verbose);                /* 0, or -1 with a message printed */
int ma034_start(ma034_audio cb, void *ctx); /* audio running */
int ma034_hook(int off);                    /* 1 = pick up, 0 = hang up (checked and retried) */
int ma034_read(int reg);                    /* line chip register, -1 on failure */
int ma034_write(int reg, int val);
int ma034_cmd(int op, int a, int b);
int ma034_jack(void);  /* last report: 4 unplugged, 5 plugged, -1 none yet */
int ma034_rings(void); /* ring notifications so far */
double ma034_now(void);
void ma034_stats(long *rx, long *tx, long *bad);
void ma034_close(void);
#endif
