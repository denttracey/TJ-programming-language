static V *tj_box_byte(unsigned char x);

V *tj_int(long long x) {
    if (!tj_compiler_cache_enabled) {
        V *v = make(I);
        v->x.i = x;
        return v;
    }
    /* Stable dense IDs do not evict each other or collide with AST IDs.
     * Populate lazily in serial mode and freeze before worker admission. */
    if (x >= 0 && (uint64_t)x < (tj_compiler_r5_fast ? TJ_COMPILER_DENSE_INT_CACHE
                                                     : TJ_COMPILER_LEGACY_DENSE_INT_CACHE)) {
        V *dense = tj_compiler_dense_int_cache[x];
        if (dense) {
            if (tj_profile_enabled)
                atomic_fetch_add_explicit(&tj_compiler_int_hits, 1, memory_order_relaxed);
            return dense;
        }
        if (!tj_parallel_mode) {
            dense = make(I);
            dense->x.i = x;
            tj_compiler_dense_int_cache[x] = dense;
            return dense;
        }
        /* Frozen dense misses use the traced mutator-local cache below. */
    }
    uint64_t u = (uint64_t)x;
    size_t slot = (size_t)(u ^ (u >> 12) ^ (u >> 32)) &
                  ((tj_compiler_r5_fast ? TJ_COMPILER_INT_CACHE : 4096u) - 1);
    V *v = tj_compiler_int_cache[slot];
    if (v && v->x.i == x) {
        if (tj_profile_enabled)
            atomic_fetch_add_explicit(&tj_compiler_int_hits, 1, memory_order_relaxed);
        return v;
    }
    TJCompilerLocalCache *local = tj_compiler_get_local_cache();
    size_t local_slot = slot & (TJ_COMPILER_LOCAL_INT_CACHE - 1);
    if (local) {
        v = local->ints[local_slot];
        if (v && v->x.i == x) {
            if (tj_profile_enabled)
                atomic_fetch_add_explicit(&tj_compiler_local_int_hits, 1, memory_order_relaxed);
            return v;
        }
    }
    v = make(I);
    v->x.i = x;
    if (local)
        local->ints[local_slot] = v;
    else if (!tj_parallel_mode)
        tj_compiler_int_cache[slot] = v;
    return v;
}
V *tj_float(double x) {
    V *v = make(F);
    v->x.f = x;
    return v;
}
V *tj_bool(int x) {
    _Atomic(V *) *slot = &tj_bool_boxes[!!x];
    V *cached = atomic_load_explicit(slot, memory_order_acquire);
    if (cached) {
        if (tj_compiler_cache_enabled && tj_profile_enabled)
            atomic_fetch_add_explicit(&tj_compiler_simple_hits, 1, memory_order_relaxed);
        return cached;
    }
    V *v = tj_make_cached_scalar(B);
    v->x.b = !!x;
    if (atomic_compare_exchange_strong_explicit(slot, &cached, v, memory_order_acq_rel,
                                                memory_order_acquire))
        return v;
    return cached;
}

static V *tj_box_byte(unsigned char x) {
    if (tj_compiler_cache_enabled)
        return tj_int(x);
    _Atomic(V *) *slot = &tj_byte_boxes[x];
    V *cached = atomic_load_explicit(slot, memory_order_acquire);
    if (cached)
        return cached;
    V *value = tj_make_cached_scalar(I);
    value->x.i = x;
    atomic_store_explicit(&tj_byte_boxes_used, 1, memory_order_release);
    if (atomic_compare_exchange_strong_explicit(slot, &cached, value, memory_order_acq_rel,
                                                memory_order_acquire))
        return value;
    return cached;
}

/* Immutable text stores bytes in its own allocation. No external edge is
 * hidden: any interior text pointer resolves to the same heap object.
 * Keep the descriptor for diagnostic compatibility; atomic objects are
 * never scanned. Existing owned-buffer callers retain their old ABI. */
/* Scalar arrays retain the ordinary A identity and alias semantics. Scalar
 * payloads are immutable; reading through any materializes a box only at the
 * dynamic boundary. Heterogeneous writes promote the same array in place.
 * Callers use the existing array ownership/read/write guards. */
static int tj_array_scalar_kind(V *v) {
    return v && (v->tag == I || v->tag == F || v->tag == B) ? v->tag : N;
}
/* Scalar field views never escape the caller's scratch object. Dynamic reads
 * materialize a separate immutable value; traced fields retain identity. */
static V *tj_field_view_at(const Obj *obj, int i, V *scratch) {
    if (!obj->scalars || !obj->scalars[i].tag)
        return obj->vals[i];
    const TJScalarField *field = &obj->scalars[i];
    scratch->tag = field->tag;
    switch (field->tag) {
    case I:
        scratch->x.i = field->value.i;
        break;
    case F:
        scratch->x.f = field->value.f;
        break;
    case B:
        scratch->x.b = field->value.b;
        break;
    default:
        abort();
    }
    return scratch;
}
static V *tj_field_materialize(V *value, V *scratch) {
    if (value != scratch)
        return value;
    switch (scratch->tag) {
    case I:
        return tj_int(scratch->x.i);
    case F:
        return tj_float(scratch->x.f);
    case B:
        return tj_bool(scratch->x.b);
    default:
        abort();
    }
}
static int tj_field_store_scalar(Obj *obj, int i, V *value) {
    if (!obj->scalars)
        return 0;
    int tag = tj_array_scalar_kind(value);
    TJScalarField *field = &obj->scalars[i];
    if (!tag) {
        field->tag = N;
        return 0;
    }
    switch (tag) {
    case I:
        field->value.i = value->x.i;
        break;
    case F:
        field->value.f = value->x.f;
        break;
    case B:
        field->value.b = value->x.b;
        break;
    }
    field->tag = tag;
    obj->vals[i] = NULL; /* drop the previous traced edge */
    return 1;
}
/* Allocate the atomic sidecar only at object construction, before publication.
 * Objects with no initially scalar fields retain the boxed representation. */
static void tj_struct_unbox_initial(V *v) {
    if (!tj_unboxed_fields || !v->x.o.n)
        return;
    int n = v->x.o.n;
    int has_scalar = 0;
    for (int i = 0; i < n; ++i)
        has_scalar |= tj_array_scalar_kind(v->x.o.vals[i]) != N;
    if (!has_scalar)
        return;
    if (n < 0 || (size_t)n > SIZE_MAX / sizeof(TJScalarField))
        abort();
    size_t bytes = (size_t)n * sizeof(TJScalarField);
    v->x.o.scalars = tj_heap_atomic(bytes);
    if (!v->x.o.scalars)
        abort();
    memset(v->x.o.scalars, 0, bytes);
    for (int i = 0; i < n; ++i)
        tj_field_store_scalar(&v->x.o, i, v->x.o.vals[i]);
}
static size_t tj_array_stride(int kind) {
    return kind == B   ? sizeof(unsigned char)
           : kind == I ? sizeof(int64_t)
           : kind == F ? sizeof(double)
                       : sizeof(V *);
}
static V *tj_array_view(const Arr *a, int i, V *scratch) {
    switch (a->kind) {
    case I:
        scratch->tag = I;
        scratch->x.i = a->ints[i];
        return scratch;
    case F:
        scratch->tag = F;
        scratch->x.f = a->floats[i];
        return scratch;
    case B:
        scratch->tag = B;
        scratch->x.b = a->bools[i];
        return scratch;
    default:
        return a->a[i];
    }
}
static V *tj_array_box(const Arr *a, int i) {
    switch (a->kind) {
    case I:
        return tj_int(a->ints[i]);
    case F:
        return tj_float(a->floats[i]);
    case B:
        return tj_bool(a->bools[i]);
    default:
        return a->a[i];
    }
}
static void tj_array_store_scalar(Arr *a, int i, V *v) {
    switch (a->kind) {
    case I:
        a->ints[i] = v->x.i;
        break;
    case F:
        a->floats[i] = v->x.f;
        break;
    case B:
        a->bools[i] = (unsigned char)!!v->x.b;
        break;
    default:
        a->a[i] = v;
        break;
    }
}
static int tj_vector_is_inline(V *owner, const void *data) {
    return data == (const void *)(owner + 1) &&
           (((TJHeap *)owner - 1)->h.layout & TJ_LAYOUT_INLINE_VECTOR);
}
static V *tj_vector_inline(int tag, size_t bytes) {
    if (bytes > SIZE_MAX - sizeof(V))
        abort();
    V *v = tj_heap_malloc(sizeof(V) + bytes);
    if (!v)
        abort();
    v->tag = tag;
    TJHeap *h = (TJHeap *)v - 1;
    h->h.layout = tj_value_layouts[tag] | TJ_LAYOUT_INLINE_VECTOR;
    tj_gc_track_edges(v);
    if (tj_ownership_enabled)
        atomic_store_explicit(&h->h.owner, tj_owner_id, memory_order_relaxed);
    return v;
}
static void tj_array_remember(V *owner) {
    tj_gc_remember_store(tj_vector_is_inline(owner, owner->x.a.data) ? (void *)owner
                                                                     : owner->x.a.data);
}
static int tj_array_reserve(V *owner, int need) {
    Arr *a = &owner->x.a;
    if (need <= a->cap)
        return 1;
    int cap = a->cap < 8 ? 8 : a->cap;
    while (cap < need)
        cap = cap > INT_MAX / 2 ? need : cap * 2;
    size_t stride = tj_array_stride(a->kind);
    if ((size_t)cap > SIZE_MAX / stride)
        return 0;
    int inlined = tj_vector_is_inline(owner, a->data);
    void *data = a->data && !inlined ? tj_heap_realloc(a->data, (size_t)cap * stride)
                 : a->kind           ? tj_heap_atomic((size_t)cap * stride)
                                     : tj_heap_calloc((size_t)cap, stride);
    if (data && inlined) {
        memcpy(data, a->data, (size_t)a->n * stride);
        memset(a->data, 0, (size_t)a->cap * stride);
    }
    if (!data)
        return 0;
    tj_gc_remember_store(owner);
    a->data = data;
    a->cap = cap;
    if (!a->kind)
        tj_gc_track_edges(data);
    return 1;
}
static int tj_array_promote(V *owner) {
    Arr *a = &owner->x.a;
    if (!a->kind)
        return 1;
    V **data = tj_heap_calloc((size_t)a->cap, sizeof(*data));
    if (!data)
        return 0;
    for (int i = 0; i < a->n; i++)
        data[i] = tj_array_box(a, i);
    void *old = a->data;
    tj_gc_track_edges(data);
    tj_gc_remember_store(owner);
    if (tj_vector_is_inline(owner, old))
        memset(old, 0, (size_t)a->cap * tj_array_stride(a->kind));
    else
        tj_heap_free(old);
    a->data = data;
    a->kind = N;
    return 1;
}
static int tj_array_accept(V *owner, V *x) {
    Arr *a = &owner->x.a;
    return !a->kind || a->kind == tj_array_scalar_kind(x) || tj_array_promote(owner);
}
static V *tj_string_buffer(size_t n) {
    size_t off = offsetof(V, x) + sizeof(((V *)0)->x.text);
    if (n > SIZE_MAX - off - 1)
        abort();
    size_t bytes = off + n + 1;
    if (bytes < sizeof(V))
        bytes = sizeof(V);
    V *v = tj_heap_atomic(bytes);
    if (!v)
        abort();
    v->tag = S;
    atomic_init(&v->text_chars, UINT32_MAX);
    atomic_init(&v->x.text.cursor, 0);
    atomic_init(&v->x.text.hash, 0);
    v->text_len = n;
    v->x.s = (char *)v + off;
    ((TJHeap *)v - 1)->h.layout = tj_value_layouts[S];
    v->x.s[n] = 0;
    return v;
}
static V *tj_string_copy_uncached(const char *s, size_t n) {
    if (tj_compact_values) {
        V *v = tj_string_buffer(n);
        memcpy(v->x.s, s, n);
        return v;
    }
    V *v = make(S);
    atomic_init(&v->text_chars, UINT32_MAX);
    atomic_init(&v->x.text.cursor, 0);
    atomic_init(&v->x.text.hash, 0);
    v->x.s = tj_heap_atomic(n + 1);
    if (!v->x.s)
        abort();
    memcpy(v->x.s, s, n);
    v->x.s[n] = 0;
    v->text_len = n;
    return v;
}
/* Compare exact bytes, including embedded NUL, on every cache hit. */
static V *tj_string_copy(const char *s, size_t n) {
    if (!tj_compiler_cache_enabled || n > 64)
        return tj_string_copy_uncached(s, n);
    uint64_t hash = UINT64_C(14695981039346656037);
    for (size_t i = 0; i < n; i++)
        hash = (hash ^ (unsigned char)s[i]) * UINT64_C(1099511628211);
    size_t slot = (size_t)hash & ((tj_compiler_r5_fast ? TJ_COMPILER_TEXT_CACHE : 4096u) - 1);
    V *v = tj_compiler_text_cache[slot];
    if (v && v->text_len == n && !memcmp(v->x.s, s, n)) {
        if (tj_profile_enabled)
            atomic_fetch_add_explicit(&tj_compiler_text_hits, 1, memory_order_relaxed);
        return v;
    }
    TJCompilerLocalCache *local = tj_compiler_get_local_cache();
    size_t local_slot = slot & (TJ_COMPILER_LOCAL_TEXT_CACHE - 1);
    if (local) {
        v = local->texts[local_slot];
        if (v && v->text_len == n && !memcmp(v->x.s, s, n)) {
            if (tj_profile_enabled)
                atomic_fetch_add_explicit(&tj_compiler_local_text_hits, 1, memory_order_relaxed);
            return v;
        }
    }
    v = tj_string_copy_uncached(s, n);
    if (local)
        local->texts[local_slot] = v;
    else if (!tj_parallel_mode)
        tj_compiler_text_cache[slot] = v;
    return v;
}
V *tj_string(char *s) {
    tj_gc_setup();
    return tj_string_copy(s, strlen(s));
}
V *tj_string_n(const char *s, int64_t n) {
    tj_gc_setup();
    if (n < 0)
        return tj_throw(tj_string("invalid string length"));
    return tj_string_copy(s, (size_t)n);
}
static int tj_text_has_nul(V *v) {
    return v && v->tag == S && memchr(v->x.s, 0, v->text_len) != NULL;
}
static int tj_text_compare(V *a, V *b) {
    size_t n = a->text_len < b->text_len ? a->text_len : b->text_len;
    int c = memcmp(a->x.s, b->x.s, n);
    return c ? c : (a->text_len > b->text_len) - (a->text_len < b->text_len);
}
static const char *tj_text_find_bytes(const char *s, size_t n, const char *d, size_t m) {
    if (!m)
        return s;
    while (n >= m) {
        const char *p = memchr(s, (unsigned char)d[0], n - m + 1);
        if (!p)
            return NULL;
        if (!memcmp(p, d, m))
            return p;
        size_t step = (size_t)(p - s) + 1;
        s += step;
        n -= step;
    }
    return NULL;
}
/* Publication is synchronous and precedes the actual cross-task reference
 * store. Shared nodes already have shared descendants (the mutation barrier
 * below maintains that invariant), so they need not be traversed again.
 * Clearing private ownership before visiting children also handles cycles. */
