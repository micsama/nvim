#import <Cocoa/Cocoa.h>
#import <Carbon/Carbon.h>

// Only register/enable this input source. Leave the user's selected layout alone.
int main(int argc,char **argv) {
  @autoreleasepool {
    NSString *identifier=@"local.inputmethod.FlyCursor";
    NSURL *app=[NSURL fileURLWithPath:[@"~/Library/Input Methods/FlyCursor.app" stringByExpandingTildeInPath] isDirectory:YES];
    BOOL enable=argc==2 && !strcmp(argv[1],"--enable");
    if (enable) {
      if (![[NSBundle bundleWithURL:app].bundleIdentifier isEqual:identifier]) return 2;
      OSStatus status=TISRegisterInputSource((__bridge CFURLRef)app);
      printf("TISRegisterInputSource %d\n",(int)status);
    }
    BOOL requested=NO;
    NSDictionary *query=@{(__bridge NSString*)kTISPropertyBundleID:identifier};
    for(int attempt=0;attempt<10;attempt++){
      NSArray *sources=CFBridgingRelease(TISCreateInputSourceList((__bridge CFDictionaryRef)query,true));
      for (id object in sources) {
        TISInputSourceRef source=(__bridge TISInputSourceRef)object;
        if (enable && !requested && !CFBooleanGetValue(TISGetInputSourceProperty(source,kTISPropertyInputSourceIsEnabled))) {
          requested=YES;
          printf("TISEnableInputSource %d\n",(int)TISEnableInputSource(source));
        }
        BOOL enabled=CFBooleanGetValue(TISGetInputSourceProperty(source,kTISPropertyInputSourceIsEnabled));
        BOOL selected=CFBooleanGetValue(TISGetInputSourceProperty(source,kTISPropertyInputSourceIsSelected));
        BOOL selectable=CFBooleanGetValue(TISGetInputSourceProperty(source,kTISPropertyInputSourceIsSelectCapable));
        BOOL ascii=CFBooleanGetValue(TISGetInputSourceProperty(source,kTISPropertyInputSourceIsASCIICapable));
        printf("ASCII capable=%d ",ascii);
        NSString *name=(__bridge NSString*)TISGetInputSourceProperty(source,kTISPropertyLocalizedName);
        printf("%s enabled=%d selectable=%d selected=%d\n", name.UTF8String,enabled,selectable,selected);
        if(enabled && selectable) return 0;
      }
      if(!enable)break;
      [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.25]];
    }
    return 1;
  }
}
