/*
 * Minimal stand-in for the legacy Steam2 "steam.dll" used by
 * Typer Shark! Deluxe (Steam app 3450, WinTS.exe).
 *
 * WinTS.exe LoadLibrary()s steam.dll and resolves exactly four symbols via
 * GetProcAddress, all called with the __cdecl convention (caller cleans up):
 *
 *   SteamStartup(uUsingMask, &err)                         -> must return != 0
 *   SteamSetUser(user, &bUserSet, &err)                    -> only with -steamuser
 *   SteamBlockingCall(handle, uiBlockTime, &err)           -> only with -steamuser
 *   SteamIsAppSubscribed(appId, &bSubscribed, &bPending, &err)
 *       -> must return != 0, err.eSteamError == 0, bSubscribed != 0, bPending == 0
 *
 * This lets a legitimately purchased copy start without the Windows Steam
 * client, so it can run under Wine on macOS. For personal use with your own
 * Steam license only.
 */

typedef struct {
    int  eSteamError;          /* 0 == eSteamErrorNone */
    int  eDetailedErrorType;
    int  nDetailedErrorCode;
    char szDesc[255];
} TSteamError;

static void clear_error(TSteamError *err)
{
    if (err) {
        unsigned char *p = (unsigned char *)err;
        for (unsigned i = 0; i < sizeof(*err); i++) p[i] = 0;
    }
}

#define EXPORT __declspec(dllexport) __cdecl

int EXPORT SteamStartup(unsigned int usingMask, TSteamError *err)
{
    (void)usingMask;
    clear_error(err);
    return 1;
}

int EXPORT SteamCleanup(TSteamError *err)
{
    clear_error(err);
    return 1;
}

unsigned int EXPORT SteamSetUser(const char *user, int *userSet, TSteamError *err)
{
    (void)user;
    if (userSet) *userSet = 1;
    clear_error(err);
    return 1; /* call handle */
}

int EXPORT SteamBlockingCall(unsigned int handle, unsigned int blockTime, TSteamError *err)
{
    (void)handle; (void)blockTime;
    clear_error(err);
    return 1;
}

int EXPORT SteamIsAppSubscribed(unsigned int appId, int *subscribed, int *pending, TSteamError *err)
{
    (void)appId;
    if (subscribed) *subscribed = 1;
    if (pending) *pending = 0;
    clear_error(err);
    return 1;
}

/* No CRT: provide the DLL entry point ourselves. */
int __stdcall DllMainCRTStartup(void *inst, unsigned long reason, void *reserved)
{
    (void)inst; (void)reason; (void)reserved;
    return 1;
}