/* Batch publication uses one traversal workspace for the complete range.
 * The caller must retain the roots and delay the cross-owner store until
 * all transitively mutable children have been published. */
static void tj_publish_values(V *const *roots, size_t count) {
    if (!tj_ownership_enabled || !count)
        return;
    V *local[64];
    V **todo = local;
    size_t cap = 64, n = 0;
    for (size_t root_index = 0; root_index < count; ++root_index) {
        todo[n++] = roots[root_index];
        while (n) {
            V *v = todo[--n];
            if (!v || !tj_mutable_tag(v->tag))
                continue;
            uint64_t owner = tj_object_owner(v);
            if (!owner)
                continue;
            if (owner != tj_owner_id) {
                fputs("TJ: invalid private object publication\n", stderr);
                abort();
            }
            atomic_store_explicit(&((TJHeap *)v - 1)->h.owner, 0, memory_order_release);
            if (tj_parallel_trace_enabled && !atomic_exchange(&tj_shared_publish_reported, 1))
                fprintf(stderr, "TJ shared object publication active\n");
            size_t children = v->tag == A   ? (v->x.a.kind ? 0 : (size_t)v->x.a.n)
                              : v->tag == M ? (size_t)v->x.m.n * 2
                              : v->tag == O ? (size_t)v->x.o.n
                                            : 0;
            if (children > SIZE_MAX - n)
                abort();
            size_t need = n + children;
            if (need > cap) {
                size_t next = cap;
                while (next < need) {
                    if (next > SIZE_MAX / 2)
                        abort();
                    next *= 2;
                }
                if (next > SIZE_MAX / sizeof(*todo))
                    abort();
                V **p = todo == local ? tj_libc_malloc(next * sizeof(*todo))
                                      : tj_libc_realloc(todo, next * sizeof(*todo));
                if (!p)
                    abort();
                if (todo == local)
                    memcpy(p, local, n * sizeof(*todo));
                todo = p;
                cap = next;
            }
            if (v->tag == A) {
                for (int i = 0; !v->x.a.kind && i < v->x.a.n; i++)
                    todo[n++] = v->x.a.a[i];
            } else if (v->tag == M) {
                for (int i = 0; i < v->x.m.used; i++) {
                    if (!v->x.m.k[i])
                        continue;
                    todo[n++] = v->x.m.k[i];
                    todo[n++] = v->x.m.v[i];
                }
            } else if (v->tag == O) {
                for (int i = 0; i < v->x.o.n; i++)
                    todo[n++] = v->x.o.vals[i];
            }
        }
    }
    if (todo != local)
        tj_libc_free(todo);
}
static void tj_publish_value(V *root) {
    if (!tj_ownership_enabled || !root || !tj_mutable_tag(root->tag) || !tj_object_owner(root))
        return;
    tj_publish_values(&root, 1);
}
/* Called by the compiler driver before starting any compiler workers.
 * One strict selector activates all fail-closed retained backend gates. */
V *tj_compiler_select_strict_backend(void) {
    static const char *const keys[] = {
        "TJ_COMPILER_EXTENDED_TYPED",  "TJ_COMPILER_REQUIRE_TYPED",
        "TJ_COMPILER_REQUIRE_UNIFIED", "TJ_COMPILER_REQUIRE_RETAINED",
        "TJ_COMPILER_RETAIN_TARGET",   "TJ_COMPILER_DIRECT_MODULE",
        "TJ_COMPILER_DIRECT_METADATA", "TJ_COMPILER_INDEXED_FINALIZE",
        "TJ_COMPILER_ERROR_FASTPATH",  "TJ_COMPILER_LINE_PIPELINE",
        "TJ_COMPILER_FINAL_TRACE",
    };
    for (size_t i = 0; i < sizeof(keys) / sizeof(keys[0]); i++)
        if (setenv(keys[i], "1", 1))
            return tj_throw(tj_string("cannot configure strict compiler backend"));
    return tj_bool(1);
}
/* The frontend assigns dense stable IDs. No language-visible slot
 * exists until initialization succeeds. Reads/writes are individually atomic;
 * a compound read/modify/write still requires language synchronization. */
static int tj_module_global_id(V *id) {
    return id && id->tag == I && id->x.i >= 0 && id->x.i < TJ_MODULE_GLOBAL_LIMIT ? (int)id->x.i
                                                                                  : -1;
}
V *tj_module_global_init(V *id, V *value) {
    int slot = tj_module_global_id(id);
    if (slot < 0 || !value)
        return tj_throw(tj_string("invalid module global slot"));
    tj_publish_value(value);
    pthread_mutex_lock(&tj_module_global_lock);
    if ((size_t)slot >= tj_module_global_capacity) {
        size_t cap = tj_grow_cap(tj_module_global_capacity ? tj_module_global_capacity : 16,
                                 (size_t)slot + 1, sizeof(*tj_module_globals));
        V **next = cap ? tj_libc_realloc(tj_module_globals, cap * sizeof(*next)) : NULL;
        if (!next) {
            pthread_mutex_unlock(&tj_module_global_lock);
            return tj_throw(tj_string("module global allocation failed"));
        }
        memset(next + tj_module_global_capacity, 0,
               (cap - tj_module_global_capacity) * sizeof(*next));
        tj_module_globals = next;
        tj_module_global_capacity = cap;
    }
    int exists = tj_module_globals[slot] != NULL;
    if (!exists)
        tj_module_globals[slot] = value;
    pthread_mutex_unlock(&tj_module_global_lock);
    if (exists)
        return tj_throw(tj_string("module global already initialized"));
    return tj_bool(1);
}
V *tj_module_global_read(V *id) {
    int slot = tj_module_global_id(id);
    if (slot < 0)
        return tj_throw(tj_string("invalid module global slot"));
    pthread_mutex_lock(&tj_module_global_lock);
    V *value = (size_t)slot < tj_module_global_capacity ? tj_module_globals[slot] : NULL;
    pthread_mutex_unlock(&tj_module_global_lock);
    return value ? value : tj_throw(tj_string("module global not initialized"));
}
V *tj_module_global_write(V *id, V *value) {
    int slot = tj_module_global_id(id);
    if (slot < 0 || !value)
        return tj_throw(tj_string("invalid module global slot"));
    tj_publish_value(value);
    pthread_mutex_lock(&tj_module_global_lock);
    int exists = (size_t)slot < tj_module_global_capacity && tj_module_globals[slot];
    if (exists)
        tj_module_globals[slot] = value;
    pthread_mutex_unlock(&tj_module_global_lock);
    if (!exists)
        return tj_throw(tj_string("module global not initialized"));
    return tj_bool(1);
}
static void tj_publish_edge(V *container, V *value) {
    if (tj_ownership_enabled && !tj_object_private(container))
        tj_publish_value(value);
}
static V *tj_string_owned(char *s, size_t n) {
    if (!s)
        return tj_string("");
    V *v = make(S);
    atomic_init(&v->text_chars, UINT32_MAX);
    atomic_init(&v->x.text.cursor, 0);
    atomic_init(&v->x.text.hash, 0);
    v->x.s = s;
    v->text_len = n;
    return v;
}
long long tj_monotonic_millis_raw(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0)
        return 0;
    return (long long)ts.tv_sec * 1000LL + (long long)ts.tv_nsec / 1000000LL;
}
V *tj_monotonic_millis(void) {
    return tj_int(tj_monotonic_millis_raw());
}
V *tj_unix_seconds(void) {
    return tj_int((long long)time(NULL));
}
V *tj_compiler_gc_profile(void) {
    tj_gc_setup();
    const char *configured = getenv("TJ_GC_MIN_BYTES");
    if (!configured || !*configured) {
        if (tj_parallel_mode)
            pthread_mutex_lock(&tj_heap_lock);
        tj_gc_min = tj_gc_env_size("TJ_COMPILER_GC_MIN_BYTES", 32u * 1024u * 1024u);
        if (tj_gc_min < 4096)
            tj_gc_min = 4096;
        if (!tj_gc_generational)
            tj_gc_threshold = tj_gc_min;
        if (tj_parallel_mode)
            pthread_mutex_unlock(&tj_heap_lock);
    }
    return tj_bool(1);
}

/* At a generated-code phase boundary, retire the allocator reference.
 * Collection is a reachability proof, not a blind reset: a live AST or
 * result can retain its slab. Only the quiescent serial frontend can
 * force a major here; parallel phases use the ordinary safepoint protocol. */
/* Phase 0 and 2 retain AST/IR graph data, so use individually reclaimed
 * storage. Phase 1 is checker scratch: allow bounded thread-local slabs.
 * No reference is invalidated; phase changes only retire allocator refs. */
/* Snapshot only at coordinator barriers, not inside worker-local regions.
 * Counts are heap allocation requests, not system malloc calls or peak RSS. */
static void tj_compiler_allocation_boundary(int phase) {
    static int previous = -1;
    static size_t requests, payload;
    static const char *names[] = {"load/parse",       "check",       "IR instructions", "", "",
                                  "IR index/effects", "IR rendering"};
    if (!tj_compiler_alloc_trace || tj_current_mutator != &tj_main_mutator || phase == 3 ||
        phase == 4)
        return;
    if (tj_parallel_mode)
        tj_heap_publish();
    size_t now = tj_parallel_mode ? tj_stats_total(2) : atomic_load(&tj_gc_allocations);
    size_t bytes = tj_stats_total(3);
    size_t live = tj_parallel_mode ? tj_stats_total(0) : atomic_load(&tj_heap_bytes);
    if (previous >= 0 && previous < 7 && phase > previous && now >= requests && bytes >= payload)
        fprintf(stderr,
                "TJ compiler allocations: phase=%s requests=%zu payload_bytes=%zu "
                "live_payload_bytes=%zu\n",
                names[previous], now - requests, bytes - payload, live);
    previous = phase;
    requests = now;
    payload = bytes;
}
/* Inclusive allocation samples for selected compiler functions. No managed
 * pointers survive a boundary; serial profiling only (parallel attribution
 * requires task-local counters rather than process-wide snapshots). */
