/* Programmatic AppKit target/action and notification integration, not HID injection. */
#import "../runtime/gui/appkit.m"
#include <assert.h>
int main(void) {
    @autoreleasepool {
        int a = tj_gui_os_command(1, 0, "TJ test A", 320, 200, 0, 0, 0);
        assert(a > 0);
        NSWindow *first = windows[@(a)];
        assert(first.styleMask & NSWindowStyleMaskMiniaturizable);
        assert([first standardWindowButton:NSWindowMiniaturizeButton].enabled);
        int button = tj_gui_os_add(2, "Click", 12, 12, 120, 28);
        assert(button > 0);
        int b = tj_gui_os_command(1, 0, "TJ test B", 320, 200, 0, 0, 0);
        int list = tj_gui_os_add(8, "First\nSecond\nThird", 12, 12, 160, 100);
        assert(b > 0 && list > 0);
        for (int i = 0; i < 16; i++) {
            int event = tj_gui_os_poll();
            assert(event == 0 || event == list);
            if (!event)
                break;
        }
        assert(tj_gui_os_poll() == 0);
        TJList *l = (TJList *)controls[@(list)];
        [l.table selectRowIndexes:[NSIndexSet indexSetWithIndex:2] byExtendingSelection:NO];
        assert(tj_gui_os_poll() == list);
        assert(strcmp(tj_gui_os_get(list), "2") == 0);
        [windows[@(a)] makeKeyAndOrderFront:nil];
        assert(tj_gui_os_poll() == 0);
        NSButton *control = (NSButton *)controls[@(button)];
        [control performClick:nil];
        [control performClick:nil];
        assert(tj_gui_os_poll() == button);
        assert(tj_gui_os_poll() == button);
        assert(tj_gui_os_command(16, button, "", 107, 0, 0, 0, 0));
        NSEvent *key = [NSEvent keyEventWithType:NSEventTypeKeyDown
                                        location:NSZeroPoint
                                   modifierFlags:NSEventModifierFlagCommand
                                       timestamp:0
                                    windowNumber:windows[@(a)].windowNumber
                                         context:nil
                                      characters:@"k"
                     charactersIgnoringModifiers:@"k"
                                       isARepeat:NO
                                         keyCode:40];
        assert([control performKeyEquivalent:key]);
        assert(tj_gui_os_poll() == button);
        [windows[@(b)] performClose:nil];
        assert(tj_gui_os_poll() == -b - 2);
        [windows[@(a)] performClose:nil];
        assert(tj_gui_os_poll() == -a - 2);
        assert(tj_gui_os_poll() == -2);
        tj_gui_os_close();
        puts("AppKit programmatic events: PASS");
    }
    return 0;
}
