/* Phase K optional platform GUI: main thread only; backend owns plain C/OS data. */
#ifdef TJ_NATIVE_GUI
extern int tj_gui_os_open(const char *, int, int);
extern int tj_gui_os_add(int, const char *, int, int, int, int);
extern int tj_gui_os_set(int, const char *);
extern const char *tj_gui_os_get(int);
extern int tj_gui_os_poll(void);
extern void tj_gui_os_close(void);
extern int tj_gui_os_command(int, int, const char *, int, int, int, int, int);
extern const char *tj_gui_os_query(int, int, const char *);
#else
static int tj_gui_os_open(const char *t, int w, int h) {
    (void)t;
    (void)w;
    (void)h;
    return 0;
}
static int tj_gui_os_add(int k, const char *t, int x, int y, int w, int h) {
    (void)k;
    (void)t;
    (void)x;
    (void)y;
    (void)w;
    (void)h;
    return -1;
}
static int tj_gui_os_set(int i, const char *t) {
    (void)i;
    (void)t;
    return 0;
}
static const char *tj_gui_os_get(int i) {
    (void)i;
    return NULL;
}
static int tj_gui_os_poll(void) {
    return -1;
}
static void tj_gui_os_close(void) {
}
static int tj_gui_os_command(int op, int id, const char *t, int a, int b, int c, int d, int color) {
    (void)op;
    (void)id;
    (void)t;
    (void)a;
    (void)b;
    (void)c;
    (void)d;
    (void)color;
    return 0;
}
static const char *tj_gui_os_query(int op, int id, const char *t) {
    (void)op;
    (void)id;
    (void)t;
    return NULL;
}
#endif
/* The main mutator must also be running on the original native thread. */
static int tj_gui_owner(void) {
    return tj_current_mutator == &tj_main_mutator && pthread_equal(pthread_self(), tj_gc_owner);
}
/* Platform bridges take NUL-terminated UTF-8 and use bounded storage. */
static int tj_gui_text(V *v) {
    return v && v->tag == S && !tj_text_has_nul(v) && v->text_len <= 4096;
}
static int tj_gui_int(V *v, int lo, int hi) {
    return v && v->tag == I && v->x.i >= lo && v->x.i <= hi;
}
V *tj_gui_open(V *t, V *w, V *h) {
    if (!tj_gui_owner())
        return tj_throw(tj_string("GUI requires main thread"));
    if (!tj_gui_text(t) || !tj_gui_int(w, 80, 4096) || !tj_gui_int(h, 80, 4096))
        return tj_throw(tj_string("invalid GUI window"));
    return tj_bool(tj_gui_os_open(t->x.s, (int)w->x.i, (int)h->x.i));
}
V *tj_gui_add(V *k, V *t, V *x, V *y, V *w, V *h) {
    if (!tj_gui_owner())
        return tj_throw(tj_string("GUI requires main thread"));
    if (!tj_gui_int(k, 1, 10) || !tj_gui_text(t) || !tj_gui_int(x, 0, 4096) ||
        !tj_gui_int(y, 0, 4096) || !tj_gui_int(w, 12, 4096) || !tj_gui_int(h, 12, 4096))
        return tj_throw(tj_string("invalid GUI widget"));
    if (k->x.i == 9) {
        if (h->x.i < 44)
            return tj_throw(tj_string("invalid GUI table height"));
        int columns = 0, current = 1, rows = 0;
        for (size_t j = 0; j <= t->text_len; j++) {
            char ch = t->x.s[j];
            if (ch == '\t')
                current++;
            if (ch == '\n' || !ch) {
                if (!rows)
                    columns = current;
                else if (current != columns)
                    return tj_throw(tj_string("invalid GUI table row width"));
                if (current > 8 || ++rows > 65)
                    return tj_throw(tj_string("invalid GUI table bounds"));
                current = 1;
            }
        }
        if (rows < 2)
            return tj_throw(tj_string("GUI table requires data"));
    }
    if (k->x.i == 5) {
        int n = 0;
        if (!t->text_len || t->text_len > 3)
            return tj_throw(tj_string("invalid GUI progress"));
        for (size_t i = 0; i < t->text_len; i++) {
            if (t->x.s[i] < '0' || t->x.s[i] > '9')
                return tj_throw(tj_string("invalid GUI progress"));
            n = n * 10 + t->x.s[i] - '0';
        }
        if (n > 100)
            return tj_throw(tj_string("invalid GUI progress"));
    }
    int id = tj_gui_os_add(k->x.i, t->x.s, x->x.i, y->x.i, w->x.i, h->x.i);
    return id < 1 ? tj_throw(tj_string("GUI widget creation failed")) : tj_int(id);
}
V *tj_gui_set(V *i, V *t) {
    if (!tj_gui_owner())
        return tj_throw(tj_string("GUI requires main thread"));
    if (!tj_gui_int(i, 1, INT_MAX) || !tj_gui_text(t))
        return tj_throw(tj_string("invalid GUI text"));
    return tj_bool(tj_gui_os_set(i->x.i, t->x.s));
}
V *tj_gui_get(V *i) {
    if (!tj_gui_owner())
        return tj_throw(tj_string("GUI requires main thread"));
    if (!tj_gui_int(i, 1, INT_MAX))
        return tj_throw(tj_string("invalid GUI handle"));
    const char *s = tj_gui_os_get(i->x.i);
    return s ? tj_string((char *)s) : tj_throw(tj_string("stale GUI handle or oversized text"));
}
static void tj_gui_idle_pause(void *unused) {
    (void)unused;
    struct timespec interval = {0, 10000000};
    nanosleep(&interval, NULL);
}
V *tj_gui_poll(void) {
    if (!tj_gui_owner())
        return tj_throw(tj_string("GUI requires main thread"));
    int event = tj_gui_os_poll();
    if (!event || event == -2)
        tj_blocking_run(tj_gui_idle_pause, NULL);
    return tj_int(event);
}
V *tj_gui_close(void) {
    if (!tj_gui_owner())
        return tj_throw(tj_string("GUI requires main thread"));
    tj_gui_os_close();
    return tj_bool(1);
}

