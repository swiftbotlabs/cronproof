/* Preloaded into cronie's crond for the differential run, together with libfaketime. Two jobs:
   1. Inside an unprivileged user namespace setgroups() is always refused. crond only calls it to drop to the
      crontab owner's groups, and that owner is the one mapped user, so pretend it worked.
   2. Record the moment crond starts each job. execle() is the call crond's job process makes to start the
      user's shell. Before passing it on, append "<epoch seconds> <command>" to the file named by CRONIE_FIRES,
      using time(), which libfaketime answers with the fake clock crond runs on. Nothing else changes. */
#define _GNU_SOURCE
#include <grp.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

int initgroups(const char *user, gid_t group) { (void)user; (void)group; return 0; }
int setgroups(size_t size, const gid_t *list) { (void)size; (void)list; return 0; }

static char fires[512];

__attribute__((constructor)) static void init(void) {
    const char *p = getenv("CRONIE_FIRES"); /* read at load: crond builds a fresh environment for each job */
    if (p) snprintf(fires, sizeof fires, "%s", p);
}

int execle(const char *path, const char *arg, ...) {
    const char *argv[64];
    int n = 0;
    va_list ap;
    va_start(ap, arg);
    argv[n++] = arg;
    while (n < 63 && (argv[n] = va_arg(ap, const char *)) != NULL) n++;
    argv[n] = NULL;
    char *const *envp = va_arg(ap, char *const *);
    va_end(ap);
    if (fires[0]) {
        FILE *f = fopen(fires, "a");
        if (f) { fprintf(f, "%ld %s\n", (long)time(NULL), n > 2 ? argv[2] : "?"); fclose(f); }
    }
    return execve(path, (char *const *)argv, envp);
}