V *tj_compiler_function_profile(V *label, V *target, V *begin) {
    static _Thread_local size_t requests[16], payload[16];
    static _Thread_local unsigned depth;
    if (!tj_compiler_function_trace || tj_parallel_mode || tj_current_mutator != &tj_main_mutator ||
        !label || label->tag != S || !target || target->tag != S || !begin || begin->tag != B)
        return tj_bool(0);
    if (begin->x.b) {
        if (depth == 16)
            abort();
        requests[depth] = atomic_load(&tj_gc_allocations);
        payload[depth++] = tj_stats_total(3);
    } else {
        if (!depth)
            return tj_bool(0);
        --depth;
        fprintf(stderr, "TJ function allocations: function=%s target=", label->x.s);
        for (size_t i = 0; i < target->text_len; i++)
            fprintf(stderr, "%02x", (unsigned char)target->x.s[i]);
        fprintf(stderr, " requests=%zu payload_bytes=%zu\n",
                atomic_load(&tj_gc_allocations) - requests[depth],
                tj_stats_total(3) - payload[depth]);
    }
    return tj_bool(1);
}
V *tj_compiler_arena_phase(V *phase) {
    if (!phase || phase->tag != I || phase->x.i < 0 || phase->x.i > 7)
        return tj_throw(tj_string("invalid compiler phase"));
    tj_compiler_allocation_boundary((int)phase->x.i);
    /* Enter only after all worker tasks have been joined and their mutators
     * retired. Do not disable parallel GC, publication or writer locking.
     * A trylock avoids waiting on a collector that needs this mutator. */
    if (phase->x.i == 5 && tj_compiler_process && tj_parallel_mode &&
        tj_current_mutator == &tj_main_mutator && tj_gc_env_size("TJ_COMPILER_R7_FINAL_READS", 1)) {
        int alone = 0;
        tj_rt_lock();
        if (!tj_tasks_running && !pthread_mutex_trylock(&tj_world_lock)) {
            alone = tj_mutators == &tj_main_mutator && !tj_main_mutator.next;
            for (size_t i = 0; alone && i < tj_task_slots; ++i)
                if (tj_tasks[i].used)
                    alone = 0;
            pthread_mutex_unlock(&tj_world_lock);
        }
        tj_rt_unlock();
        tj_compiler_final_read_region = alone;
        if (tj_gc_env_size("TJ_COMPILER_WORKER_TRACE", 0))
            fprintf(stderr, "TJ compiler final read region=%d\n", alone);
    }
    if (phase->x.i == 7 || phase->x.i < 5)
        tj_compiler_final_read_region = 0;
    if (phase->x.i >= 5)
        return tj_bool(1);
    /* Function scratch scopes are mutator-local, not a global mode change.
     * Retire the allocating thread's reference; live escaping values remain
     * traced and pin their original slab until ordinary collection. */
    if (phase->x.i >= 3) {
        if (tj_compiler_process && tj_current_mutator && tj_compiler_r7_lane_slabs &&
            tj_current_mutator->worker && tj_compiler_r8_retire_slabs && phase->x.i == 4)
            tj_slab_retire();
        if (tj_compiler_process && tj_compiler_ir_arenas && tj_current_mutator) {
            if (!tj_compiler_r7_lane_slabs || !tj_current_mutator->worker)
                tj_slab_retire();
            tj_current_mutator->compiler_ir_region = phase->x.i == 3;
        }
        return tj_bool(1);
    }
    if (!tj_compiler_process || tj_current_mutator != &tj_main_mutator || tj_parallel_mode)
        return tj_bool(1);
    tj_compiler_arena_phase_id = (int)phase->x.i;
    if (tj_compiler_arenas && tj_compiler_arena_split) {
        tj_slab_retire();
        const char *disable = getenv("TJ_DISABLE_TLAB");
        tj_slab_enabled = phase->x.i == 1 && (!disable || strcmp(disable, "1"));
    }
    return tj_bool(1);
}
V *tj_compiler_epoch(void) {
    if (!tj_compiler_process || tj_current_mutator != &tj_main_mutator)
        return tj_bool(1);
    if (!tj_compiler_arenas && !tj_compiler_epoch_collect)
        return tj_bool(1);
    size_t before = atomic_load_explicit(&tj_slab_reserved, memory_order_relaxed);
    tj_slab_retire();
    if (tj_compiler_epoch_collect && !tj_parallel_mode && !tj_tasks_running &&
        !tj_main_mutator.next && !tj_gc_disabled && tj_gc_frames) {
        tj_gc_minor_streak = tj_gc_major_interval;
        tj_collect_heap();
    }
    const char *trace = getenv("TJ_COMPILER_EPOCH_TRACE");
    if (trace && !strcmp(trace, "1"))
        fprintf(stderr, "TJ compiler epoch: slab_bytes_before=%zu after=%zu\n", before,
                atomic_load_explicit(&tj_slab_reserved, memory_order_relaxed));
    return tj_bool(1);
}

/* A one-way transition at the compiler render barrier. There is exactly
 * one live mutator, no active scalar region or task, and no outstanding
 * native I/O. Preserve every existing heap/index/root entry; existing
 * values are shared (owner zero). Seed shard accounting before enabling
 * parallel allocation, then admit workers with a conservative RSS estimate.
 * The compiler-specific call must not be surrounded by the writer gate. */
V *tj_compiler_start_workers(V *functions) {
    tj_gc_setup();
    unsigned workers = tj_compiler_requested_workers;
    if (tj_parallel_mode) {
        if (!tj_compiler_process || tj_current_mutator != &tj_main_mutator ||
            !tj_gc_env_size("TJ_COMPILER_DYNAMIC_WORKERS", 1))
            return tj_int(tj_compiler_dispatch_workers);
        size_t budget = tj_compiler_memory_budget(), rss = tj_compiler_resident_mib();
        unsigned previous = tj_compiler_dispatch_workers;
        size_t peak = tj_compiler_peak_mib();
        if (tj_gc_env_size("TJ_COMPILER_R6_WAVE_RESERVE", 1)) {
            tj_compiler_wave_reserve = tj_compiler_observe_wave(
                tj_compiler_wave_reserve, tj_compiler_wave_peak, peak, previous);
            tj_compiler_wave_peak = peak;
        }
        tj_compiler_dispatch_workers = tj_compiler_adapt_dispatch_reserved(
            previous, workers, budget, rss, tj_compiler_wave_reserve, &tj_compiler_headroom_waves);
        if (previous != tj_compiler_dispatch_workers) {
            const char *trace = getenv("TJ_COMPILER_WORKER_TRACE");
            if (trace && !strcmp(trace, "1"))
                fprintf(stderr,
                        "TJ compiler wave workers=%u previous=%u rss_mib=%zu budget_mib=%zu\n",
                        tj_compiler_dispatch_workers, previous, rss, budget);
        }
        return tj_int(tj_compiler_dispatch_workers);
    }
    if (workers < 2 || !functions || functions->tag != I ||
        !tj_compiler_enough_functions(functions->x.i) || tj_current_mutator != &tj_main_mutator ||
        tj_mutators != &tj_main_mutator || tj_main_mutator.next || tj_main_mutator.scalar_active ||
        tj_tasks_running || tj_task_slots)
        return tj_int(1);
    size_t budget = tj_compiler_memory_budget(), peak = tj_compiler_peak_mib();
    size_t reserve = peak > SIZE_MAX - 64 ? SIZE_MAX : peak + 64;
    if (reserve < 128)
        reserve = 128;
    size_t allowed = budget > reserve ? (budget - reserve) / tj_compiler_initial_lane_reserve() : 0;
    if (workers > allowed)
        workers = (unsigned)allowed;
    if (workers < 2)
        return tj_int(1);
    /* No concurrent readers yet. Each value is installed in a traced root
     * before the next allocation; after transition the table is immutable. */
    if (tj_compiler_cache_enabled) {
        for (size_t i = 0; i < (tj_compiler_r5_fast ? TJ_COMPILER_DENSE_INT_CACHE
                                                    : TJ_COMPILER_LEGACY_DENSE_INT_CACHE);
             i++)
            (void)tj_int((long long)i);
        (void)tj_bool(0);
        (void)tj_bool(1);
        (void)tj_null();
    }
    for (unsigned i = 0; i < TJ_HEAP_SHARDS; i++)
        if (pthread_mutex_init(&tj_heap_shards[i], NULL))
            abort();
    for (unsigned i = 0; i < TJ_SYNC_BUCKETS; i++)
        if (pthread_mutex_init(&tj_sync_locks[i], NULL))
            abort();
    if (tj_compiler_parallel_sweep) {
        /* Reconstruct exact per-shard totals before enabling concurrent mutators. */
        for (unsigned shard = 0; shard < TJ_HEAP_SHARDS; shard++) {
            size_t bytes = 0, count = 0;
            for (TJHeap *h = tj_heap_heads[shard]; h; h = h->h.next) {
                bytes += h->h.size;
                count++;
            }
            atomic_store(&tj_heap_stats[shard].bytes, bytes);
            atomic_store(&tj_heap_stats[shard].count, count);
        }
    } else {
        atomic_store(&tj_heap_stats[0].bytes, atomic_load(&tj_heap_bytes));
        atomic_store(&tj_heap_stats[0].count, atomic_load(&tj_heap_count));
    }
    atomic_store(&tj_heap_stats[0].allocations, atomic_load(&tj_gc_allocations));
    atomic_store(&tj_published_bytes, atomic_load(&tj_heap_bytes));
    atomic_store(&tj_heap_next_shard, 1);
    const char *ownership = getenv("TJ_DISABLE_OWNERSHIP");
    tj_ownership_enabled = !ownership || strcmp(ownership, "1");
    /* Sparse, long-lived compiler graphs pin bump slabs. Disable TLAB by
     * default for compiler workers; ordinary applications are unaffected. */
    const char *slab = getenv("TJ_DISABLE_TLAB");
    tj_slab_enabled =
        slab ? !strcmp(slab, "0")
             : (tj_compiler_arenas && (!tj_compiler_arena_split || tj_compiler_arena_phase_id < 0 ||
                                       tj_compiler_arena_phase_id == 1));
    if (!tj_slab_enabled)
        tj_slab_retire();
    if (!getenv("TJ_FIBER_STACK_BYTES") && setenv("TJ_FIBER_STACK_BYTES", "4194304", 0))
        abort();
    const char *fibers = getenv("TJ_ENABLE_FIBERS");
    tj_fibers_enabled =
        TJ_FIBER_SUPPORTED && (!fibers || !strcmp(fibers, "auto") || !strcmp(fibers, "1"));
    tj_fiber_migration = tj_fibers_enabled && tj_gc_env_size("TJ_MIGRATE_FIBERS", 0) != 0;
    const char *trace = getenv("TJ_PARALLEL_TRACE");
    tj_parallel_trace_enabled = trace && !strcmp(trace, "1");
    tj_pool_initial = workers;
    tj_compiler_requested_workers = workers;
    tj_compiler_dispatch_workers = workers;
    tj_compiler_headroom_waves = 0;
    tj_compiler_wave_peak = tj_compiler_peak_mib();
    tj_compiler_wave_reserve = 64;
    size_t batch = tj_gc_env_size("TJ_COMPILER_HEAP_BATCH", 128);
    tj_heap_batch_limit = (unsigned)(batch < 1 ? 1 : batch > TJ_HEAP_BATCH ? TJ_HEAP_BATCH : batch);
    tj_heap_batch_bytes = 128u * 1024u;
    /* Preserve the coordinator's pre-admission ownership token. Objects
     * reachable through a task or global are published by the usual barrier. */
    if (!tj_main_mutator.owner_id)
        tj_main_mutator.owner_id = tj_new_owner();
    tj_owner_id = tj_main_mutator.owner_id;
    tj_mutator_release();
    tj_parallel_mode = 1;
    tj_active_add(&tj_main_mutator);
    atomic_store(&tj_gc_due, (tj_gc_generational
                                  ? atomic_load(&tj_young_bytes)
                                  : atomic_load(&tj_heap_bytes)) >= atomic_load(&tj_gc_threshold));
    char count[16];
    snprintf(count, sizeof count, "%u", workers);
    if (setenv("TJ_COMPILER_EFFECTIVE_WORKERS", count, 1))
        abort();
    return tj_int(workers);
}

/* Compiler-private stack box ABI. No heap header and no pointer payloads.
   Only audited noncapturing readers may receive these addresses. */
_Static_assert(sizeof(V) <= 64, "stack box storage too small");
_Static_assert(_Alignof(V) <= 16, "stack box alignment too small");
void tj_scalar_stack_int(V *v, long long x) {
    *v = (V){.tag = I, .x.i = x};
}
void tj_scalar_stack_float(V *v, double x) {
    *v = (V){.tag = F, .x.f = x};
}
void tj_scalar_stack_bool(V *v, int x) {
    *v = (V){.tag = B, .x.b = !!x};
}

