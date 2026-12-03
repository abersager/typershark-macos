// Loaded into Wine's processes with DYLD_INSERT_LIBRARIES by the launcher.
//
// Wine runs Windows programs as lib/wine/x86_64-unix/wine, which is not in an
// app bundle, so macOS names the Dock icon after that file: "wine". Once a
// process has started its Cocoa app (only Wine's GUI processes do), set its
// LaunchServices display name instead, the way Java and Chromium rename
// their Dock entries. Private API, looked up at runtime: if it's missing,
// nothing happens.
#include <CoreFoundation/CoreFoundation.h>

#define APP_NAME "Typer Shark"

typedef CFTypeRef (*get_asn_fn)(void);
typedef OSStatus (*set_item_fn)(int session, CFTypeRef asn, CFStringRef key,
                                CFTypeRef value, CFDictionaryRef *out);

static void set_display_name(CFNotificationCenterRef center, void *observer,
                             CFNotificationName name, const void *object,
                             CFDictionaryRef info)
{
    CFBundleRef ls = CFBundleGetBundleWithIdentifier(CFSTR("com.apple.LaunchServices"));
    if (!ls) return;
    get_asn_fn get_asn = (get_asn_fn)CFBundleGetFunctionPointerForName(
        ls, CFSTR("_LSGetCurrentApplicationASN"));
    set_item_fn set_item = (set_item_fn)CFBundleGetFunctionPointerForName(
        ls, CFSTR("_LSSetApplicationInformationItem"));
    CFStringRef *key = (CFStringRef *)CFBundleGetDataPointerForName(
        ls, CFSTR("_kLSDisplayNameKey"));
    if (!get_asn || !set_item || !key || !*key) return;

    CFTypeRef asn = get_asn();
    if (asn) set_item(-2 /* kLSDefaultSessionID */, asn, *key, CFSTR(APP_NAME), NULL);
}

__attribute__((constructor)) static void init(void)
{
    // NSNotificationCenter's default center is CF's local center.
    CFNotificationCenterAddObserver(CFNotificationCenterGetLocalCenter(), NULL,
        set_display_name, CFSTR("NSApplicationWillFinishLaunchingNotification"),
        NULL, CFNotificationSuspensionBehaviorDeliverImmediately);
}
