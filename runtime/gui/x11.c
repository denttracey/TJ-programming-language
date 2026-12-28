/* Main-thread-owned X11 GUI. Windows, widgets and retained drawing commands
 * are bounded; X events never retain managed pointers. */
#include "backend.h"
#include "image_input.h"
#include <X11/Xlib.h>
#include <X11/Xatom.h>
#include <X11/Xutil.h>
#include <X11/keysym.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <limits.h>
#include <time.h>
#include <locale.h>
#include <stdint.h>
#include <dlfcn.h>
#define MAX_WINDOWS 16
#define MAX_WIDGETS 128
#define MAX_DRAW 512
#define MAX_TEXT 4096
static Display *d;
static GC gc;
static XFontSet fonts[73];
static XIM im;
static Atom wm_delete, wm_protocols, clipboard, utf8, targets, selection_property;
static Atom drop_aware, drop_enter, drop_position, drop_status, drop_leave, drop_drop,
    drop_selection, drop_finished, drop_copy, drop_types, drop_uri_list, drop_property;
static char pending_drop[TJ_GUI_FILE_REPLY + 1];
static int drop_owner;
static int next_id = 1, active, events[256], head, used, overflow, ever_open;
static char result[MAX_TEXT + 1], cliptext[MAX_TEXT + 1];
static struct Win {
    int id, w, h, focus;
    Window x;
    XIC ic;
    int accepts_drop, drop_supported, drop_wait;
    Window drop_source;
} windows[MAX_WINDOWS];
static struct Widget {
    int id, owner, kind, x, y, w, h, value, enabled, right, bottom, font, shortcut, visible, scroll;
    size_t caret;
    char text[MAX_TEXT + 1];
} widgets[MAX_WIDGETS];
static struct Draw {
    int id, kind, a, b, c, d, color;
    XImage *image;
    char text[MAX_TEXT + 1];
} draws[MAX_DRAW];
static int number(const char *s, int max) {
    if (!*s)
        return -1;
    int n = 0;
    for (; *s; s++) {
        if (*s < '0' || *s > '9' || n > (max - (*s - '0')) / 10)
            return -1;
        n = n * 10 + *s - '0';
        if (n > max)
            return -1;
    }
    return n;
}
static struct Win *window_id(int id) {
    for (int i = 0; i < MAX_WINDOWS; i++)
        if (windows[i].id == id && id)
            return &windows[i];
    return NULL;
}
static struct Win *window_x(Window x) {
    for (int i = 0; i < MAX_WINDOWS; i++)
        if (windows[i].id && windows[i].x == x)
            return &windows[i];
    return NULL;
}
static struct Widget *find(int id) {
    for (int i = 0; i < MAX_WIDGETS; i++)
        if (widgets[i].id == id && id)
            return &widgets[i];
    return NULL;
}
static int newid(void) {
    return next_id >= INT_MAX - 2 ? 0 : next_id++;
}
static void enqueue(int id) {
    if (used == 256) {
        overflow = 1;
        return;
    }
    events[(head + used) % 256] = id;
    used++;
}
static unsigned long channel(unsigned long mask, unsigned v) {
    if (!mask)
        return 0;
    unsigned shift = 0;
    while (!(mask & 1)) {
        mask >>= 1;
        shift++;
    }
    return (((unsigned long)v * mask + 127) / 255) << shift;
}
static unsigned long rgb(int c) {
    Visual *v = DefaultVisual(d, DefaultScreen(d));
    if (v->class != TrueColor && v->class != DirectColor)
        return c ? WhitePixel(d, DefaultScreen(d)) : BlackPixel(d, DefaultScreen(d));
    return channel(v->red_mask, (c >> 16) & 255) | channel(v->green_mask, (c >> 8) & 255) |
           channel(v->blue_mask, c & 255);
}
/* The decoder is an optional desktop system library; never an interpreter. */
static XImage *decode_image(const char *path, int width, int height) {
    static void *lib;
    static int initialized;
    static void *(*new_loader)(const char *, void **);
    static int (*write_loader)(void *, const unsigned char *, size_t, void **);
    static int (*close_loader)(void *, void **);
    static void *(*get_pixbuf)(void *);
    static int (*get_width)(void *), (*get_height)(void *), (*get_channels)(void *),
        (*get_stride)(void *);
    static unsigned char *(*get_pixels)(void *);
    static void (*unref)(void *);
    if (!initialized) {
        initialized = 1;
        lib = dlopen("libgdk_pixbuf-2.0.so.0", RTLD_NOW | RTLD_LOCAL);
        if (!lib)
            return NULL;
#define IMG_SYM(v, n)                                                                              \
    do {                                                                                           \
        void *q = dlsym(lib, n);                                                                   \
        if (!q)                                                                                    \
            return NULL;                                                                           \
        memcpy(&v, &q, sizeof q);                                                                  \
    } while (0)
        IMG_SYM(new_loader, "gdk_pixbuf_loader_new_with_type");
        IMG_SYM(write_loader, "gdk_pixbuf_loader_write");
        IMG_SYM(close_loader, "gdk_pixbuf_loader_close");
        IMG_SYM(get_pixbuf, "gdk_pixbuf_loader_get_pixbuf");
        IMG_SYM(get_width, "gdk_pixbuf_get_width");
        IMG_SYM(get_height, "gdk_pixbuf_get_height");
        IMG_SYM(get_channels, "gdk_pixbuf_get_n_channels");
        IMG_SYM(get_stride, "gdk_pixbuf_get_rowstride");
        IMG_SYM(get_pixels, "gdk_pixbuf_get_pixels");
        IMG_SYM(unref, "g_object_unref");
#undef IMG_SYM
        initialized = 2;
    }
    if (initialized != 2)
        return NULL;
    size_t n;
    int w, h, kind;
    unsigned char *data = tj_img_read(path, &n, &w, &h, &kind);
    if (!data)
        return NULL;
    void *loader = new_loader(kind == 1 ? "png" : "jpeg", NULL);
    if (!loader) {
        free(data);
        return NULL;
    }
    int ok = write_loader(loader, data, n, NULL);
    free(data);
    int complete = close_loader(loader, NULL);
    void *pix = ok && complete ? get_pixbuf(loader) : NULL;
    XImage *out = NULL;
    if (pix && get_width(pix) == w && get_height(pix) == h) {
        int channels = get_channels(pix), stride = get_stride(pix);
        unsigned char *p = get_pixels(pix);
        if (p && (channels == 3 || channels == 4) && stride >= w * channels) {
            int screen = DefaultScreen(d);
            out = XCreateImage(d, DefaultVisual(d, screen), DefaultDepth(d, screen), ZPixmap, 0,
                               NULL, width, height, 32, 0);
            if (out) {
                out->data = calloc((size_t)out->bytes_per_line, height);
                if (!out->data) {
                    XDestroyImage(out);
                    out = NULL;
                } else
                    for (int y = 0; y < height; y++)
                        for (int x = 0; x < width; x++) {
                            unsigned char *q =
                                p + (y * h / height) * stride + (x * w / width) * channels;
                            int alpha = channels == 4 ? q[3] : 255;
                            int r = (q[0] * alpha + 255 * (255 - alpha) + 127) / 255,
                                g = (q[1] * alpha + 255 * (255 - alpha) + 127) / 255,
                                b = (q[2] * alpha + 255 * (255 - alpha) + 127) / 255;
                            XPutPixel(out, x, y, rgb((r << 16) | (g << 8) | b));
                        }
            }
        }
    }
    unref(loader);
    return out;
}
static int hex(char c) {
    if (c >= '0' && c <= '9')
        return c - '0';
    if (c >= 'a' && c <= 'f')
        return c - 'a' + 10;
    if (c >= 'A' && c <= 'F')
        return c - 'A' + 10;
    return -1;
}
static XFontSet font(int size) {
    if (size < 8 || size > 72)
        size = 14;
    if (!fonts[size]) {
        char pattern[128];
        snprintf(pattern, sizeof pattern, "-*-*-medium-r-normal--%d-*-*-*-*-*-*-*", size);
        char **missing = NULL, *def = NULL;
        int n = 0;
        fonts[size] = XCreateFontSet(d, pattern, &missing, &n, &def);
        if (missing)
            XFreeStringList(missing);
    }
    return fonts[size];
}
static void text(Window w, int x, int y, const char *s, int size) {
    XFontSet f = font(size);
    if (f)
        Xutf8DrawString(d, w, f, gc, x, y, s, (int)strlen(s));
    else
        XDrawString(d, w, gc, x, y, s, (int)strlen(s));
}
static int rows(const char *t) {
    int n = 1;
    for (; *t; t++)
        if (*t == '\n')
            n++;
    return n;
}
static void table_row(struct Win *w, struct Widget *v, const char *start, size_t n, int y,
                      int columns, int highlighted, int header) {
    int cell = (v->w - 6) / columns;
    int height = v->y + v->h - 2 - y;
    if (height > 20)
        height = 20;
    if (cell < 1 || height <= 0)
        return;
    XSetForeground(d, gc, rgb(header ? 0xe5e5e5 : highlighted ? 0x316ba5 : 0xffffff));
    XFillRectangle(d, w->x, gc, v->x + 3, y, v->w - 6, height);
    size_t offset = 0;
    for (int k = 0; k < columns; k++) {
        size_t end = offset;
        while (end < n && start[end] != '\t')
            end++;
        char label[MAX_TEXT + 1];
        memcpy(label, start + offset, end - offset);
        label[end - offset] = 0;
        XRectangle clip = {(short)(v->x + 3 + k * cell), (short)y, (unsigned short)cell,
                           (unsigned short)height};
        if (clip.height > 0) {
            XSetClipRectangles(d, gc, 0, 0, &clip, 1, Unsorted);
            XSetForeground(d, gc, rgb(highlighted ? 0xffffff : 0));
            text(w->x, v->x + 6 + k * cell, y + 15, label, v->font);
            XSetForeground(d, gc, rgb(0xaaaaaa));
            XDrawLine(d, w->x, gc, v->x + 3 + (k + 1) * cell - 1, y, v->x + 3 + (k + 1) * cell - 1,
                      y + height - 1);
        }
        offset = end < n ? end + 1 : end;
    }
    XSetClipMask(d, gc, None);
}
static void paint_table(struct Win *w, struct Widget *v) {
    const char *p = v->text, *end = strchr(p, '\n');
    if (!end)
        return;
    int columns = 1;
    for (const char *q = p; q < end; q++)
        if (*q == '\t')
            columns++;
    table_row(w, v, p, end - p, v->y + 4, columns, 0, 1);
    p = end + 1;
    int row = 0, visible = 0;
    while (1) {
        end = strchr(p, '\n');
        size_t n = end ? (size_t)(end - p) : strlen(p);
        if (row >= v->scroll) {
            int y = v->y + 24 + visible * 20;
            if (y >= v->y + v->h - 2)
                break;
            table_row(w, v, p, n, y, columns, row == v->value, 0);
            visible++;
        }
        if (!end)
            break;
        p = end + 1;
        row++;
    }
}
static int anchored_size(int available, int origin, int margin) {
    int size = available - origin - margin;
    return size < 12 ? 12 : size > 4096 ? 4096 : size;
}