_Bool tj_truth(V *v) {
    if (!v)
        return 0;
    switch (v->tag) {
    case N:
        return 0;
    case B:
        return v->x.b;
    case I:
        return v->x.i != 0;
    case F:
        return v->x.f != 0;
    case S:
        return v->text_len != 0;
    case Y:
    case Z:
        return v->x.bytes.n != 0;
    default:
        return 1;
    }
}
long long tj_unbox_int(V *v) {
    if (!v)
        return 0;
    if (v->tag == I)
        return v->x.i;
    if (v->tag == B)
        return v->x.b;
    if (v->tag == F)
        return (long long)v->x.f;
    return 0;
}
double tj_unbox_float(V *v) {
    if (!v)
        return 0.0;
    if (v->tag == F)
        return v->x.f;
    if (v->tag == I)
        return (double)v->x.i;
    if (v->tag == B)
        return (double)v->x.b;
    return 0.0;
}
_Bool tj_unbox_bool(V *v) {
    return tj_truth(v);
}

static double num(V *v) {
    return v->tag == F ? v->x.f : (double)v->x.i;
}
/* A small growable formatter used by print() and toString(). Strings are
   unquoted at top level, but quoted when nested in arrays/maps/structs. */
typedef struct {
    char *p;
    size_t n, cap;
} StrBuf;
static void sb_need(StrBuf *b, size_t extra) {
    if (b->n == SIZE_MAX || extra > SIZE_MAX - b->n - 1) {
        fputs("TJ: formatter length overflow\n", stderr);
        abort();
    }
    size_t need = b->n + extra + 1;
    if (need > b->cap) {
        size_t c = tj_grow_cap(b->cap ? b->cap : 64, need, 1);
        char *next = c ? (b->p ? tj_heap_realloc(b->p, c) : tj_heap_atomic(c)) : NULL;
        if (!next) {
            fputs("TJ: formatter allocation failed\n", stderr);
            abort();
        }
        b->p = next;
        b->cap = c;
    }
}
static void sb_addn(StrBuf *b, const char *s, size_t n) {
    sb_need(b, n);
    memcpy(b->p + b->n, s, n);
    b->n += n;
    b->p[b->n] = 0;
}
static void sb_add(StrBuf *b, const char *s) {
    sb_addn(b, s, strlen(s));
}
static void sb_value(StrBuf *b, V *v, int nested, int depth) {
    char numbuf[128];
    if (!v) {
        sb_add(b, "null");
        return;
    }
    if (depth > 32) {
        sb_add(b, "<depth-limit>");
        return;
    }
    switch (v->tag) {
    case N:
        sb_add(b, "null");
        break;
    case B:
        sb_add(b, v->x.b ? "true" : "false");
        break;
    case I:
        snprintf(numbuf, sizeof numbuf, "%lld", v->x.i);
        sb_add(b, numbuf);
        break;
    case F:
        snprintf(numbuf, sizeof numbuf, "%.15g", v->x.f);
        sb_add(b, numbuf);
        break;
    case TJ_TASK_HANDLE:
        sb_add(b, "<task>");
        break;
    case TJ_ERROR_VALUE:
        sb_value(b, v->x.error.message, nested, depth + 1);
        break;
    case S:
        if (nested) {
            sb_add(b, "\"");
            for (const unsigned char *p = (const unsigned char *)v->x.s;
                 p < (const unsigned char *)v->x.s + v->text_len; p++) {
                char q[8];
                switch (*p) {
                case '\\':
                    sb_add(b, "\\\\");
                    break;
                case '\"':
                    sb_add(b, "\\\"");
                    break;
                case '\n':
                    sb_add(b, "\\n");
                    break;
                case '\r':
                    sb_add(b, "\\r");
                    break;
                case '\t':
                    sb_add(b, "\\t");
                    break;
                default:
                    if (*p < 32) {
                        snprintf(q, sizeof q, "\\u%04x", *p);
                        sb_add(b, q);
                    } else
                        sb_addn(b, (const char *)p, 1);
                }
            }
            sb_add(b, "\"");
        } else
            sb_addn(b, v->x.s, v->text_len);
        break;
    case Z:
        sb_add(b, "bytearray(");
        snprintf(numbuf, sizeof numbuf, "%zu", v->x.bytes.n);
        sb_add(b, numbuf);
        sb_add(b, ")");
        break;
    case Y:
        sb_add(b, "bytes(");
        for (size_t i = 0; i < v->x.bytes.n; i++) {
            snprintf(numbuf, sizeof numbuf, "%02x", v->x.bytes.p[i]);
            sb_add(b, numbuf);
        }
        sb_add(b, ")");
        break;
    case A:
        sb_add(b, "[");
        for (int i = 0; i < v->x.a.n; i++) {
            if (i)
                sb_add(b, ", ");
            V scalar = {0};
            sb_value(b, tj_array_view(&v->x.a, i, &scalar), 1, depth + 1);
        }
        sb_add(b, "]");
        break;
    case M: {
        sb_add(b, "{");
        int emitted = 0;
        for (int i = 0; i < v->x.m.used; i++) {
            if (!v->x.m.k[i])
                continue;
            if (emitted++)
                sb_add(b, ", ");
            sb_value(b, v->x.m.k[i], 1, depth + 1);
            sb_add(b, ": ");
            sb_value(b, v->x.m.v[i], 1, depth + 1);
        }
        sb_add(b, "}");
        break;
    }
    case O:
        sb_add(b, v->x.o.type ? v->x.o.type : "Object");
        sb_add(b, "{");
        for (int i = 0; i < v->x.o.n; i++) {
            if (i)
                sb_add(b, ", ");
            sb_add(b, v->x.o.names[i]);
            sb_add(b, ": ");
            V scalar = {0};
            sb_value(b, tj_field_view_at(&v->x.o, i, &scalar), 1, depth + 1);
        }
        sb_add(b, "}");
        break;
    default:
        sb_add(b, "<unknown>");
    }
}
static char *str(V *v) {
    StrBuf b = {0};
    sb_value(&b, v, 0, 0);
    if (!b.p)
        return tj_heap_strdup("");
    return b.p;
}
static int64_t tj_wrap_i64(uint64_t bits) {
    int64_t value;
    memcpy(&value, &bits, sizeof value);
    return value;
}
V *tj_unary(char *op, V *a) {
    if (!strcmp(op, "!"))
        return tj_bool(!tj_truth(a));
    if (!strcmp(op, "-"))
        return a->tag == F ? tj_float(-a->x.f) : tj_int(tj_wrap_i64(0 - (uint64_t)a->x.i));
    if (!strcmp(op, "~") && a->tag == I)
        return tj_int(tj_wrap_i64(~(uint64_t)a->x.i));
    return tj_null();
}
static int eq(V *a, V *b) {
    if (a->tag != b->tag)
        return 0;
    switch (a->tag) {
    case N:
        return 1;
    case B:
        return a->x.b == b->x.b;
    case I:
        return a->x.i == b->x.i;
    case F:
        return a->x.f == b->x.f;
    case S:
        return a->text_len == b->text_len && !memcmp(a->x.s, b->x.s, a->text_len);
    case Y:
        return a->x.bytes.n == b->x.bytes.n &&
               memcmp(a->x.bytes.p, b->x.bytes.p, a->x.bytes.n) == 0;
    default:
        return a == b;
    }
}
V *tj_raise_library_error(V *code, V *message) {
    if (!code || code->tag != S || !message || message->tag != S)
        return tj_throw(tj_string("raiseError expects a code and message"));
    V *error = make(TJ_ERROR_VALUE);
    error->x.error.code = code;
    error->x.error.message = message;
    return tj_throw(error);
}

static V *tj_builtin_error(const char *code, const char *message) {
    return tj_raise_library_error(tj_string_copy(code, strlen(code)),
                                  tj_string_copy(message, strlen(message)));
}

V *tj_error_code(V *error) {
    if (!error || error->tag != TJ_ERROR_VALUE)
        return tj_builtin_error("TypeMismatch", "expected Error");
    return error->x.error.code;
}

V *tj_error_message(V *error) {
    if (!error || error->tag != TJ_ERROR_VALUE)
        return tj_builtin_error("TypeMismatch", "expected Error");
    return error->x.error.message;
}

/* Unsigned formatting is the only managed boundary for unsigned scalars. */
V *tj_uint_to_string(uint64_t value) {
    char text[32];
    int n = snprintf(text, sizeof text, "%llu", (unsigned long long)value);
    return tj_string_copy(text, (size_t)n);
}

V *tj_sint_to_string(int64_t value) {
    char text[32];
    int n = snprintf(text, sizeof text, "%lld", (long long)value);
    return tj_string_copy(text, (size_t)n);
}

/* Native scalar arithmetic allocates only when raising a checked error. */
int64_t tj_int_div(int64_t a, int64_t b) {
    if (!b) {
        tj_builtin_error("DivisionByZero", "division by zero");
        return 0;
    }
    if (a == INT64_MIN && b == -1)
        return INT64_MIN;
    return a / b;
}
int64_t tj_int_rem(int64_t a, int64_t b) {
    if (!b) {
        tj_builtin_error("DivisionByZero", "division by zero");
        return 0;
    }
    if (a == INT64_MIN && b == -1)
        return 0;
    return a % b;
}
enum {
    TJ_OP_EQ = 1,
    TJ_OP_NE = 2,
    TJ_OP_ADD = 3,
    TJ_OP_LT = 4,
    TJ_OP_LE = 5,
    TJ_OP_GT = 6,
    TJ_OP_GE = 7,
    TJ_OP_SUB = 8,
    TJ_OP_MUL = 9,
    TJ_OP_DIV = 10,
    TJ_OP_REM = 11,
    TJ_OP_BIT_AND = 12,
    TJ_OP_BIT_OR = 13,
    TJ_OP_BIT_XOR = 14,
    TJ_OP_SHL = 15,
    TJ_OP_ASHR = 16
};
static int tj_binary_decode(const char *op) {
    if (!op || !op[0])
        return 0;
    unsigned key = (unsigned char)op[0];
    if (op[1]) {
        if (op[2])
            return 0;
        key |= (unsigned char)op[1] << 8;
    }
    switch (key) {
    case 15677:
        return TJ_OP_EQ;
    case 15649:
        return TJ_OP_NE;
    case 43:
        return TJ_OP_ADD;
    case 60:
        return TJ_OP_LT;
    case 15676:
        return TJ_OP_LE;
    case 62:
        return TJ_OP_GT;
    case 15678:
        return TJ_OP_GE;
    case 45:
        return TJ_OP_SUB;
    case 42:
        return TJ_OP_MUL;
    case 47:
        return TJ_OP_DIV;
    case 37:
        return TJ_OP_REM;
    case 38:
        return TJ_OP_BIT_AND;
    case 124:
        return TJ_OP_BIT_OR;
    case 94:
        return TJ_OP_BIT_XOR;
    case 15420:
        return TJ_OP_SHL;
    case 15934:
        return TJ_OP_ASHR;
    default:
        return 0;
    }
}
V *tj_binary_opcode(int op, V *a, V *b) {
    if (op >= TJ_OP_BIT_AND && op <= TJ_OP_ASHR) {
        if (a->tag != I || b->tag != I)
            return tj_builtin_error("TypeMismatch", "bitwise operators require int operands");
        uint64_t x = (uint64_t)a->x.i, y = (uint64_t)b->x.i;
        if (op == TJ_OP_BIT_AND)
            return tj_int(tj_wrap_i64(x & y));
        if (op == TJ_OP_BIT_OR)
            return tj_int(tj_wrap_i64(x | y));
        if (op == TJ_OP_BIT_XOR)
            return tj_int(tj_wrap_i64(x ^ y));
        if (y >= 64)
            return tj_builtin_error("ShiftOutOfRange", "shift count must be between 0 and 63");
        if (op == TJ_OP_SHL)
            return tj_int(tj_wrap_i64(x << y));
        /* Explicit sign extension, avoiding implementation-defined signed shifts. */
        return tj_int(tj_wrap_i64(a->x.i < 0 ? ~(~x >> y) : x >> y));
    }
    if (op == TJ_OP_EQ)
        return tj_bool(eq(a, b));
    if (op == TJ_OP_NE)
        return tj_bool(!eq(a, b));
    if (op == TJ_OP_ADD && a->tag == S && b->tag == S) {
        size_t n = a->text_len, m = b->text_len;
        if (n > SIZE_MAX - m - 1)
            return tj_throw(tj_string("string too large"));
        if (tj_compiler_r4_cache) {
            if (!n)
                return b;
            if (!m)
                return a;
            if (n + m <= 64) {
                char text[64];
                memcpy(text, a->x.s, n);
                memcpy(text + n, b->x.s, m);
                return tj_string_copy(text, n + m);
            }
        }
        if (tj_compact_values) {
            V *v = tj_string_buffer(n + m);
            memcpy(v->x.s, a->x.s, n);
            memcpy(v->x.s + n, b->x.s, m + 1);
            return v;
        }
        char *s = tj_heap_atomic(n + m + 1);
        if (!s)
            return tj_throw(tj_string("string allocation failed"));
        memcpy(s, a->x.s, n);
        memcpy(s + n, b->x.s, m + 1);
        return tj_string_owned(s, n + m);
    }
    if (op == TJ_OP_LT)
        return tj_bool(a->tag == S
                           ? tj_text_compare(a, b) < 0
                           : (a->tag == I && b->tag == I ? a->x.i < b->x.i : num(a) < num(b)));
    if (op == TJ_OP_LE)
        return tj_bool(a->tag == S
                           ? tj_text_compare(a, b) <= 0
                           : (a->tag == I && b->tag == I ? a->x.i <= b->x.i : num(a) <= num(b)));
    if (op == TJ_OP_GT)
        return tj_bool(a->tag == S
                           ? tj_text_compare(a, b) > 0
                           : (a->tag == I && b->tag == I ? a->x.i > b->x.i : num(a) > num(b)));
    if (op == TJ_OP_GE)
        return tj_bool(a->tag == S
                           ? tj_text_compare(a, b) >= 0
                           : (a->tag == I && b->tag == I ? a->x.i >= b->x.i : num(a) >= num(b)));
    if (a->tag == F || b->tag == F) {
        double x = num(a), y = num(b);
        if (op == TJ_OP_ADD)
            return tj_float(x + y);
        if (op == TJ_OP_SUB)
            return tj_float(x - y);
        if (op == TJ_OP_MUL)
            return tj_float(x * y);
        if (op == TJ_OP_DIV)
            return tj_float(x / y);
    }
    long long x = a->x.i, y = b->x.i;
    if (op == TJ_OP_ADD)
        return tj_int(tj_wrap_i64((uint64_t)x + (uint64_t)y));
    if (op == TJ_OP_SUB)
        return tj_int(tj_wrap_i64((uint64_t)x - (uint64_t)y));
    if (op == TJ_OP_MUL)
        return tj_int(tj_wrap_i64((uint64_t)x * (uint64_t)y));
    if (op == TJ_OP_DIV || op == TJ_OP_REM) {
        if (!y)
            return tj_builtin_error("DivisionByZero", "division by zero");
        return tj_int(op == TJ_OP_DIV ? tj_int_div(x, y) : tj_int_rem(x, y));
    }
    return tj_null();
}
V *tj_binary(char *op, V *a, V *b) {
    return tj_binary_opcode(tj_binary_decode(op), a, b);
}
/* Truth conversion reads mutable storage only for bytearrays. */
_Bool tj_parallel_truth(V *v) {
    if (!tj_parallel_mode || !v || v->tag != Z)
        return tj_truth(v);
    tj_object_read_enter(v);
    int value = tj_truth(v);
    tj_object_read_leave(v);
    return value;
}
_Bool tj_parallel_unbox_bool(V *v) {
    return tj_parallel_truth(v);
}
static int tj_compiler_sealed(V *v) {
    return v && (v->tag == A || v->tag == M || v->tag == O) &&
           (v->flags & (TJ_VALUE_SEALED | TJ_VALUE_SHALLOW_SEALED)) != 0;
}
static int tj_immutable_value(V *v) {
    return v &&
           (tj_compiler_sealed(v) || (v->tag != A && v->tag != M && v->tag != O && v->tag != Z));
}
/* Seal only a record's own fields. Its children may remain mutable and
 * must retain their own ownership/locking checks. Before worker admission
 * there can be no concurrent observer of this flag. */
