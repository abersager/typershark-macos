// Loaded into Wine's processes with DYLD_INSERT_LIBRARIES by the launcher.
//
// The Dock names an app that isn't in a bundle after its executable file.
// Wine starts every Windows program by running lib/wine/x86_64-unix/wine, so
// the game shows up in the Dock as "wine". The build puts a copy of that
// loader next to it, named "Typer Shark"; this library makes Wine run the copy
// instead, by intercepting the execv() call Wine uses to start the loader.
// If the copy is missing, Wine runs the original.
#include <limits.h>
#include <string.h>
#include <unistd.h>

#define APP_NAME "Typer Shark"
#define LOADER "/x86_64-unix/wine"

static int typershark_execv(const char *path, char *const argv[])
{
    char renamed[PATH_MAX];
    size_t len = strlen(path), suffix = strlen(LOADER), dir = len - strlen("wine");

    if (len >= suffix && !strcmp(path + len - suffix, LOADER) &&
        dir + sizeof(APP_NAME) <= sizeof(renamed))
    {
        memcpy(renamed, path, dir);
        memcpy(renamed + dir, APP_NAME, sizeof(APP_NAME));
        if (!access(renamed, X_OK)) path = renamed;
    }
    return execv(path, argv);  // calls from this library aren't interposed
}

__attribute__((used, section("__DATA,__interpose")))
static const struct { const void *replacement, *replacee; } interpose_execv = {
    (const void *)typershark_execv, (const void *)execv
};