static size_t previous_character(const char *text, size_t at) {
    if (at)
        do {
            at--;
        } while (at && ((unsigned char)text[at] & 0xc0) == 0x80);
    return at;
}

static size_t next_character(const char *text, size_t at) {
    if (text[at])
        do {
            at++;
        } while (((unsigned char)text[at] & 0xc0) == 0x80);
    return at;
}

static size_t line_start(const char *text, size_t at) {
    while (at && text[at - 1] != '\n')
        at--;
    return at;
}

static size_t line_end(const char *text, size_t at) {
    while (text[at] && text[at] != '\n')
        at++;
    return at;
}

static void reveal_caret(struct Widget *view) {
    int row = 0;
    for (size_t i = 0; i < view->caret; ++i)
        row += view->text[i] == '\n';
    int visible = (view->h - 4) / 20;
    if (visible < 1)
        visible = 1;
    if (row < view->scroll)
        view->scroll = row;
    else if (row >= view->scroll + visible)
        view->scroll = row - visible + 1;
}

static int text_width(struct Widget *view, const char *start, size_t length) {
    XFontSet selected = font(view->font);
    return selected ? Xutf8TextEscapement(selected, start, (int)length) : 8 * (int)length;
}

static void place_caret(struct Widget *view, int x, int y) {
    int row = view->scroll + (y - view->y - 4) / 20;
    size_t start = 0;
    while (row > 0) {
        size_t end = line_end(view->text, start);
        if (!view->text[end]) {
            view->caret = end;
            return;
        }
        start = end + 1;
        row--;
    }
    int relative = x - view->x - 6;
    size_t end = line_end(view->text, start);
    size_t at = start;
    int width = 0;
    while (at < end) {
        size_t after = next_character(view->text, at);
        int next = text_width(view, view->text + start, after - start);
        if (relative < width + (next - width) / 2)
            break;
        at = after;
        width = next;
    }
    view->caret = at;
}

