/* For C functions run by the Newton's ARM610 as 'BinCFunctions; also compiled for the Mac (HOST) by the
   tests. Arguments arrive as pointers to pointers to Refs. Nothing here may call the ROM, so no object can
   move meanwhile. Must compile to position independent ARMv3: no library calls, no division, no 16-bit types,
   no constant arrays. */
typedef unsigned char u8;
typedef unsigned int u32;
/* Packages are paged in on demand. A load that also moves its pointer could move it twice if it faults and is
   run again, so the compiler is kept from making any (tools/build.py checks). */
#define KEEP(v) ({ __asm__("" : "+r"(v)); })
#ifndef HOST
typedef u32 **RefArg;
#define ENTRY __attribute__((section(".text.entry"))) int entry
#define ISPTR(r) ((**(r) & 3) == 1)
#define DATA(o) ((u8 *)((o) + 3))
#define LENGTH(o) ((int)(*(o) >> 8) - 12)
static inline __attribute__((always_inline)) u32 *object(RefArg r) {
    u32 *o = (u32 *)(**r - 1);
    KEEP(o);
    while (*o & 32) {
        o = (u32 *)(o[2] - 1);
        KEEP(o);
    } /* moved: word 2 is its new Ref (ROM 1D99F4) */
    return o;
}
#endif
