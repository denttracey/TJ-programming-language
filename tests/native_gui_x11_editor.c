/* X11 multiline editing and viewport behavior with a real font/display. */
#include "../runtime/gui/x11.c"

static void require(int condition, const char *message) {
    if (!condition) {
        fprintf(stderr, "X11 text area: %s\n", message);
        exit(1);
    }
}

int main(void) {
    require(tj_gui_os_command(1, 0, "TJ editor qualification", 300, 200, 0, 0, 0) > 0,
            "open display");
    int id = tj_gui_os_add(10, "a\xc3\xa9\nb", 10, 10, 280, 24);
    struct Widget *editor = find(id);
    require(editor && editor->caret == 5, "initial caret");
    editor_key(editor, XK_Up, "", 0, 0);
    require(editor->caret == 1 && editor->scroll == 0, "vertical navigation");
    editor_key(editor, XK_Delete, "", 0, 0);
    require(!strcmp(tj_gui_os_get(id), "a\nb"), "delete complete UTF-8 character");
    editor_key(editor, XK_Return, "", 0, 0);
    editor_key(editor, NoSymbol, "\xe9\x9b\xaa", 3, 0);
    require(!strcmp(tj_gui_os_get(id), "a\n\xe9\x9b\xaa\nb") && editor->scroll == 1,
            "insert UTF-8 and reveal caret");
    editor_key(editor, XK_BackSpace, "", 0, 0);
    require(!strcmp(tj_gui_os_get(id), "a\n\nb"), "backspace complete UTF-8 character");
    editor_key(editor, XK_Home, "", 0, ControlMask);
    require(editor->caret == 0 && editor->scroll == 0, "document start");
    char full[MAX_TEXT + 1];
    memset(full, 'x', MAX_TEXT);
    full[MAX_TEXT] = '\0';
    require(tj_gui_os_set(id, full), "set maximum content");
    editor_key(editor, XK_Return, "", 0, 0);
    require(!strcmp(tj_gui_os_get(id), full), "reject input beyond byte limit");
    tj_gui_os_close();
    puts("X11 text area UTF-8 editing, navigation and limits: PASS");
    return 0;
}