/* Keep caret offsets at UTF-8 character boundaries when editing the byte buffer. */
static void editor_key(struct Widget *view, KeySym key, const char *input, int bytes,
                       unsigned state) {
    size_t length = strlen(view->text);
    size_t start = view->caret, end = start;
    if (key == XK_BackSpace)
        start = previous_character(view->text, start);
    else if (key == XK_Delete)
        end = next_character(view->text, end);
    else if (key == XK_Left)
        view->caret = previous_character(view->text, start);
    else if (key == XK_Right)
        view->caret = next_character(view->text, end);
    else if (key == XK_Home)
        view->caret = state & ControlMask ? 0 : line_start(view->text, start);
    else if (key == XK_End)
        view->caret = state & ControlMask ? length : line_end(view->text, end);
    else if (key == XK_Up || key == XK_Down) {
        size_t line = line_start(view->text, start);
        size_t target = line;
        if (key == XK_Up && line)
            target = line_start(view->text, line - 1);
        else if (key == XK_Down && view->text[line_end(view->text, line)])
            target = line_end(view->text, line) + 1;
        if (line != target) {
            for (size_t at = line; at < start && view->text[target] != '\n' && view->text[target];
                 at = next_character(view->text, at))
                target = next_character(view->text, target);
            view->caret = target;
        }
    } else if (!(state & ControlMask)) {
        if (key == XK_Return || key == XK_KP_Enter) {
            input = "\n";
            bytes = 1;
        } else {
            for (int i = 0; i < bytes; i++)
                if ((unsigned char)input[i] < 32 || input[i] == 127)
                    return;
        }
        if (bytes > 0 && length + (size_t)bytes <= MAX_TEXT) {
            memmove(view->text + start + bytes, view->text + start, length - start + 1);
            memcpy(view->text + start, input, (size_t)bytes);
            view->caret = start + (size_t)bytes;
        }
    }
    if (start != end) {
        memmove(view->text + start, view->text + end, length - end + 1);
        view->caret = start;
    }
    reveal_caret(view);
}
/* Draw retained controls and clip each control to its current bounds. */
static void paint(struct Win *w) {
    if (!d || !w || !w->x)
        return;
    int s = DefaultScreen(d);
    XClearWindow(d, w->x);
    for (int i = 0; i < MAX_WIDGETS; i++) {
        struct Widget *v = &widgets[i];
        if (!v->id || v->owner != w->id || !v->visible)
            continue;
        XSetForeground(d, gc, v->enabled ? BlackPixel(d, s) : rgb(0x888888));
        if (v->kind != 1 && v->kind != 4)
            XDrawRectangle(d, w->x, gc, v->x, v->y, v->w - 1, v->h - 1);
        if (w->focus == v->id)
            XDrawRectangle(d, w->x, gc, v->x + 2, v->y + 2, v->w - 5, v->h - 5);
        if (v->kind == 5) {
            XFillRectangle(d, w->x, gc, v->x + 2, v->y + 2, (unsigned)(v->w - 4) * v->value / 100,
                           (unsigned)v->h - 4);
            continue;
        }
        XRectangle clip = {(short)(v->x + 2), (short)(v->y + 2), (unsigned short)(v->w - 4),
                           (unsigned short)(v->h - 4)};
        XSetClipRectangles(d, gc, 0, 0, &clip, 1, Unsorted);
        if (v->kind == 6) {
            for (int j = 0; j < MAX_DRAW; j++) {
                struct Draw *q = &draws[j];
                if (q->id != v->id)
                    continue;
                XSetForeground(d, gc, rgb(q->color));
                int x = v->x + q->a, y = v->y + q->b;
                if (q->kind == 6)
                    XFillRectangle(d, w->x, gc, x, y, q->c, q->d);
                else if (q->kind == 7)
                    XDrawLine(d, w->x, gc, x, y, v->x + q->c, v->y + q->d);
                else if (q->kind == 8)
                    text(w->x, x, y, q->text, 14);
                else if (q->kind == 21 && q->image) {
                    XPutImage(d, w->x, gc, q->image, 0, 0, x, y, q->c, q->d);
                } else if (q->kind == 13) {
                    const char *p = q->text;
                    for (int yy = 0; yy < q->d; yy++)
                        for (int xx = 0; xx < q->c; xx++) {
                            int c = 0;
                            for (int k = 0; k < 6; k++)
                                c = (c << 4) | hex(*p++);
                            XSetForeground(d, gc, rgb(c));
                            XDrawPoint(d, w->x, gc, x + xx, y + yy);
                        }
                }
            }
        } else if (v->kind == 9) {
            paint_table(w, v);
        } else if (v->kind == 7 || v->kind == 8 || v->kind == 10) {
            int row = 0, display = 0;
            const char *p = v->text;
            int start = v->scroll;
            while (1) {
                const char *end = strchr(p, '\n');
                size_t n = end ? (size_t)(end - p) : strlen(p);
                if (row >= start) {
                    char line[MAX_TEXT + 1];
                    memcpy(line, p, n);
                    line[n] = 0;
                    int y = v->y + 4 + display * 20;
                    XSetForeground(d, gc,
                                   rgb(v->kind == 8 && row == v->value ? 0x316ba5 : 0xffffff));
                    XFillRectangle(d, w->x, gc, v->x + 3, y, v->w - 6, 20);
                    XSetForeground(d, gc, rgb(v->kind == 8 && row == v->value ? 0xffffff : 0));
                    text(w->x, v->x + 6, y + 15, line, v->font);
                    if (v->kind == 10 && w->focus == v->id && v->caret >= (size_t)(p - v->text) &&
                        v->caret <= (size_t)(p - v->text) + n) {
                        int x = v->x + 6 + text_width(v, p, v->caret - (size_t)(p - v->text));
                        XDrawLine(d, w->x, gc, x, y + 2, x, y + 17);
                    }
                    if (++display * 20 >= v->h - 4)
                        break;
                }
                if (!end)
                    break;
                p = end + 1;
                row++;
            }
        } else {
            int offset = 6;
            if (v->kind == 4) {
                XDrawRectangle(d, w->x, gc, v->x + 4, v->y + v->h / 2 - 7, 14, 14);
                if (v->value) {
                    XDrawLine(d, w->x, gc, v->x + 6, v->y + v->h / 2, v->x + 10,
                              v->y + v->h / 2 + 4);
                    XDrawLine(d, w->x, gc, v->x + 10, v->y + v->h / 2 + 4, v->x + 16,
                              v->y + v->h / 2 - 5);
                }
                offset = 24;
            }
            text(w->x, v->x + offset, v->y + v->h / 2 + 5, v->text, v->font);
        }
        XSetClipMask(d, gc, None);
    }
    XFlush(d);
}
static void clear_draws(int id) {
    int j = 0;
    for (int i = 0; i < MAX_DRAW; i++)
        if (draws[i].id) {
            if (draws[i].id == id) {
                if (draws[i].image)
                    XDestroyImage(draws[i].image);
            } else {
                if (j != i)
                    draws[j] = draws[i];
                j++;
            }
        }
    for (; j < MAX_DRAW; j++)
        memset(&draws[j], 0, sizeof draws[j]);
}
static void remove_widget(struct Widget *v) {
    int id = v->id;
    struct Win *w = window_id(v->owner);
    if (w && w->focus == id)
        w->focus = 0;
    clear_draws(id);
    v->id = 0;
}
static void destroy(struct Win *w, int already) {
    if (!w)
        return;
    int id = w->id;
    for (int i = 0; i < MAX_WIDGETS; i++)
        if (widgets[i].owner == id && widgets[i].id)
            remove_widget(&widgets[i]);
    if (drop_owner == id)
        drop_owner = 0;
    if (w->ic)
        XDestroyIC(w->ic);
    if (!already && w->x)
        XDestroyWindow(d, w->x);
    memset(w, 0, sizeof *w);
    if (active == id) {
        active = 0;
        for (int i = 0; i < MAX_WINDOWS; i++)
            if (windows[i].id) {
                active = windows[i].id;
                break;
            }
    }
    XFlush(d);
}
static int initialize(void) {
    if (d)
        return 1;
    setlocale(LC_CTYPE, "");
    XSetLocaleModifiers("");
    d = XOpenDisplay(NULL);
    if (!d && ever_open) {
        struct timespec t = {0, 20000000};
        nanosleep(&t, NULL);
        d = XOpenDisplay(NULL);
    }
    if (!d)
        return 0;
    int s = DefaultScreen(d);
    gc = XCreateGC(d, RootWindow(d, s), 0, NULL);
    if (!gc) {
        tj_gui_os_close();
        return 0;
    }
    wm_delete = XInternAtom(d, "WM_DELETE_WINDOW", False);
    wm_protocols = XInternAtom(d, "WM_PROTOCOLS", False);
    utf8 = XInternAtom(d, "UTF8_STRING", False);
    clipboard = XInternAtom(d, "CLIPBOARD", False);
    targets = XInternAtom(d, "TARGETS", False);
    selection_property = XInternAtom(d, "TJ_CLIPBOARD", False);
    font(14);
    im = XOpenIM(d, NULL, NULL, NULL);
    return 1;
}
static int create(const char *title, int w, int h) {
    if (w < 80 || h < 80 || !initialize())
        return 0;
    struct Win *v = NULL;
    for (int i = 0; i < MAX_WINDOWS; i++)
        if (!windows[i].id) {
            v = &windows[i];
            break;
        }
    if (!v)
        return 0;
    int id = newid();
    if (!id)
        return 0;
    int s = DefaultScreen(d);
    Window x =
        XCreateSimpleWindow(d, RootWindow(d, s), 0, 0, w, h, 0, BlackPixel(d, s), WhitePixel(d, s));
    if (!x)
        return 0;
    *v = (struct Win){.id = id, .w = w, .h = h, .x = x};
    active = id;
    ever_open = 1;
    XStoreName(d, x, title);
    Atom name = XInternAtom(d, "_NET_WM_NAME", False);
    XChangeProperty(d, x, name, utf8, 8, PropModeReplace, (const unsigned char *)title,
                    (int)strlen(title));
    XSetWMProtocols(d, x, &wm_delete, 1);
    XSelectInput(d, x,
                 ExposureMask | StructureNotifyMask | ButtonPressMask | KeyPressMask |
                     FocusChangeMask | PropertyChangeMask);
    if (im)
        v->ic = XCreateIC(im, XNInputStyle, XIMPreeditNothing | XIMStatusNothing, XNClientWindow, x,
                          XNFocusWindow, x, NULL);
    XMapWindow(d, x);
    XFlush(d);
    return id;
}
int tj_gui_os_open(const char *t, int w, int h) {
    return !active && create(t, w, h) > 0;
}
int tj_gui_os_add(int kind, const char *t, int x, int y, int w, int h) {
    if (!window_id(active))
        return -1;
    struct Widget *v = NULL;
    for (int i = 0; i < MAX_WIDGETS; i++)
        if (!widgets[i].id) {
            v = &widgets[i];
            break;
        }
    if (!v)
        return -1;
    int id = newid();
    if (!id)
        return -1;
    *v = (struct Widget){.id = id,
                         .owner = active,
                         .kind = kind,
                         .x = x,
                         .y = y,
                         .w = w,
                         .h = h,
                         .value = kind == 5 ? atoi(t) : 0,
                         .enabled = 1,
                         .right = -1,
                         .bottom = -1,
                         .font = 14,
                         .visible = 1};
    strcpy(v->text, t);
    if (kind == 10) {
        v->caret = strlen(t);
        reveal_caret(v);
    }
    paint(window_id(active));
    return id;
}
int tj_gui_os_set(int id, const char *t) {
    struct Widget *v = find(id);
    if (!v || v->kind == 6)
        return 0;
    if (v->kind == 4 || v->kind == 5 || v->kind == 8 || v->kind == 9) {
        int n = number(t, v->kind == 4   ? 1
                          : v->kind == 5 ? 100
                                         : rows(v->text) - (v->kind == 9 ? 2 : 1));
        if (n < 0)
            return 0;
        v->value = n;
        if ((v->kind == 8 || v->kind == 9) &&
            (n < v->scroll || n >= v->scroll + (v->h - (v->kind == 9 ? 24 : 4)) / 20))
            v->scroll = n;
    } else {
        strcpy(v->text, t);
        if (v->kind == 7) {
            int n = rows(t) - (v->h - 4) / 20;
            v->scroll = n > 0 ? n : 0;
        } else if (v->kind == 10) {
            v->caret = strlen(t);
            reveal_caret(v);
        }
    }
    paint(window_id(v->owner));
    return 1;
}
const char *tj_gui_os_get(int id) {
    struct Widget *v = find(id);
    if (!v || v->kind == 6)
        return NULL;
    if (v->kind == 4 || v->kind == 5 || v->kind == 8 || v->kind == 9) {
        snprintf(result, sizeof result, "%d", v->value);
        return result;
    }
    return v->text;
}
static void activate(struct Widget *v) {
    if (!v || !v->enabled || !v->visible)
        return;
    if (v->kind == 4)
        v->value = !v->value;
    if (v->kind == 2 || v->kind == 4)
        enqueue(v->id);
    paint(window_id(v->owner));
}
static int focusable(struct Widget *v, int owner) {
    return v->id && v->owner == owner && v->enabled && v->visible &&
           (v->kind == 2 || v->kind == 3 || v->kind == 4 || v->kind == 7 || v->kind == 8 ||
            v->kind == 9 || v->kind == 10);
}
/* Clipboard data is sent on demand by the window that owns the selection. */
static void selection_request(XSelectionRequestEvent *r) {
    XEvent e = {0};
    e.xselection.type = SelectionNotify;
    e.xselection.display = r->display;
    e.xselection.requestor = r->requestor;
    e.xselection.selection = r->selection;
    e.xselection.target = r->target;
    e.xselection.time = r->time;
    e.xselection.property = None;
    Atom p = r->property == None ? r->target : r->property;
    if (r->selection == clipboard && r->target == targets) {
        Atom a[] = {targets, utf8};
        XChangeProperty(d, r->requestor, p, XA_ATOM, 32, PropModeReplace, (unsigned char *)a, 2);
        e.xselection.property = p;
    } else if (r->selection == clipboard && r->target == utf8) {
        XChangeProperty(d, r->requestor, p, utf8, 8, PropModeReplace, (unsigned char *)cliptext,
                        (int)strlen(cliptext));
        e.xselection.property = p;
    }
    XSendEvent(d, r->requestor, False, 0, &e);
    XFlush(d);
}
/* XDND v5 file drops. Keep the selection transfer bounded and accept only
 * local file URLs. Paths use the same encoded records as modal selection. */