V *tj_compiler_seal_record(V *root) {
    if (tj_parallel_mode || tj_tasks_running || !root || root->tag != O)
        return tj_throw(tj_string("compiler record sealing requires a serial record"));
    root->flags |= TJ_VALUE_SHALLOW_SEALED;
    return tj_bool(1);
}
/* The AST is sealed before starting compiler workers. The publication is
 * irreversible and all ordinary mutation helpers reject sealed aggregates.
 * The flag doubles as the visited set for cyclic object graphs. */
V *tj_compiler_seal_graph(V *root) {
    if (tj_parallel_mode || tj_tasks_running)
        return tj_throw(tj_string("compiler graph sealing requires serial execution"));
    size_t cap = 256, n = 0;
    V **todo = tj_libc_malloc(cap * sizeof(*todo));
    if (!todo)
        abort();
    todo[n++] = root;
    while (n) {
        V *v = todo[--n];
        if (!v || (v->tag != A && v->tag != M && v->tag != O) || (v->flags & TJ_VALUE_SEALED))
            continue;
        v->flags |= TJ_VALUE_SEALED;
        size_t kids = v->tag == A   ? (v->x.a.kind ? 0 : (size_t)v->x.a.n)
                      : v->tag == M ? (size_t)v->x.m.n * 2
                                    : (size_t)v->x.o.n;
        if (kids > SIZE_MAX - n || n + kids > SIZE_MAX / sizeof(*todo))
            abort();
        if (n + kids > cap) {
            cap = tj_grow_cap(cap, n + kids, sizeof(*todo));
            if (!cap)
                abort();
            V **p = tj_libc_realloc(todo, cap * sizeof(*todo));
            if (!p)
                abort();
            todo = p;
        }
        if (v->tag == A) {
            for (int i = 0; !v->x.a.kind && i < v->x.a.n; i++)
                todo[n++] = v->x.a.a[i];
        } else if (v->tag == M) {
            for (int i = 0; i < v->x.m.used; i++) {
                if (!v->x.m.k[i])
                    continue;
                todo[n++] = v->x.m.k[i];
                todo[n++] = v->x.m.v[i];
            }
        } else {
            for (int i = 0; i < v->x.o.n; i++)
                todo[n++] = v->x.o.vals[i];
        }
    }
    tj_libc_free(todo);
    return tj_bool(1);
}
V *tj_parallel_binary_opcode(int op, V *a, V *b) {
    if (!tj_parallel_mode || (tj_immutable_value(a) && tj_immutable_value(b)))
        return tj_binary_opcode(op, a, b);
    tj_rt_lock();
    V *result = tj_binary_opcode(op, a, b);
    tj_rt_unlock();
    return result;
}
V *tj_parallel_binary(char *op, V *a, V *b) {
    return tj_parallel_binary_opcode(tj_binary_decode(op), a, b);
}
/* Process-local keyed hashing protects externally supplied string/byte keys.
 * Iteration remains insertion ordered, independent of the hash seed. */
static pthread_once_t tj_map_seed_once = PTHREAD_ONCE_INIT;
static uint64_t tj_map_seed[2];
static void tj_map_seed_init(void) {
#if defined(__APPLE__)
    arc4random_buf(tj_map_seed, sizeof tj_map_seed);
#elif defined(__linux__)
    size_t at = 0;
    while (at < sizeof tj_map_seed) {
        ssize_t got = getrandom((unsigned char *)tj_map_seed + at, sizeof tj_map_seed - at, 0);
        if (got < 0 && errno == EINTR)
            continue;
        if (got <= 0) {
            fputs("TJ: map hash entropy unavailable\n", stderr);
            abort();
        }
        at += (size_t)got;
    }
#else
    fputs("TJ: map hash entropy unavailable\n", stderr);
    abort();
#endif
}
static inline uint64_t tj_map_rotl(uint64_t v, unsigned n) {
    return (v << n) | (v >> (64 - n));
}
#define TJ_SIPROUND()                                                                              \
    do {                                                                                           \
        v0 += v1;                                                                                  \
        v1 = tj_map_rotl(v1, 13) ^ v0;                                                             \
        v0 = tj_map_rotl(v0, 32);                                                                  \
        v2 += v3;                                                                                  \
        v3 = tj_map_rotl(v3, 16) ^ v2;                                                             \
        v0 += v3;                                                                                  \
        v3 = tj_map_rotl(v3, 21) ^ v0;                                                             \
        v2 += v1;                                                                                  \
        v1 = tj_map_rotl(v1, 17) ^ v2;                                                             \
        v2 = tj_map_rotl(v2, 32);                                                                  \
    } while (0)
static uint64_t tj_siphash24(const unsigned char *p, size_t n, uint64_t k0, uint64_t k1) {
    uint64_t v0 = UINT64_C(0x736f6d6570736575) ^ k0, v1 = UINT64_C(0x646f72616e646f6d) ^ k1;
    uint64_t v2 = UINT64_C(0x6c7967656e657261) ^ k0, v3 = UINT64_C(0x7465646279746573) ^ k1;
    uint64_t last = (uint64_t)n << 56;
    while (n >= 8) {
        uint64_t word = 0;
        for (unsigned i = 0; i < 8; ++i)
            word |= (uint64_t)p[i] << (8 * i);
        v3 ^= word;
        TJ_SIPROUND();
        TJ_SIPROUND();
        v0 ^= word;
        p += 8;
        n -= 8;
    }
    for (unsigned i = 0; i < n; ++i)
        last |= (uint64_t)p[i] << (8 * i);
    v3 ^= last;
    TJ_SIPROUND();
    TJ_SIPROUND();
    v0 ^= last;
    v2 ^= 0xff;
    TJ_SIPROUND();
    TJ_SIPROUND();
    TJ_SIPROUND();
    TJ_SIPROUND();
    return v0 ^ v1 ^ v2 ^ v3;
}
#undef TJ_SIPROUND
static uint64_t map_hash(V *k) {
    if (k->tag == S) {
        uint64_t cached = atomic_load_explicit(&k->x.text.hash, memory_order_relaxed);
        if (cached)
            return cached;
    }
    if (pthread_once(&tj_map_seed_once, tj_map_seed_init))
        abort();
    uint64_t domain = tj_map_seed[0] ^ (unsigned)k->tag;
    if (k->tag == S) {
        uint64_t h =
            tj_siphash24((const unsigned char *)k->x.s, k->text_len, domain, tj_map_seed[1]);
        /* Immutable strings: racing computations produce the same keyed value. */
        atomic_store_explicit(&k->x.text.hash, h, memory_order_relaxed);
        return h;
    }
    if (k->tag == Y)
        return tj_siphash24(k->x.bytes.p, k->x.bytes.n, domain, tj_map_seed[1]);
    uint64_t x = 0;
    switch (k->tag) {
    case N:
        break;
    case B:
        x = k->x.b;
        break;
    case I:
        x = (uint64_t)k->x.i;
        break;
    case F:
        if (k->x.f != 0)
            memcpy(&x, &k->x.f, 8);
        break;
    default:
        x = (uintptr_t)k;
    }
    /* Scalar keys use a seeded avalanche without materializing bytes. */
    uint64_t h = domain ^ x;
    h ^= h >> 33;
    h *= UINT64_C(0xff51afd7ed558ccd);
    h ^= h >> 33;
    h *= UINT64_C(0xc4ceb9fe1a85ec53);
    return (h ^ (h >> 33)) ^ tj_map_seed[1];
}
/* Keep the probe table free of tombstones. Ordered entry storage may have
 * cleared holes; compact only after enough removals to amortize the scan. */
