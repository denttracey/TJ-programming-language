/* Private compiler packed columns, immutable publication and slab budgets. */
#include "../runtime/tj_runtime.c"
static void require(int yes, const char *why) {
    if (!yes) {
        fprintf(stderr, "packed compiler: %s\n", why);
        exit(1);
    }
}
static void error(void) {
    require(tj_has_error(), "expected error");
    tj_take_error();
}
int main(void) {
    setenv("TJ_COMPILER_VALUE_CACHE", "0", 1);
    tj_compiler_parallel_enable();
    TJGCFrame frame;
    void *roots[6] = {0};
    tj_gc_enter(&frame, roots, 6);
    tj_compiler_arena_phase(tj_int(0));
    require(!tj_slab_enabled, "persistent allocations use slabs");
    V *b = tj_bytearray(tj_int(0));
    roots[0] = b;
    require(tj_truth(tj_compiler_packed_push(b, tj_int(4294967295LL))), "append maximum");
    require(tj_truth(tj_compiler_packed_push(b, tj_int(17))), "append second");
    require(tj_compiler_packed_len_i64(b) == 2, "packed count");
    V *sealed = tj_compiler_packed_seal(b);
    roots[1] = sealed;
    require(tj_truth(tj_compiler_packed_set(b, tj_int(0), tj_int(9))), "builder write");
    require(tj_compiler_packed_get_i64(sealed, tj_int(0)) == 4294967295LL, "snapshot alias");
    require(!tj_compact_values || sealed->x.bytes.p == (unsigned char *)(sealed + 1),
            "packed payload not inline");
    V *vector = tj_array(0);
    roots[5] = vector;
    tj_push(vector, tj_int(31));
    tj_push(vector, tj_int(47));
    V *frozen = tj_compiler_packed_seal(vector);
    roots[5] = frozen;
    require(!tj_compact_values || frozen->x.bytes.p == (unsigned char *)(frozen + 1),
            "array snapshot not inline");
    require(tj_compiler_packed_get_i64(frozen, tj_int(1)) == 47, "packed array value");
    require(tj_compiler_packed_seal(frozen) == frozen, "immutable snapshot copied");

    tj_compiler_packed_set(sealed, tj_int(0), tj_int(3));
    error();
    tj_compiler_packed_get(b, tj_int(2));
    error();
    tj_compiler_packed_push(b, tj_int(-1));
    error();
    V *a = tj_array(0);
    roots[2] = a;
    V *child = tj_array(0);
    roots[3] = child;
    tj_push(a, child);
    tj_push(child, a);
    tj_push(child, tj_int(42));
    require(tj_truth(tj_compiler_seal_graph(a)), "seal graph");
    require(tj_compiler_sealed(a) && tj_compiler_sealed(child), "recursive seal");
    tj_push(child, tj_int(0));
    error();
    tj_setindex(child, tj_int(1), tj_int(7));
    error();
    tj_compiler_array_truncate(child, tj_int(0));
    error();
    V *scope = tj_array(0);
    roots[4] = scope;
    tj_push(scope, tj_int(1));
    tj_push(scope, tj_string("dead"));
    require(tj_truth(tj_compiler_array_truncate(scope, tj_int(1))), "scope truncate");
    require(scope->x.a.n == 1 && !scope->x.a.a[1], "stale root");
    tj_compiler_arena_phase(tj_int(1));
    require(tj_slab_enabled, "checker scratch slabs disabled");
    for (int i = 0; i < 30000; i++)
        (void)tj_string("scratch allocation");
    require(atomic_load(&tj_slab_reserved) <= 1024u * 1024u, "slab budget exceeded");
    tj_compiler_epoch();
    tj_compiler_arena_phase(tj_int(2));
    require(!tj_slab_enabled, "emit persistent phase uses slabs");
    require(tj_compiler_packed_get_i64(sealed, tj_int(1)) == 17, "retirement lost column");
    require(tj_compiler_packed_get_i64(frozen, tj_int(0)) == 31,
            "inline payload lost during collection");
    roots[5] = tj_compiler_start_workers(tj_int(32));
    require(tj_parallel_mode, "worker publication");
    require(tj_parallel_index(child, tj_int(1))->x.i == 42, "published graph read");
    tj_parallel_setindex(child, tj_int(1), tj_int(8));
    error();
    memset(roots, 0, sizeof roots);
    tj_heap_publish();
    /* Snapshot the initialized permanent scalar roots before collection.
     * Boolean and octet boxes are lazy, even with the compiler cache disabled. */
    V *cached[2 + 256];
    for (int i = 0; i < 2 + 256; i++)
        cached[i] = i < 2 ? atomic_load(&tj_bool_boxes[i])
                          : atomic_load(&tj_byte_boxes[i - 2]);
    tj_gc_minor_streak = tj_gc_major_interval;
    tj_collect_heap();
    /* Every initialized slot must retain its unique, immutable box. Every
     * other object and all scratch slabs must be reclaimed. */
    size_t cached_count = 0, cached_bytes = 0;
    for (int i = 0; i < 2 + 256; i++) {
        V *box = i < 2 ? atomic_load(&tj_bool_boxes[i])
                       : atomic_load(&tj_byte_boxes[i - 2]);
        require(box == cached[i], "permanent scalar cache slot changed");
        if (!cached[i])
            continue;
        require(box != NULL, "missing permanent scalar root");
        if (i < 2)
            require(box->tag == B && box->x.b == i, "damaged cached boolean");
        else
            require(box->tag == I && box->x.i == i - 2, "damaged cached byte");
        for (int j = 0; j < i; j++)
            require(box != cached[j], "duplicate permanent scalar root");
        cached_count++;
        cached_bytes += ((TJHeap *)box - 1)->h.size;
    }
    require(tj_heap_count == cached_count && tj_heap_bytes == cached_bytes &&
                atomic_load(&tj_slab_reserved) == 0,
            "dead objects retained");
    tj_gc_leave(&frame);
    puts("packed compiler storage, sealed graph and bounded split arenas: PASS");
    return 0;
}