static void dnd_atoms(void) {
    drop_aware = XInternAtom(d, "XdndAware", False);
    drop_enter = XInternAtom(d, "XdndEnter", False);
    drop_position = XInternAtom(d, "XdndPosition", False);
    drop_status = XInternAtom(d, "XdndStatus", False);
    drop_leave = XInternAtom(d, "XdndLeave", False);
    drop_drop = XInternAtom(d, "XdndDrop", False);
    drop_selection = XInternAtom(d, "XdndSelection", False);
    drop_finished = XInternAtom(d, "XdndFinished", False);
    drop_copy = XInternAtom(d, "XdndActionCopy", False);
    drop_types = XInternAtom(d, "XdndTypeList", False);
    drop_uri_list = XInternAtom(d, "text/uri-list", False);
    drop_property = XInternAtom(d, "TJ_DROPPED_FILES", False);
}

static int dnd_paths(const unsigned char *data, size_t length) {
    size_t pos = 0, used = 0, count = 0;
    pending_drop[0] = 0;
    while (pos < length) {
        size_t start = pos;
        while (pos < length && data[pos] != '\r' && data[pos] != '\n')
            pos++;
        size_t end = pos;
        while (pos < length && (data[pos] == '\r' || data[pos] == '\n'))
            pos++;
        if (start == end || data[start] == '#')
            continue;
        if (end - start < 8 || memcmp(data + start, "file://", 7))
            return 0;
        start += 7;
        if (end - start >= 10 && !memcmp(data + start, "localhost/", 10))
            start += 9;
        if (data[start] != '/')
            return 0;
        char path[4097];
        size_t n = 0;
        while (start < end && n < sizeof path - 1) {
            unsigned char byte = data[start++];
            if (byte == '%') {
                if (end - start < 2)
                    return 0;
                int hi = hex((char)data[start++]), lo = hex((char)data[start++]);
                if (hi < 0 || lo < 0)
                    return 0;
                byte = (unsigned char)(hi * 16 + lo);
            }
            if (!byte)
                return 0;
            path[n++] = (char)byte;
        }
        path[n] = 0;
        if (start != end || ++count > TJ_GUI_MAX_FILES ||
            !tj_gui_append_path(pending_drop, &used, path))
            return 0;
    }
    return count > 0;
}