/* Commands carry bounded plain data, never foreign managed pointers. */
V *tj_gui_command(V *op, V *id, V *t, V *a, V *b, V *c, V *d, V *color) {
    if (!tj_gui_owner())
        return tj_throw(tj_string("GUI requires main thread"));
    if (!tj_gui_int(op, 1, 23) || !tj_gui_int(id, 0, INT_MAX - 2) || !tj_gui_text(t) ||
        !tj_gui_int(a, 0, 4096) || !tj_gui_int(b, 0, 4096) || !tj_gui_int(c, 0, 4096) ||
        !tj_gui_int(d, 0, 4096) || !tj_gui_int(color, 0, 0xffffff))
        return tj_throw(tj_string("invalid GUI command"));
    if (op->x.i == 19)
        return tj_int(tj_gui_os_poll());
    if (op->x.i == 22) {
        unsigned rows = 1;
        for (size_t j = 0; j < t->text_len; j++)
            rows += t->x.s[j] == '\n';
        if (rows > 64)
            return tj_throw(tj_string("GUI list capacity"));
    }
    return tj_int(
        tj_gui_os_command(op->x.i, id->x.i, t->x.s, a->x.i, b->x.i, c->x.i, d->x.i, color->x.i));
}
V *tj_gui_query(V *op, V *id, V *t) {
    if (!tj_gui_owner())
        return tj_throw(tj_string("GUI requires main thread"));
    if (!tj_gui_int(op, 1, 11) || !tj_gui_int(id, 0, INT_MAX - 2) || !tj_gui_text(t))
        return tj_throw(tj_string("invalid GUI query"));
    int operation = (int)op->x.i, handle = (int)id->x.i;
    if (operation == 6 && handle && (handle < 8 || handle > 72))
        return tj_throw(tj_string("invalid font size"));
    char text[4097];
    memcpy(text, t->x.s, t->text_len + 1);
    /* Keep modal dialogs on the OS main thread while allowing other mutators
     * to run. All inputs are copied; no managed allocation while parked. */
    const char *s;
    if ((operation <= 4 || operation == 10) && tj_parallel_mode) {
        tj_rt_unlock();
        tj_world_park();
        s = tj_gui_os_query(operation, handle, text);
        tj_world_resume();
        tj_rt_lock();
    } else
        s = tj_gui_os_query(operation, handle, text);
    size_t limit = operation >= 10 ? 65536 : 4096; /* TJ_GUI_FILE_REPLY in the backend ABI. */
    return s && strlen(s) <= limit ? tj_string((char *)s)
                                   : tj_throw(tj_string("GUI query unavailable or oversized"));
}
