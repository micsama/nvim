#import <Cocoa/Cocoa.h>
#import <Carbon/Carbon.h>

// Pump AppKit so the system can activate the input session between keystrokes.
static void pump(double seconds) {
  NSDate *end = [NSDate dateWithTimeIntervalSinceNow:seconds];
  while (end.timeIntervalSinceNow > 0) {
    NSEvent *event = [NSApp nextEventMatchingMask:NSEventMaskAny untilDate:end
                                          inMode:NSDefaultRunLoopMode dequeue:YES];
    if (event) [NSApp sendEvent:event];
  }
}

static NSString *sourceID(TISInputSourceRef source) {
  return (__bridge NSString *)TISGetInputSourceProperty(source, kTISPropertyInputSourceID);
}

static BOOL selectSource(NSString *target) {
  NSArray *list = CFBridgingRelease(TISCreateInputSourceList(NULL, false));
  for (id item in list) {
    TISInputSourceRef source = (__bridge TISInputSourceRef)item;
    if (![sourceID(source) isEqual:target]) continue;
    if (TISSelectInputSource(source) != noErr) return NO;
    pump(0.5);
    TISInputSourceRef current = TISCopyCurrentKeyboardInputSource();
    BOOL ok = current && [sourceID(current) isEqual:target];
    if (current) CFRelease(current);
    return ok;
  }
  return NO;
}

static BOOL check(NSWindow *window, NSTextView *view, BOOL chinese) {
  if (!selectSource(chinese ? @"local.inputmethod.Xiaohe.Shuangpin" : @"com.apple.keylayout.ABC"))
    return NO;
  view.string = @"";
  // Send nihc + space only to our window. Never post global keyboard events.
  CGKeyCode codes[] = {45, 34, 4, 8, 49};
  for (int i = 0; i < 5; ++i) {
    if (!window.keyWindow) return NO;
    CGEventRef key = CGEventCreateKeyboardEvent(NULL, codes[i], true);
    CGEventSetFlags(key, 0);
    [window sendEvent:[NSEvent eventWithCGEvent:key]];
    CFRelease(key);
    pump(0.08);
    if (i == 3 && view.hasMarkedText != chinese) return NO;
  }
  return !view.hasMarkedText && [view.string isEqual:(chinese ? @"你好" : @"nihc ")];
}

// Marked text can still be selected with number keys when the candidate panel
// is missing. Check WindowServer's on-screen list, without capturing any pixels.
static BOOL panelOnScreen(void) {
  NSArray *servers = [NSRunningApplication runningApplicationsWithBundleIdentifier:@"local.inputmethod.Xiaohe"];
  NSArray *windows = CFBridgingRelease(CGWindowListCopyWindowInfo(
    kCGWindowListOptionOnScreenOnly | kCGWindowListExcludeDesktopElements, kCGNullWindowID));
  for (NSRunningApplication *server in servers) {
    for (NSDictionary *info in windows) {
      if ([info[(id)kCGWindowOwnerPID] intValue] != server.processIdentifier ||
          [info[(id)kCGWindowLayer] integerValue] != NSPopUpMenuWindowLevel ||
          [info[(id)kCGWindowAlpha] doubleValue] <= 0) continue;
      CGRect rect;
      if (CGRectMakeWithDictionaryRepresentation((__bridge CFDictionaryRef)info[(id)kCGWindowBounds], &rect)
          && rect.size.width >= 100 && rect.size.height >= 24) return YES;
    }
  }
  return NO;
}

static BOOL checkPanel(NSWindow *window, NSTextView *view) {
  if (!selectSource(@"local.inputmethod.Xiaohe.Shuangpin")) return NO;
  CGKeyCode codes[] = {45, 34, 4, 8, 53}; // nihc, Escape. Never commit a test string.
  BOOL ok = YES;
  for (int round = 0; round < 3; ++round) {
    for (int i = 0; i < 5; ++i) {
      if (!window.keyWindow) {
        fprintf(stderr, "Candidate panel check interrupted: test window lost focus\n");
        return NO;
      }
      CGEventRef key = CGEventCreateKeyboardEvent(NULL, codes[i], true);
      CGEventSetFlags(key, 0);
      [window sendEvent:[NSEvent eventWithCGEvent:key]];
      CFRelease(key);
      pump(0.06);
      if (i == 3) {
        BOOL visible = panelOnScreen();
        printf("round %d marked=%d panel=%d\n", round+1, view.hasMarkedText, visible);
        ok &= view.hasMarkedText && visible;
      }
    }
  }
  pump(0.15);
  return ok && !view.hasMarkedText && !view.string.length && !panelOnScreen();
}

