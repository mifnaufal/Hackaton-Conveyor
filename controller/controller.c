/* Conveyor simulation only. Not a physical machine controller. */
#include <stdio.h>
#include <string.h>

#ifdef __QNXNTO__
#define PLATFORM "qnx"
#else
#define PLATFORM "host"
#endif
#ifdef DEMO_HELD_START_BUG
#define VARIANT "bug"
#else
#define VARIANT "fixed"
#endif

enum State { STOPPED, RUNNING, JAMMED, READY };
static const char *const names[] = {"STOPPED", "RUNNING", "JAMMED", "READY"};
struct Controller {
    enum State state;
    unsigned armed_at, prev_start, prev_inlet;
};

static void step(struct Controller *c, unsigned tick, unsigned inlet,
                 unsigned outlet, unsigned start, unsigned reset)
{
    unsigned new_start = start && !c->prev_start;
    unsigned new_package = inlet && !c->prev_inlet;
    if (c->state == JAMMED) {
        if (reset && !inlet && !outlet) {
            c->state = READY;
            c->armed_at = 0;
#ifdef DEMO_HELD_START_BUG
            if (start) c->state = RUNNING;
#endif
        }
    } else {
        if ((c->state == READY || c->state == STOPPED) && new_start && !reset) {
            c->state = RUNNING;
            if (inlet) new_package = 1;
        }
        if (c->state == RUNNING) {
            if (outlet) c->armed_at = 0;
            if (new_package && !outlet && !c->armed_at) c->armed_at = tick;
            if (c->armed_at && tick - c->armed_at >= 6) c->state = JAMMED;
        }
    }
    c->prev_start = start;
    c->prev_inlet = inlet;
}

int main(void)
{
    char line[80], extra;
    unsigned tick, previous = 0;
    char bits[4][2];
    struct Controller c = {STOPPED, 0, 0, 0};
    puts("CONVEYOR/1 " PLATFORM " " VARIANT);
    if (fflush(stdout) == EOF) return 3;
    while (fgets(line, sizeof line, stdin)) {
        if (!strchr(line, '\n') || line[0] < '1' || line[0] > '9' ||
            sscanf(line, "%6u %1[01] %1[01] %1[01] %1[01] %c", &tick,
                   bits[0], bits[1], bits[2], bits[3], &extra) != 5 || tick != previous + 1) {
            fputs("Invalid sensor frame\n", stderr);
            return 2;
        }
        step(&c, tick, (unsigned)(bits[0][0] - '0'), (unsigned)(bits[1][0] - '0'),
             (unsigned)(bits[2][0] - '0'), (unsigned)(bits[3][0] - '0'));
        previous = tick;
        printf("%u %s %s\n", tick, c.state == RUNNING ? "RUN" : "STOP", names[c.state]);
        if (fflush(stdout) == EOF) return 3;
    }
    return ferror(stdin) ? 3 : 0;
}
