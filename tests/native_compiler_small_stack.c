/* Linux-only fault-injection library: change the default for newly created
 * pthreads without changing the main thread's stack or explicit attributes. */
#define _GNU_SOURCE
#include <pthread.h>
#include <stdlib.h>

__attribute__((constructor)) static void constrain_worker_stack(void) {
    pthread_attr_t attr;
    if (pthread_attr_init(&attr))
        abort();
    if (pthread_attr_setstacksize(&attr, 512u * 1024u) || pthread_setattr_default_np(&attr))
        abort();
    pthread_attr_destroy(&attr);
}
