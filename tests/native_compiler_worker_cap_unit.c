/* Compiler jobs are leaf tasks; a burst must not bypass admission. */
#include "../runtime/tj_runtime.c"
static void require(int ok, const char *why) {
    if (!ok) { fprintf(stderr, "compiler worker cap: %s\n", why); exit(1); }
}
static V *leaf(V *arg) {
    size_t stack_size = 0;
#if defined(__APPLE__)
    stack_size = pthread_get_stacksize_np(pthread_self());
#elif defined(__linux__)
    pthread_attr_t attr;
    require(!pthread_getattr_np(pthread_self(), &attr), "get worker attributes");
    require(!pthread_attr_getstacksize(&attr, &stack_size), "get worker stack size");
    pthread_attr_destroy(&attr);
#else
    stack_size = 4u * 1024u * 1024u;
#endif
    require(stack_size >= 4u * 1024u * 1024u, "compiler pthread stack below 4 MiB");
    return arg;
}
int main(void) {
    setenv("TJ_ENABLE_FIBERS", "0", 1);
    setenv("TJ_COMPILER_WORKERS", "2", 1);
    setenv("TJ_COMPILER_MEMORY_BUDGET_MB", "1024", 1);
    tj_compiler_parallel_enable();
    TJGCFrame frame;
    void *roots[32] = {0};
    tj_gc_enter(&frame, roots, 32);
    V *width = tj_compiler_start_workers(tj_int(64));
    require(width->tag == I && width->x.i == 2 && tj_parallel_mode, "two admitted workers required");
    tj_rt_lock();
    for (int i = 0; i < 32; ++i) {
        roots[i] = tj_task_spawn((void *)leaf, tj_int(i), 0);
        require(atomic_load(&tj_pool_workers) <= 2, "pool grew beyond compiler admission");
    }
    require(atomic_load(&tj_pool_workers) == 2, "actual pool width");
    for (int i = 0; i < 32; ++i) {
        V *value = tj_task_join(roots[i]);
        require(value && value->tag == I && value->x.i == i, "lost task result");
        roots[i] = NULL;
    }
    tj_rt_unlock();
    tj_gc_leave(&frame);
    tj_runtime_shutdown();
    require(atomic_load(&tj_pool_workers) == 0, "pool not shut down");
    puts("Compiler leaf-task admission cap: PASS (2 workers, 32 tasks)");
    return 0;
}
