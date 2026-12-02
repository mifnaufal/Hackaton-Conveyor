/*
 * A/B sorting conveyor controller. Simulation only; not a physical machine controller.
 *
 * Machine: one belt of 7 cells (0..6). A scanner reads the box label at cell 2 and a
 * photo-eye sees whether a box is at the diverter (cell 6). Each tick the belt moves every
 * box one cell while the motor runs; the box at cell 6 leaves into lane A when the diverter
 * points to A, otherwise straight into lane B.
 *
 * Protocol CONVEYOR/2 over stdin/stdout, one line per tick:
 *   in : tick scan label pe_div full_a full_b start stop reset      (label 0=A 1=B)
 *   out: tick RUN|STOP A|B STOPPED|RUNNING|HOLDING|JAMMED|READY track
 * track is the controller's own belief about cells 2..6, e.g. "A.B.." ('.' = empty).
 */
#include <stdio.h>
#include <string.h>

#ifdef __QNXNTO__
#define PLATFORM "qnx"
#else
#define PLATFORM "host"
#endif
#if defined(DEMO_HELD_START_BUG)
#define VARIANT "restart-bug"
#elif defined(DEMO_TRACKING_BUG)
#define VARIANT "sort-bug"
#else
#define VARIANT "fixed"
#endif

#define SCANNER 2
#define DIVERTER 6
#define EMPTY '.'

enum State { STOPPED, RUNNING, HOLDING, JAMMED, READY };
static const char *const names[] = {"STOPPED", "RUNNING", "HOLDING", "JAMMED", "READY"};

struct Controller {
    enum State state;
    char cell[DIVERTER + 1];      /* tracking register; only cells SCANNER..DIVERTER are used */
    unsigned prev_start, ran;     /* ran: the previous command was RUN, so every box moved */
};

struct Frame { unsigned scan, label, pe_div, full_a, full_b, start, stop, reset; };

static void clear_tracking(struct Controller *c)
{
    for (int i = SCANNER; i <= DIVERTER; i++) c->cell[i] = EMPTY;
}

static char decision_label(const struct Controller *c)
{
#ifdef DEMO_TRACKING_BUG
    return c->cell[DIVERTER - 1];  /* off by one: decides with the box behind the diverter */
#else
    return c->cell[DIVERTER];
#endif
}

static void step(struct Controller *c, const struct Frame *f)
{
    unsigned new_start = f->start && !c->prev_start;

    if (c->ran) {  /* the belt moved one cell: shift the register; cell 6 left into a lane */
        for (int i = DIVERTER; i > SCANNER; i--) c->cell[i] = c->cell[i - 1];
        c->cell[SCANNER] = EMPTY;
    }
    if (f->scan && c->cell[SCANNER] == EMPTY) c->cell[SCANNER] = f->label ? 'B' : 'A';

    if (c->state == JAMMED) {
        if (f->reset && !f->pe_div) {
            clear_tracking(c);  /* the operator cleared the jam zone by hand */
            c->state = READY;
#ifdef DEMO_HELD_START_BUG
            if (f->start) c->state = RUNNING;
#endif
        }
    } else if (f->stop) {
        c->state = STOPPED;
    } else {
        if ((c->state == READY || c->state == STOPPED) && new_start && !f->reset) c->state = RUNNING;
        if (c->state == RUNNING || c->state == HOLDING) {
            unsigned expected = c->cell[DIVERTER] != EMPTY;
            if (f->pe_div != expected) {
                c->state = JAMMED;  /* a tracked box did not arrive, or an unknown box did */
            } else if (expected && (c->cell[DIVERTER] == 'A' ? f->full_a : f->full_b)) {
                c->state = HOLDING;  /* its lane is full: wait at the diverter */
            } else {
                c->state = RUNNING;
            }
        }
    }
    c->prev_start = f->start;
    c->ran = c->state == RUNNING;
}

int main(void)
{
    char line[96], extra, track[DIVERTER - SCANNER + 2];
    unsigned tick, previous = 0;
    char bits[8][2];
    struct Controller c = {STOPPED, {0}, 0, 0};
    clear_tracking(&c);
    puts("CONVEYOR/2 " PLATFORM " " VARIANT);
    if (fflush(stdout) == EOF) return 3;
    while (fgets(line, sizeof line, stdin)) {
        if (!strchr(line, '\n') || line[0] < '1' || line[0] > '9' ||
            sscanf(line, "%6u %1[01] %1[01] %1[01] %1[01] %1[01] %1[01] %1[01] %1[01] %c", &tick,
                   bits[0], bits[1], bits[2], bits[3], bits[4], bits[5], bits[6], bits[7], &extra) != 9 ||
            tick != previous + 1) {
            fputs("Invalid sensor frame\n", stderr);
            return 2;
        }
        struct Frame f = {(unsigned)(bits[0][0] - '0'), (unsigned)(bits[1][0] - '0'), (unsigned)(bits[2][0] - '0'),
                          (unsigned)(bits[3][0] - '0'), (unsigned)(bits[4][0] - '0'), (unsigned)(bits[5][0] - '0'),
                          (unsigned)(bits[6][0] - '0'), (unsigned)(bits[7][0] - '0')};
        step(&c, &f);
        previous = tick;
        memcpy(track, c.cell + SCANNER, DIVERTER - SCANNER + 1);
        track[DIVERTER - SCANNER + 1] = '\0';
        printf("%u %s %c %s %s\n", tick, c.state == RUNNING ? "RUN" : "STOP",
               c.state == RUNNING && decision_label(&c) == 'A' ? 'A' : 'B', names[c.state], track);
        if (fflush(stdout) == EOF) return 3;
    }
    return ferror(stdin) ? 3 : 0;
}
