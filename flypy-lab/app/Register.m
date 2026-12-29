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
    BOOL enable = argc == 2 && !strcmp(argv[1], "--enable");
    BOOL diagnose = argc == 2 && !strcmp(argv[1], "--diagnose");
    if (argc != 1 && !enable && !diagnose) {
      fprintf(stderr, "Usage: Register [--enable | --diagnose]\n");
      return 2;
    }
    NSString *path = [@"~/Library/Input Methods/Xiaohe.app" stringByExpandingTildeInPath];
    NSURL *app = [NSURL fileURLWithPath:path isDirectory:YES];
    NSBundle *bundle = [NSBundle bundleWithURL:app];
    BOOL installed = [bundle.bundleIdentifier isEqual:identifier];
    if (diagnose) {
      NSString *version = [bundle objectForInfoDictionaryKey:@"CFBundleShortVersionString"];
      printf("installed=%d version=%s\n", installed, (version ?: @"-").UTF8String);
    }
    if (enable) {
      if (!installed) return 2;
      OSStatus status = TISRegisterInputSource((__bridge CFURLRef)app);
      if (status != noErr) {
        fprintf(stderr, "TISRegisterInputSource status=%d\n", (int)status);
        return 1;
      }
    }
    BOOL ready = YES;
    for (NSString *key in @[identifier, mode]) {
      id item = sources(key, YES).firstObject;
      TISInputSourceRef source = (__bridge TISInputSourceRef)item;
      BOOL enabled = source && [property(source, kTISPropertyInputSourceIsEnabled) boolValue];
      if (enable) {
        if (enabled) continue;
        if (!source) {
          fprintf(stderr, "%s registered=0\n", key.UTF8String);
          return 1;
        }
        OSStatus status = TISEnableInputSource(source);
        if (status != noErr) {
          fprintf(stderr, "TISEnableInputSource %s status=%d\n", key.UTF8String, (int)status);
          return 1;
        }
        continue;
      }
      BOOL selectable = source && [property(source, kTISPropertyInputSourceIsSelectCapable) boolValue];
      BOOL selected = source && [property(source, kTISPropertyInputSourceIsSelected) boolValue];
      BOOL isMode = [key isEqual:mode];
      // The parent must be enabled, but only its mode is selectable.
      ready &= enabled && (!isMode || selectable);
      if (diagnose || (isMode && ready)) {
        printf("%s enabled=%d selectable=%d selected=%d registered=%d\n",
               key.UTF8String, enabled, selectable, selected, source != NULL);
      }
    }
    return ready && (!diagnose || installed) ? 0 : 1;
  }
}
