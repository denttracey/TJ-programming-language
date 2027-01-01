/* Ordinary binary allocation, checked append spans, detach and GC safety. */
#include "../runtime/tj_runtime.c"
static void require(int yes, const char *why) {
    if (!yes) {
        fprintf(stderr, "phase5 buffers: %s\n", why);
        exit(1);
    }
}
static size_t allocations(void) {
    tj_heap_publish();
    return atomic_load(&tj_gc_allocations);
}
int main(void) {
    TJGCFrame frame;
    void *roots[8] = {0};
    tj_gc_enter(&frame, roots, 8);
    const unsigned char input[] = {0, 17, 34, 51, 255};
    size_t before = allocations();
    V *bytes = roots[0] = tj_bytes_copy(input, sizeof input);
    if (tj_compact_values && !tj_compiler_process)
        require(allocations() == before + 1, "immutable bytes not coallocated");
    before = allocations();
    V *buf = roots[1] = tj_bytearray_i64(0);
    if (tj_compact_values && !tj_compiler_process)
        require(allocations() == before + 1 && tj_vector_is_inline(buf, buf->x.bytes.p),
                "small buffer not coallocated");
    require(tj_truth(tj_buffer_extend_range_raw(buf, bytes, 1, 3)), "initial range");
    V *snapshot = roots[2] = tj_buffer_freeze(buf);
    require(tj_truth(tj_buffer_extend_range_raw(buf, buf, 0, 3)), "self append");
    require(tj_truth(tj_buffer_extend_range_raw(buf, buf, 0, 6)), "inline append");
    require(tj_truth(tj_buffer_extend_range_raw(buf, buf, 0, 12)), "detach on self append");
    require(buf->x.bytes.n == 24 && !tj_vector_is_inline(buf, buf->x.bytes.p), "detached");
    for (size_t i = 0; i < 24; i++)
        require(buf->x.bytes.p[i] == input[1 + i % 3], "detached bytes");
    require(tj_truth(tj_buffer_extend_range_raw(buf, bytes, 5, 0)), "empty end span");
    before = allocations();
    for (int i = 0; i < 1000; i++) {
        require(tj_truth(tj_buffer_extend_range_raw(buf, bytes, 1, 3)), "raw append");
        require(tj_truth(tj_buffer_consume_raw(buf, 3)), "raw consume");
    }
    require(allocations() == before, "range loop allocated");
    for (int i = 0; i < 1000; i++) {
        require(tj_truth(tj_buffer_extend_slice_raw(buf, bytes, 1, 3)), "fused slice append");
        require(tj_truth(tj_buffer_consume_raw(buf, 3)), "fused consume");
    }
    require(allocations() == before, "fused slice loop allocated");
    before = allocations();
    V *combined = roots[3] = tj_bytes_concat3(bytes, snapshot, bytes);
    if (tj_compact_values && !tj_compiler_process)
        require(allocations() == before + 1, "bytes concat3 allocated intermediate");
    require(combined->x.bytes.n == 13 && !memcmp(combined->x.bytes.p, input, 5) &&
                !memcmp(combined->x.bytes.p + 5, input + 1, 3) &&
                !memcmp(combined->x.bytes.p + 8, input, 5),
            "bytes concat3 content");
    before = allocations();
    V *text = roots[4] = tj_bytes_slice_decode_raw(bytes, 0, 4);
    if (tj_compact_values && !tj_compiler_process)
        require(allocations() == before + 1, "slice decode allocated intermediate");
    require(text->text_len == 4 && !memcmp(text->x.s, input, 4), "slice decode preserves NUL");
    V *empty = roots[5] = tj_string("");
    V *suffix = roots[6] = tj_string("x");
    before = allocations();
    V *joined = roots[7] = tj_string_concat3(text, empty, suffix);
    if (tj_compact_values && !tj_compiler_process)
        require(allocations() == before + 1, "string concat3 allocated intermediate");
    require(joined->text_len == 5 && !memcmp(joined->x.s, input, 4) && joined->x.s[4] == 'x',
            "string concat3 content");
    tj_gc_minor_streak = tj_gc_major_interval;
    tj_collect_heap();
    require(snapshot->x.bytes.n == 3 && !memcmp(snapshot->x.bytes.p, input + 1, 3),
            "freeze snapshot independent after collection");
    require(!memcmp(bytes->x.bytes.p, input, sizeof input), "immutable source after collection");
    for (size_t i = 0; i < buf->x.bytes.n; i++)
        require(buf->x.bytes.p[i] == input[1 + i % 3], "buffer bytes after collection");
    require(!memcmp(combined->x.bytes.p + 8, input, 5) && joined->x.s[4] == 'x',
            "fused results after collection");
    tj_gc_leave(&frame);
    puts("phase5 buffers: PASS");
}