@interface TimedView : NSTextView
@property NSTimeInterval markedAt;
@end

@implementation TimedView
- (void)setMarkedText:(id)text selectedRange:(NSRange)selection replacementRange:(NSRange)range {
  [super setMarkedText:text selectedRange:selection replacementRange:range];
  self.markedAt = NSProcessInfo.processInfo.systemUptime;
}
@end

static void summarize(NSString *label, NSMutableArray<NSNumber *> *times) {
  [times sortUsingSelector:@selector(compare:)];
  printf("%s n=%lu p50/p95/p99 ms %.3f %.3f %.3f\n", label.UTF8String,
         (unsigned long)times.count, times[times.count/2].doubleValue,
         times[times.count*95/100].doubleValue, times[times.count*99/100].doubleValue);
}

// Two complete 128-key batches even if the first batch contains earlier keys.
static BOOL profile(NSWindow *window, TimedView *view) {
  if (!selectSource(@"com.apple.keylayout.ABC") ||
      !selectSource(@"local.inputmethod.Xiaohe.Shuangpin")) return NO;
  // womfmktmzdquba + Escape. Do not submit synthetic training feedback.
  CGKeyCode codes[] = {13, 31, 46, 3, 46, 40, 17, 46, 6, 2, 12, 32, 11, 0, 53};
  NSMutableArray *marked = [NSMutableArray array], *handled = [NSMutableArray array];
  for (int n = 0; n < 18; ++n) {
    for (int i = 0; i < 15; ++i) {
      if (!window.keyWindow) return NO;
      CGEventRef key = CGEventCreateKeyboardEvent(NULL, codes[i], true);
      CGEventSetFlags(key, 0);
      NSEvent *event = [NSEvent eventWithCGEvent:key];
      view.markedAt = 0;
      NSTimeInterval start = NSProcessInfo.processInfo.systemUptime;
      [window sendEvent:event];
      NSTimeInterval end = NSProcessInfo.processInfo.systemUptime;
      CFRelease(key);
      pump(0.05);
      if (view.hasMarkedText != (i < 14)) {
        fprintf(stderr, "Unexpected composition at sequence %d key %d\n", n + 1, i + 1);
        return NO;
      }
      if (i < 14) {
        if (view.markedAt < start || view.string.length != (NSUInteger)i+1) return NO;
        [marked addObject:@((view.markedAt-start)*1000)];
        [handled addObject:@((end-start)*1000)];
      }
    }
  }
  summarize(@"host to marked text", marked);
  summarize(@"host sendEvent", handled);
  return view.string.length == 0;
}

int main(int argc, char **argv) {
  @autoreleasepool {
    [NSApplication sharedApplication];
    [NSApp setActivationPolicy:NSApplicationActivationPolicyAccessory];
    [NSApp finishLaunching];
    NSWindow *window = [[NSWindow alloc] initWithContentRect:NSMakeRect(300, 400, 500, 120)
        styleMask:NSWindowStyleMaskTitled backing:NSBackingStoreBuffered defer:NO];
    TimedView *view = [[TimedView alloc] initWithFrame:window.contentView.bounds];
    window.contentView = view;
    window.title = @"小鹤切换测试";
    [window makeKeyAndOrderFront:nil];
    [window makeFirstResponder:view];
    [NSApp activateIgnoringOtherApps:YES];
    pump(0.5);
    TISInputSourceRef old = TISCopyCurrentKeyboardInputSource();
    if (!old) return 1;
    BOOL ok = YES;
    @try {
      BOOL timing = argc == 2 && !strcmp(argv[1], "--profile");
      BOOL panel = argc == 2 && !strcmp(argv[1], "--panel");
      if (panel) {
        ok = checkPanel(window, view);
        puts(ok ? "PASS candidate panel" : "FAIL candidate panel");
      } else if (timing) {
        ok = profile(window, view);
        puts(ok ? "PASS 270 paced keys" : "FAIL paced input");
      }
      for (int i = 0; !timing && !panel && i < 5; ++i) {
        if (!check(window, view, NO) || !check(window, view, YES)) {
          fprintf(stderr, "FAIL switch round %d\n", i + 1);
          ok = NO;
          break;
        }
        printf("PASS ABC -> Xiaohe %d\n", i + 1);
      }
    } @finally {
      if (!selectSource(sourceID(old))) {
        fprintf(stderr, "Failed to restore input source\n");
        ok = NO;
      }
      CFRelease(old);
    }
    return ok ? 0 : 1;
  }
}