static void dnd_reply(struct Win *w, Atom type, long flags, long action) {
    XEvent reply = {0};
    reply.xclient.type = ClientMessage;
    reply.xclient.display = d;
    reply.xclient.window = w->drop_source;
    reply.xclient.message_type = type;
    reply.xclient.format = 32;
    reply.xclient.data.l[0] = (long)w->x;
    reply.xclient.data.l[1] = flags;
    reply.xclient.data.l[type == drop_status ? 4 : 2] = action;
    XSendEvent(d, w->drop_source, False, 0, &reply);
    XFlush(d);
}

static int dnd_event(struct Win *w, XEvent *e) {
    if (!w->accepts_drop)
        return 0;
    if (e->type == SelectionNotify && e->xselection.selection == drop_selection && w->drop_wait) {
        Atom type;
        unsigned long count, remaining;
        int format;
        unsigned char *data = NULL;
        int ok = !drop_owner && e->xselection.property == drop_property &&
                 XGetWindowProperty(d, w->x, drop_property, 0, 16384, True, drop_uri_list,
                                    &type, &format, &count, &remaining, &data) == Success &&
                 type == drop_uri_list && format == 8 && !remaining && data &&
                 dnd_paths(data, count);
        if (data)
            XFree(data);
        if (ok)
            drop_owner = w->id;
        dnd_reply(w, drop_finished, ok, ok ? (long)drop_copy : 0);
        w->drop_wait = 0;
        w->drop_source = 0;
        return 1;
    }
    if (e->type != ClientMessage || e->xclient.format != 32)
        return 0;
    const XClientMessageEvent *message = &e->xclient;
    Window source = (Window)message->data.l[0];
    if (message->message_type == drop_enter && !w->drop_wait && source) {
        w->drop_source = source;
        w->drop_supported = 0;
        if (message->data.l[1] & 1) {
            Atom type;
            int format;
            unsigned long count, remaining;
            unsigned char *data = NULL;
            if (XGetWindowProperty(d, source, drop_types, 0, 64, False, XA_ATOM,
                                   &type, &format, &count, &remaining, &data) == Success &&
                type == XA_ATOM && format == 32 && data) {
                const Atom *offers = (const Atom *)data;
                for (unsigned long i = 0; i < count; i++)
                    w->drop_supported |= offers[i] == drop_uri_list;
            }
            if (data)
                XFree(data);
        } else {
            for (int i = 2; i <= 4; i++)
                w->drop_supported |= (Atom)message->data.l[i] == drop_uri_list;
        }
        return 1;
    }
    if (!source || source != w->drop_source)
        return 0;
    if (message->message_type == drop_position) {
        int ok = w->drop_supported && !drop_owner && !w->drop_wait;
        dnd_reply(w, drop_status, ok ? 3 : 0, ok ? (long)drop_copy : 0);
        return 1;
    }
    if (message->message_type == drop_drop) {
        if (w->drop_supported && !drop_owner && !w->drop_wait) {
            w->drop_wait = 1;
            XConvertSelection(d, drop_selection, drop_uri_list, drop_property, w->x,
                              (Time)message->data.l[2]);
            XFlush(d);
        } else {
            dnd_reply(w, drop_finished, 0, 0);
        }
        return 1;
    }
    if (message->message_type == drop_leave && !w->drop_wait) {
        w->drop_source = 0;
        return 1;
    }
    return 0;
}