static void map_fill_slots(Map *m, int *slots, int cap) {
    for (int i = 0; i < m->used; i++) {
        if (!m->k[i])
            continue;
        size_t j = map_hash(m->k[i]) & (cap - 1);
        while (slots[j])
            j = (j + 1) & (cap - 1);
        slots[j] = i + 1;
    }
}
static int map_rehash(Map *m, int cap) {
    if (cap <= 0 || (cap & (cap - 1)) || (size_t)cap > SIZE_MAX / sizeof(int) || m->n >= cap)
        return 0;
    int *slots = tj_heap_atomic((size_t)cap * sizeof(int));
    if (!slots)
        return 0;
    map_fill_slots(m, slots, cap);
    tj_heap_free(m->slots);
    m->slots = slots;
    m->slots_cap = cap;
    return 1;
}
static int map_lookup_slot(Map *m, V *k) {
    if (!m->slots_cap)
        return -1;
    size_t j = map_hash(k) & (m->slots_cap - 1);
    while (m->slots[j]) {
        int i = m->slots[j] - 1;
        if (eq(m->k[i], k))
            return (int)j;
        j = (j + 1) & (m->slots_cap - 1);
    }
    return -1;
}
static int map_lookup(Map *m, V *k) {
    int slot = map_lookup_slot(m, k);
    return slot < 0 ? -1 : m->slots[slot] - 1;
}
static void map_compact(Map *m) {
    int out = 0;
    for (int i = 0; i < m->used; i++) {
        if (!m->k[i])
            continue;
        if (out != i) {
            m->k[out] = m->k[i];
            m->v[out] = m->v[i];
            m->k[i] = NULL;
            m->v[i] = NULL;
        }
        ++out;
    }
    m->used = out;
    memset(m->slots, 0, (size_t)m->slots_cap * sizeof(*m->slots));
    map_fill_slots(m, m->slots, m->slots_cap);
}
static void map_shrink(V *map) {
    Map *m = &map->x.m;
    if (!m->n) {
        tj_heap_free(m->k);
        tj_heap_free(m->v);
        tj_heap_free(m->slots);
        *m = (Map){0};
        return;
    }
    if (m->slots_cap > 16 && m->n <= m->slots_cap / 8) {
        int cap = m->slots_cap / 2;
        if (map_rehash(m, cap))
            tj_gc_remember_store(map);
    }
    if (m->cap > 8 && m->used <= m->cap / 4) {
        int cap = m->cap / 2;
        V **keys = tj_heap_realloc(m->k, (size_t)cap * sizeof(*keys));
        if (!keys)
            return;
        m->k = keys;
        tj_gc_track_edges(keys);
        /* If shrinking values fails, the larger values allocation remains
         * valid; publish the smaller logical capacity shared by both arrays. */
        V **values = tj_heap_realloc(m->v, (size_t)cap * sizeof(*values));
        if (values) {
            m->v = values;
            tj_gc_track_edges(values);
        }
        m->cap = cap;
        tj_gc_remember_store(map);
    }
}
/* Explicit missing-key operations; direct indexing is checked separately. */
V *tj_map_get(V *map, V *key, V *fallback) {
    if (!map || map->tag != M)
        return tj_throw(tj_string("map required"));
    int guard = tj_parallel_mode && !tj_compiler_sealed(map);
    if (guard)
        tj_object_read_enter(map);
    int at = map_lookup(&map->x.m, key);
    V *value = at < 0 ? fallback : map->x.m.v[at];
    if (guard)
        tj_object_read_leave(map);
    return value;
}
V *tj_map_has(V *map, V *key) {
    if (!map || map->tag != M)
        return tj_throw(tj_string("map required"));
    int guard = tj_parallel_mode && !tj_compiler_sealed(map);
    if (guard)
        tj_object_read_enter(map);
    int found = map_lookup(&map->x.m, key) >= 0;
    if (guard)
        tj_object_read_leave(map);
    return tj_bool(found);
}
/* Backward-shift deletion preserves linear-probe reachability. Clear both
 * GC edges immediately; order-preserving compaction is amortized, not per delete. */
V *tj_map_delete(V *map, V *key) {
    if (!map || map->tag != M)
        return tj_throw(tj_string("mapDelete requires a map"));
    if (tj_compiler_sealed(map))
        return tj_throw(tj_string("compiler-sealed object is read-only"));
    int guard = tj_parallel_mode;
    if (guard)
        tj_object_enter(map);
    Map *m = &map->x.m;
    int found = map_lookup_slot(m, key);
    if (found >= 0) {
        int at = m->slots[found] - 1;
        m->k[at] = NULL;
        m->v[at] = NULL;
        --m->n;
        size_t mask = (size_t)m->slots_cap - 1, hole = (size_t)found;
        for (size_t j = (hole + 1) & mask; m->slots[j]; j = (j + 1) & mask) {
            size_t home = map_hash(m->k[m->slots[j] - 1]) & mask;
            if (((hole - home) & mask) < ((j - home) & mask)) {
                m->slots[hole] = m->slots[j];
                hole = j;
            }
        }
        m->slots[hole] = 0;
        if (m->used - m->n >= m->n)
            map_compact(m);
        map_shrink(map);
    }
    if (guard)
        tj_object_leave(map);
    return tj_bool(found >= 0);
}
/* Lookup only: stack keys/fallbacks must never enter a retaining operation. */
V *tj_map_has_int_raw(V *map, long long key) {
    V k = {.tag = I, .x.i = key};
    return tj_map_has(map, &k);
}
long long tj_map_get_string_int_raw(V *map, V *key, long long fallback) {
    V f = {.tag = I, .x.i = fallback};
    return tj_unbox_int(tj_map_get(map, key, &f));
}
long long tj_map_get_int_raw(V *map, long long key, long long fallback) {
    V k = {.tag = I, .x.i = key};
    return tj_map_get_string_int_raw(map, &k, fallback);
}
static inline int map_put_mode(Map *m, V *k, V *x, int fresh) {
    int i = map_lookup(m, k);
    if (i >= 0) {
        if (!fresh)
            tj_gc_remember_store(m->v);
        else if (tj_profile_enabled && tj_gc_generational)
            atomic_fetch_add_explicit(&tj_gc_static_barrier_skips, 1, memory_order_relaxed);
        m->v[i] = x;
        return 1;
    }
    if (!m->slots_cap || m->n >= m->slots_cap / 2) {
        if (m->slots_cap > INT_MAX / 2 || !map_rehash(m, m->slots_cap ? m->slots_cap * 2 : 16))
            return 0;
    }
    if (m->used == m->cap) {
        size_t cap = tj_grow_cap(m->cap ? (size_t)m->cap : 8, (size_t)m->used + 1, sizeof(V *));
        if (!cap || cap > INT_MAX)
            return 0;
        V **keys = tj_heap_realloc(m->k, cap * sizeof(V *));
        if (!keys)
            return 0;
        m->k = keys;
        tj_gc_track_edges(keys);
        V **values = tj_heap_realloc(m->v, cap * sizeof(V *));
        if (!values)
            return 0;
        m->v = values;
        tj_gc_track_edges(values);
        m->cap = (int)cap;
    }
    i = m->used++;
    ++m->n;
    if (!fresh) {
        tj_gc_remember_store(m->k);
        tj_gc_remember_store(m->v);
    } else if (tj_profile_enabled && tj_gc_generational)
        atomic_fetch_add_explicit(&tj_gc_static_barrier_skips, 2, memory_order_relaxed);
    m->k[i] = k;
    m->v[i] = x;
    size_t j = map_hash(k) & (m->slots_cap - 1);
    while (m->slots[j])
        j = (j + 1) & (m->slots_cap - 1);
    m->slots[j] = i + 1;
    return 1;
}
static int map_put(Map *m, V *k, V *x) {
    return map_put_mode(m, k, x, 0);
}
static V *tj_array_new_storage(int n, int kind) {
    size_t stride = tj_array_stride(kind);
    if (n < 0 || (size_t)n > SIZE_MAX / stride)
        abort();
    if ((tj_compiler_r6_vectors || (!tj_compiler_process && kind == N)) && tj_compact_values &&
        n > 0 && n <= 32) {
        V *v = tj_vector_inline(A, (size_t)n * stride);
        v->x.a.n = v->x.a.cap = n;
        v->x.a.kind = kind;
        v->x.a.data = v + 1;
        return v;
    }
    V *v = make(A);
    v->x.a.n = v->x.a.cap = n;
    v->x.a.kind = kind;
    if (n || !tj_compact_values) {
        v->x.a.data = kind ? tj_heap_atomic((size_t)n * stride) : tj_heap_calloc((size_t)n, stride);
        if (!v->x.a.data)
            abort();
    }
    if (!kind)
        tj_gc_track_edges(v->x.a.data);
    return v;
}
V *tj_array(int n, ...) {
    va_list ap, scan;
    va_start(ap, n);
    int kind = N;
    if (tj_unboxed_arrays && n > 0) {
        va_copy(scan, ap);
        kind = tj_array_scalar_kind(va_arg(scan, V *));
        for (int i = 1; kind && i < n; i++)
            if (tj_array_scalar_kind(va_arg(scan, V *)) != kind)
                kind = N;
        va_end(scan);
    }
    V *v = tj_array_new_storage(n, kind);
    for (int i = 0; i < n; i++)
        tj_array_store_scalar(&v->x.a, i, va_arg(ap, V *));
    va_end(ap);
    return v;
}
V *tj_array_fixed(int n, V **items) {
    int kind = tj_unboxed_arrays && n > 0 ? tj_array_scalar_kind(items[0]) : N;
    for (int i = 1; kind && i < n; i++)
        if (tj_array_scalar_kind(items[i]) != kind)
            kind = N;
    V *v = tj_array_new_storage(n, kind);
    for (int i = 0; i < n; i++)
        tj_array_store_scalar(&v->x.a, i, items[i]);
    return v;
}
V *tj_array_int_fixed(int n, const int64_t *items) {
    V *v = tj_array_new_storage(n, I);
    if (n)
        memcpy(v->x.a.ints, items, (size_t)n * sizeof(*items));
    return v;
}
V *tj_array_float_fixed(int n, const double *items) {
    V *v = tj_array_new_storage(n, F);
    if (n)
        memcpy(v->x.a.floats, items, (size_t)n * sizeof(*items));
    return v;
}
V *tj_array_bool_fixed(int n, const unsigned char *items) {
    V *v = tj_array_new_storage(n, B);
    for (int i = 0; i < n; i++)
        v->x.a.bools[i] = items[i] & 1u;
    return v;
}
/* Root the snapshot before releasing the read guard: another thread may
 * delete keys while the result is being allocated. Never allocate managed
 * objects under the guard (heap publication may acquire the world gate). */
V *tj_map_keys(V *map) {
    if (!map || map->tag != M)
        return tj_throw(tj_string("mapKeys requires a map"));
    int guard = tj_parallel_mode && !tj_compiler_sealed(map);
    if (guard)
        tj_object_read_enter(map);
    int n = map->x.m.n;
    V **keys = n ? tj_libc_malloc((size_t)n * sizeof(*keys)) : NULL;
    TJGCFrame frame;
    if (keys) {
        int out = 0;
        for (int i = 0; i < map->x.m.used; i++)
            if (map->x.m.k[i])
                keys[out++] = map->x.m.k[i];
        tj_gc_enter(&frame, (void **)keys, (size_t)n);
    }
    if (guard)
        tj_object_read_leave(map);
    if (n && !keys)
        return tj_throw(tj_string("mapKeys allocation failed"));
    V *result = tj_array_fixed(n, keys);
    if (keys)
        tj_gc_leave(&frame);
    tj_libc_free(keys);
    return result;
}
/* Preserve reference identity and native scalar storage. Clear unused
 * backing slots because the collector scans reference-array capacity. */
static V *tj_array_remove(V *a, long long index, int last) {
    if (!a || a->tag != A)
        return tj_throw(tj_string("array required"));
    if (tj_compiler_sealed(a))
        return tj_throw(tj_string("compiler-sealed object is read-only"));
    int guard = tj_parallel_mode;
    if (guard)
        tj_object_enter(a);
    Arr *arr = &a->x.a;
    if (last)
        index = (long long)arr->n - 1;
    if (index < 0 || index >= arr->n) {
        if (guard)
            tj_object_leave(a);
        return tj_throw(tj_string("array index out of bounds"));
    }
    int kind = arr->kind;
    V scalar;
    V *value = tj_array_view(arr, (int)index, &scalar);
    size_t stride = tj_array_stride(kind);
    unsigned char *data = arr->data;
    --arr->n;
    memmove(data + (size_t)index * stride, data + ((size_t)index + 1) * stride,
            (size_t)(arr->n - index) * stride);
    memset(data + (size_t)arr->n * stride, 0, stride);
    if (guard)
        tj_object_leave(a);
    if (kind == I)
        return tj_int(scalar.x.i);
    if (kind == F)
        return tj_float(scalar.x.f);
    if (kind == B)
        return tj_bool(scalar.x.b);
    return value;
}
V *tj_pop(V *a) {
    return tj_array_remove(a, 0, 1);
}
V *tj_remove_at(V *a, V *index) {
    if (!index || index->tag != I)
        return tj_throw(tj_string("array index must be int"));
    return tj_array_remove(a, index->x.i, 0);
}
V *tj_map(int n, ...) {
    V *v = make(M);
    va_list ap;
    va_start(ap, n);
    for (int i = 0; i < n; i++) {
        V *k = va_arg(ap, V *);
        V *x = va_arg(ap, V *);
        if (!map_put(&v->x.m, k, x)) {
            fputs("TJ: map construction allocation failed\n", stderr);
            abort();
        }
    }
    va_end(ap);
    return v;
}
V *tj_map_fixed(int n, V **items) {
    V *v = make(M);
    for (int i = 0; i < n; i++)
        if (!map_put(&v->x.m, items[2 * i], items[2 * i + 1])) {
            fputs("TJ: map construction allocation failed\n", stderr);
            abort();
        }
    return v;
}
/* Verified fresh-construction ABI: operands evaluated before entry,
 * no safepoint or escape until return. Resizes allocate fresh backing.
 * Keep the runtime barrier-off reference path selectable. */
