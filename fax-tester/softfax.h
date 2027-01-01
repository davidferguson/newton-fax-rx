/* A fax machine that places a call, as pure signal processing: feed it what the line says, send what it
 * returns. 8000 Hz. */
#ifndef SOFTFAX_H
#define SOFTFAX_H
#include <stdint.h>
typedef struct fax fax;
/* data = pages of T.4 (MH) bytes joined together, LSB first; len[i] = bytes in page i; rate = 96, 72, 48 or
 * 24 */
fax *fax_new(const uint8_t *data, const int *len, int pages, int rate, int fine, const char *ident,
             double level_dbm0, int wait_seconds);
void fax_audio(void *f, const int16_t *rx, int16_t *tx, int n);
int fax_event(fax *f, char *buf, int size); /* next log line, 0 if none */
int fax_result(fax *f);                     /* 0 running, 1 all pages confirmed, -1 failed */
int fax_sent(fax *f);                       /* pages confirmed */
void fax_gap(fax *f, int ms);               /* silence before fast signals; the standard says 75 +- 20 */
void fax_2d(fax *f, const uint8_t *data, const int *len); /* the same pages in two-dimensional (MR) coding,
                                                             sent instead if the receiver accepts it */
void fax_break(fax *f, int page, double share,
               int ms); /* for tests: silence once, this far into a page (0 = first page) */
void fax_dial(fax *f, const char *digits,
              int lead_ms); /* tone dialling before the calling tone; call before fax_audio runs */
int fax_record(fax *f, const char *path); /* stereo raw 16-bit: left heard, right sent */
void fax_free(fax *f);
#endif
