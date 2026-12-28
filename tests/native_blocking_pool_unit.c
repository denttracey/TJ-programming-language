/* Test queued demand before any signaled worker can dequeue its job. */
#include "../runtime/tj_runtime.c"
static _Atomic int released;
static void check(int ok, const char *message) {
    if (!ok) { fprintf(stderr, "blocking pool: %s\n", message); abort(); }
}
static void pause_until_released(void *unused) {
    (void)unused;
    while (!atomic_load_explicit(&released, memory_order_acquire)) {
        struct timespec delay = {0, 1000000};
        nanosleep(&delay, NULL);
    }
}
static void release(void *unused) {
    (void)unused;
    atomic_store_explicit(&released, 1, memory_order_release);
}
static void noop(void *unused) { (void)unused; }
static void await(TJBlockingJob *job) {
    while (!atomic_load_explicit(&job->done, memory_order_acquire)) {
        struct timespec delay = {0, 1000000};
        nanosleep(&delay, NULL);
    }
}
int main(void) {
    check(setenv("TJ_BLOCKING_WORKERS", "2", 1) == 0, "set worker limit");
    TJBlockingJob warm = {.run = noop};
    atomic_init(&warm.done, 0);
    check(tj_blocking_submit(&warm), "warmup submission");
    await(&warm);
    /* Wait for the warmed worker to stop counting as active. */
    for (;;) {
        pthread_mutex_lock(&tj_blocking_lock);
        if (!tj_blocking_active) break;
        pthread_mutex_unlock(&tj_blocking_lock);
        struct timespec delay = {0, 1000000};
        nanosleep(&delay, NULL);
    }
    check(tj_blocking_workers == 1 && !tj_blocking_queued, "warm pool state");
    TJBlockingJob first = {.run = pause_until_released}, second = {.run = release};
    atomic_init(&first.done, 0);
    atomic_init(&second.done, 0);
    check(tj_blocking_submit_locked(&first), "first submission");
    check(tj_blocking_workers == 1 && tj_blocking_queued == 1, "first queued demand");
    check(tj_blocking_submit_locked(&second), "dependent submission");
    check(tj_blocking_workers == 2 && tj_blocking_queued == 2, "second worker required before dequeue");
    pthread_mutex_unlock(&tj_blocking_lock);
    await(&first); await(&second);
    pthread_mutex_lock(&tj_blocking_lock);
    tj_blocking_stop = 1;
    pthread_cond_broadcast(&tj_blocking_ready);
    pthread_mutex_unlock(&tj_blocking_lock);
    for (unsigned i=0; i<tj_blocking_workers; ++i)
        check(pthread_join(tj_blocking_threads[i], NULL) == 0, "worker join");
    check(!tj_blocking_active && !tj_blocking_queued && !tj_blocking_head, "drained pool");
    puts("Blocking pool queued-demand regression: PASS");
    return 0;
}