V *tj_map_fixed_fresh(int n, V **items) {
    V *v = make(M);
    int fresh = tj_gc_barrier_elide;
    for (int i = 0; i < n; i++)
        if (!map_put_mode(&v->x.m, items[2 * i], items[2 * i + 1], fresh)) {
            fputs("TJ: map construction allocation failed\n", stderr);
            abort();
        }
    return v;
}
V *tj_struct(char *t, int n, ...) {
    if (n < 0 || (size_t)n > SIZE_MAX / sizeof(V *))
        abort();
    V *v = make(O);
    v->x.o.type = tj_heap_strdup(t);
    v->x.o.n = n;
    v->x.o.names = tj_heap_calloc((size_t)n, sizeof(char *));
    v->x.o.vals = tj_heap_calloc((size_t)n, sizeof(V *));
    if (!v->x.o.type || (n && (!v->x.o.names || !v->x.o.vals)))
        abort();
    tj_gc_track_edges(v->x.o.vals);
    va_list ap;
    va_start(ap, n);
    for (int i = 0; i < n; i++) {
        v->x.o.names[i] = tj_heap_strdup(va_arg(ap, char *));
        if (!v->x.o.names[i])
            abort();
        v->x.o.vals[i] = va_arg(ap, V *);
    }
    va_end(ap);
    tj_struct_unbox_initial(v);
    return v;
}
_Bool tj_object_is(V *v, const char *t) {
    return v && v->tag == O && v->x.o.type && !strcmp(v->x.o.type, t);
}
static V *tj_struct_inline_at(int n, size_t metadata) {
    if (n < 0 || metadata > SIZE_MAX - sizeof(V) ||
        (size_t)n > (SIZE_MAX - sizeof(V) - metadata) / sizeof(V *))
        abort();
    V *v = tj_heap_malloc(sizeof(V) + (size_t)n * sizeof(V *) + metadata);
    if (!v)
        abort();
    v->tag = O;
    v->x.o.n = n;
    v->x.o.vals = (V **)(v + 1);
    atomic_init(&v->x.o.field_hint, 0);
    TJHeap *h = (TJHeap *)v - 1;
    h->h.layout = tj_value_layouts[O] | TJ_LAYOUT_INLINE_FIELDS;
    tj_gc_track_edges(v);
    if (tj_ownership_enabled)
        atomic_store_explicit(&h->h.owner, tj_owner_id, memory_order_relaxed);
    return v;
}
/* Compiler configurations keep their explicit inline-fields selector. */
static V *tj_struct_value_storage(int n, size_t metadata) {
    if (!tj_compiler_cache_enabled || tj_compiler_r5_inline)
        return tj_struct_inline_at(n, metadata);
    V *v = make(O);
    v->x.o.n = n;
    v->x.o.vals = n ? tj_heap_calloc((size_t)n, sizeof(V *)) : NULL;
    if (n && !v->x.o.vals)
        abort();
    tj_gc_track_edges(v->x.o.vals);
    return v;
}
static void tj_struct_remember(V *v) {
    tj_gc_remember_store(v->x.o.vals == (V **)(v + 1) &&
                                 (((TJHeap *)v - 1)->h.layout & TJ_LAYOUT_INLINE_FIELDS)
                             ? (void *)v
                             : (void *)v->x.o.vals);
}
/* The pack alternates text pointers and value pointers. A field name may
 * point to an unaligned byte array in the emitted function's stack frame. */
static const char *tj_struct_pack_name(V **items, int index) {
    const char *name;
    memcpy(&name, items + 2 * index, sizeof(name));
    return name;
}

V *tj_struct_fixed(char *t, int n, V **items) {
    if (n < 0 || (size_t)n > SIZE_MAX / sizeof(V *))
        abort();
    if (!tj_compact_values) {
        V *v = make(O);
        v->x.o.n = n;
        v->x.o.vals = tj_heap_calloc((size_t)n, sizeof(V *));
        if (!v->x.o.vals)
            abort();
        tj_gc_track_edges(v->x.o.vals);
        v->x.o.type = tj_heap_strdup(t);
        v->x.o.names = tj_heap_calloc((size_t)n, sizeof(char *));
        if (!v->x.o.type || (n && !v->x.o.names))
            abort();
        for (int i = 0; i < n; i++) {
            v->x.o.names[i] = tj_heap_strdup(tj_struct_pack_name(items, i));
            if (!v->x.o.names[i])
                abort();
            v->x.o.vals[i] = items[2 * i + 1];
        }
        tj_struct_unbox_initial(v);
        return v;
    }
    /* Names and type are immutable copies, even when the incoming C strings
     * are stack allocated. All internal pointers stay in a single atomic block. */
    if (n < 0 || (size_t)n > SIZE_MAX / sizeof(char *))
        abort();
    TJCompilerSchema *schema = NULL;
    if (tj_compiler_r4_cache) {
        uint64_t hash = UINT64_C(14695981039346656037);
        for (const unsigned char *p = (const unsigned char *)t; *p; p++)
            hash = (hash ^ *p) * UINT64_C(1099511628211);
        schema = &tj_compiler_schemas[(hash ^ (uint64_t)n) & (TJ_COMPILER_SCHEMA_CACHE - 1)];
        if (schema->names && schema->count == (size_t)n &&
            !strcmp((char *)(schema->names + n), t)) {
            int i = 0;
            for (; i < n; i++)
                if (strcmp(schema->names[i], tj_struct_pack_name(items, i)))
                    break;
            if (i == n) {
                V *v = tj_struct_value_storage(n, 0);
                v->x.o.names = schema->names;
                v->x.o.type = (char *)(schema->names + n);
                for (i = 0; i < n; i++)
                    v->x.o.vals[i] = items[2 * i + 1];
                tj_struct_unbox_initial(v);
                return v;
            }
        }
    }
    size_t total = (size_t)n * sizeof(char *), type_len = strlen(t) + 1;
    if (type_len > SIZE_MAX - total)
        abort();
    total += type_len;
    for (int i = 0; i < n; i++) {
        size_t z = strlen(tj_struct_pack_name(items, i)) + 1;
        if (z > SIZE_MAX - total)
            abort();
        total += z;
    }
    /* Trace the inline values exactly. The trailing metadata contains only
     * immutable names and pointers into the same allocation. */
    int inline_metadata = !schema && (!tj_compiler_cache_enabled || tj_compiler_r5_inline);
    V *v = tj_struct_value_storage(n, inline_metadata ? total : 0);
    v->x.o.names = inline_metadata ? (char **)(v->x.o.vals + n) : tj_heap_atomic(total);
    if (!v->x.o.names)
        abort();
    char *dst = (char *)(v->x.o.names + n);
    v->x.o.type = dst;
    memcpy(dst, t, type_len);
    dst += type_len;
    for (int i = 0; i < n; i++) {
        const char *name = tj_struct_pack_name(items, i);
        size_t z = strlen(name) + 1;
        v->x.o.names[i] = dst;
        memcpy(dst, name, z);
        dst += z;
        v->x.o.vals[i] = items[2 * i + 1];
    }
    if (schema && !tj_parallel_mode) {
        schema->count = (size_t)n;
        schema->names = v->x.o.names;
    }
    tj_struct_unbox_initial(v);
    return v;
}
/* A compiler-proven raw field uses a native operand rather than a heap V.
 * The 64-bit native ABI pack is caller-owned scratch, never retained. The
 * compact precise-GC layout coallocates the reference slots, scalar payload
 * and immutable names. The conservative fallback keeps scalars atomic. */
typedef struct {
    const char *name;
    V *reference;
    union {
        int64_t i;
        double f;
        _Bool b;
    } scalar;
    uint64_t tag;
} TJDirectField;
_Static_assert(sizeof(TJDirectField) == 4 * sizeof(void *) && sizeof(void *) == 8,
               "direct field ABI requires 64-bit slots");
_Static_assert(offsetof(TJDirectField, scalar) == 16 && offsetof(TJDirectField, tag) == 24,
               "direct field ABI layout");
_Static_assert(_Alignof(TJScalarField) <= _Alignof(V *) && sizeof(V) % _Alignof(TJScalarField) == 0,
               "inline scalar field alignment");
V *tj_struct_direct(char *t, int n, const TJDirectField *items) {
    if (n <= 0 || n > 256 || !items)
        abort();
    size_t total = (size_t)n * (sizeof(TJScalarField) + sizeof(char *));
    size_t type_len = strlen(t) + 1;
    if (type_len > SIZE_MAX - total)
        abort();
    total += type_len;
    for (int i = 0; i < n; ++i) {
        size_t z = strlen(items[i].name) + 1;
        if (z > SIZE_MAX - total || items[i].tag > F)
            abort();
        total += z;
    }
    int inline_fields = tj_compact_values && tj_gc_precise && !tj_compiler_cache_enabled;
    V *v = inline_fields ? tj_struct_inline_at(n, total) : make(O);
    Obj *obj = &v->x.o;
    if (inline_fields) {
        /* The precise layout scans only the reference slots, not the scalar tail. */
        memset(obj->vals, 0, (size_t)n * sizeof(V *));
        obj->scalars = (TJScalarField *)(obj->vals + n);
    } else {
        obj->n = n;
        obj->vals = tj_heap_calloc((size_t)n, sizeof(V *));
        tj_gc_track_edges(obj->vals);
        obj->scalars = tj_heap_atomic(total);
    }
    if (!obj->vals || !obj->scalars)
        abort();
    obj->names = (char **)(obj->scalars + n);
    char *dst = (char *)(obj->names + n);
    obj->type = dst;
    memcpy(dst, t, type_len);
    dst += type_len;
    for (int i = 0; i < n; ++i) {
        const TJDirectField *in = &items[i];
        size_t z = strlen(in->name) + 1;
        obj->names[i] = dst;
        memcpy(dst, in->name, z);
        dst += z;
        TJScalarField *field = &obj->scalars[i];
        field->tag = (int)in->tag;
        switch (in->tag) {
        case I:
            field->value.i = in->scalar.i;
            break;
        case F:
            field->value.f = in->scalar.f;
            break;
        case B:
            field->value.b = in->scalar.b;
            break;
        case N:
            obj->vals[i] = in->reference;
            break;
        default:
            abort();
        }
    }
    return v;
}
/* Text positions count Unicode scalar values, not UTF-8 bytes.
 * Invalid leading or continuation bytes occupy one position (ord returns U+FFFD). */
static size_t tj_utf8_width(const unsigned char *p, size_t n) {
    if (!n || p[0] < 0x80)
        return n ? 1 : 0;
    size_t w = p[0] >= 0xc2 && p[0] <= 0xdf   ? 2
               : p[0] >= 0xe0 && p[0] <= 0xef ? 3
               : p[0] >= 0xf0 && p[0] <= 0xf4 ? 4
                                              : 1;
    if (w > n)
        return 1;
    for (size_t i = 1; i < w; ++i)
        if ((p[i] & 0xc0) != 0x80)
            return 1;
    if (w == 3 && ((p[0] == 0xe0 && p[1] < 0xa0) || (p[0] == 0xed && p[1] >= 0xa0)))
        return 1;
    if (w == 4 && ((p[0] == 0xf0 && p[1] < 0x90) || (p[0] == 0xf4 && p[1] >= 0x90)))
        return 1;
    return w;
}
static size_t tj_utf8_count(const char *s, size_t n) {
    size_t count = 0;
    for (size_t i = 0; i < n; ++count)
        i += tj_utf8_width((const unsigned char *)s + i, n - i);
    return count;
}
static size_t tj_text_count(V *v) {
    uint32_t cached = atomic_load_explicit(&v->text_chars, memory_order_relaxed);
    if (cached != UINT32_MAX)
        return cached;
    size_t n = tj_utf8_count(v->x.s, v->text_len);
    if (n < UINT32_MAX)
        atomic_store_explicit(&v->text_chars, (uint32_t)n, memory_order_relaxed);
    return n;
}
static size_t tj_text_offset(V *v, size_t at) {
    if (tj_text_count(v) == v->text_len)
        return at;
    uint64_t cursor = atomic_load_explicit(&v->x.text.cursor, memory_order_relaxed);
    size_t cp = (uint32_t)(cursor >> 32), i = (uint32_t)cursor;
    if (cp > at || i > v->text_len) {
        cp = 0;
        i = 0;
    }
    while (cp < at && i < v->text_len) {
        i += tj_utf8_width((const unsigned char *)v->x.s + i, v->text_len - i);
        ++cp;
    }
    if (cp <= UINT32_MAX && i <= UINT32_MAX)
        atomic_store_explicit(&v->x.text.cursor, ((uint64_t)cp << 32) | i, memory_order_relaxed);
    return i;
}
/* Every direct read checks bounds/key presence before scalar unboxing. */
V *tj_index(V *v, V *k) {
    if (!v || !k)
        return tj_throw(tj_string("invalid index"));
    if ((v->tag == Y || v->tag == Z) && k->tag == I) {
        if (k->x.i < 0 || (uint64_t)k->x.i >= v->x.bytes.n)
            return tj_throw(tj_string("bytes index out of range"));
        return tj_box_byte(v->x.bytes.p[k->x.i]);
    }
    if (v->tag == S && k->tag == I) {
        if (k->x.i < 0 || (uint64_t)k->x.i >= tj_text_count(v))
            return tj_throw(tj_string("string index out of range"));
        size_t i = tj_text_offset(v, (size_t)k->x.i);
        size_t w = tj_utf8_width((const unsigned char *)v->x.s + i, v->text_len - i);
        if (w == 1 && (unsigned char)v->x.s[i] >= 128)
            return tj_string("\xef\xbf\xbd");
        return tj_string_copy(v->x.s + i, w);
    }
    if (v->tag == A && k->tag == I) {
        if (k->x.i < 0 || k->x.i >= v->x.a.n)
            return tj_throw(tj_string("array index out of range"));
        return tj_array_box(&v->x.a, (int)k->x.i);
    }
    if (v->tag == M) {
        int i = map_lookup(&v->x.m, k);
        if (i >= 0)
            return v->x.m.v[i];
        if (getenv("TJ_INDEX_TRACE"))
            fprintf(stderr, "TJ missing map key: %s\n", str(k));
        return tj_throw(tj_string("map key does not exist"));
    }
    return tj_throw(tj_string("invalid index type"));
}
/* Cache only a numeric field-position hint, never a managed pointer.
 * Recheck the actual name and index every time: stack names, differing
 * field layouts, address reuse and cache collisions are safe misses. */
