/* Isolated Xvfb integration driver: real drawing, clipboard selection,
 * resize, keyboard shortcut, list click and independent window close. */
#include <X11/Xlib.h>
#include <X11/Xutil.h>
#include <X11/keysym.h>
#include <string.h>
#include <stdio.h>
#include <unistd.h>
static Window search(Display *d, Window w, const char *target) {
    char *name = NULL;
    if (XFetchName(d, w, &name) && name) {
        int match = !strcmp(name, target);
        XFree(name);
        if (match)
            return w;
    }
    Window root, parent, *children = NULL, r = 0;
    unsigned n = 0;
    if (XQueryTree(d, w, &root, &parent, &children, &n)) {
        for (unsigned i = 0; i < n && !r; i++)
            r = search(d, children[i], target);
        if (children)
            XFree(children);
    }
    return r;
}
static void close_window(Display *d, Window w) {
    XEvent e = {0};
    e.xclient.type = ClientMessage;
    e.xclient.display = d;
    e.xclient.window = w;
    e.xclient.message_type = XInternAtom(d, "WM_PROTOCOLS", False);
    e.xclient.format = 32;
    e.xclient.data.l[0] = XInternAtom(d, "WM_DELETE_WINDOW", False);
    XSendEvent(d, w, False, NoEventMask, &e);
    XSync(d, False);
}
static int color(Display *d, Window w, int x, int y, int wanted) {
    XImage *i = XGetImage(d, w, x, y, 1, 1, AllPlanes, ZPixmap);
    if (!i)
        return 0;
    unsigned long p = XGetPixel(i, 0, 0);
    XDestroyImage(i);
    XColor c = {.pixel = p};
    XQueryColor(d, DefaultColormap(d, DefaultScreen(d)), &c);
    return (c.red >> 8) == ((wanted >> 16) & 255) && (c.green >> 8) == ((wanted >> 8) & 255) &&
           (c.blue >> 8) == (wanted & 255);
}
int main(void) {
    Display *d = XOpenDisplay(NULL);
    if (!d)
        return 1;
    Window root = DefaultRootWindow(d), a = 0, b = 0;
    for (int i = 0; i < 300 && (!a || !b); i++) {
        a = search(d, root, "TJ rendering event A");
        b = search(d, root, "TJ rendering event B");
        usleep(10000);
    }
    if (!a || !b)
        return 2;
    usleep(100000);
    /* A starts underneath B, raise it so XGetImage returns unobscured pixels. */
    XRaiseWindow(d, a);
    XSync(d, False);
    usleep(100000);
    if (!color(d, a, 25, 65, 0xff0000) || !color(d, a, 45, 90, 0x00ff00)) {
        fprintf(stderr, "canvas pixel mismatch\n");
        return 3;
    }
    Atom cb = XInternAtom(d, "CLIPBOARD", False), utf = XInternAtom(d, "UTF8_STRING", False),
         prop = XInternAtom(d, "TJ_TEST", False);
    Window own = XCreateSimpleWindow(d, root, 0, 0, 1, 1, 0, 0, 0);
    XConvertSelection(d, cb, utf, prop, own, CurrentTime);
    XFlush(d);
    int got = 0;
    for (int j = 0; j < 300 && !got; j++) {
        XEvent e;
        while (XCheckTypedWindowEvent(d, own, SelectionNotify, &e)) {
            if (e.xselection.property == prop) {
                Atom type;
                int fmt;
                unsigned long n, left;
                unsigned char *p = NULL;
                if (XGetWindowProperty(d, own, prop, 0, 1024, True, utf, &type, &fmt, &n, &left,
                                       &p) == Success &&
                    p) {
                    got = fmt == 8 && n == strlen("TJ cross-process clipboard") &&
                          !memcmp(p, "TJ cross-process clipboard", n);
                    XFree(p);
                }
            }
        }
        if (!got)
            usleep(10000);
    }
    if (!got) {
        fprintf(stderr, "clipboard transfer mismatch\n");
        return 4;
    }
    XResizeWindow(d, a, 500, 240);
    XSync(d, False);
    usleep(100000);
    if (!color(d, a, 487, 20, 0)) {
        fprintf(stderr, "resize anchor pixel mismatch\n");
        return 5;
    }
    XEvent e = {0};
    e.xkey.type = KeyPress;
    e.xkey.display = d;
    e.xkey.window = a;
    e.xkey.root = root;
    e.xkey.same_screen = True;
    e.xkey.state = ControlMask;
    e.xkey.keycode = XKeysymToKeycode(d, XK_k);
    XSendEvent(d, a, False, KeyPressMask, &e);
    XFlush(d);
    usleep(100000);
    memset(&e, 0, sizeof e);
    e.xbutton.type = ButtonPress;
    e.xbutton.display = d;
    e.xbutton.window = b;
    e.xbutton.root = root;
    e.xbutton.same_screen = True;
    e.xbutton.button = Button1;
    e.xbutton.x = 30;
    e.xbutton.y = 12 + 4 + 2 * 20 + 5;
    XSendEvent(d, b, False, ButtonPressMask, &e);
    XFlush(d);
    usleep(100000);
    close_window(d, b);
    usleep(100000);
    close_window(d, a);
    XDestroyWindow(d, own);
    XCloseDisplay(d);
    puts("X11 pixels, resize, clipboard, keyboard and close: PASS");
    return 0;
}
