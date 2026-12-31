/* Source allocation elision: raw lengths and first scalar append. */
#include "../runtime/tj_runtime.c"
static void require(int yes, const char *why) {
    if (!yes) {
        fprintf(stderr, "allocation sources: %s\n", why);
        exit(1);
    }
}
static size_t allocations(void) {
    tj_heap_publish();
    return tj_parallel_mode ? tj_stats_total(2) : atomic_load(&tj_gc_allocations);
}
static void collect(void) {
    tj_heap_publish();
    tj_gc_minor_streak = tj_gc_major_interval;
    tj_collect_heap();
}
int main(int argc, char **argv) {
    if (argc > 1 && !strcmp(argv[1], "parallel"))
        tj_parallel_enable();
    TJGCFrame frame;
    void *roots[12] = {0};
    tj_gc_enter(&frame, roots, 12);
    const unsigned char binary[] = {0, 255, 7};
    V *a = roots[0] = tj_array(0);
    V *s = roots[1] = tj_string_n("A\xc3\xa9\0Z", 5);
    V *bytes = roots[2] = tj_bytes_copy(binary, sizeof binary);
    V *buffer = roots[3] = tj_bytearray(tj_int(3));
    V *map = roots[4] = tj_map_fixed(0, NULL);
    V *object = roots[5] = tj_struct_fixed("Empty", 0, NULL);
    require(tj_len_raw(s) == 4 && tj_len_raw(bytes) == 3 && tj_len_raw(buffer) == 3,
            "UTF-8 length, embedded NUL and binary length");
    require(tj_len_raw(map) == 0 && tj_len_raw(object) == 0 && tj_len_raw(tj_null()) == 0,
            "empty map and non-sequence len semantics");
    size_t before = allocations();
    tj_array_push_int_raw(a, INT64_MIN);
    require(!tj_has_error() && tj_array_index_int_raw(a, 0) == INT64_MIN, "first append value");
    if (tj_unboxed_arrays)
        require(a->x.a.kind == I && allocations() == before + 1, "first append boxed a scalar");
    else
        require(a->x.a.kind == N, "boxed representation changed");
    if (tj_parallel_mode) {
        /* Shared values must retain the read guard; an object with no length
         * must not acquire unnecessary guards merely to return zero. */
        tj_publish_value(a);
        tj_publish_value(object);
    }
    uint64_t reads = atomic_load(&tj_profile_calls[TJ_PROF_READER]);
    before = allocations();
    for (int i = 0; i < 1000; i++) {
        require(tj_len_raw(a) == 1 && tj_sequence_len_raw(a) == 1, "raw array length");
        require(tj_len_raw(s) == 4 && tj_len_raw(object) == 0, "immutable/tag-only length");
    }
    require(allocations() == before, "raw length allocated");
    if (tj_parallel_mode && tj_profile_enabled)
        require(atomic_load(&tj_profile_calls[TJ_PROF_READER]) - reads == 2000,
                "shared length guard missing or redundant");
    require(tj_parallel_len(a)->x.i == 1, "boxed length ABI");
    tj_sequence_len_raw(object);
    require(tj_has_error(), "invalid sequence accepted");
    (void)tj_take_error();
    /* A raw first append must not retain unmanaged stack pointers. Test both
     * storage modes and a later heterogeneous promotion across collection. */
    roots[6] = tj_string("retained");
    tj_parallel_push(a, roots[6]);
    collect();
    require(tj_len_raw(a) == 2 && tj_array_index_int_raw(a, 0) == INT64_MIN,
            "promotion lost original scalar");
    require(tj_parallel_index(a, tj_int(1)) == roots[6], "promotion lost reference");
    V *floats = roots[7] = tj_array(0);
    before = allocations();
    tj_array_push_float_raw(floats, -0.0);
    require(signbit(tj_array_index_float_raw(floats, 0)), "first float append lost sign");
    if (tj_unboxed_arrays)
        require(allocations() == before + 1, "first float append boxed a scalar");
    collect();
    require(signbit(tj_array_index_float_raw(floats, 0)), "float not retained after GC");
    /* Raw buffer operands and map lookup defaults are non-retaining. */
    require(tj_buffer_reserve_raw(buffer, 128)->x.b, "reserve");
    roots[8] = tj_int(INT64_MIN);
    roots[9] = tj_int(INT64_MAX);
    V *entries[] = {roots[8], roots[9], s, roots[9]};
    roots[4] = map = tj_map_fixed(2, entries);
    require(tj_map_has_int_raw(map, INT64_MIN)->x.b, "integer map key");
    require(!tj_map_has_int_raw(map, -1)->x.b, "warm false singleton");
    before = allocations();
    for (int i = 0; i < 1000; ++i) {
        require(tj_buffer_length_raw(buffer) == 3, "buffer length");
        require(tj_buffer_append_raw(buffer, 255)->x.b, "append");
        require(tj_buffer_consume_raw(buffer, 1)->x.b, "consume");
        require(tj_buffer_reserve_raw(buffer, 128)->x.b, "reserve in capacity");
        require(tj_map_get_int_raw(map, INT64_MIN, 0) == INT64_MAX, "map hit");
        require(tj_map_get_int_raw(map, -1, INT64_MIN) == INT64_MIN, "map miss");
        require(tj_map_get_string_int_raw(map, s, 0) == INT64_MAX, "string map hit");
        require(!tj_map_has_int_raw(map, -1)->x.b, "map missing key");
    }
    require(allocations() == before, "buffer/map loop allocated");
    if (tj_parallel_mode) {
        tj_publish_value(bytes);
        reads = atomic_load(&tj_profile_calls[TJ_PROF_READER]);
        require(tj_buffer_write_at_raw(buffer, 0, bytes)->x.b &&
                    tj_parallel_buffer_extend(buffer, bytes)->x.b,
                "private immutable copy");
        if (tj_profile_enabled)
            require(atomic_load(&tj_profile_calls[TJ_PROF_READER]) - reads ==
                        (tj_ownership_enabled ? 0 : 2),
                    "private immutable copy took redundant reader lock");
        tj_publish_value(buffer);
        reads = atomic_load(&tj_profile_calls[TJ_PROF_READER]);
        require(tj_buffer_write_at_raw(buffer, 0, bytes)->x.b &&
                    tj_parallel_buffer_extend(buffer, bytes)->x.b,
                "shared immutable copy");
        if (tj_profile_enabled)
            require(atomic_load(&tj_profile_calls[TJ_PROF_READER]) - reads == 2,
                    "shared destination must still lock");
        tj_publish_value(map);
    }
    roots[10] = tj_buffer_read_at_raw(buffer, 0, 3);
    require(((V *)roots[10])->tag == Y, "readAt bytes");
    tj_buffer_append_raw(buffer, 256);
    require(tj_has_error(), "invalid byte accepted");
    (void)tj_take_error();
    tj_buffer_read_at_raw(buffer, -1, 1);
    require(tj_has_error(), "invalid offset accepted");
    (void)tj_take_error();
    tj_buffer_write_at_raw(buffer, INT64_MAX, bytes);
    require(tj_has_error(), "invalid write offset accepted");
    (void)tj_take_error();
    /* Small reference arrays share their allocation with the slots. Grow
     * after promotion, then prove the detached payload retains young edges. */
    V *refs[] = {s, bytes};
    before = allocations();
    V *refArray = roots[11] = tj_array_fixed(2, refs);
    require(allocations() == before + (tj_compact_values ? 1 : 2), "reference array allocation");
    require(tj_vector_is_inline(refArray, refArray->x.a.data) == tj_compact_values,
            "reference array inline representation");
    if (tj_gc_generational) {
        tj_gc_promotion_age = 1;
        collect();
        require(tj_gc_old((TJHeap *)refArray - 1), "array did not promote");
    } else {
        collect();
    }
    V *young = tj_string("young");
    tj_array_set_ref_raw(refArray, 0, young);
    if (tj_gc_generational) {
        tj_heap_publish();
        size_t minors = tj_gc_minors;
        tj_gc_minor_streak = 0;
        tj_collect_heap();
        require(tj_gc_minors == minors + 1, "minor collection did not run");
        require(tj_array_index_ref_raw(refArray, 0) == young && !strcmp(young->x.s, "young"),
                "old inline/boxed array lost young edge");
    }
    tj_parallel_push(refArray, young);
    require(!tj_vector_is_inline(refArray, refArray->x.a.data), "growth failed to detach slots");
    collect();
    require(tj_array_index_ref_raw(refArray, 0) == young &&
                tj_array_index_ref_raw(refArray, 2) == young && !strcmp(young->x.s, "young"),
            "reference array lost retained edge");
    tj_gc_leave(&frame);
    puts("Allocation sources: PASS");
    return 0;
}
