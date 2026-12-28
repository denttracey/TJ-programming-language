/* OS backend ABI: main-thread only. No managed TJ pointers retained. */
#ifndef TJ_GUI_BACKEND_H
#define TJ_GUI_BACKEND_H
#include <stddef.h>
#include <string.h>

#define TJ_GUI_MAX_FILES 64
#define TJ_GUI_FILE_REPLY 65536

/* Hex rows preserve whitespace and newline characters in native paths. */
static inline int tj_gui_append_path(char *out, size_t *used, const char *path) {
    static const char digits[] = "0123456789abcdef";
    if (!path || !*path)
        return 0;
    size_t length = strlen(path);
    if (length > 4096 || 2 * length + 1 > TJ_GUI_FILE_REPLY - *used)
        return 0;
    for (size_t i = 0; i < length; i++) {
        unsigned char byte = (unsigned char)path[i];
        out[(*used)++] = digits[byte >> 4];
        out[(*used)++] = digits[byte & 15];
    }
    out[(*used)++] = '\n';
    out[*used] = '\0';
    return 1;
}

#ifdef __cplusplus
extern "C" {
#endif
int tj_gui_os_open(const char *title, int w, int h);
/* Kind 10 is a bounded editable multiline text control. */
int tj_gui_os_add(int kind, const char *text, int x, int y, int w, int h);
int tj_gui_os_set(int id, const char *text);
const char *tj_gui_os_get(int id);
int tj_gui_os_poll(void); /* click ID, 0 idle, -(window ID+2) closed, -2 all closed, -1 error */
void tj_gui_os_close(void);
/* 1 create window, 2 select, 3 destroy, 4 move widget, 5 clear canvas,
 * 6 rectangle, 7 line, 8 canvas text, 9 clipboard write, 10 anchor width,
 * 11 enable, 12 remove widget, 13 canvas RGB image, 14 font size, 15 focus,
 * 16 shortcut, 17 visibility, 18 menu item, 20 accessibility label, 21 bounded PNG/JPEG file,
 * 22 replace list items, 23 anchor height.
 * Operation 19 is handled by the runtime (poll without idle sleep).
 * Return zero on failure, positive on success. */
int tj_gui_os_command(int op, int id, const char *text, int a, int b, int c, int d, int color);
/* 1 clipboard, 2 open file, 3 directory, 4 save file, 5 window size,
 * 6 text measurement, 7 active window, 8 backend name, 9 scale (thousandths),
 * 10 open multiple files, 11 register or drain file drops.
 * Path lists contain newline-delimited hex. NULL on failure.
 * Empty string = dialog cancelled / empty clipboard. */
const char *tj_gui_os_query(int op, int id, const char *text);
#ifdef __cplusplus
}
#endif
#endif
