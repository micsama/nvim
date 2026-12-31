#import <Cocoa/Cocoa.h>
#import <Carbon/Carbon.h>

static id property(TISInputSourceRef source, CFStringRef key) {
  return (__bridge id)TISGetInputSourceProperty(source, key);
}

static NSArray *sources(NSString *identifier, BOOL all) {
  NSDictionary *query = @{(__bridge NSString *)kTISPropertyInputSourceID:identifier};
  return CFBridgingRelease(TISCreateInputSourceList((__bridge CFDictionaryRef)query, all));
}

static NSString *currentSource(void) {
  TISInputSourceRef current = TISCopyCurrentKeyboardInputSource();
  if (!current) return nil;
  NSString *identifier = property(current, kTISPropertyInputSourceID);
  CFRelease(current);
  return identifier;
}

static BOOL selectSource(NSString *identifier) {
  id item = sources(identifier, NO).firstObject;
  if (!item) return NO;
  OSStatus status = TISSelectInputSource((__bridge TISInputSourceRef)item);
  if (status != noErr) {
    fprintf(stderr, "TISSelectInputSource %s status=%d\n", identifier.UTF8String, (int)status);
    return NO;
  }
  for (int i = 0; i < 40; i++) {
    [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.05]];
    if ([currentSource() isEqual:identifier]) return YES;
  }
  return NO;
}

int main(int argc, char **argv) {
  @autoreleasepool {
    NSString *identifier = @"local.inputmethod.Xiaohe";
    NSString *mode = [identifier stringByAppendingString:@".Shuangpin"];
    NSString *system = @"com.apple.inputmethod.SCIM.Shuangpin";
    BOOL enable = argc == 2 && !strcmp(argv[1], "--enable");
    BOOL diagnose = argc == 2 && !strcmp(argv[1], "--diagnose");
    NSString *path = [@"~/Library/Input Methods/Xiaohe.app" stringByExpandingTildeInPath];
    NSURL *app = [NSURL fileURLWithPath:path isDirectory:YES];
    NSBundle *bundle = [NSBundle bundleWithURL:app];
    BOOL installed = [bundle.bundleIdentifier isEqual:identifier];
    if (argc == 2 && !strcmp(argv[1], "--switch-for-update")) {
      NSString *current = currentSource();
      if (!installed || !current) return 1;
      if (![current isEqual:mode]) return 0;
      if (!selectSource(system)) {
        fprintf(stderr, "未能切到系统简体双拼，保留当前小鹤。\n");
        return 1;
      }
      puts("switched");
      return 0;
    }
    if (argc == 2 && !strcmp(argv[1], "--resume")) {
      // Respect a different selection made while the update was running.
      if (![currentSource() isEqual:system]) return 0;
      if (installed && selectSource(mode)) {
        puts("已切回小鹤前文。");
        return 0;
      }
      fprintf(stderr, "未能自动切回，请在输入法菜单选择小鹤前文。\n");
      return 1;
    }
    if (argc == 2 && !strcmp(argv[1], "--quit-for-update")) {
      if (!installed) return 1;
      NSString *exe = [path stringByAppendingPathComponent:@"Contents/MacOS/FlyCursor"];
      for (NSRunningApplication *process in
           [NSRunningApplication runningApplicationsWithBundleIdentifier:identifier]) {
        if (![process.executableURL.path isEqual:exe]) continue;
        NSString *current = currentSource();
        if (!current || [current isEqual:mode]) return 1;
        [process terminate];
        for (int i = 0; !process.terminated && i < 40; i++)
          [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.05]];
        if (!process.terminated) {
          fprintf(stderr, "旧版小鹤尚未退出，取消替换。\n");
          return 1;
        }
      }
      return 0;
    }
    if (argc != 1 && !enable && !diagnose) {
      fprintf(stderr, "Usage: Register [--enable | --diagnose | --switch-for-update | --quit-for-update | --resume]\n");
      return 2;
    }
    if (diagnose) {
      NSString *version = [bundle objectForInfoDictionaryKey:@"CFBundleShortVersionString"];
      printf("installed=%d version=%s\n", installed, (version ?: @"-").UTF8String);
      printf("current=%s\n", (currentSource() ?: @"-").UTF8String);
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
