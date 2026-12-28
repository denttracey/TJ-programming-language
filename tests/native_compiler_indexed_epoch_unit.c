/* Phase retirement retains live roots, and adaptive sweeping obeys work limits. */
#include "../runtime/tj_runtime.c"
static void require(int yes, const char *why) {
    if (!yes) {
        fprintf(stderr, "indexed epochs: %s\n", why);
        exit(1);
    }
}
int main(void) {
    setenv("TJ_COMPILER_VALUE_CACHE", "0", 1);
    tj_compiler_parallel_enable();
    TJGCFrame f;
    void *roots[1] = {0};
    tj_gc_enter(&f, roots, 1);
    V *live = tj_string("keep across phase");
    roots[0] = live;
    for (int i = 0; i < 10000; i++)
        (void)tj_string("discarded phase scratch");
    require(tj_compiler_arenas && tj_compiler_epoch_collect,
            "expected compiler arena and phase collection");
    require(tj_slab_capacity == tj_gc_env_size("TJ_COMPILER_ARENA_KIB", 8) * 1024, "slab capacity");
    size_t before = atomic_load(&tj_slab_reserved);
    require(before > tj_slab_capacity, "no scratch regions");
    (void)tj_compiler_epoch();
    size_t after = atomic_load(&tj_slab_reserved);
    require(after < before, "dead scratch regions not reclaimed");
    require(roots[0] == live && !strcmp(live->x.s, "keep across phase"), "lost live object");
    require(tj_gc_choose_sweep(tj_gc_sweep_min - 1, 4) == 1, "small heap uses parallel sweep");
    /* Populate enough allocation shards to exercise admission without synthetic pointers. */
    for (int i = 0; i < 4096; i++)
        (void)tj_string("scratch");
    require(tj_gc_choose_sweep(tj_gc_sweep_min, 4) == 2, "medium heap fanout");
    require(tj_gc_choose_sweep(tj_gc_sweep_min * 4, 4) == 4, "large heap fanout");
    require(tj_gc_choose_sweep(tj_gc_sweep_min * 8, 2) == 2, "mark worker ceiling");
    roots[0] = NULL;
    V *success = tj_compiler_epoch();
    tj_gc_minor_streak = tj_gc_major_interval;
    tj_collect_heap();
    /* The epoch result is a permanent boolean root. Scratch storage and all
     * other unreachable managed values should have been reclaimed. */
    require(success == atomic_load(&tj_bool_boxes[1]) && success->tag == B && success->x.b,
            "epoch result cache lost");
    require(tj_heap_count == 1 && tj_heap_bytes == ((TJHeap *)success - 1)->h.size &&
                atomic_load(&tj_slab_reserved) == 0,
            "dead heap not reclaimed");
    tj_gc_leave(&f);
    puts("indexed epoch retirement and adaptive sweep: PASS");
    return 0;
}
