#import <Cocoa/Cocoa.h>
#import <Carbon/Carbon.h>

static id property(TISInputSourceRef source, CFStringRef key) {
  return (__bridge id)TISGetInputSourceProperty(source, key);
}

static NSArray *sources(NSString *identifier, BOOL all) {
  NSDictionary *query = @{(__bridge NSString *)kTISPropertyInputSourceID:identifier};
  return CFBridgingRelease(TISCreateInputSourceList((__bridge CFDictionaryRef)query, all));
}

int main(int argc, char **argv) {
  @autoreleasepool {
    NSString *identifier = @"local.inputmethod.Xiaohe";
    NSString *mode = [identifier stringByAppendingString:@".Shuangpin"];
    if (argc == 2 && !strcmp(argv[1], "--enable")) {
      NSString *path = [@"~/Library/Input Methods/Xiaohe.app" stringByExpandingTildeInPath];
      NSURL *app = [NSURL fileURLWithPath:path isDirectory:YES];
      if (![[NSBundle bundleWithURL:app].bundleIdentifier isEqual:identifier]) return 2;
      if (TISRegisterInputSource((__bridge CFURLRef)app) != noErr) return 1;
      // TIS requires the parent to be enabled before its mode.
      for (NSString *key in @[identifier, mode]) {
        if (sources(key, NO).count) continue;
        id item = sources(key, YES).firstObject;
        if (!item || TISEnableInputSource((__bridge TISInputSourceRef)item) != noErr) return 1;
      }
      return 0;
    }
    // Check from a new process, against the enabled list, not the registration cache.
    id item = sources(mode, NO).firstObject;
    if (!item) return 1;
    TISInputSourceRef source = (__bridge TISInputSourceRef)item;
    BOOL selectable = [property(source, kTISPropertyInputSourceIsSelectCapable) boolValue];
    BOOL selected = [property(source, kTISPropertyInputSourceIsSelected) boolValue];
    printf("%s enabled=1 selectable=%d selected=%d\n", mode.UTF8String, selectable, selected);
    return selectable ? 0 : 1;
  }
}
