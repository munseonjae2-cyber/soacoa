#ifndef NC_ENGINE_H
#define NC_ENGINE_H
#include "win.h"

typedef struct { int x,y,w,h; } Box;
typedef struct { int w,h; uint32_t *pix; } Frame;
typedef struct { int x,y,score; uint32_t values[8]; } Anchor;
typedef struct { Frame image; Anchor anchor[2]; } Reference;
typedef struct { HWND window; DWORD pid; WCHAR title[768], cls[256], app[4096]; } Target;
typedef struct { Target *items; unsigned count,capacity; } Targets;
typedef struct { WCHAR path[600], name[81]; Reference ref; } Sample;
typedef struct { Sample *items; unsigned count,capacity; } Samples;
typedef struct { Frame frame; Box bounds; } Shot;
typedef struct { Box box; int sample, ambiguous; } Match;
typedef struct {
    int unreadable;
    Samples samples;
    Target target;
    Shot shot;
    Box highlight;
    unsigned revision;
} Session;

void *alloc(size_t);
void *grow(void *,size_t);
void release(void *);
unsigned wlen(const WCHAR *);
void wcopy(WCHAR *,unsigned,const WCHAR *);
void wnumber(WCHAR *,unsigned,unsigned);
int wequal(const WCHAR *,const WCHAR *);
void hex(char *,const unsigned char *,unsigned);
int min(int,int); int max(int,int); int absint(int);
int boxeq(Box,Box);
void clear_frame(Frame *);
void clear_shot(Shot *);
void clear_samples(Samples *);
void clear_session(Session *);
int build_reference(Reference *,Frame);
Frame crop(const Frame *,Box);
int same_image(const Frame *,const Frame *);
Match match_frame(const Frame *,const Samples *,int,const volatile int *);
int stopped(const volatile int *);
void stop_set(volatile int *,int);
Targets windows(void);
void free_targets(Targets *);
const WCHAR *set_target(Session *,const Target *);
void setup_store(void);
const WCHAR *load_samples(Session *);
const WCHAR *learn(Session *,Box,const WCHAR *);
const WCHAR *remove_sample(Session *,int);
const WCHAR *capture(const Target *,Shot *,const volatile int *);
const WCHAR *press(const Target *,Box,Box,const Samples *,int,const volatile int *);
const WCHAR *run_once(Session *,int,volatile int *);
const WCHAR *test_once(Session *,int,volatile int *);
#endif