static int tj_field_position(V *v, const char *n) {
    if (!v || v->tag != O)
        return -1;
    int hint = atomic_load_explicit(&v->x.o.field_hint, memory_order_relaxed) - 1;
    if (tj_field_hints_enabled && hint >= 0 && hint < v->x.o.n && !strcmp(v->x.o.names[hint], n))
        return hint;
    for (int i = 0; i < v->x.o.n; i++)
        if (!strcmp(v->x.o.names[i], n)) {
            if (tj_field_hints_enabled)
                atomic_store_explicit(&v->x.o.field_hint, i + 1, memory_order_relaxed);
            return i;
        }
    return -1;
}
V *tj_field(V *v, char *n) {
    int i = tj_field_position(v, n);
    if (i < 0)
        return tj_throw(tj_string("invalid or missing object field"));
    V scratch = {0};
    return tj_field_materialize(tj_field_view_at(&v->x.o, i, &scratch), &scratch);
}
_Bool tj_has_error(void);
static long long tj_checked_int_value(V *v) {
    if (tj_has_error())
        return 0;
    if (v && v->tag == I)
        return v->x.i;
    tj_throw(tj_string("expected integer aggregate value"));
    return 0;
}
static double tj_checked_float_value(V *v) {
    if (tj_has_error())
        return 0.0;
    if (v && v->tag == F)
        return v->x.f;
    if (v && v->tag == I)
        return (double)v->x.i;
    tj_throw(tj_string("expected numeric aggregate value"));
    return 0.0;
}
static int tj_checked_bool_value(V *v) {
    if (tj_has_error())
        return 0;
    if (v && v->tag == B)
        return v->x.b;
    tj_throw(tj_string("expected boolean aggregate value"));
    return 0;
}
long long tj_index_int(V *v, V *k) {
    if (!tj_has_error() && v && k && (v->tag == Y || v->tag == Z) && k->tag == I) {
        if (k->x.i < 0 || (uint64_t)k->x.i >= v->x.bytes.n) {
            tj_throw(tj_string("bytes index out of range"));
            return 0;
        }
        return v->x.bytes.p[k->x.i];
    }
    if (!tj_has_error() && v && k && v->tag == A && k->tag == I && v->x.a.kind && k->x.i >= 0 &&
        k->x.i < v->x.a.n) {
        V scalar = {0};
        return tj_checked_int_value(tj_array_view(&v->x.a, (int)k->x.i, &scalar));
    }
    return tj_checked_int_value(tj_index(v, k));
}
double tj_index_float(V *v, V *k) {
    if (!tj_has_error() && v && k && v->tag == A && k->tag == I && v->x.a.kind && k->x.i >= 0 &&
        k->x.i < v->x.a.n) {
        V scalar = {0};
        return tj_checked_float_value(tj_array_view(&v->x.a, (int)k->x.i, &scalar));
    }
    return tj_checked_float_value(tj_index(v, k));
}
_Bool tj_index_bool(V *v, V *k) {
    if (!tj_has_error() && v && k && v->tag == A && k->tag == I && v->x.a.kind && k->x.i >= 0 &&
        k->x.i < v->x.a.n) {
        V scalar = {0};
        return tj_checked_bool_value(tj_array_view(&v->x.a, (int)k->x.i, &scalar));
    }
    return tj_checked_bool_value(tj_index(v, k));
}
long long tj_field_int(V *v, char *n) {
    int i = tj_field_position(v, n);
    V scratch = {0};
    V *value = i >= 0 ? tj_field_view_at(&v->x.o, i, &scratch)
                      : tj_throw(tj_string("invalid or missing object field"));
    return tj_checked_int_value(value);
}
double tj_field_float(V *v, char *n) {
    int i = tj_field_position(v, n);
    V scratch = {0};
    V *value = i >= 0 ? tj_field_view_at(&v->x.o, i, &scratch)
                      : tj_throw(tj_string("invalid or missing object field"));
    return tj_checked_float_value(value);
}
_Bool tj_field_bool(V *v, char *n) {
    int i = tj_field_position(v, n);
    V scratch = {0};
    V *value = i >= 0 ? tj_field_view_at(&v->x.o, i, &scratch)
                      : tj_throw(tj_string("invalid or missing object field"));
    return tj_checked_bool_value(value);
}
void tj_check_array_bounds(int64_t index, int64_t count) {
    if (index < 0 || index >= count)
        tj_throw(tj_string("array index out of range"));
}
V *tj_setindex(V *v, V *k, V *x) {
    if (!v || !k)
        return tj_throw(tj_string("invalid index assignment"));
    if (tj_compiler_sealed(v))
        return tj_throw(tj_string("compiler-sealed object is read-only"));
    if (v->tag == A) {
        if (k->tag != I || k->x.i < 0 || k->x.i >= v->x.a.n)
            return tj_throw(tj_string("array index out of range"));
        if (!tj_array_accept(v, x))
            return tj_throw(tj_string("array allocation failed"));
        if (!v->x.a.kind) {
            /* A proven private unchanged edge was already published/remembered
             * when installed; no new old-to-young edge is introduced. */
            if (tj_compiler_r5_fast && tj_object_private(v) && v->x.a.a[k->x.i] == x)
                return tj_null();
            tj_publish_edge(v, x);
            tj_array_remember(v);
        }
        tj_array_store_scalar(&v->x.a, (int)k->x.i, x);
    } else if (v->tag == M) {
        tj_publish_edge(v, k);
        tj_publish_edge(v, x);
        if (!map_put(&v->x.m, k, x))
            return tj_throw(tj_string("map allocation failed"));
    } else
        return tj_throw(tj_string("invalid index assignment"));
    return tj_null();
}
V *tj_setfield(V *v, char *n, V *x) {
    if (tj_compiler_sealed(v))
        return tj_throw(tj_string("compiler-sealed object is read-only"));
    int i = tj_field_position(v, n);
    if (i < 0)
        return tj_throw(tj_string("invalid or missing object field"));
    if (tj_field_store_scalar(&v->x.o, i, x))
        return tj_null();
    if (tj_compiler_r5_fast && tj_object_private(v) && v->x.o.vals[i] == x)
        return tj_null();
    tj_publish_edge(v, x);
    tj_struct_remember(v);
    v->x.o.vals[i] = x;
    return tj_null();
}
typedef struct {
    char *prompt, *line;
    ssize_t n;
} TJInputJob;
static pthread_mutex_t tj_input_lock = PTHREAD_MUTEX_INITIALIZER;
static void tj_input_raw(void *ptr) {
    TJInputJob *j = ptr;
    size_t cap = 0;
    pthread_mutex_lock(&tj_input_lock);
    fputs(j->prompt, stdout);
    fflush(stdout);
    j->n = getline(&j->line, &cap, stdin);
    pthread_mutex_unlock(&tj_input_lock);
}
V *tj_input(V *prompt) {
    if (tj_text_has_nul(prompt))
        return tj_throw(tj_string("embedded NUL in external text argument"));
    TJInputJob j = {.prompt = tj_libc_strdup(str(prompt))};
    if (!j.prompt)
        return tj_string("");
    tj_blocking_run(tj_input_raw, &j);
    tj_libc_free(j.prompt);
    if (j.n < 0) {
        tj_libc_free(j.line);
        return tj_string("");
    }
    while (j.n > 0 && (j.line[j.n - 1] == '\n' || j.line[j.n - 1] == '\r'))
        j.line[--j.n] = 0;
    V *result = tj_string_copy(j.line, (size_t)j.n);
    tj_libc_free(j.line);
    return result;
}
/* Read the length without allocating. Callers provide the existing object
 * guard for mutable containers; the result is a scalar snapshot. */
static long long tj_len_count(V *v) {
    if (v->tag == Y || v->tag == Z)
        return (long long)v->x.bytes.n;
    if (v->tag == S)
        return (long long)tj_text_count(v);
    if (v->tag == A)
        return v->x.a.n;
    if (v->tag == M)
        return v->x.m.n;
    return 0;
}
V *tj_len(V *v) {
    return tj_int(tj_len_count(v));
}
V *tj_str_upper(V *v);
V *tj_upper(V *v) {
    return tj_str_upper(v);
}
V *tj_str_lower(V *v);
V *tj_lower(V *v) {
    return tj_str_lower(v);
}
V *tj_print(int n, ...) {
    va_list ap;
    va_start(ap, n);
    for (int i = 0; i < n; i++) {
        V *v = va_arg(ap, V *);
        if (i)
            putchar(' ');
        if (v && v->tag == S)
            fwrite(v->x.s, 1, v->text_len, stdout);
        else
            fputs(str(v), stdout);
    }
    va_end(ap);
    return tj_null();
}
typedef struct {
    FILE *stream;
    char *text;
    size_t len;
    int flush;
} TJPrintJob;
static void tj_print_raw(void *ptr) {
    TJPrintJob *j = ptr;
    flockfile(j->stream);
    if (j->len)
        fwrite(j->text, 1, j->len, j->stream);
    if (j->flush)
        fflush(j->stream);
    funlockfile(j->stream);
}
static V *tj_print_snapshot(int n, V **items, FILE *stream, int newline, int flush) {
    StrBuf b = {0};
    for (int i = 0; i < n; i++) {
        if (i)
            sb_add(&b, " ");
        sb_value(&b, items[i], 0, 0);
    }
    if (newline)
        sb_add(&b, "\n");
    TJPrintJob j = {
        .stream = stream, .len = b.n, .flush = flush, .text = tj_libc_malloc(b.n ? b.n : 1)};
    if (!j.text) {
        tj_heap_free(b.p);
        return tj_throw(tj_string("print allocation failed"));
    }
    if (b.n)
        memcpy(j.text, b.p, b.n);
    tj_heap_free(b.p);
    tj_blocking_run(tj_print_raw, &j);
    tj_libc_free(j.text);
    return tj_null();
}
V *tj_print_fixed_no_newline(int n, V **items) {
    return tj_print_snapshot(n, items, stdout, 0, 1);
}
V *tj_print_fixed(int n, V **items) {
    return tj_print_snapshot(n, items, stdout, 1, 1);
}
void tj_drop(V *v) {
    (void)v;
}

V *tj_substr(V *v, V *start, V *count) {
    if (v->tag != S)
        return tj_string("");
    long long a = start->x.i, n = count->x.i;
    size_t z = tj_text_count(v);
    if (a < 0)
        a = 0;
    if ((size_t)a > z)
        a = z;
    if (n < 0)
        n = 0;
    if ((size_t)n > z - (size_t)a)
        n = (long long)(z - (size_t)a);
    size_t lo = tj_text_offset(v, (size_t)a), hi = lo;
    if (z == v->text_len)
        hi += (size_t)n;
    else
        for (size_t left = (size_t)n; left && hi < v->text_len; --left)
            hi += tj_utf8_width((const unsigned char *)v->x.s + hi, v->text_len - hi);
    if (z != v->text_len && (uint64_t)a + n <= UINT32_MAX && hi <= UINT32_MAX)
        atomic_store_explicit(&v->x.text.cursor, ((uint64_t)(a + n) << 32) | hi,
                              memory_order_relaxed);
    return tj_string_copy(v->x.s + lo, hi - lo);
}
V *tj_char_at(V *v, V *i) {
    return tj_index(v, i);
}

V *tj_unix_millis(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_REALTIME, &ts) != 0)
        return tj_throw(tj_string("realtime clock failed"));
    return tj_int((long long)ts.tv_sec * 1000LL + (long long)ts.tv_nsec / 1000000LL);
}
