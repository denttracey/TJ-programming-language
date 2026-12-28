/* Test-only X11 event driver. Targets the isolated Xvfb window by title. */
#include <X11/Xlib.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
static Window search(Display *d, Window w) {
    char *name = NULL;
    if (XFetchName(d, w, &name) && name) {
        int match = !strcmp(name, "TJ event qualification");
        XFree(name);
        if (match)
            return w;
    }
    Window root, parent, *children = NULL, result = 0;
    unsigned n = 0;
    if (XQueryTree(d, w, &root, &parent, &children, &n)) {
        for (unsigned i = 0; i < n && !result; i++)
            result = search(d, children[i]);
        if (children)
            XFree(children);
    }
    return result;
}
int main(void) {
    Display *d = XOpenDisplay(NULL);
    if (!d)
        return 1;
    Window w = 0;
    for (int i = 0; i < 200 && !w; i++) {
        w = search(d, DefaultRootWindow(d));
        if (!w)
            usleep(10000);
    }
    if (!w)
        return 2;
    XEvent e;
    memset(&e, 0, sizeof e);
    e.xbutton.type = ButtonPress;
    e.xbutton.display = d;
    e.xbutton.window = w;
    e.xbutton.root = DefaultRootWindow(d);
    e.xbutton.same_screen = True;
    e.xbutton.button = Button1;
    e.xbutton.x = 30;
    e.xbutton.y = 25;
    if (!XSendEvent(d, w, False, ButtonPressMask, &e) ||
        !XSendEvent(d, w, False, ButtonPressMask, &e))
        return 3;
    XFlush(d);
    usleep(100000);
    memset(&e, 0, sizeof e);
    e.xclient.type = ClientMessage;
    e.xclient.display = d;
    e.xclient.window = w;
    e.xclient.message_type = XInternAtom(d, "WM_PROTOCOLS", False);
    e.xclient.format = 32;
    e.xclient.data.l[0] = XInternAtom(d, "WM_DELETE_WINDOW", False);
    if (!XSendEvent(d, w, False, NoEventMask, &e))
        return 4;
    XSync(d, False);
    XCloseDisplay(d);
    return 0;
}
