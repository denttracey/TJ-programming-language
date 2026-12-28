#define TJ_COMPILER_VALUE_CACHE_BUILD 1
/* Exact cache semantics, bounded lifetime, GC roots, and post-publication reads. */
#include "../runtime/tj_runtime.c"
static void require(int yes, const char *why) {
    if (!yes) { fprintf(stderr, "compiler value cache: %s\n", why); exit(1); }
}
static void collect(void) {
    tj_heap_publish();
    tj_gc_minor_streak = tj_gc_major_interval;
    tj_collect_heap();
}
int main(int argc, char **argv) {
    if (argc > 1 && !strcmp(argv[1], "ordinary")) {
        TJGCFrame f; void *roots[4] = {0}; tj_gc_enter(&f, roots, 4);
        roots[0] = tj_int(42); roots[1] = tj_int(42);
        require(roots[0] != roots[1] && !tj_compiler_cache_enabled, "ordinary runtime cached values");
        static const unsigned char data[] = {0, 255};
        roots[3] = tj_int(1);
        roots[2] = tj_bytes_copy(data, sizeof data);
        V *key = roots[3];
        V *binary = roots[2];
        require(tj_index_int(binary, key) == 255 && !tj_has_error(), "unboxed byte read");
        require(!atomic_load(&tj_byte_boxes_used), "direct read initialized byte cache");
        (void)tj_index_int(binary, tj_int(-1));
        require(tj_has_error(), "unboxed byte bounds");
        tj_take_error();
        V *octet = tj_index(binary, key);
        V *truth = tj_bool(1);
        require(octet->tag == I && octet->x.i == 255, "byte box value");
        require(truth->tag == B && truth->x.b == 1 && tj_bool(0) != truth, "boolean box value");
        tj_heap_publish();
        tj_collect_heap();
        collect();
        require(tj_index(binary, key) == octet && tj_bool(1) == truth, "scalar cache root lost");
        tj_gc_leave(&f);
        puts("ordinary scalar caches and integer isolation: PASS");
        return 0;
    }
    tj_compiler_parallel_enable();
    TJGCFrame f; void *roots[5] = {0}; tj_gc_enter(&f, roots, 5);
    roots[0] = tj_int(42);
    require(tj_int(42) == roots[0], "integer cache miss");
    roots[1] = tj_string_n("a\0b", 3);
    require(tj_string_n("a\0b", 3) == roots[1], "embedded NUL cache miss");
    require(tj_string_n("a\0c", 3) != roots[1], "embedded NUL collision");
    roots[2] = tj_bool(1); roots[3] = tj_null();
    require(tj_bool(1) == roots[2] && tj_null() == roots[3], "simple immutable cache miss");
    roots[4] = tj_string("rooted outside a frame");
    V *cached = roots[4]; roots[4] = NULL;
    collect();
    require(tj_string("rooted outside a frame") == cached, "cache root lost during major collection");
    for (int i = 0; i < 12000; i++) {
        char buf[64]; snprintf(buf, sizeof buf, "cache-key-%d", i);
        V *v = tj_int(i); require(v->x.i == i, "integer collision wrong value");
        V *s = tj_string(buf); require(!strcmp(s->x.s, buf), "text collision wrong value");
        if (i % 128 == 0) collect();
    }
    require(tj_int(42) == roots[0], "dense ID evicted by collision");
    require(((V *)roots[0])->x.i == 42 && ((V *)roots[1])->text_len == 3 && !memcmp(((V *)roots[1])->x.s, "a\0b", 3), "evicted live object lost");
    V *retained = tj_string("worker-visible"); roots[4] = retained;
    (void)tj_compiler_start_workers(tj_int(32));
    if (tj_parallel_mode) {
        require(tj_string("worker-visible") == retained, "published cache lookup failed");
        for (size_t i = 0; i < (tj_compiler_r5_fast ? TJ_COMPILER_DENSE_INT_CACHE : TJ_COMPILER_LEGACY_DENSE_INT_CACHE); i++)
            require(tj_compiler_dense_int_cache[i] && tj_int((long long)i) == tj_compiler_dense_int_cache[i], "dense cache not frozen before parallel admission");
        collect();
        require(tj_string("worker-visible") == retained, "published cache root lost");
    }
    memset(roots, 0, sizeof roots); collect();
    require(tj_heap_count <= TJ_COMPILER_DENSE_INT_CACHE + TJ_COMPILER_INT_CACHE + TJ_COMPILER_TEXT_CACHE + 3, "cache retained an unbounded graph");
    tj_gc_leave(&f); puts("compiler immutable value cache: PASS"); return 0;
}
