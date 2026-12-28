/* AppKit, ARC. All platform state is main-thread-owned. */
#import <AppKit/AppKit.h>
#include "backend.h"
#include "image_input.h"
#include <limits.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
static NSMutableDictionary<NSNumber *, NSWindow *> *windows;
static NSMutableDictionary<NSNumber *, NSView *> *controls;
static NSMutableDictionary<NSNumber *, NSNumber *> *owners;
static NSMutableSet<NSNumber *> *checks;
static NSMenu *actionMenu;
static NSMutableDictionary<NSNumber *, NSMenuItem *> *menuItems;
static int next_id = 1, active, app_ready, events[256], head, used, overflow, draw_count;
static char result[4097];
static void enqueue(int id) {
    if (used == 256) {
        overflow = 1;
        return;
    }
    events[(head + used) % 256] = id;
    used++;
}
static int newid(void) {
    return next_id >= INT_MAX - 2 ? 0 : next_id++;
}
static const char *copy(NSString *s) {
    const char *p = s.UTF8String;
    if (!p || strlen(p) > 4096 || [s lengthOfBytesUsingEncoding:NSUTF8StringEncoding] != strlen(p))
        return NULL;
    strcpy(result, p);
    return result;
}
static NSColor *rgb(int c) {
    return [NSColor colorWithSRGBRed:((c >> 16) & 255) / 255.0
                               green:((c >> 8) & 255) / 255.0
                                blue:(c & 255) / 255.0
                               alpha:1.0];
}
@interface TJGuiView : NSView
@property(nonatomic, copy) NSArray<NSURL *> *droppedFiles;
@end
@implementation TJGuiView
- (BOOL)isFlipped {
    return YES;
}
- (NSDragOperation)draggingEntered:(id<NSDraggingInfo>)sender {
    return [sender.draggingPasteboard canReadObjectForClasses:@[[NSURL class]]
                                                    options:@{NSPasteboardURLReadingFileURLsOnlyKey : @YES}]
               ? NSDragOperationCopy : NSDragOperationNone;
}
- (BOOL)performDragOperation:(id<NSDraggingInfo>)sender {
    NSArray<NSURL *> *files =
        [sender.draggingPasteboard readObjectsForClasses:@[[NSURL class]]
                                                 options:@{NSPasteboardURLReadingFileURLsOnlyKey : @YES}];
    if (!files.count || files.count > TJ_GUI_MAX_FILES || self.droppedFiles)
        return NO;
    self.droppedFiles = files;
    return YES;
}
@end
@interface TJCanvas : TJGuiView
@property(nonatomic, strong) NSMutableArray<NSDictionary *> *drawing;
@end
@implementation TJCanvas
- (instancetype)initWithFrame:(NSRect)r {
    if ((self = [super initWithFrame:r]))
        _drawing = [NSMutableArray new];
    return self;
}
- (void)drawRect:(NSRect)dirty {
    (void)dirty;
    [[NSColor textBackgroundColor] setFill];
    NSRectFill(self.bounds);
    [[NSColor separatorColor] setStroke];
    NSFrameRect(self.bounds);
    [NSGraphicsContext saveGraphicsState];
    NSRectClip(NSInsetRect(self.bounds, 2, 2));
    for (NSDictionary *q in self.drawing) {
        int kind = [q[@"kind"] intValue], a = [q[@"a"] intValue], b = [q[@"b"] intValue],
            c = [q[@"c"] intValue], d = [q[@"d"] intValue];
        NSColor *col = rgb([q[@"color"] intValue]);
        [col set];
        if (kind == 6)
            NSRectFill(NSMakeRect(a, b, c, d));
        else if (kind == 7) {
            NSBezierPath *p = [NSBezierPath bezierPath];
            [p moveToPoint:NSMakePoint(a, b)];
            [p lineToPoint:NSMakePoint(c, d)];
            [p stroke];
        } else if (kind == 8) {
            [q[@"text"] drawAtPoint:NSMakePoint(a, b - 14)
                     withAttributes:@{
                         NSFontAttributeName : [NSFont systemFontOfSize:14],
                         NSForegroundColorAttributeName : col
                     }];
        } else if (kind == 13 || kind == 21) {
            NSBitmapImageRep *bitmap = q[@"image"];
            [bitmap drawInRect:NSMakeRect(a, b, c, d)];
        }
    }
    [NSGraphicsContext restoreGraphicsState];
}
@end
@interface TJLog : NSScrollView <NSTextViewDelegate>
@property(nonatomic, strong) NSTextView *text;
@property(nonatomic) BOOL editor;
@end
@implementation TJLog
- (instancetype)initWithFrame:(NSRect)r {
    if ((self = [super initWithFrame:r])) {
        self.hasVerticalScroller = YES;
        self.borderType = NSBezelBorder;
        _text = [[NSTextView alloc] initWithFrame:NSMakeRect(0, 0, r.size.width, r.size.height)];
        _text.editable = NO;
        _text.selectable = YES;
        _text.verticallyResizable = YES;
        _text.autoresizingMask = NSViewWidthSizable;
        _text.textContainer.widthTracksTextView = YES;
        self.documentView = _text;
    }
    return self;
}
- (BOOL)textView:(NSTextView *)view
    shouldChangeTextInRange:(NSRange)range
          replacementString:(NSString *)replacement {
    if (!replacement)
        return YES;
    NSString *existing = view.string;
    if (range.location > existing.length || range.length > existing.length - range.location)
        return NO;
    NSString *candidate = [existing stringByReplacingCharactersInRange:range
                                                            withString:replacement];
    const char *data = candidate.UTF8String;
    NSUInteger length = [candidate lengthOfBytesUsingEncoding:NSUTF8StringEncoding];
    return data && length <= 4096 && strlen(data) == length;
}
@end
@interface TJList : NSScrollView <NSTableViewDataSource, NSTableViewDelegate>
@property(nonatomic, strong) NSTableView *table;
@property(nonatomic, strong) NSArray<NSString *> *rows;
@property(nonatomic) int widgetID;
@property(nonatomic) BOOL updating;
@end
@implementation TJList
- (instancetype)initWithFrame:(NSRect)r {
    if ((self = [super initWithFrame:r])) {
        self.hasVerticalScroller = YES;
        self.borderType = NSBezelBorder;
        _table = [[NSTableView alloc] initWithFrame:NSMakeRect(0, 0, r.size.width, r.size.height)];
        NSTableColumn *c = [[NSTableColumn alloc] initWithIdentifier:@"value"];
        c.width = MAX(12, r.size.width - 18);
        [_table addTableColumn:c];
        _table.headerView = nil;
        _table.dataSource = self;
        _table.delegate = self;
        _table.allowsMultipleSelection = NO;
        _table.allowsEmptySelection = NO;
        _table.columnAutoresizingStyle = NSTableViewUniformColumnAutoresizingStyle;
        self.documentView = _table;
    }
    return self;
}
- (NSInteger)numberOfRowsInTableView:(NSTableView *)t {
    (void)t;
    return self.rows.count;
}
- (id)tableView:(NSTableView *)t objectValueForTableColumn:(NSTableColumn *)c row:(NSInteger)r {
    (void)t;
    (void)c;
    return self.rows[(NSUInteger)r];
}
- (void)tableViewSelectionDidChange:(NSNotification *)n {
    (void)n;
    if (!self.updating && self.table.selectedRow >= 0)
        enqueue(self.widgetID);
}
@end
@interface TJTable : TJList
@end
@implementation TJTable
- (id)tableView:(NSTableView *)t objectValueForTableColumn:(NSTableColumn *)c row:(NSInteger)r {
    (void)t;
    NSArray *values = [self.rows[(NSUInteger)r] componentsSeparatedByString:@"\t"];
    NSUInteger index = (NSUInteger)[[c.identifier substringFromIndex:1] integerValue];
    return index < values.count ? values[index] : @"";
}
@end
static void remove_widget(NSNumber *key) {
    NSMenuItem *item = menuItems[key];
    if (item) {
        [actionMenu removeItem:item];
        [menuItems removeObjectForKey:key];
    }
    NSView *v = controls[key];
    if ([v isKindOfClass:[TJCanvas class]])
        draw_count -= (int)[(TJCanvas *)v drawing].count;
    [v removeFromSuperview];
    [controls removeObjectForKey:key];
    [owners removeObjectForKey:key];
    [checks removeObject:key];
}
static void destroy(int id) {
    NSWindow *w = windows[@(id)];
    if (!w)
        return;
    for (NSNumber *k in [owners allKeys])
        if ([owners[k] intValue] == id)
            remove_widget(k);
    w.delegate = nil;
    [w orderOut:nil];
    [w close];
    [windows removeObjectForKey:@(id)];
    if (active == id)
        active = [windows.allKeys.firstObject intValue];
}
@interface TJGuiDelegate : NSObject <NSWindowDelegate>
- (void)clicked:(id)sender;
@end
@implementation TJGuiDelegate
- (void)clicked:(id)sender {
    enqueue((int)[sender tag]);
}
- (BOOL)validateMenuItem:(NSMenuItem *)item {
    NSNumber *k = @(item.tag);
    NSView *v = controls[k];
    return v && !v.hidden && v.window == NSApp.keyWindow && [v isKindOfClass:[NSControl class]] &&
           [(NSControl *)v isEnabled];
}
- (void)windowWillClose:(NSNotification *)note {
    NSWindow *sender = note.object;
    NSNumber *key = [[windows allKeysForObject:sender] firstObject];
    if (key) {
        int n = key.intValue;
        for (NSNumber *k in [owners allKeys])
            if ([owners[k] intValue] == n)
                remove_widget(k);
        [windows removeObjectForKey:key];
        if (active == n)
            active = [windows.allKeys.firstObject intValue];
        enqueue(-n - 2);
    }
}
@end
static TJGuiDelegate *delegate;
static int create(const char *title, int w, int h) {
    if (w < 80 || h < 80 || ![NSThread isMainThread] || windows.count >= 16)
        return 0;
    NSString *name = [NSString stringWithUTF8String:title];
    if (!name)
        return 0;
    NSApplication *app = [NSApplication sharedApplication];
    if (!app_ready) {
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        [app finishLaunching];
        app_ready = 1;
    }
    if (!windows) {
        windows = [NSMutableDictionary new];
        controls = [NSMutableDictionary new];
        owners = [NSMutableDictionary new];
        checks = [NSMutableSet new];
        delegate = [TJGuiDelegate new];
        menuItems = [NSMutableDictionary new];
    }
    int id = newid();
    if (!id)
        return 0;
    NSWindow *win =
        [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, w, h)
                                    styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable |
                                              NSWindowStyleMaskMiniaturizable |
                                              NSWindowStyleMaskResizable
                                      backing:NSBackingStoreBuffered
                                        defer:NO];
    if (!win)
        return 0;
    win.releasedWhenClosed = NO;
    win.title = name;
    win.contentView = [[TJGuiView alloc] initWithFrame:NSMakeRect(0, 0, w, h)];
    win.delegate = delegate;
    windows[@(id)] = win;
    active = id;
    [win center];
    [win makeKeyAndOrderFront:nil];
    [app activateIgnoringOtherApps:YES];
    return id;
}
int tj_gui_os_open(const char *t, int w, int h) {
    @autoreleasepool {
        return !active && create(t, w, h) > 0;
    }
}
int tj_gui_os_add(int kind, const char *t, int x, int y, int w, int h) {
    @autoreleasepool {
        NSWindow *win = windows[@(active)];
        if (!win || controls.count >= 128)
            return -1;
        NSString *value = [NSString stringWithUTF8String:t];
        if (!value)
            return -1;
        NSView *control;
        int id = newid();
        if (!id)
            return -1;
        if (kind == 2) {
            NSButton *b = [NSButton buttonWithTitle:value
                                             target:delegate
                                             action:@selector(clicked:)];
            b.bezelStyle = NSBezelStyleRounded;
            control = b;
        } else if (kind == 1)
            control = [NSTextField labelWithString:value];
        else if (kind == 4)
            control = [NSButton checkboxWithTitle:value target:delegate action:@selector(clicked:)];
        else if (kind == 5) {
            NSProgressIndicator *p = [[NSProgressIndicator alloc] initWithFrame:NSZeroRect];
            p.indeterminate = NO;
            p.minValue = 0;
            p.maxValue = 100;
            p.doubleValue = value.integerValue;
            control = p;
        } else if (kind == 6)
            control = [[TJCanvas alloc] initWithFrame:NSZeroRect];
        else if (kind == 7 || kind == 10) {
            TJLog *l = [[TJLog alloc] initWithFrame:NSMakeRect(x, y, w, h)];
            l.text.string = value;
            l.editor = kind == 10;
            l.text.editable = l.editor;
            if (l.editor) {
                l.text.delegate = l;
                l.text.richText = NO;
                l.text.importsGraphics = NO;
            }
            control = l;
        } else if (kind == 8 || kind == 9) {
            TJList *l = kind == 9 ? [[TJTable alloc] initWithFrame:NSMakeRect(x, y, w, h)]
                                  : [[TJList alloc] initWithFrame:NSMakeRect(x, y, w, h)];
            l.widgetID = id;
            NSArray *lines = [value componentsSeparatedByString:@"\n"];
            if (kind == 9) {
                NSArray *names = [lines[0] componentsSeparatedByString:@"\t"];
                l.rows = [lines subarrayWithRange:NSMakeRange(1, lines.count - 1)];
                for (NSTableColumn *c in [l.table.tableColumns copy])
                    [l.table removeTableColumn:c];
                for (NSUInteger j = 0; j < names.count; j++) {
                    NSTableColumn *c = [[NSTableColumn alloc]
                        initWithIdentifier:[NSString stringWithFormat:@"c%lu", (unsigned long)j]];
                    c.headerCell.stringValue = names[j];
                    c.width = MAX(12, (w - 18) / (int)names.count);
                    [l.table addTableColumn:c];
                }
                l.table.headerView =
                    [[NSTableHeaderView alloc] initWithFrame:NSMakeRect(0, 0, w, 20)];
            } else
                l.rows = lines;
            l.updating = YES;
            [l.table reloadData];
            [l.table selectRowIndexes:[NSIndexSet indexSetWithIndex:0] byExtendingSelection:NO];
            l.updating = NO;
            control = l;
        } else {
            NSTextField *f = [[NSTextField alloc] initWithFrame:NSZeroRect];
            f.stringValue = value;
            control = f;
        }
        control.frame = NSMakeRect(x, y, w, h);
        control.autoresizingMask = NSViewMaxXMargin | NSViewMaxYMargin;
        if ([control isKindOfClass:[NSControl class]])
            [(NSControl *)control setTag:id];
        controls[@(id)] = control;
        owners[@(id)] = @(active);
        if (kind == 4)
            [checks addObject:@(id)];
        [win.contentView addSubview:control];
        [win recalculateKeyViewLoop];
        return id;
    }
}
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
int tj_gui_os_set(int id, const char *t) {
    @autoreleasepool {
        NSView *c = controls[@(id)];
        NSString *v = [NSString stringWithUTF8String:t];
        if (!c || !v || [c isKindOfClass:[TJCanvas class]])
            return 0;
        if ([c isKindOfClass:[TJLog class]]) {
            TJLog *l = (TJLog *)c;
            l.text.string = v;
            [l.text scrollRangeToVisible:NSMakeRange(l.text.string.length, 0)];
        } else if ([c isKindOfClass:[TJList class]]) {
            TJList *l = (TJList *)c;
            int n = number(t, (int)l.rows.count - 1);
            if (n < 0)
                return 0;
            l.updating = YES;
            [l.table selectRowIndexes:[NSIndexSet indexSetWithIndex:n] byExtendingSelection:NO];
            [l.table scrollRowToVisible:n];
            l.updating = NO;
        } else if ([c isKindOfClass:[NSProgressIndicator class]]) {
            int n = number(t, 100);
            if (n < 0)
                return 0;
            [(NSProgressIndicator *)c setDoubleValue:n];
        } else if ([c isKindOfClass:[NSButton class]]) {
            NSButton *b = (NSButton *)c;
            if ([checks containsObject:@(id)]) {
                int n = number(t, 1);
                if (n < 0)
                    return 0;
                b.state = n ? NSControlStateValueOn : NSControlStateValueOff;
            } else
                b.title = v;
        } else
            [(NSControl *)c setStringValue:v];
        return 1;
    }
}
const char *tj_gui_os_get(int id) {
    @autoreleasepool {
        NSView *c = controls[@(id)];
        if (!c || [c isKindOfClass:[TJCanvas class]])
            return NULL;
        NSString *s;
        if ([c isKindOfClass:[TJLog class]])
            s = [(TJLog *)c text].string;
        else if ([c isKindOfClass:[TJList class]])
            s = [NSString stringWithFormat:@"%ld", (long)[(TJList *)c table].selectedRow];
        else if ([c isKindOfClass:[NSProgressIndicator class]])
            s = [NSString stringWithFormat:@"%d", (int)[(NSProgressIndicator *)c doubleValue]];
        else if ([c isKindOfClass:[NSButton class]]) {
            NSButton *b = (NSButton *)c;
            s = [checks containsObject:@(id)] ? (b.state == NSControlStateValueOn ? @"1" : @"0")
                                              : b.title;
        } else {
            NSTextField *f = (NSTextField *)c;
            NSText *editor = [f currentEditor];
            s = editor ? editor.string : f.stringValue;
        }
        return copy(s);
    }
}
/* Process pending AppKit events on the main thread in bounded batches. */
int tj_gui_os_poll(void) {
    @autoreleasepool {
        if (!windows)
            return -1;
        for (int i = 0; i < 64 && !used && !overflow; i++) {
            NSEvent *e = [NSApp nextEventMatchingMask:NSEventMaskAny
                                            untilDate:[NSDate distantPast]
                                               inMode:NSDefaultRunLoopMode
                                              dequeue:YES];
            if (!e)
                break;
            [NSApp sendEvent:e];
        }
        [NSApp updateWindows];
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
int tj_gui_os_command(int op, int id, const char *t, int a, int b, int c, int d, int color) {
    @autoreleasepool {
        NSWindow *w = windows[@(id)];
        NSView *v = controls[@(id)];
        NSString *s = [NSString stringWithUTF8String:t];
        if (!s)
            return 0;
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
            destroy(id);
            return 1;
        }
        if (op == 9) {
            NSPasteboard *p = [NSPasteboard generalPasteboard];
            [p clearContents];
            return [p setString:s forType:NSPasteboardTypeString];
        }
        if (!v)
            return 0;
        if (op == 4) {
            if (c < 12 || d < 12)
                return 0;
            v.frame = NSMakeRect(a, b, c, d);
            v.autoresizingMask = NSViewMaxXMargin | NSViewMaxYMargin;
        } else if (op == 10) {
            NSRect r = v.frame;
            r.size.width = MAX(12, MIN(4096, v.superview.bounds.size.width - r.origin.x - a));
            v.frame = r;
            v.autoresizingMask = (v.autoresizingMask & ~NSViewMaxXMargin) | NSViewWidthSizable;
        } else if (op == 23) {
            NSRect rect = v.frame;
            rect.size.height =
                MAX(12, MIN(4096, v.superview.bounds.size.height - rect.origin.y - a));
            v.frame = rect;
            v.autoresizingMask = (v.autoresizingMask & ~NSViewMaxYMargin) | NSViewHeightSizable;
        } else if (op == 11) {
            if (a > 1)
                return 0;
            if ([v isKindOfClass:[TJLog class]] && [(TJLog *)v editor]) {
                NSTextView *editor = [(TJLog *)v text];
                editor.editable = a != 0;
                editor.selectable = a != 0;
            } else if ([v isKindOfClass:[NSControl class]]) {
                [(NSControl *)v setEnabled:a != 0];
            } else
                return 0;
        } else if (op == 12) {
            remove_widget(@(id));
        } else if (op == 14) {
            if (a < 8 || a > 72 || ![v isKindOfClass:[NSControl class]])
                return 0;
            [(NSControl *)v setFont:[NSFont systemFontOfSize:a]];
        } else if (op == 15) {
            if ([v isKindOfClass:[TJLog class]])
                return [v.window makeFirstResponder:[(TJLog *)v text]];
            return [v.window makeFirstResponder:v];
        } else if (op == 16) {
            if (a < 97 || a > 122 || ![v isKindOfClass:[NSButton class]])
                return 0;
            NSButton *b = (NSButton *)v;
            b.keyEquivalent = [NSString stringWithFormat:@"%c", a];
            b.keyEquivalentModifierMask = NSEventModifierFlagCommand;
        } else if (op == 17) {
            if (a > 1)
                return 0;
            v.hidden = !a;
        } else if (op == 18) {
            if (a < 97 || a > 122 || ![v isKindOfClass:[NSButton class]] || !s.length ||
                menuItems[@(id)])
                return 0;
            if (!actionMenu) {
                NSMenu *bar = NSApp.mainMenu;
                if (!bar) {
                    bar = [NSMenu new];
                    NSApp.mainMenu = bar;
                }
                NSMenuItem *root = [[NSMenuItem alloc] initWithTitle:@"Actions"
                                                              action:NULL
                                                       keyEquivalent:@""];
                actionMenu = [[NSMenu alloc] initWithTitle:@"Actions"];
                [bar addItem:root];
                [bar setSubmenu:actionMenu forItem:root];
            }
            NSMenuItem *item =
                [[NSMenuItem alloc] initWithTitle:s
                                           action:@selector(clicked:)
                                    keyEquivalent:[NSString stringWithFormat:@"%c", a]];
            item.target = delegate;
            item.tag = id;
            item.keyEquivalentModifierMask = NSEventModifierFlagCommand;
            [actionMenu addItem:item];
            menuItems[@(id)] = item;
        } else if (op == 20) {
            [v setAccessibilityLabel:s];
        } else if (op == 22) {
            if (![v isMemberOfClass:[TJList class]])
                return 0;
            TJList *list = (TJList *)v;
            list.updating = YES;
            list.rows = [s componentsSeparatedByString:@"\n"];
            [list.table reloadData];
            [list.table selectRowIndexes:[NSIndexSet indexSetWithIndex:0] byExtendingSelection:NO];
            [list.table scrollRowToVisible:0];
            list.updating = NO;
        } else {
            if (![v isKindOfClass:[TJCanvas class]])
                return 0;
            TJCanvas *canvas = (TJCanvas *)v;
            if (op == 5) {
                draw_count -= (int)canvas.drawing.count;
                [canvas.drawing removeAllObjects];
            } else if (op == 6 || op == 7 || op == 8 || op == 13 || op == 21) {
                if (draw_count >= 512)
                    return 0;
                NSMutableDictionary *q = [@{
                    @"kind" : @(op),
                    @"a" : @(a),
                    @"b" : @(b),
                    @"c" : @(c),
                    @"d" : @(d),
                    @"color" : @(color),
                    @"text" : s
                } mutableCopy];
                if (op == 13) {
                    if (c < 1 || d < 1 || c * d > 682 || strlen(t) != (size_t)c * d * 6)
                        return 0;
                    NSBitmapImageRep *bitmap =
                        [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:NULL
                                                                pixelsWide:c
                                                                pixelsHigh:d
                                                             bitsPerSample:8
                                                           samplesPerPixel:3
                                                                  hasAlpha:NO
                                                                  isPlanar:NO
                                                            colorSpaceName:NSDeviceRGBColorSpace
                                                               bytesPerRow:c * 3
                                                              bitsPerPixel:24];
                    if (!bitmap)
                        return 0;
                    unsigned char *p = bitmap.bitmapData;
                    for (int i = 0; i < c * d * 3; i++) {
                        int x = hex(t[i * 2]), y = hex(t[i * 2 + 1]);
                        if (x < 0 || y < 0)
                            return 0;
                        p[i] = (x << 4) | y;
                    }
                    q[@"image"] = bitmap;
                } else if (op == 21) {
                    int count = 0;
                    for (NSView *view in controls.allValues)
                        if ([view isKindOfClass:[TJCanvas class]])
                            for (NSDictionary *item in [(TJCanvas *)view drawing])
                                if ([item[@"kind"] intValue] == 21)
                                    count++;
                    if (count >= 16 || c < 1 || d < 1 || c > TJ_IMAGE_DIM || d > TJ_IMAGE_DIM)
                        return 0;
                    size_t size;
                    int iw, ih, kind;
                    unsigned char *data = tj_img_read(t, &size, &iw, &ih, &kind);
                    if (!data)
                        return 0;
                    NSData *encoded = [NSData dataWithBytesNoCopy:data
                                                           length:size
                                                     freeWhenDone:YES];
                    NSBitmapImageRep *bitmap = [NSBitmapImageRep imageRepWithData:encoded];
                    if (!bitmap || bitmap.pixelsWide != iw || bitmap.pixelsHigh != ih)
                        return 0;
                    q[@"image"] = bitmap;
                }
                [canvas.drawing addObject:q];
                draw_count++;
            } else
                return 0;
            [canvas setNeedsDisplay:YES];
        }
        return 1;
    }
}
const char *tj_gui_os_query(int op, int id, const char *t) {
    @autoreleasepool {
        if (op == 11) {
            TJGuiView *view = (TJGuiView *)windows[@(id)].contentView;
            if (!view)
                return NULL;
            if (!view.registeredDraggedTypes.count)
                [view registerForDraggedTypes:@[NSPasteboardTypeFileURL]];
            NSArray<NSURL *> *pending = view.droppedFiles;
            view.droppedFiles = nil;
            static char paths[TJ_GUI_FILE_REPLY + 1];
            paths[0] = 0;
            size_t used = 0;
            for (NSURL *url in pending)
                if (!tj_gui_append_path(paths, &used, url.path.UTF8String))
                    return NULL;
            return paths;
        }
        if (op == 8)
            return "appkit";
        if (op == 9) {
            NSWindow *w = windows[@(id)];
            if (!w)
                return NULL;
            snprintf(result, sizeof result, "%d", (int)round(w.backingScaleFactor * 1000));
            return result;
        }
        if (op == 7) {
            snprintf(result, sizeof result, "%d", active);
            return result;
        }
        if (op == 1)
            return copy([[NSPasteboard generalPasteboard] stringForType:NSPasteboardTypeString]
                            ?: @"");
        if (op == 5) {
            NSWindow *w = windows[@(id)];
            if (!w)
                return NULL;
            NSSize s = w.contentView.bounds.size;
            snprintf(result, sizeof result, "%d %d", (int)s.width, (int)s.height);
            return result;
        }
        NSString *s = [NSString stringWithUTF8String:t];
        if (!s)
            return NULL;
        if (op == 6) {
            NSSize size = [s
                sizeWithAttributes:@{NSFontAttributeName : [NSFont systemFontOfSize:id ? id : 14]}];
            snprintf(result, sizeof result, "%d", (int)ceil(size.width));
            return result;
        }
        if (!active)
            return NULL;
        if (op == 2 || op == 3 || op == 10) {
            NSOpenPanel *p = [NSOpenPanel openPanel];
            p.message = s;
            p.canChooseFiles = op != 3;
            p.canChooseDirectories = op == 3;
            p.allowsMultipleSelection = op == 10;
            if ([p runModal] != NSModalResponseOK)
                return "";
            if (op != 10)
                return copy(p.URL.path);
            if (p.URLs.count > TJ_GUI_MAX_FILES)
                return NULL;
            static char paths[TJ_GUI_FILE_REPLY + 1];
            paths[0] = '\0';
            size_t used = 0;
            for (NSURL *url in p.URLs)
                if (!tj_gui_append_path(paths, &used, url.path.UTF8String))
                    return NULL;
            return paths;
        }
        if (op == 4) {
            NSSavePanel *p = [NSSavePanel savePanel];
            p.message = s;
            return [p runModal] == NSModalResponseOK ? copy(p.URL.path) : "";
        }
        return NULL;
    }
}
void tj_gui_os_close(void) {
    @autoreleasepool {
        for (NSNumber *k in [windows allKeys])
            destroy(k.intValue);
        windows = nil;
        controls = nil;
        owners = nil;
        checks = nil;
        delegate = nil;
        menuItems = nil;
        active = head = used = overflow = draw_count = 0;
    }
}