/* Reduce X events to widget actions and queue only integer IDs for TJ. */
static void process(XEvent *e) {
    if (e->type == SelectionRequest) {
        selection_request(&e->xselectionrequest);
        return;
    }
    if (XFilterEvent(e, None))
        return;
    struct Win *w = window_x(e->xany.window);
    if (!w || dnd_event(w, e))
        return;
    if (e->type == DestroyNotify ||
        (e->type == ClientMessage && e->xclient.message_type == wm_protocols &&
         (Atom)e->xclient.data.l[0] == wm_delete)) {
        int id = w->id;
        destroy(w, e->type == DestroyNotify);
        enqueue(-id - 2);
        return;
    }
    if (e->type == ConfigureNotify) {
        w->w = e->xconfigure.width;
        w->h = e->xconfigure.height;
        for (int i = 0; i < MAX_WIDGETS; i++) {
            struct Widget *v = &widgets[i];
            if (v->id && v->owner == w->id) {
                if (v->right >= 0)
                    v->w = anchored_size(w->w, v->x, v->right);
                if (v->bottom >= 0)
                    v->h = anchored_size(w->h, v->y, v->bottom);
            }
        }
        paint(w);
    }
    if (e->type == Expose && e->xexpose.count == 0)
        paint(w);
    if (e->type == FocusIn && w->ic)
        XSetICFocus(w->ic);
    if (e->type == FocusOut && w->ic)
        XUnsetICFocus(w->ic);
    if (e->type == ButtonPress && (e->xbutton.button == Button4 || e->xbutton.button == Button5)) {
        for (int i = 0; i < MAX_WIDGETS; i++) {
            struct Widget *v = &widgets[i];
            if (v->id && v->owner == w->id && v->visible &&
                (v->kind == 7 || v->kind == 8 || v->kind == 9 || v->kind == 10) &&
                e->xbutton.x >= v->x && e->xbutton.x < v->x + v->w && e->xbutton.y >= v->y &&
                e->xbutton.y < v->y + v->h) {
                int n = v->scroll + (e->xbutton.button == Button4 ? -1 : 1),
                    max = rows(v->text) - (v->kind == 9 ? 2 : 1);
                v->scroll = n < 0 ? 0 : n > max ? max : n;
                paint(w);
                break;
            }
        }
    }
    if (e->type == ButtonPress && e->xbutton.button == Button1) {
        w->focus = 0;
        for (int i = MAX_WIDGETS - 1; i >= 0; i--) {
            struct Widget *v = &widgets[i];
            if (focusable(v, w->id) && e->xbutton.x >= v->x && e->xbutton.x < v->x + v->w &&
                e->xbutton.y >= v->y && e->xbutton.y < v->y + v->h) {
                w->focus = v->id;
                if (v->kind == 8 || v->kind == 9) {
                    int base = v->kind == 9 ? 24 : 4;
                    int row = v->scroll + (e->xbutton.y - v->y - base) / 20;
                    if (e->xbutton.y >= v->y + base && row >= 0 &&
                        row < rows(v->text) - (v->kind == 9 ? 1 : 0)) {
                        v->value = row;
                        enqueue(v->id);
                    }
                } else if (v->kind == 10)
                    place_caret(v, e->xbutton.x, e->xbutton.y);
                else
                    activate(v);
                break;
            }
        }
        paint(w);
    }
    if (e->type == KeyPress) {
        char buf[128];
        KeySym key = NoSymbol;
        Status status = 0;
        int n = w->ic ? Xutf8LookupString(w->ic, &e->xkey, buf, sizeof buf, &key, &status)
                      : XLookupString(&e->xkey, buf, sizeof buf, &key, NULL);
        if (status == XBufferOverflow)
            n = 0;
        struct Widget *v = find(w->focus);
        if (e->xkey.state & ControlMask) {
            int handled = 0;
            for (int k = 0; k < MAX_WIDGETS; k++) {
                struct Widget *q = &widgets[k];
                if (q->owner == w->id && q->shortcut &&
                    (key == (KeySym)q->shortcut || key == (KeySym)(q->shortcut - 32))) {
                    activate(q);
                    handled = 1;
                    break;
                }
            }
            if (handled)
                return;
        }
        if (key == XK_Tab || key == XK_ISO_Left_Tab) {
            int start = v ? (int)(v - widgets) : -1;
            int dir = (e->xkey.state & ShiftMask) ? -1 : 1;
            for (int i = 1; i <= MAX_WIDGETS; i++) {
                int k = (start + dir * i + 2 * MAX_WIDGETS) % MAX_WIDGETS;
                if (focusable(&widgets[k], w->id)) {
                    w->focus = widgets[k].id;
                    break;
                }
            }
        } else if (v && v->enabled && (v->kind == 8 || v->kind == 9) &&
                   (key == XK_Up || key == XK_Down)) {
            int n = v->value + (key == XK_Up ? -1 : 1);
            if (n >= 0 && n < rows(v->text) - (v->kind == 9 ? 1 : 0)) {
                v->value = n;
                if (n < v->scroll || n >= v->scroll + (v->h - (v->kind == 9 ? 24 : 4)) / 20)
                    v->scroll = n;
                enqueue(v->id);
            }
        } else if (v && v->enabled && v->kind == 10) {
            if (n < 0 || n > (int)sizeof buf)
                n = 0;
            if (!w->ic && n > 0 && (unsigned char)buf[0] >= 128)
                n = 0;
            editor_key(v, key, buf, n, e->xkey.state);
        } else if (v && v->enabled && (key == XK_Return || key == XK_space) && v->kind != 3)
            activate(v);
        else if (v && v->enabled && v->kind == 3) {
            size_t len = strlen(v->text);
            if (key == XK_BackSpace && len) {
                do {
                    len--;
                } while (len && ((unsigned char)v->text[len] & 0xc0) == 0x80);
                v->text[len] = 0;
            } else if (n > 0 && n <= (int)sizeof buf && len + (size_t)n <= MAX_TEXT &&
                       (unsigned char)buf[0] >= 32 && !(e->xkey.state & ControlMask)) {
                if (!memchr(buf, 0, n)) {
                    memcpy(v->text + len, buf, n);
                    v->text[len + n] = 0;
                }
            }
        }
        paint(w);
    }
}
int tj_gui_os_poll(void) {
    if (!d)
        return -1;
    if (overflow)
        return -1;
    for (int i = 0; i < 64 && !used && !overflow && XPending(d); i++) {
        XEvent e;
        XNextEvent(d, &e);
        process(&e);
    }
    if (overflow)
        return -1;
    if (used) {
        int id = events[head];
        head = (head + 1) % 256;
        used--;
        return id;
    }
    return active ? 0 : -2;
}
int tj_gui_os_command(int op, int id, const char *t, int a, int b, int c, int e, int color) {
    struct Win *w = window_id(id);
    struct Widget *v = find(id);
    if (op == 1)
        return create(t, a, b);
    if (op == 2) {
        if (!w)
            return 0;
        active = id;
        return 1;
    }
    if (op == 3) {
        if (!w)
            return 0;
        destroy(w, 0);
        return 1;
    }
    if (op == 9) {
        w = window_id(active);
        if (!w)
            return 0;
        strcpy(cliptext, t);
        XSetSelectionOwner(d, clipboard, w->x, CurrentTime);
        XFlush(d);
        return XGetSelectionOwner(d, clipboard) == w->x;
    }
    if (!v)
        return 0;
    w = window_id(v->owner);
    if (op == 4) {
        if (c < 12 || e < 12)
            return 0;
        v->x = a;
        v->y = b;
        v->w = c;
        v->h = e;
        v->right = -1;
        v->bottom = -1;
    } else if (op == 10) {
        v->right = a;
        v->w = anchored_size(w->w, v->x, a);
    } else if (op == 23) {
        v->bottom = a;
        v->h = anchored_size(w->h, v->y, a);
    } else if (op == 22) {
        if (v->kind != 8)
            return 0;
        strcpy(v->text, t);
        v->value = 0;
        v->scroll = 0;
    } else if (op == 11) {
        if (a > 1)
            return 0;
        v->enabled = a;
        if (!a && w->focus == id)
            w->focus = 0;
    } else if (op == 12) {
        remove_widget(v);
    } else if (op == 15) {
        if (!focusable(v, w->id))
            return 0;
        w->focus = id;
    } else if (op == 14) {
        if (a < 8 || a > 72 || !font(a))
            return 0;
        v->font = a;
    } else if (op == 16) {
        if (a < 97 || a > 122 || v->kind != 2)
            return 0;
        v->shortcut = a;
    } else if (op == 17) {
        if (a > 1)
            return 0;
        v->visible = a;
        if (!a && w->focus == id)
            w->focus = 0;
    } else if (op == 18) {
        return 0;
    } else {
        if (v->kind != 6)
            return 0;
        if (op == 5) {
            clear_draws(id);
        } else if (op == 6 || op == 7 || op == 8 || op == 13 || op == 21) {
            if (op == 13) {
                if (c < 1 || e < 1 || c * e > 682 || strlen(t) != (size_t)c * e * 6)
                    return 0;
                for (const char *p = t; *p; p++)
                    if (hex(*p) < 0)
                        return 0;
            }
            struct Draw *q = NULL;
            for (int i = 0; i < MAX_DRAW; i++)
                if (!draws[i].id) {
                    q = &draws[i];
                    break;
                }
            if (!q)
                return 0;
            XImage *image = NULL;
            if (op == 21) {
                int count = 0;
                for (int i = 0; i < MAX_DRAW; i++)
                    if (draws[i].id && draws[i].image)
                        count++;
                if (count >= 16 || c < 1 || e < 1 || c > TJ_IMAGE_DIM || e > TJ_IMAGE_DIM)
                    return 0;
                image = decode_image(t, c, e);
                if (!image)
                    return 0;
            }
            *q = (struct Draw){.id = id,
                               .kind = op,
                               .a = a,
                               .b = b,
                               .c = c,
                               .d = e,
                               .color = color,
                               .image = image};
            strcpy(q->text, t);
        } else
            return 0;
    }
    paint(w);
    return 1;
}
/* GTK3 is optional and dynamically loaded only for desktop file dialogs.
 * GTK owns global event and type state, so keep the provider loaded for
 * the lifetime of the process. */
