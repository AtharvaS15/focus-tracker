/* Starts run.sh and stays alive as its parent, so macOS attributes the camera
   permission to Focus Tracker.app and its usage description. Forwards quit signals. */
#include <signal.h>
#include <spawn.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <errno.h>

extern char **environ;
static pid_t child;
static void forward(int sig) { if (child > 0) kill(child, sig); }

int main(void) {
    char *argv[] = {"/bin/bash", PROJECT "/run.sh", NULL};
    signal(SIGTERM, forward); signal(SIGINT, forward); signal(SIGHUP, forward);
    if (posix_spawn(&child, argv[0], NULL, NULL, argv, environ) != 0) return 1;
    int status = 0;
    while (waitpid(child, &status, 0) < 0 && errno == EINTR) {}
    return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
}