/* GTK is loaded only when a dialog is used. This is the public GSList ABI. */
typedef struct TJGtkFileList {
    void *data;
    struct TJGtkFileList *next;
} TJGtkFileList;

static const char *file_dialog(int op, const char *title) {
    static void *lib;
    static int loaded;
    static int (*init)(int *, char ***);
    static void *(*new_dialog)(const char *, void *, int, const char *, ...);
    static int (*run)(void *);
    static char *(*filename)(void *);
    static TJGtkFileList *(*filenames)(void *);
    static void (*multi)(void *, int);
    static void (*free_list)(TJGtkFileList *, void (*)(void *));
    static void (*destroy_widget)(void *);
    static void (*free_text)(void *);
    static int (*pending)(void);
    static int (*iterate)(int);
    if (!loaded) {
        loaded = 1;
        lib = dlopen("libgtk-3.so.0", RTLD_NOW | RTLD_LOCAL);
        if (!lib)
            return NULL;
#define SYM(v, n)                                                                                  \
    do {                                                                                           \
        void *p = dlsym(lib, n);                                                                   \
        if (!p)                                                                                    \
            return NULL;                                                                           \
        memcpy(&v, &p, sizeof p);                                                                  \
    } while (0)
        SYM(init, "gtk_init_check");
        SYM(new_dialog, "gtk_file_chooser_dialog_new");
        SYM(run, "gtk_dialog_run");
        SYM(filename, "gtk_file_chooser_get_filename");
        SYM(filenames, "gtk_file_chooser_get_filenames");
        SYM(multi, "gtk_file_chooser_set_select_multiple");
        SYM(free_list, "g_slist_free_full");
        SYM(destroy_widget, "gtk_widget_destroy");
        SYM(free_text, "g_free");
        SYM(pending, "gtk_events_pending");
        SYM(iterate, "gtk_main_iteration_do");
#undef SYM
        if (!init(NULL, NULL))
            return NULL;
        loaded = 2;
    }
    if (loaded != 2)
        return NULL;
    void *dialog = new_dialog(title, NULL,
                              op == 3   ? 2
                              : op == 4 ? 1
                                        : 0,
                              "_Cancel", -6, op == 4 ? "_Save" : "_Open", -3, NULL);
    if (!dialog)
        return NULL;
    static char paths[TJ_GUI_FILE_REPLY + 1];
    char *reply = op == 10 ? paths : result;
    reply[0] = 0;
    if (op == 10)
        multi(dialog, 1);
    int code = run(dialog), ok = 1;
    if (code == -3 && op == 10) {
        TJGtkFileList *list = filenames(dialog);
        size_t used = 0, count = 0;
        for (TJGtkFileList *file = list; file; file = file->next) {
            if (++count > TJ_GUI_MAX_FILES || !tj_gui_append_path(paths, &used, file->data)) {
                ok = 0;
                break;
            }
        }
        free_list(list, free_text);
    } else if (code == -3) {
        char *p = filename(dialog);
        if (!p || strlen(p) > MAX_TEXT)
            ok = 0;
        else
            strcpy(result, p);
        if (p)
            free_text(p);
    }
    destroy_widget(dialog);
    for (int i = 0; i < 64 && pending(); i++)
        iterate(0);
    return ok ? reply : NULL;
}
const char *tj_gui_os_query(int op, int id, const char *t) {
    if (op == 8)
        return "x11";
    if (op == 9)
        return "1000";
    if (op == 7) {
        snprintf(result, sizeof result, "%d", active);
        return result;
    }
    if (!d)
        return NULL;
    struct Win *w = window_id(id);
    if (op == 11 && w) {
        if (!w->accepts_drop) {
            dnd_atoms();
            unsigned long version = 5;
            XChangeProperty(d, w->x, drop_aware, XA_ATOM, 32, PropModeReplace,
                            (unsigned char *)&version, 1);
            XFlush(d);
            w->accepts_drop = 1;
        }
        if (drop_owner == id) {
            drop_owner = 0;
            return pending_drop;
        }
        return "";
    }
    if (op == 5 && w) {
        snprintf(result, sizeof result, "%d %d", w->w, w->h);
        return result;
    }
    if ((op >= 2 && op <= 4) || op == 10)
        return file_dialog(op, t);
    if (op == 6) {
        XFontSet f = font(id ? id : 14);
        int n = f ? Xutf8TextEscapement(f, t, strlen(t)) : 8 * (int)strlen(t);
        snprintf(result, sizeof result, "%d", n);
        return result;
    }
    if (op == 1) {
        w = window_id(active);
        if (!w)
            return NULL;
        Window owner = XGetSelectionOwner(d, clipboard);
        if (!owner)
            return "";
        if (window_x(owner))
            return cliptext; /* bounded synchronous selection transfer, no INCR */
        XDeleteProperty(d, w->x, selection_property);
        XConvertSelection(d, clipboard, utf8, selection_property, w->x, CurrentTime);
        XFlush(d);
        for (int i = 0; i < 100; i++) {
            XEvent e;
            while (XCheckTypedWindowEvent(d, w->x, SelectionNotify, &e)) {
                if (e.xselection.selection != clipboard || e.xselection.target != utf8 ||
                    e.xselection.property == None)
                    continue;
                Atom type;
                int format;
                unsigned long n, left;
                unsigned char *p = NULL;
                int ok = XGetWindowProperty(d, w->x, selection_property, 0, 1025, True, utf8, &type,
                                            &format, &n, &left, &p) == Success &&
                         type == utf8 && format == 8 && !left && n <= MAX_TEXT && p &&
                         !memchr(p, 0, n);
                if (ok) {
                    memcpy(result, p, n);
                    result[n] = 0;
                }
                if (p)
                    XFree(p);
                return ok ? result : NULL;
            }
            struct timespec delay = {0, 10000000};
            nanosleep(&delay, NULL);
        }
        return NULL;
    }
    return NULL;
}
void tj_gui_os_close(void) {
    if (d) {
        for (int i = 0; i < MAX_WINDOWS; i++)
            if (windows[i].id)
                destroy(&windows[i], 0);
        if (im)
            XCloseIM(im);
        for (int i = 8; i <= 72; i++)
            if (fonts[i])
                XFreeFontSet(d, fonts[i]);
        if (gc)
            XFreeGC(d, gc);
        XCloseDisplay(d);
    }
    d = NULL;
    gc = 0;
    memset(fonts, 0, sizeof fonts);
    im = NULL;
    active = head = used = overflow = 0;
    cliptext[0] = 0;
    memset(widgets, 0, sizeof widgets);
    memset(draws, 0, sizeof draws);
}
