#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <stdarg.h>
#include <string.h>
#include <math.h>
#include <float.h>
#include <locale.h>
#ifdef __APPLE__
#include <xlocale.h>
#endif
#ifdef __APPLE__
/* Darwin exports the reentrant variant even in SDK modes that hide its prototype. */
extern double lgamma_r(double, int *);
#endif
#include <ctype.h>
#include <errno.h>
/* EAGAIN and EWOULDBLOCK share a value on Linux and macOS but may differ elsewhere. */
#if EAGAIN == EWOULDBLOCK
#define TJ_ERRNO_WOULD_BLOCK(e) ((e) == EAGAIN)
#else
#define TJ_ERRNO_WOULD_BLOCK(e) ((e) == EAGAIN || (e) == EWOULDBLOCK)
#endif
#include <limits.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/time.h>
#include <sys/resource.h>
#include <time.h>
#include <sys/wait.h>
#include <sys/mman.h>
#include <unistd.h>
#include <signal.h>
#include <spawn.h>
#include <sys/socket.h>
#include <poll.h>
#if defined(__linux__)
#include <sys/epoll.h>
#include <sys/random.h>
#include <sys/auxv.h>
#elif defined(__APPLE__)
#include <sys/event.h>
#endif
#include <fcntl.h>
#include <dirent.h>
#include <netdb.h>
#include <arpa/inet.h>
#include <dlfcn.h>
#ifdef __APPLE__
#include <mach-o/dyld.h>
#include <mach/mach.h>
#endif
/* Explicit full-LTO builds can inline checked scalar/arena entry points
 * into generated code. Normal runtime objects keep the stable callable ABI. */
#if defined(TJ_NATIVE_LTO_BUILD) && defined(__clang__)
#define TJ_LTO_INLINE __attribute__((always_inline))
#else
#define TJ_LTO_INLINE
#endif
static void tj_ignore_sigpipe(void) __attribute__((constructor));
static void tj_ignore_sigpipe(void) {
    signal(SIGPIPE, SIG_IGN);
}

/* TJ-owned, non-moving mark/sweep collector with compiler-generated roots.
 * Each native TJ function registers a zeroed array of managed references in
 * a shadow frame. The compiler records boxed SSA results and stores before
 * polling at safepoints. Native helpers must preserve roots across operations
 * that can park or allocate. Full and generational collection use known typed
 * layouts where available, with conservative fallback for unknown layouts. No platform-
 * specific stack/register scanning or third-party GC is needed.
 * New native task programs use registered mutators and stop-the-world
 * collection; the older cooperative token remains an ABI fallback.
 * Parked thread roots are included in tracing. Foreign network workers only
 * access their explicitly rooted immutable/atomic buffers. */
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stddef.h>
static void *tj_libc_malloc(size_t n) {
    return malloc(n);
}
static void *tj_libc_calloc(size_t n, size_t size) {
    return calloc(n, size);
}
static void *tj_libc_realloc(void *p, size_t n) {
    return realloc(p, n);
}
static void tj_libc_free(void *p) {
    free(p);
}
static char *tj_libc_strdup(const char *p) {
    size_t n = strlen(p) + 1;
    char *r = tj_libc_malloc(n);
    if (r)
        memcpy(r, p, n);
    return r;
}
typedef union TJHeap TJHeap;
typedef union TJSlab TJSlab;
union TJHeap {
    max_align_t alignment;
    struct {
        TJHeap *next, *prev, *gen_next, *gen_prev;
        size_t size;
        uint32_t slab_offset, index_slot;
        _Atomic uint32_t owner;
        uint16_t layout;
        _Atomic unsigned char marked, remembered, registration, object_busy;
        unsigned char atomic, shard, age, tracked, clean_candidate;
    } h;
};
/* Small managed objects use a thread-local bump region. Each allocation
 * and the allocating thread own one reference to the backing slab. Sweep
 * and explicit free release individual references, including cross-thread
 * frees. The region itself is not traced; live object headers remain in the
 * normal heap index. Large allocations retain the individual libc path. */
union TJSlab {
    max_align_t alignment;
    struct {
        _Atomic size_t refs;
        size_t used, capacity;
    } s;
};
#define TJ_SLAB_BYTES (32u * 1024u)
#define TJ_SLAB_MAX_OBJECT 256u
static _Thread_local TJSlab *tj_local_slab;
static int tj_slab_enabled;
static int tj_compiler_function_slab(void);
static size_t tj_slab_capacity = TJ_SLAB_BYTES, tj_slab_limit;
static _Atomic size_t tj_slab_reserved;

static void tj_slab_release_n(TJSlab *slab, size_t n) {
    if (slab && n && atomic_fetch_sub_explicit(&slab->s.refs, n, memory_order_acq_rel) == n) {
        atomic_fetch_sub_explicit(&tj_slab_reserved, slab->s.capacity + sizeof(TJSlab),
                                  memory_order_relaxed);
        tj_libc_free(slab);
    }
}
static void tj_slab_release(TJSlab *slab) {
    tj_slab_release_n(slab, 1);
}
static void tj_slab_retire(void) {
    TJSlab *slab = tj_local_slab;
    tj_local_slab = NULL;
    tj_slab_release(slab);
}
static int tj_slab_reserve(size_t bytes) {
    size_t old = atomic_load_explicit(&tj_slab_reserved, memory_order_relaxed);
    do {
        if (old > SIZE_MAX - bytes ||
            (tj_slab_limit && (old > tj_slab_limit || bytes > tj_slab_limit - old)))
            return 0;
    } while (!atomic_compare_exchange_weak_explicit(&tj_slab_reserved, &old, old + bytes,
                                                    memory_order_relaxed, memory_order_relaxed));
    return 1;
}
static TJHeap *tj_storage_alloc(size_t n, int use_slab) {
    if (use_slab && n <= TJ_SLAB_MAX_OBJECT && (tj_slab_enabled || tj_compiler_function_slab())) {
        size_t align = _Alignof(TJHeap), total = (sizeof(TJHeap) + n + align - 1) / align * align;
        if (!tj_local_slab || tj_local_slab->s.used > tj_local_slab->s.capacity - total) {
            tj_slab_retire();
            size_t bytes = sizeof(TJSlab) + tj_slab_capacity;
            if (tj_slab_reserve(bytes)) {
                tj_local_slab = tj_libc_calloc(1, bytes);
                if (tj_local_slab) {
                    atomic_init(&tj_local_slab->s.refs, 1);
                    tj_local_slab->s.capacity = tj_slab_capacity;
                } else
                    atomic_fetch_sub_explicit(&tj_slab_reserved, bytes, memory_order_relaxed);
            }
        }
        TJSlab *slab = tj_local_slab;
        if (slab) {
            TJHeap *h = (TJHeap *)((unsigned char *)(slab + 1) + slab->s.used);
            slab->s.used += total;
            atomic_fetch_add_explicit(&slab->s.refs, 1, memory_order_relaxed);
            h->h.slab_offset = (uint32_t)((unsigned char *)h - (unsigned char *)slab);
            return h;
        }
    }
    return tj_libc_calloc(1, sizeof(TJHeap) + n);
}
static inline TJSlab *tj_heap_slab(TJHeap *h) {
    return h->h.slab_offset ? (TJSlab *)((unsigned char *)h - h->h.slab_offset) : NULL;
}
static void tj_storage_free(TJHeap *h) {
    TJSlab *slab = tj_heap_slab(h);
    if (slab)
        tj_slab_release(slab);
    else
        tj_libc_free(h);
}
#define TJ_HEAP_SHARDS 64
static TJHeap *tj_heap_heads[TJ_HEAP_SHARDS];
/* Orthogonal lists: the primary heap list preserves the persistent address
 * index invariant (unindexed allocations at its head). A generation link is
 * in exactly one nursery or remembered list, or neither for clean/atomic old
 * blocks. Mutators change membership under the existing shard lock. */
static TJHeap *tj_young_heads[TJ_HEAP_SHARDS], *tj_remembered_heads[TJ_HEAP_SHARDS];
static pthread_mutex_t tj_heap_shards[TJ_HEAP_SHARDS];
static _Atomic unsigned tj_heap_next_shard;
static _Thread_local unsigned tj_heap_shard;
static _Thread_local uint64_t tj_owner_id;
/* Never recycle owner IDs: exhaustion permanently selects the shared path. */
static _Atomic uint32_t tj_next_owner = 1;
static uint32_t tj_new_owner(void) {
    uint32_t next = atomic_load_explicit(&tj_next_owner, memory_order_relaxed);
    while (next &&
           !atomic_compare_exchange_weak_explicit(&tj_next_owner, &next, next + 1u,
                                                  memory_order_relaxed, memory_order_relaxed)) {
    }
    return next;
}
static int tj_ownership_enabled;
/* A bounded batch is owned by the allocating mutator until publication.
 * Explicit frees may arrive from another mutator: state 0=pending,
 * 1=published, 2=freed-before-publication. */
#define TJ_HEAP_BATCH 256
static unsigned tj_heap_batch_limit = 64;
static size_t tj_heap_batch_bytes = 65536;
static _Thread_local TJHeap *tj_pending_heap[TJ_HEAP_BATCH];
static _Thread_local unsigned tj_pending_heap_count;
static _Thread_local size_t tj_pending_heap_bytes;
static void tj_heap_publish(void);
static _Atomic size_t tj_heap_bytes, tj_heap_count, tj_gc_threshold = 8 * 1024 * 1024;
static _Atomic size_t tj_published_bytes;
static size_t tj_gc_collections;
static size_t tj_gc_min = 8 * 1024 * 1024, tj_gc_stress_every, tj_gc_polls;
static _Atomic size_t tj_gc_allocations;
static size_t tj_gc_last_collection;
/* Opt-in non-moving generations. All fields except remembered are changed
 * only by the stopped-world collector or by the allocating mutator before
 * publication. Unknown pointer-bearing allocations stay conservatively
 * remembered after promotion; only audited pointer buffers can be cleaned. */
static int tj_gc_generational, tj_gc_minor, tj_gc_barrier_elide = 1;
static unsigned tj_gc_promotion_age = 2;
/* Age 255 is a permanent old-generation tag, independent of policy. */
static int tj_gc_nursery_adaptive, tj_gc_age_adaptive, tj_gc_major_exact = 1, tj_gc_major_auto;
static size_t tj_gc_nursery_min, tj_gc_nursery_max, tj_gc_last_old, tj_gc_last_young;
static unsigned tj_gc_high_survival_streak, tj_gc_low_survival_streak;
static size_t tj_gc_policy_young_before, tj_gc_policy_survived, tj_gc_policy_retained;
static size_t tj_gc_policy_grows, tj_gc_policy_shrinks;
static size_t tj_gc_policy_changes, tj_gc_pressure_majors, tj_gc_major_hint_refresh;
static _Atomic size_t tj_gc_static_barrier_skips;
static size_t tj_gc_major_interval = 8, tj_gc_nursery = 2 * 1024 * 1024;
static size_t tj_gc_minors, tj_gc_majors, tj_gc_minor_streak, tj_gc_remembered_scans;
static _Atomic size_t tj_gc_cleaned;
static _Atomic size_t tj_gc_promoted, tj_gc_barrier_writes, tj_gc_barrier_skips,
    tj_gc_barrier_dirty_skips;
static _Atomic size_t tj_young_bytes, tj_young_count, tj_gc_minor_swept, tj_gc_major_swept;
static int tj_gc_old(TJHeap *h) {
    return h->h.age == 255;
}
static void tj_gen_link(TJHeap **head, TJHeap *h) {
    if (h->h.gen_next || h->h.gen_prev || *head == h)
        abort();
    h->h.gen_next = *head;
    if (*head)
        (*head)->h.gen_prev = h;
    *head = h;
}
static void tj_gen_unlink(TJHeap **head, TJHeap *h) {
    if (h->h.gen_prev)
        h->h.gen_prev->h.gen_next = h->h.gen_next;
    else {
        if (*head != h)
            abort();
        *head = h->h.gen_next;
    }
    if (h->h.gen_next)
        h->h.gen_next->h.gen_prev = h->h.gen_prev;
    h->h.gen_next = h->h.gen_prev = NULL;
}
static void tj_gen_remember(TJHeap *h) {
    tj_gen_link(&tj_remembered_heads[h->h.shard], h);
    atomic_store_explicit(&h->h.remembered, 1, memory_order_relaxed);
}
static void tj_gen_forget(TJHeap *h) {
    tj_gen_unlink(&tj_remembered_heads[h->h.shard], h);
    h->h.clean_candidate = 0;
    atomic_store_explicit(&h->h.remembered, 0, memory_order_relaxed);
}
/* Detach a published object before freeing it. Return whether its bytes
 * count against the nursery; callers batch counter changes where possible. */
static int tj_gen_detach(TJHeap *h) {
    if (!tj_gc_generational)
        return 0;
    if (!tj_gc_old(h)) {
        tj_gen_unlink(&tj_young_heads[h->h.shard], h);
        return 1;
    }
    if (atomic_load_explicit(&h->h.remembered, memory_order_relaxed))
        tj_gen_forget(h);
    return 0;
}
static void tj_gen_subtract(size_t bytes, size_t count) {
    if (count) {
        atomic_fetch_sub_explicit(&tj_young_bytes, bytes, memory_order_relaxed);
        atomic_fetch_sub_explicit(&tj_young_count, count, memory_order_relaxed);
    }
}
static void tj_gc_track_edges(void *base) {
    if (tj_gc_generational && base)
        ((TJHeap *)base - 1)->h.tracked = 1;
}

/* Parallel collector: mutators remain stopped in every phase. */
static unsigned tj_gc_workers = 1;
static int tj_gc_auto;
static unsigned tj_gc_auto_max = 1;
static size_t tj_gc_previous_count, tj_gc_previous_live;
static size_t tj_gc_previous_index_count, tj_gc_previous_index_live;
static size_t tj_gc_parallel_min = 16384;
static int tj_gc_adaptive;
static int tj_gc_batch_roots = 1;
static int tj_gc_precise = 1, tj_gc_local_mark = 1, tj_gc_batch_refs = 1, tj_gc_adaptive_index = 1,
           tj_gc_tune = 1;
static _Atomic size_t tj_index_rebuilds, tj_mark_local_scans, tj_mark_shared_batches,
    tj_precise_scans, tj_ref_batches, tj_tune_samples;
/* Timing samples are confined to the coordinating collector. Separate heap
 * size/survival classes avoid comparing unrelated collection workloads. */
typedef struct {
    double cost[17];
    unsigned samples[17], visits;
} TJGCTune;
static TJGCTune tj_gc_tuning[2][64][3];
static size_t tj_gc_previous_minor_count, tj_gc_previous_minor_live;
static TJGCTune *tj_gc_tune_current;
static unsigned tj_gc_parallel_reported, tj_gc_last_worker_count, tj_gc_last_sweep_count;
/* Cache-line-separated shard statistics avoid three globally contended
 * atomic RMW operations on every allocation. Exact totals are sampled
 * with the mutator world stopped; active snapshots are only GC hints. */
typedef struct {
    _Alignas(64) _Atomic size_t bytes, count, allocations, requested_bytes;
} TJHeapStats;
static TJHeapStats tj_heap_stats[TJ_HEAP_SHARDS];
static size_t tj_stats_total(int field) {
    size_t total = 0;
    for (unsigned i = 0; i < TJ_HEAP_SHARDS; i++) {
        size_t n = atomic_load_explicit(field == 0   ? &tj_heap_stats[i].bytes
                                        : field == 1 ? &tj_heap_stats[i].count
                                        : field == 2 ? &tj_heap_stats[i].allocations
                                                     : &tj_heap_stats[i].requested_bytes,
                                        memory_order_relaxed);
        if (n > SIZE_MAX - total)
            return SIZE_MAX;
        total += n;
    }
    return total;
}

/* Reuse unmanaged collector workspaces. Release excess capacity after a
 * large live-heap contraction, so short spikes do not pin scratch memory. */
static TJHeap **tj_trace_index, **tj_trace_queue;
static size_t tj_trace_capacity, tj_trace_index_count;
static uint64_t tj_trace_generation;
static _Atomic size_t tj_index_reused_total, tj_index_new_total, tj_gc_helper_creations,
    tj_gc_phase_dispatches;
/* Keep the address key even after reclamation, using the otherwise zero
 * low alignment bit as a tombstone. Header slots are hints, not permanent
 * array offsets: high-survival merging can move retained pointers without
 * writing to every object's header. Search only when reclaiming a moved
 * object. The index is sorted during mutation and sweep; atomic accesses
 * make concurrent tombstone writes and lookup safe. A stop-the-world
 * compaction removes all tombstones before the next marking phase. */
static int tj_index_dead(TJHeap *h) {
    return !h || ((uintptr_t)h & 1);
}
static uintptr_t tj_index_key(TJHeap *h) {
    return (uintptr_t)h & ~(uintptr_t)1;
}
/* A saturated hint remains nonzero (published/indexed), but is resolved
 * by address lookup. Large heaps and size_t allocation sizes stay supported. */
static uint32_t tj_index_hint(size_t position) {
    return position >= UINT32_MAX - 1u ? UINT32_MAX : (uint32_t)(position + 1);
}
static size_t tj_index_position(TJHeap *h) {
    if (!h->h.index_slot)
        return SIZE_MAX;
    size_t hint = h->h.index_slot - 1;
    if (h->h.index_slot != UINT32_MAX && hint < tj_trace_index_count &&
        __atomic_load_n(&tj_trace_index[hint], __ATOMIC_RELAXED) == h)
        return hint;
    size_t lo = 0, hi = tj_trace_index_count;
    while (lo < hi) {
        size_t m = lo + (hi - lo) / 2;
        uintptr_t key = tj_index_key(__atomic_load_n(&tj_trace_index[m], __ATOMIC_RELAXED));
        if (key < (uintptr_t)h)
            lo = m + 1;
        else
            hi = m;
    }
    if (lo >= tj_trace_index_count || __atomic_load_n(&tj_trace_index[lo], __ATOMIC_RELAXED) != h)
        abort();
    return lo;
}
static void tj_index_forget(TJHeap *h) {
    if (h->h.index_slot) {
        size_t i = tj_index_position(h);
        __atomic_store_n(&tj_trace_index[i], (TJHeap *)((uintptr_t)h | 1), __ATOMIC_RELAXED);
        h->h.index_slot = 0;
    }
}
static pthread_t tj_gc_owner;
static int tj_gc_initialized, tj_gc_disabled, tj_gc_required;
/* Legacy FIFO token for older generated IR; new task programs use the
 * separately coordinated mutator world below. */
static pthread_mutex_t tj_mutator_gate = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t tj_mutator_ready = PTHREAD_COND_INITIALIZER;
static uint64_t tj_mutator_next, tj_mutator_serving;
/* The old token remains available for previously generated IR. New task
 * programs explicitly opt into a safepoint-coordinated mutator world. */
static int tj_parallel_mode, tj_parallel_trace_enabled;
/* Only the compiler coordinator may enter this proven quiescent region.
 * TLS keeps worker cleanup and all ordinary application reads guarded. */
static _Thread_local int tj_compiler_final_read_region;
static void tj_stats_snapshot(void) {
    if (tj_parallel_mode) {
        tj_heap_bytes = tj_stats_total(0);
        tj_heap_count = tj_stats_total(1);
        tj_gc_allocations = tj_stats_total(2);
    }
}
/* Optional diagnostic timings. Disabled in normal benchmark runs. */
enum {
    TJ_PROF_GATE,
    TJ_PROF_READER,
    TJ_PROF_OBJECT,
    TJ_PROF_SHARD,
    TJ_PROF_GC_WAIT,
    TJ_PROF_GC_SWEEP,
    TJ_PROF_IO,
    TJ_PROF_GC_INDEX,
    TJ_PROF_GC_ROOTS,
    TJ_PROF_GC_MARK,
    TJ_PROF_GC_RECLAIM,
    TJ_PROF_COUNT
};
static const char *tj_profile_names[] = {"runtime_writer_wait",
                                         "runtime_reader_wait",
                                         "object_wait",
                                         "heap_shard_wait",
                                         "gc_barrier_wait",
                                         "gc_collect",
                                         "parked_io",
                                         "gc_index",
                                         "gc_roots",
                                         "gc_mark",
                                         "gc_sweep"};
static _Atomic uint64_t tj_profile_calls[TJ_PROF_COUNT], tj_profile_ns[TJ_PROF_COUNT],
    tj_profile_contended[TJ_PROF_COUNT];
static int tj_profile_enabled;
/* Count actual shared-lock acquisitions at packed access sites. Profile-only;
 * do not change the synchronization or GC protocols. */
enum {
    TJ_PACK_GET,
    TJ_PACK_LEN,
    TJ_PACK_PUSH,
    TJ_PACK_SET,
    TJ_PACK_FILL,
    TJ_PACK_ROW,
    TJ_PACK_COPY,
    TJ_PACK_FIELD,
    TJ_PACK_OPERAND,
    TJ_PACK_RETIRE,
    TJ_PACK_SEAL,
    TJ_PACK_TAKE,
    TJ_PACK_VALIDATE,
    TJ_PACK_SPAN,
    TJ_PACK_REMAP,
    TJ_PACK_INDEX_BLOCK,
    TJ_PACK_DEF_AT,
    TJ_PACK_CFG,
    TJ_PACK_ROOT_GRAPH,
    TJ_PACK_GRAPH_SCAN,
    TJ_PACK_GRAPH_ROOTS,
    TJ_PACK_COUNT
};
#ifndef TJ_DISABLE_PACKED_PROFILE
static const char *tj_packed_profile_names[TJ_PACK_COUNT] = {
    "get",   "len",         "push",   "set",  "fill",       "row",           "copy",
    "field", "operand",     "retire", "seal", "take",       "validate_rows", "span_get",
    "remap", "index_block", "def_at", "cfg",  "root_graph", "graph_scan",    "graph_roots"};
static _Atomic uint64_t tj_packed_calls[TJ_PACK_COUNT], tj_packed_readers[TJ_PACK_COUNT],
    tj_packed_objects[TJ_PACK_COUNT];
static void tj_packed_profile(unsigned op, unsigned objects) {
    if (!tj_profile_enabled)
        return;
    atomic_fetch_add_explicit(&tj_packed_calls[op], 1, memory_order_relaxed);
    if (objects) {
        atomic_fetch_add_explicit(&tj_packed_readers[op], 1, memory_order_relaxed);
        atomic_fetch_add_explicit(&tj_packed_objects[op], objects, memory_order_relaxed);
    }
}

#define TJ_PACK_PROFILE(op, objects)                                                               \
    do {                                                                                           \
        if (tj_profile_enabled)                                                                    \
            tj_packed_profile(op, objects);                                                        \
    } while (0)
#else
#define TJ_PACK_PROFILE(op, objects) ((void)0)
#endif

/* Opt-in exact successful managed allocation requests, attributed to the
 * runtime C allocation call site (not to the generated application's caller).
 * A line may contain several calls; those deliberately share one record.
 * No managed references or dynamic allocation in the profiler itself. */
#define TJ_ALLOC_SITE_LIMIT 32768u
static int tj_alloc_site_enabled;
static struct {
    _Atomic uint64_t requests, bytes;
    _Atomic(const char *) function;
} tj_alloc_sites[TJ_ALLOC_SITE_LIMIT];
static void tj_alloc_site_record(unsigned line, const char *function, size_t bytes) {
    if (!tj_alloc_site_enabled)
        return;
    if (line >= TJ_ALLOC_SITE_LIMIT) {
        line = 0;
        function = "overflow";
    }
    atomic_store_explicit(&tj_alloc_sites[line].function, function, memory_order_relaxed);
    atomic_fetch_add_explicit(&tj_alloc_sites[line].bytes, bytes, memory_order_relaxed);
    atomic_fetch_add_explicit(&tj_alloc_sites[line].requests, 1, memory_order_relaxed);
}
static void tj_alloc_site_report(void) {
    uint64_t requests = 0, bytes = 0;
    for (unsigned i = 0; i < TJ_ALLOC_SITE_LIMIT; ++i) {
        uint64_t count = atomic_load_explicit(&tj_alloc_sites[i].requests, memory_order_relaxed);
        if (!count)
            continue;
        uint64_t payload = atomic_load_explicit(&tj_alloc_sites[i].bytes, memory_order_relaxed);
        const char *function =
            atomic_load_explicit(&tj_alloc_sites[i].function, memory_order_relaxed);
        fprintf(stderr, "TJ alloc site line=%u function=%s requests=%llu bytes=%llu\n", i,
                function ? function : "unknown", (unsigned long long)count,
                (unsigned long long)payload);
        requests += count;
        bytes += payload;
    }
    fprintf(stderr, "TJ alloc site total requests=%llu bytes=%llu\n", (unsigned long long)requests,
            (unsigned long long)bytes);
}

static void tj_profile_contention(unsigned kind) {
    if (tj_profile_enabled)
        atomic_fetch_add_explicit(&tj_profile_contended[kind], 1, memory_order_relaxed);
}
/* Only instrumented runs perform a trylock. Production locking is unchanged. */
static int tj_profile_mutex_lock(pthread_mutex_t *lock) {
    int waited = 0;
    if (tj_profile_enabled) {
        int rc = pthread_mutex_trylock(lock);
        if (!rc)
            return 0;
        if (rc == EBUSY)
            waited = 1;
    }
    if (pthread_mutex_lock(lock))
        abort();
    return waited;
}
static uint64_t tj_profile_start(void);
static void tj_profile_end(unsigned kind, uint64_t start);
static void tj_profile_shard_lock(unsigned shard) {
    uint64_t start = tj_profile_start();
    if (tj_profile_mutex_lock(&tj_heap_shards[shard]))
        tj_profile_contention(TJ_PROF_SHARD);
    tj_profile_end(TJ_PROF_SHARD, start);
}
static int tj_unboxed_arrays = 0; /* opt-in until platform qualification */
static int tj_unboxed_fields = 0; /* experimental scalar struct payloads */
static int tj_compact_values = 1, tj_gc_batch_serial_sweep = 1, tj_object_shared_reads = 1,
           tj_field_hints_enabled = 1;
static _Atomic size_t tj_gc_observed_peak_payload, tj_gc_observed_peak_objects;
static void tj_peak_update(_Atomic size_t *peak, size_t n) {
    size_t old = atomic_load_explicit(peak, memory_order_relaxed);
    while (n > old && !atomic_compare_exchange_weak_explicit(peak, &old, n, memory_order_relaxed,
                                                             memory_order_relaxed)) {
    }
}
static void tj_gc_remember_store(void *base) {
    if (!tj_gc_generational || !base)
        return;
    TJHeap *h = (TJHeap *)base - 1;
    /* A young destination cannot create an old-to-young edge. Do not
     * inspect the incoming value (it may be an unmanaged scalar box). */
    int old = tj_gc_old(h); /* age changes only at a stopped-world boundary */
    if (tj_gc_barrier_elide && !old) {
        if (tj_profile_enabled)
            atomic_fetch_add_explicit(&tj_gc_barrier_skips, 1, memory_order_relaxed);
        return;
    }
    int wrote = 0;
    if (old) {
        /* A clean old pointer buffer must be linked before the edge is stored.
         * The same shard lock serializes explicit free and dirty-list insertion.
         * Collection never runs while this mutator is active. */
        if (!atomic_load_explicit(&h->h.remembered, memory_order_relaxed)) {
            unsigned shard = h->h.shard;
            if (tj_parallel_mode)
                tj_profile_shard_lock(shard);
            if (!atomic_load_explicit(&h->h.remembered, memory_order_relaxed)) {
                tj_gen_remember(h);
                wrote = 1;
            }
            if (tj_parallel_mode)
                pthread_mutex_unlock(&tj_heap_shards[shard]);
        }
    } else {
        atomic_store_explicit(&h->h.remembered, 1, memory_order_relaxed);
        wrote = 1;
    }
    if (tj_profile_enabled)
        atomic_fetch_add_explicit(wrote ? &tj_gc_barrier_writes : &tj_gc_barrier_dirty_skips, 1,
                                  memory_order_relaxed);
}
static uint64_t tj_slice_clock(void);
static uint64_t tj_profile_start(void) {
    return tj_profile_enabled ? tj_slice_clock() : 0;
}
static void tj_profile_end(unsigned kind, uint64_t start) {
    if (start) {
        uint64_t now = tj_slice_clock();
        atomic_fetch_add_explicit(&tj_profile_calls[kind], 1, memory_order_relaxed);
        if (now >= start)
            atomic_fetch_add_explicit(&tj_profile_ns[kind], now - start, memory_order_relaxed);
    }
}
static void tj_gc_extra_report(void);
static void tj_compiler_cache_report(void);
static void tj_profile_report(void) {
    for (unsigned i = 0; i < TJ_PROF_COUNT; i++)
        fprintf(stderr, "TJ profile %s calls=%llu total_ns=%llu contended=%llu\n",
                tj_profile_names[i], (unsigned long long)atomic_load(&tj_profile_calls[i]),
                (unsigned long long)atomic_load(&tj_profile_ns[i]),
                (unsigned long long)atomic_load(&tj_profile_contended[i]));
    fprintf(
        stderr,
        "TJ GC reuse: index_retained=%zu index_new=%zu helpers_created=%zu phase_dispatches=%zu\n",
        atomic_load(&tj_index_reused_total), atomic_load(&tj_index_new_total),
        atomic_load(&tj_gc_helper_creations), atomic_load(&tj_gc_phase_dispatches));
#ifndef TJ_DISABLE_PACKED_PROFILE
    for (unsigned i = 0; i < TJ_PACK_COUNT; ++i)
        fprintf(stderr, "TJ packed profile %s calls=%llu reader_locks=%llu object_locks=%llu\n",
                tj_packed_profile_names[i], (unsigned long long)atomic_load(&tj_packed_calls[i]),
                (unsigned long long)atomic_load(&tj_packed_readers[i]),
                (unsigned long long)atomic_load(&tj_packed_objects[i]));
#endif
    tj_gc_extra_report();
    tj_compiler_cache_report();
    if (tj_gc_generational)
        fprintf(stderr,
                "TJ GC sweep work: minor_objects=%zu major_objects=%zu dirty_barrier_skips=%zu\n",
                atomic_load(&tj_gc_minor_swept), atomic_load(&tj_gc_major_swept),
                atomic_load(&tj_gc_barrier_dirty_skips));
    if (tj_gc_generational)
        fprintf(stderr,
                "TJ GC generations: minor=%zu major=%zu promoted=%zu remembered_scans=%zu "
                "cleaned=%zu barrier_writes=%zu barrier_skips=%zu\n",
                tj_gc_minors, tj_gc_majors, atomic_load(&tj_gc_promoted), tj_gc_remembered_scans,
                atomic_load(&tj_gc_cleaned), atomic_load(&tj_gc_barrier_writes),
                atomic_load(&tj_gc_barrier_skips));
    fprintf(stderr, "TJ GC allocations: requests=%zu requested_payload_bytes=%zu\n",
            tj_parallel_mode ? tj_stats_total(2) : atomic_load(&tj_gc_allocations),
            tj_stats_total(3));
}
static void tj_gc_extra_report(void) {
    fprintf(stderr,
            "TJ GC memory: observed_peak_payload_bytes=%zu observed_peak_objects=%zu "
            "compiler_min_bytes=%zu compact_values=%d\n",
            atomic_load(&tj_gc_observed_peak_payload), atomic_load(&tj_gc_observed_peak_objects),
            tj_gc_min, tj_compact_values);
    if (tj_gc_generational)
        fprintf(stderr,
                "TJ GC policy: header_bytes=%zu nursery=%zu promotion_age=%u changes=%zu "
                "pressure_majors=%zu major_hint_refresh=%zu static_barrier_skips=%zu\n",
                sizeof(TJHeap), tj_gc_nursery, tj_gc_promotion_age, tj_gc_policy_changes,
                tj_gc_pressure_majors, tj_gc_major_hint_refresh,
                atomic_load(&tj_gc_static_barrier_skips));
    if (tj_gc_generational)
        fprintf(stderr,
                "TJ GC nursery survival: young_before=%zu survived=%zu retained_young=%zu "
                "grows=%zu shrinks=%zu min=%zu max=%zu\n",
                tj_gc_policy_young_before, tj_gc_policy_survived, tj_gc_policy_retained,
                tj_gc_policy_grows, tj_gc_policy_shrinks, tj_gc_nursery_min, tj_gc_nursery_max);
    fprintf(stderr,
            "TJ GC optimization: index_rebuilds=%zu local_scans=%zu shared_batches=%zu "
            "precise_scans=%zu ref_batches=%zu tune_samples=%zu\n",
            atomic_load(&tj_index_rebuilds), atomic_load(&tj_mark_local_scans),
            atomic_load(&tj_mark_shared_batches), atomic_load(&tj_precise_scans),
            atomic_load(&tj_ref_batches), atomic_load(&tj_tune_samples));
}
static pthread_mutex_t tj_world_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t tj_world_changed = PTHREAD_COND_INITIALIZER;
static pthread_mutex_t tj_heap_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t tj_object_lock = PTHREAD_MUTEX_INITIALIZER;
/* Legacy/global helpers take the writer side; certified single-object
 * helpers take the reader side and an exact object lock. Distinct objects
 * can operate concurrently, including capacity growth. */
/* Writer-preferred distributed reader gate. Sequential consistency is
 * required for the increment/recheck versus writer flag protocol. A
 * writer owns tj_object_lock before closing the gate. */
typedef struct {
    _Alignas(64) _Atomic unsigned count;
} TJReaderSlot;
static TJReaderSlot tj_readers[TJ_HEAP_SHARDS];
static _Atomic unsigned tj_writer;
static void tj_reader_enter(void) {
    TJReaderSlot *slot = &tj_readers[tj_heap_shard];
    int waited = 0;
    for (;;) {
        while (atomic_load(&tj_writer)) {
            waited = 1;
            sched_yield();
        }
        atomic_fetch_add(&slot->count, 1);
        if (!atomic_load(&tj_writer)) {
            if (waited)
                tj_profile_contention(TJ_PROF_READER);
            return;
        }
        waited = 1;
        atomic_fetch_sub(&slot->count, 1);
    }
}
static void tj_reader_leave(void) {
    atomic_fetch_sub(&tj_readers[tj_heap_shard].count, 1);
}
static int tj_writer_enter(void) {
    atomic_store(&tj_writer, 1);
    int waited = 0;
    for (unsigned i = 0; i < TJ_HEAP_SHARDS; i++)
        while (atomic_load(&tj_readers[i].count)) {
            waited = 1;
            sched_yield();
        }
    return waited;
}
static void tj_writer_leave(void) {
    atomic_store(&tj_writer, 0);
}
/* Exact object locks live in the non-moving allocation header. The world
 * reader lock still excludes legacy helpers that traverse multiple objects. */
static _Atomic unsigned tj_object_active, tj_object_peak;
static _Atomic unsigned char tj_null_object_busy;
/* A mutable value stays private until publication through a task, channel,
 * or shared container. Published values never become private again. */
static uint64_t tj_object_owner(const void *p) {
    return p ? atomic_load_explicit(&((TJHeap *)p - 1)->h.owner, memory_order_acquire) : 0;
}
static int tj_object_private(const void *p) {
    return tj_ownership_enabled && tj_owner_id && tj_object_owner(p) == tj_owner_id;
}
static _Atomic unsigned char *tj_object_busy(const void *p) {
    return p ? &((TJHeap *)p - 1)->h.object_busy : &tj_null_object_busy;
}
/* One-byte writer-preferred object lock. Bit 7 reserves the writer;
 * the other seven bits count concurrent readers (saturation waits).
 * Once a writer reserves the lock, no new reader can enter. */
#define TJ_OBJECT_WRITER 128u
static void tj_object_acquire(const void *p) {
    uint64_t started = tj_profile_start();
    _Atomic unsigned char *busy = tj_object_busy(p);
    unsigned char current = atomic_load_explicit(busy, memory_order_relaxed);
    int waited = 0;
    for (;;) {
        if (!(current & TJ_OBJECT_WRITER) &&
            atomic_compare_exchange_weak_explicit(busy, &current,
                                                  (unsigned char)(current | TJ_OBJECT_WRITER),
                                                  memory_order_acquire, memory_order_relaxed))
            break;
        waited = 1;
        sched_yield();
        current = atomic_load_explicit(busy, memory_order_relaxed);
    }
    while (atomic_load_explicit(busy, memory_order_acquire) != TJ_OBJECT_WRITER) {
        waited = 1;
        sched_yield();
    }
    if (waited)
        tj_profile_contention(TJ_PROF_OBJECT);
    tj_profile_end(TJ_PROF_OBJECT, started);
}
static void tj_object_release(const void *p) {
    atomic_store_explicit(tj_object_busy(p), 0, memory_order_release);
}
static void tj_object_read_acquire(const void *p) {
    if (!tj_object_shared_reads) {
        tj_object_acquire(p);
        return;
    }
    uint64_t started = tj_profile_start();
    _Atomic unsigned char *busy = tj_object_busy(p);
    unsigned char current = atomic_load_explicit(busy, memory_order_relaxed);
    int waited = 0;
    for (;;) {
        if (current < TJ_OBJECT_WRITER - 1 &&
            atomic_compare_exchange_weak_explicit(busy, &current, (unsigned char)(current + 1),
                                                  memory_order_acquire, memory_order_relaxed))
            break;
        waited = 1;
        sched_yield();
        current = atomic_load_explicit(busy, memory_order_relaxed);
    }
    if (waited)
        tj_profile_contention(TJ_PROF_OBJECT);
    tj_profile_end(TJ_PROF_OBJECT, started);
}
static void tj_object_read_release(const void *p) {
    if (!tj_object_shared_reads) {
        tj_object_release(p);
        return;
    }
    /* The final reader synchronizes the reserving writer. acq_rel chains
     * readers so that the writer observes every preceding read-side action. */
    atomic_fetch_sub_explicit(tj_object_busy(p), 1, memory_order_acq_rel);
}
static _Atomic unsigned tj_private_fast_reported, tj_shared_publish_reported;
static void tj_object_trace_enter(int private) {
    if (tj_parallel_trace_enabled) {
        unsigned n = atomic_fetch_add(&tj_object_active, 1) + 1,
                 peak = atomic_load(&tj_object_peak);
        while (n > peak && !atomic_compare_exchange_weak(&tj_object_peak, &peak, n)) {
        }
        if (n > peak)
            fprintf(stderr, "TJ object regions active=%u\n", n);
        if (private && !atomic_exchange(&tj_private_fast_reported, 1))
            fprintf(stderr, "TJ private object fast path active\n");
    }
}
static void tj_object_trace_leave(void) {
    if (tj_parallel_trace_enabled)
        atomic_fetch_sub(&tj_object_active, 1);
}
static void tj_object_enter(const void *p) {
    int private = tj_object_private(p);
    if (!private) {
        uint64_t started = tj_profile_start();
        tj_reader_enter();
        tj_profile_end(TJ_PROF_READER, started);
        tj_object_acquire(p);
    }
    tj_object_trace_enter(private);
}
static void tj_object_leave(const void *p) {
    tj_object_trace_leave();
    if (!tj_object_private(p)) {
        tj_object_release(p);
        tj_reader_leave();
    }
}
static void tj_object_read_enter(const void *p) {
    if (tj_compiler_final_read_region)
        return;
    int private = tj_object_private(p);
    if (!private) {
        uint64_t started = tj_profile_start();
        tj_reader_enter();
        tj_profile_end(TJ_PROF_READER, started);
        tj_object_read_acquire(p);
    }
    tj_object_trace_enter(private);
}
static void tj_object_read_leave(const void *p) {
    if (tj_compiler_final_read_region)
        return;
    tj_object_trace_leave();
    if (!tj_object_private(p)) {
        tj_object_read_release(p);
        tj_reader_leave();
    }
}

/* Lock pairs in total address order and collapse aliases, so opposing
 * buffer copies and self-extension cannot deadlock. Acquire the world
 * reader gate once; recursive acquisition can starve a waiting writer. */
static void tj_object_pair_enter(const void *a, const void *b) {
    if ((uintptr_t)a > (uintptr_t)b) {
        const void *t = a;
        a = b;
        b = t;
    }
    int pa = tj_object_private(a), pb = tj_object_private(b);
    if (!pa || !pb) {
        uint64_t started = tj_profile_start();
        tj_reader_enter();
        tj_profile_end(TJ_PROF_READER, started);
        if (!pa)
            tj_object_acquire(a);
        if (a != b && !pb)
            tj_object_acquire(b);
    }
    tj_object_trace_enter(pa && pb);
}
static void tj_object_pair_leave(const void *a, const void *b) {
    if ((uintptr_t)a > (uintptr_t)b) {
        const void *t = a;
        a = b;
        b = t;
    }
    int pa = tj_object_private(a), pb = tj_object_private(b);
    tj_object_trace_leave();
    if (!pa || !pb) {
        if (a != b && !pb)
            tj_object_release(b);
        if (!pa)
            tj_object_release(a);
        tj_reader_leave();
    }
}
static _Atomic int tj_gc_requested, tj_gc_due;
static unsigned tj_active_mutators, tj_active_peak, tj_multi_gc_reported;
static _Atomic unsigned tj_allocating, tj_allocating_peak;
void tj_parallel_enable(void) {
    if (tj_gc_initialized)
        abort();
    tj_parallel_mode = 1;
    const char *ownership = getenv("TJ_DISABLE_OWNERSHIP");
    tj_ownership_enabled = !ownership || strcmp(ownership, "1");
    const char *slab = getenv("TJ_DISABLE_TLAB");
    tj_slab_enabled = !slab || strcmp(slab, "1");
    const char *trace = getenv("TJ_PARALLEL_TRACE");
    tj_parallel_trace_enabled = trace && !strcmp(trace, "1");
    const char *profile = getenv("TJ_RUNTIME_PROFILE");
    tj_profile_enabled = profile && !strcmp(profile, "1");
    if (tj_profile_enabled)
        atexit(tj_profile_report);
}
void tj_rt_lock(void) {
    if (tj_parallel_mode) {
        uint64_t started = tj_profile_start();
        int waited = tj_profile_mutex_lock(&tj_object_lock);
        int reader_wait = tj_writer_enter();
        if (waited || reader_wait)
            tj_profile_contention(TJ_PROF_GATE);
        tj_profile_end(TJ_PROF_GATE, started);
    }
}
void tj_rt_unlock(void) {
    if (tj_parallel_mode) {
        tj_writer_leave();
        pthread_mutex_unlock(&tj_object_lock);
    }
}

static void tj_mutator_acquire(void) {
    pthread_mutex_lock(&tj_mutator_gate);
    uint64_t ticket = tj_mutator_next++;
    while (ticket != tj_mutator_serving)
        pthread_cond_wait(&tj_mutator_ready, &tj_mutator_gate);
    pthread_mutex_unlock(&tj_mutator_gate);
}
static void tj_mutator_release(void) {
    pthread_mutex_lock(&tj_mutator_gate);
    tj_mutator_serving++;
    pthread_cond_broadcast(&tj_mutator_ready);
    pthread_mutex_unlock(&tj_mutator_gate);
}
#define TJ_LEGACY_TASK_LIMIT 64
#define TJ_TASK_LIMIT 4096
#define TJ_POOL_LIMIT 64
/* Native stack switching is intentionally opt-in during this preview. */
#ifndef __has_feature
#define __has_feature(x) 0
#endif
#if defined(__SANITIZE_ADDRESS__) || __has_feature(address_sanitizer)
#define TJ_ASAN 1
#include <sanitizer/common_interface_defs.h>
#else
#define TJ_ASAN 0
#endif
#if defined(__SANITIZE_THREAD__) || __has_feature(thread_sanitizer)
#define TJ_TSAN 1
#include <sanitizer/tsan_interface.h>
#else
#define TJ_TSAN 0
#endif
#if defined(__CET__) || defined(__CYGWIN__)
#define TJ_FIBER_SUPPORTED 0
#elif defined(__x86_64__) || (defined(__aarch64__) && !defined(__arm64e__))
#define TJ_FIBER_SUPPORTED 1
#else
#define TJ_FIBER_SUPPORTED 0
#endif
static int tj_fibers_enabled, tj_fiber_migration;
typedef struct TJFiber TJFiber;
typedef struct TJTask {
    pthread_t thread;
    void *fn, *arg, *result, *error;
    struct TJTask *waiting_on;
    TJFiber *fiber;
    uint64_t id;
    int abi, used, done, claimed;
    _Atomic int cancelled;
} TJTask;
static TJTask tj_tasks[TJ_TASK_LIMIT];
static size_t tj_tasks_running, tj_task_slots;
static uint64_t tj_task_next_id = 1;
/* Elastic reusable workers: a blocking callback retains its C stack; grow
 * when no idle worker can service queued work. The task limit bounds growth. */
static pthread_mutex_t tj_pool_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t tj_pool_ready = PTHREAD_COND_INITIALIZER;
static pthread_cond_t tj_task_completed = PTHREAD_COND_INITIALIZER;
typedef struct {
    pthread_mutex_t lock;
    TJTask *items[TJ_TASK_LIMIT];
    unsigned head, count;
} TJTaskQueue;
static TJTaskQueue tj_pool_queues[TJ_POOL_LIMIT];
static _Atomic unsigned tj_pool_count, tj_pool_workers;
static unsigned tj_pool_idle, tj_pool_next;
static pthread_t tj_pool_threads[TJ_POOL_LIMIT];
static int tj_pool_stop; /* protected by tj_pool_lock */
static _Thread_local int tj_pool_worker_index = -1;
static unsigned tj_pool_initial = 1;
static _Atomic unsigned long tj_pool_steals;
/* Reactor wake pipes are owned by the native worker and exposed only
 * while it is sleeping outside the scheduler lock. All accesses to the
 * following arrays are protected by tj_pool_lock. */
static int tj_io_native, tj_io_trace;
static _Atomic uint64_t tj_io_fd_epoch;
static void tj_io_fd_changed(void) {
    atomic_fetch_add_explicit(&tj_io_fd_epoch, 1, memory_order_release);
}
static int tj_reactor_waiting[TJ_POOL_LIMIT], tj_reactor_wake_fd[TJ_POOL_LIMIT];
/* Used by tests and by fiber builds only; silence builds without them. */
#define TJ_MAYBE_UNUSED __attribute__((unused))
static _Atomic unsigned tj_io_native_reported TJ_MAYBE_UNUSED;
static _Atomic unsigned tj_io_fallback_reported TJ_MAYBE_UNUSED;
static void tj_pool_notify_locked(int all) {
    if (all)
        pthread_cond_broadcast(&tj_pool_ready);
    else
        pthread_cond_signal(&tj_pool_ready);
    if (tj_io_native) {
        int saved = errno;
        char byte = 1;
        for (unsigned i = 0; i < tj_pool_workers; i++)
            if (tj_reactor_waiting[i]) {
                ssize_t n;
                do {
                    n = write(tj_reactor_wake_fd[i], &byte, 1);
                } while (n < 0 && errno == EINTR);
                /* EAGAIN means a wake notification is already queued. */
            }
        errno = saved;
    }
}
static _Atomic uint64_t tj_fiber_epoch;
static _Thread_local TJFiber *tj_running_fiber;
static void tj_fiber_wake(void);
static int tj_fiber_poll(int fd, int timeout);
static int tj_fiber_poll_many(struct pollfd *fds, nfds_t n, int timeout);
static void tj_fiber_suspend_locked(int ready);
typedef struct TJBlockingJob {
    struct TJBlockingJob *next;
    void (*run)(void *);
    void *arg;
    _Atomic int done;
    int error;
} TJBlockingJob;
static void tj_fiber_wait_blocking(TJBlockingJob *job);

static _Thread_local TJTask *tj_current_task;
static int tj_task_is_cancelled(void) {
    return tj_current_task &&
           atomic_load_explicit(&tj_current_task->cancelled, memory_order_acquire);
}
#define TJ_NET_JOBS 16
static pthread_mutex_t tj_net_lock = PTHREAD_MUTEX_INITIALIZER;
static void *tj_net_roots[TJ_NET_JOBS][3];
typedef struct TJGCFrame {
    struct TJGCFrame *prev;
    void **roots;
    size_t count;
} TJGCFrame;
struct TJSync;
/* A mutator-local cache follows a suspended fiber, not its OS thread.
 * All cached values are immutable, and the stopped-world root pass traces
 * these bounded tables. No lock or cross-worker cache publication. */
#define TJ_COMPILER_LOCAL_INT_CACHE 4096u
#define TJ_COMPILER_LOCAL_TEXT_CACHE 4096u
typedef struct {
    struct V *ints[TJ_COMPILER_LOCAL_INT_CACHE];
    struct V *texts[TJ_COMPILER_LOCAL_TEXT_CACHE];
} TJCompilerLocalCache;
typedef struct TJMutator {
    struct TJMutator *next;
    struct TJSync *owned_mutexes;
    TJCompilerLocalCache *compiler_cache;
    TJGCFrame *frames;
    void *error;
    size_t polls;
    uint64_t slice_started_ns, owner_id;
    int worker, scalar_active, scalar_parked, active, compiler_ir_region;
} TJMutator;
/* Check the clock only every 64 safepoints. Time-based slices avoid
 * bouncing the execution token thousands of times per millisecond while
 * maintaining bounded cooperative fairness for generated loops. */
static uint64_t tj_slice_clock(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0)
        return 0;
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}
/* Explicit, generation-safe synchronization handles. Channel slots are
 * GC roots until a receive or a close/destroy removes them. */
#define TJ_SYNC_BUCKETS 256
#define TJ_CHANNEL_LIMIT 4096
enum { TJ_MUTEX = 1, TJ_ATOMIC = 2, TJ_CHANNEL = 3 };
typedef struct TJSync {
    struct TJSync *next, *owned_next, **owned_link;
    uint64_t id;
    int kind, closed, poisoned;
    size_t waiters, receivers, cap, head, count;
    TJMutator *owner;
    _Atomic int64_t value;
    void **items;
    uint64_t sent, received;
} TJSync;
static TJSync *tj_sync[TJ_SYNC_BUCKETS];
static pthread_mutex_t tj_sync_locks[TJ_SYNC_BUCKETS];
static size_t tj_sync_bucket(uint64_t id) {
    return (size_t)(id % TJ_SYNC_BUCKETS);
}
static _Atomic uint64_t tj_sync_next = (UINT64_C(1) << 40) + 1;
static pthread_cond_t tj_sync_changed = PTHREAD_COND_INITIALIZER;
static TJMutator *tj_mutators;
static TJMutator tj_main_mutator;
static _Thread_local TJMutator *tj_current_mutator;
#define tj_gc_frames (tj_current_mutator->frames)
#define tj_gc_error_root (tj_current_mutator->error)
/* Active mutators may use the heap. Parked mutators have stable root
 * frames and cannot touch the heap until the collector releases the world. */
static void tj_active_add(TJMutator *m) {
    if (m->active)
        abort();
    m->active = 1;
    if (++tj_active_mutators > tj_active_peak) {
        tj_active_peak = tj_active_mutators;
        const char *trace = getenv("TJ_PARALLEL_TRACE");
        if (trace && !strcmp(trace, "1"))
            fprintf(stderr, "TJ managed mutators active=%u\n", tj_active_peak);
    }
}
static void tj_active_remove(TJMutator *m) {
    tj_heap_publish();
    if (!m->active || !tj_active_mutators)
        abort();
    m->active = 0;
    --tj_active_mutators;
    pthread_cond_broadcast(&tj_world_changed);
}
static void tj_world_park(void) {
    pthread_mutex_lock(&tj_world_lock);
    tj_active_remove(tj_current_mutator);
    pthread_mutex_unlock(&tj_world_lock);
}
static void tj_world_resume(void) {
    pthread_mutex_lock(&tj_world_lock);
    while (tj_gc_requested)
        pthread_cond_wait(&tj_world_changed, &tj_world_lock);
    tj_active_add(tj_current_mutator);
    pthread_mutex_unlock(&tj_world_lock);
}
static void tj_mutator_register(TJMutator *m, int worker) {
    memset(m, 0, sizeof(*m));
    m->worker = worker;
    m->owner_id = tj_parallel_mode ? tj_new_owner() : 0;
    tj_owner_id = m->owner_id;
    tj_heap_shard = tj_parallel_mode
                        ? atomic_fetch_add_explicit(&tj_heap_next_shard, 1, memory_order_relaxed) %
                              TJ_HEAP_SHARDS
                        : 0;
    if (tj_parallel_mode) {
        pthread_mutex_lock(&tj_world_lock);
        while (tj_gc_requested)
            pthread_cond_wait(&tj_world_changed, &tj_world_lock);
    }
    m->next = tj_mutators;
    tj_mutators = m;
    tj_current_mutator = m;
    if (tj_parallel_mode) {
        tj_active_add(m);
        pthread_mutex_unlock(&tj_world_lock);
    }
}
static void tj_mutator_unregister(TJMutator *m) {
    if (m->frames) {
        fputs("TJ: thread exited with GC frames\n", stderr);
        abort();
    }
    tj_heap_publish();
    tj_slab_retire();
    if (tj_profile_enabled) {
        tj_stats_snapshot();
        tj_peak_update(&tj_gc_observed_peak_payload, tj_heap_bytes);
        tj_peak_update(&tj_gc_observed_peak_objects, tj_heap_count);
    }
    if (tj_parallel_mode)
        pthread_mutex_lock(&tj_world_lock);
    TJMutator **p = &tj_mutators;
    while (*p && *p != m)
        p = &(*p)->next;
    if (*p != m)
        abort();
    *p = m->next;
    tj_libc_free(m->compiler_cache);
    m->compiler_cache = NULL;
    tj_current_mutator = NULL;
    tj_owner_id = 0;
    if (tj_parallel_mode) {
        tj_active_remove(m);
        pthread_mutex_unlock(&tj_world_lock);
    }
}
static size_t tj_gc_env_size(const char *name, size_t fallback) {
    const char *s = getenv(name);
    if (!s || !*s)
        return fallback;
    char *end = NULL;
    errno = 0;
    unsigned long long n = strtoull(s, &end, 10);
    if (errno || end == s || *end || *s == '-' || n > SIZE_MAX)
        return fallback;
    return (size_t)n;
}
/* R10 automatic admission is opt-in through WORKERS=auto. A legacy
 * policy switch permits exact comparison without changing fixed counts. */
enum {
    TJ_AUTO_BUDGET_MIB = 768,
    TJ_LEGACY_BUDGET_MIB = 512,
    TJ_AUTO_LANE_MIB = 64,
    TJ_LEGACY_LANE_MIB = 128,
    TJ_COORDINATOR_MIB = 128,
    TJ_AUTO_FUNCTION_THRESHOLD = 256,
    TJ_LEGACY_FUNCTION_THRESHOLD = 8,
    TJ_AUTO_WORKER_LIMIT = 6,
    TJ_LEGACY_WORKER_LIMIT = 8
};
static int tj_compiler_workload_auto(void) {
    const char *setting = getenv("TJ_COMPILER_WORKERS");
    return setting && !strcmp(setting, "auto") && tj_gc_env_size("TJ_COMPILER_R10_AUTO", 1);
}
static size_t tj_compiler_memory_budget(void) {
    return tj_gc_env_size("TJ_COMPILER_MEMORY_BUDGET_MB",
                          tj_compiler_workload_auto() ? TJ_AUTO_BUDGET_MIB : TJ_LEGACY_BUDGET_MIB);
}
static size_t tj_compiler_initial_lane_reserve(void) {
    return tj_compiler_workload_auto() ? TJ_AUTO_LANE_MIB : TJ_LEGACY_LANE_MIB;
}
static int tj_compiler_enough_functions(long long functions) {
    return functions >= (tj_compiler_workload_auto() ? TJ_AUTO_FUNCTION_THRESHOLD
                                                     : TJ_LEGACY_FUNCTION_THRESHOLD);
}
static unsigned tj_compiler_worker_limit(void) {
    const char *setting = getenv("TJ_COMPILER_WORKERS");
    if (!setting || !*setting || !strcmp(setting, "1"))
        return 1;
    long cpus = sysconf(_SC_NPROCESSORS_ONLN);
#ifdef __linux__
    cpu_set_t available;
    if (!sched_getaffinity(0, sizeof(available), &available)) {
        int n = CPU_COUNT(&available);
        if (n > 0)
            cpus = n;
    }
#endif
    unsigned max =
        cpus > 1 ? (cpus > TJ_LEGACY_WORKER_LIMIT ? TJ_LEGACY_WORKER_LIMIT : (unsigned)cpus) : 1;
    if (tj_compiler_workload_auto() && max > TJ_AUTO_WORKER_LIMIT)
        max = TJ_AUTO_WORKER_LIMIT;
    size_t wanted = !strcmp(setting, "auto") ? max : tj_gc_env_size("TJ_COMPILER_WORKERS", 1);
    size_t budget = tj_compiler_memory_budget();
    /* Admission estimate, not a process RSS limit: reserve 128 MiB for
     * module data and a measured-policy initial estimate per lane. */
    size_t allowed = budget > TJ_COORDINATOR_MIB
                         ? (budget - TJ_COORDINATOR_MIB) / tj_compiler_initial_lane_reserve()
                         : 1;
    if (allowed < 1)
        allowed = 1;
    if (wanted > allowed)
        wanted = allowed;
    if (wanted > max)
        wanted = max;
    return wanted > 1 ? (unsigned)wanted : 1;
}
/* The compiler starts serially: parsing and ordered planning do not need
 * a task pool. Activate only at its render barrier, after measuring the
 * actual frontend footprint. This hook is emitted only for the compiler. */
static unsigned tj_compiler_requested_workers = 1;
static unsigned tj_compiler_dispatch_workers = 1;
static unsigned tj_compiler_headroom_waves;
static size_t tj_compiler_wave_peak, tj_compiler_wave_reserve = 64;
static int tj_compiler_process;
static int tj_compiler_alloc_trace, tj_compiler_function_trace;
#ifdef TJ_COMPILER_VALUE_CACHE_BUILD
static int tj_compiler_cache_enabled;
#else
#define tj_compiler_cache_enabled 0
#endif
static int tj_compiler_policy;
static int tj_compiler_r4_cache, tj_compiler_r5_inline, tj_compiler_r5_fast, tj_compiler_r6_vectors;
static int tj_compiler_r7_local_cache;
static TJCompilerLocalCache *tj_compiler_get_local_cache(void) {
    if (!tj_compiler_r7_local_cache || !tj_parallel_mode || !tj_current_mutator)
        return NULL;
    TJCompilerLocalCache *cache = tj_current_mutator->compiler_cache;
    if (!cache) {
        cache = tj_libc_calloc(1, sizeof(*cache));
        tj_current_mutator->compiler_cache = cache;
    }
    return cache;
}
/* Opt-in compiler-only allocation epochs and serial-front-end sharding. */
static int tj_compiler_ir_arenas, tj_compiler_r7_lane_slabs, tj_compiler_r8_retire_slabs;
static int tj_compiler_arenas, tj_compiler_parallel_sweep, tj_gc_sweep_adaptive,
    tj_compiler_epoch_collect, tj_compiler_arena_split, tj_compiler_arena_phase_id = -1;
static size_t tj_gc_sweep_min = 32768;
static int tj_compiler_function_slab(void) {
    return tj_current_mutator &&
           ((tj_compiler_ir_arenas && tj_current_mutator->compiler_ir_region) ||
            (tj_compiler_r7_lane_slabs && tj_current_mutator->worker));
}

void tj_compiler_parallel_enable(void) {
    tj_compiler_process = 1;
    tj_compiler_function_trace = tj_gc_env_size("TJ_COMPILER_FUNCTION_ALLOC_TRACE", 0) == 1;
    tj_compiler_alloc_trace =
        tj_compiler_function_trace || tj_gc_env_size("TJ_COMPILER_ALLOC_TRACE", 0) == 1;
#ifdef TJ_COMPILER_VALUE_CACHE_BUILD
    tj_compiler_cache_enabled = tj_gc_env_size("TJ_COMPILER_VALUE_CACHE", 1) != 0;
#endif
    tj_compiler_r4_cache =
        tj_compiler_cache_enabled && tj_gc_env_size("TJ_COMPILER_R4_CACHE", 1) != 0;
    tj_compiler_r5_inline =
        tj_compiler_cache_enabled && tj_gc_env_size("TJ_COMPILER_R5_INLINE", 1) != 0;
    tj_compiler_r5_fast =
        tj_compiler_cache_enabled && tj_gc_env_size("TJ_COMPILER_R5_FAST", 1) != 0;
    tj_compiler_r6_vectors =
        tj_compiler_cache_enabled && tj_gc_env_size("TJ_COMPILER_R6_VECTORS", 1) != 0;
    tj_compiler_r7_local_cache =
        tj_compiler_cache_enabled && tj_gc_env_size("TJ_COMPILER_R7_LOCAL_CACHE", 1) != 0;
    tj_compiler_arenas = tj_gc_env_size("TJ_COMPILER_ARENAS", 0) != 0;
    tj_compiler_ir_arenas = tj_gc_env_size("TJ_COMPILER_IR_ARENAS", 0) != 0;
    /* Lane-owned physical slabs are opt-in. Fiber suspension and worker exit
     * retire the allocator reference; published live objects pin the slab. */
    tj_compiler_r7_lane_slabs = tj_gc_env_size("TJ_COMPILER_R7_LANE_SLABS", 0) != 0;
    tj_compiler_r8_retire_slabs = tj_gc_env_size("TJ_COMPILER_R8_RETIRE_SLABS", 0) != 0;
    const char *no_slab = getenv("TJ_DISABLE_TLAB");
    if (no_slab && !strcmp(no_slab, "1"))
        tj_compiler_ir_arenas = tj_compiler_r7_lane_slabs = 0;
    const char *sweep = getenv("TJ_COMPILER_PARALLEL_SWEEP");
    tj_compiler_parallel_sweep =
        sweep && (!strcmp(sweep, "auto") || tj_gc_env_size("TJ_COMPILER_PARALLEL_SWEEP", 0) != 0);
    tj_gc_sweep_adaptive = sweep && !strcmp(sweep, "auto");
    tj_compiler_epoch_collect = tj_gc_env_size("TJ_COMPILER_EPOCH_COLLECT", 0) != 0;
    tj_compiler_arena_split = tj_gc_env_size("TJ_COMPILER_ARENA_SPLIT", 1) != 0;
    if (tj_compiler_arenas || tj_compiler_ir_arenas || tj_compiler_r7_lane_slabs) {
        size_t mb = tj_gc_env_size("TJ_COMPILER_ARENA_LIMIT_MB", 64);
        if (mb > SIZE_MAX / (1024u * 1024u))
            mb = SIZE_MAX / (1024u * 1024u);
        tj_slab_limit = mb * 1024u * 1024u;
    }
    if (tj_compiler_arenas || tj_compiler_ir_arenas || tj_compiler_r7_lane_slabs) {
        size_t kb = tj_gc_env_size("TJ_COMPILER_ARENA_KIB", 8);
        if (kb < 4)
            kb = 4;
        if (kb > 32)
            kb = 32;
        tj_slab_capacity = kb * 1024;
    }

    tj_compiler_policy = tj_gc_env_size("TJ_COMPILER_ADAPTIVE_GC", 0) != 0;
    tj_compiler_requested_workers = tj_compiler_worker_limit();
    if (setenv("TJ_COMPILER_EFFECTIVE_WORKERS", "1", 1))
        abort();
    if (tj_compiler_requested_workers > 1 && !getenv("TJ_GC_WORKERS") &&
        setenv("TJ_GC_WORKERS", (tj_compiler_policy || tj_compiler_parallel_sweep) ? "auto" : "1",
               0))
        abort();
    if (tj_compiler_policy) {
        if (!getenv("TJ_GC_MODE") && setenv("TJ_GC_MODE", "generational", 0))
            abort();
        if (!getenv("TJ_GC_NURSERY_BYTES") && setenv("TJ_GC_NURSERY_BYTES", "33554432", 0))
            abort();
        if (!getenv("TJ_GC_NURSERY_ADAPTIVE") && setenv("TJ_GC_NURSERY_ADAPTIVE", "1", 0))
            abort();
        if (!getenv("TJ_GC_ADAPTIVE") && setenv("TJ_GC_ADAPTIVE", "1", 0))
            abort();
    }
}
static size_t tj_compiler_peak_mib(void) {
    struct rusage usage;
    if (getrusage(RUSAGE_SELF, &usage) || usage.ru_maxrss < 0)
        return 0;
    size_t rss = (size_t)usage.ru_maxrss;
#ifdef __APPLE__
    return rss / (1024u * 1024u) + (rss % (1024u * 1024u) != 0);
#else
    return rss / 1024u + (rss % 1024u != 0);
#endif
}
/* Current resident footprint, with peak RSS fallback on unsupported hosts.
 * Only sampled by the main compiler task after joining a complete wave. */
static size_t tj_compiler_resident_mib(void) {
#ifdef __APPLE__
    mach_task_basic_info_data_t info;
    mach_msg_type_number_t count = MACH_TASK_BASIC_INFO_COUNT;
    if (task_info(mach_task_self(), MACH_TASK_BASIC_INFO, (task_info_t)&info, &count) ==
        KERN_SUCCESS)
        return (size_t)(info.resident_size / (1024u * 1024u) +
                        (info.resident_size % (1024u * 1024u) != 0));
#elif defined(__linux__)
    FILE *f = fopen("/proc/self/statm", "r");
    unsigned long total = 0, resident = 0;
    if (f) {
        int got = fscanf(f, "%lu %lu", &total, &resident);
        fclose(f);
        long page = sysconf(_SC_PAGESIZE);
        if (got == 2 && page > 0 && resident <= SIZE_MAX / (size_t)page) {
            size_t bytes = resident * (size_t)page;
            return bytes / (1024u * 1024u) + (bytes % (1024u * 1024u) != 0);
        }
    }
#endif
    return tj_compiler_peak_mib();
}
/* Budget accounting is in MiB; subtract before multiplying to avoid overflow. */
static unsigned tj_compiler_dispatch_limit_reserved(unsigned previous, size_t budget,
                                                    size_t resident, size_t per_lane) {
    if (per_lane < 64)
        per_lane = 64;
    size_t allowed =
        budget > resident && budget - resident > 64 ? (budget - resident - 64) / per_lane : 0;
    if (allowed < 1)
        allowed = 1;
    return allowed < previous ? (unsigned)allowed : previous;
}
static TJ_MAYBE_UNUSED unsigned tj_compiler_dispatch_limit(unsigned previous, size_t budget,
                                                           size_t resident) {
    return tj_compiler_dispatch_limit_reserved(previous, budget, resident, 64);
}
/* Learn a conservative peak-growth reserve, not a hard memory limit. Peak
 * high-water growth is attributed to the completed wave, with no downward
 * adjustment during the invocation. A single large job may still exceed it. */
static size_t tj_compiler_observe_wave(size_t reserve, size_t last_peak, size_t peak,
                                       unsigned width) {
    if (reserve < 64)
        reserve = 64;
    if (peak <= last_peak || !width)
        return reserve;
    size_t delta = peak - last_peak;
    size_t observed = delta / width + (delta % width != 0);
    return observed > reserve ? observed : reserve;
}
static unsigned tj_compiler_adapt_dispatch_reserved(unsigned previous, unsigned ceiling,
                                                    size_t budget, size_t rss, size_t reserve,
                                                    unsigned *headroom) {
    if (reserve < 64)
        reserve = 64;
    unsigned lower = tj_compiler_dispatch_limit_reserved(previous, budget, rss, reserve);
    if (lower < previous) {
        *headroom = 0;
        return lower;
    }
    if (previous >= ceiling || rss >= budget || budget - rss <= 128 ||
        (budget - rss - 128) / reserve < (size_t)previous + 1) {
        *headroom = 0;
        return previous;
    }
    if (++*headroom < 2)
        return previous;
    *headroom = 0;
    return previous + 1;
}
static TJ_MAYBE_UNUSED unsigned tj_compiler_adapt_dispatch(unsigned previous, unsigned ceiling,
                                                           size_t budget, size_t rss,
                                                           unsigned *headroom) {
    return tj_compiler_adapt_dispatch_reserved(previous, ceiling, budget, rss, 64, headroom);
}
static void tj_runtime_shutdown(void);
static void tj_gc_setup(void) {
    if (tj_current_mutator)
        return;
    if (tj_gc_initialized) {
        fputs("TJ: managed heap accessed by an unregistered thread\n", stderr);
        abort();
    }
    if (tj_parallel_mode) {
        for (unsigned i = 0; i < TJ_HEAP_SHARDS; i++)
            if (pthread_mutex_init(&tj_heap_shards[i], NULL))
                abort();
        for (unsigned i = 0; i < TJ_SYNC_BUCKETS; i++)
            if (pthread_mutex_init(&tj_sync_locks[i], NULL))
                abort();
    }
    if (!tj_parallel_mode)
        tj_mutator_acquire();
    tj_mutator_register(&tj_main_mutator, 0);
    if (tj_compiler_process && !tj_parallel_mode && tj_compiler_requested_workers > 1 &&
        tj_gc_env_size("TJ_COMPILER_R18_EARLY_OWNERSHIP", 1)) {
        const char *ownership = getenv("TJ_DISABLE_OWNERSHIP");
        tj_ownership_enabled = !ownership || strcmp(ownership, "1");
        if (tj_ownership_enabled) {
            tj_main_mutator.owner_id = tj_new_owner();
            tj_owner_id = tj_main_mutator.owner_id;
        }
    }
    tj_gc_initialized = 1;
    tj_gc_owner = pthread_self();
    if (tj_compiler_arenas && !tj_parallel_mode) {
        const char *slab = getenv("TJ_DISABLE_TLAB");
        tj_slab_enabled = !slab || strcmp(slab, "1");
    }
    if (!tj_parallel_mode) {
        const char *profile = getenv("TJ_RUNTIME_PROFILE");
        tj_profile_enabled = profile && !strcmp(profile, "1");
        if (tj_profile_enabled && atexit(tj_profile_report))
            abort();
    }
    tj_alloc_site_enabled = tj_gc_env_size("TJ_ALLOC_SITE_PROFILE", 0) == 1;
    if (tj_alloc_site_enabled && atexit(tj_alloc_site_report))
        abort();
    if (atexit(tj_runtime_shutdown))
        abort();
    tj_compact_values = tj_gc_env_size("TJ_COMPACT_VALUES", 1) != 0;
    tj_unboxed_arrays = tj_gc_env_size("TJ_UNBOXED_ARRAYS", 0) != 0;
    tj_unboxed_fields = tj_gc_env_size("TJ_UNBOXED_FIELDS", 0) != 0;
    tj_gc_batch_serial_sweep = tj_gc_env_size("TJ_GC_BATCH_SERIAL_SWEEP", 1) != 0;
    tj_gc_sweep_adaptive = tj_gc_env_size("TJ_GC_SWEEP_ADAPTIVE", tj_gc_sweep_adaptive) != 0;
    tj_gc_sweep_min = tj_gc_env_size("TJ_GC_SWEEP_MIN_OBJECTS", 32768);
    if (!tj_gc_sweep_min)
        tj_gc_sweep_min = 1;
    tj_object_shared_reads = tj_gc_env_size("TJ_OBJECT_SHARED_READS", 1) != 0;
    tj_field_hints_enabled = tj_gc_env_size("TJ_FIELD_HINTS", 1) != 0;
    const char *disabled = getenv("TJ_DISABLE_GC"), *required = getenv("TJ_REQUIRE_GC");
    tj_gc_disabled = disabled && !strcmp(disabled, "1");
    tj_gc_required = required && !strcmp(required, "1");
    if (tj_gc_disabled && tj_gc_required) {
        fputs("TJ: GC required but disabled\n", stderr);
        exit(2);
    }
    tj_gc_min = tj_gc_env_size("TJ_GC_MIN_BYTES", tj_gc_min);
    if (tj_gc_min < 4096)
        tj_gc_min = 4096;
    tj_gc_threshold = tj_gc_min;
    tj_gc_stress_every = tj_gc_env_size("TJ_GC_STRESS_EVERY", 0);
    const char *mode = getenv("TJ_GC_MODE");
    if (mode && strcmp(mode, "full") && strcmp(mode, "generational")) {
        fputs("TJ: invalid TJ_GC_MODE (expected full or generational)\n", stderr);
        exit(2);
    }
    tj_gc_generational = mode && !strcmp(mode, "generational");
    size_t age = tj_gc_env_size("TJ_GC_PROMOTION_AGE", 2);
    tj_gc_promotion_age = (unsigned)(age < 1 ? 1 : age > 255 ? 255 : age);
    tj_gc_major_interval = tj_gc_env_size("TJ_GC_MAJOR_INTERVAL", 8);
    if (!tj_gc_major_interval)
        tj_gc_major_interval = 1;
    tj_gc_nursery = tj_gc_env_size("TJ_GC_NURSERY_BYTES", 2 * 1024 * 1024);
    if (tj_gc_nursery < 4096)
        tj_gc_nursery = 4096;
    tj_gc_barrier_elide = tj_gc_env_size("TJ_GC_BARRIER_ELIDE", 1) != 0;
    tj_gc_nursery_adaptive = tj_gc_env_size("TJ_GC_NURSERY_ADAPTIVE", 0) != 0;
    tj_gc_age_adaptive = tj_gc_nursery_adaptive && !getenv("TJ_GC_PROMOTION_AGE");
    const char *major_index = getenv("TJ_GC_MAJOR_INDEX_EXACT");
    tj_gc_major_auto = major_index && !strcmp(major_index, "auto");
    tj_gc_major_exact = tj_gc_major_auto || tj_gc_env_size("TJ_GC_MAJOR_INDEX_EXACT", 1) != 0;
    tj_gc_nursery_min = tj_gc_nursery < 2 * 1024 * 1024 ? tj_gc_nursery : 2 * 1024 * 1024;
    if (tj_gc_nursery_min < 4096)
        tj_gc_nursery_min = 4096;
    size_t default_max = tj_gc_nursery > SIZE_MAX / 2 ? SIZE_MAX : tj_gc_nursery * 2;
    tj_gc_nursery_max = tj_gc_env_size("TJ_GC_NURSERY_MAX_BYTES", default_max);
    if (tj_gc_nursery_max < tj_gc_nursery_min)
        tj_gc_nursery_max = tj_gc_nursery_min;
    if (tj_gc_nursery_adaptive && tj_gc_nursery > tj_gc_nursery_max)
        tj_gc_nursery = tj_gc_nursery_max;
    if (tj_gc_generational)
        tj_gc_threshold = tj_gc_nursery;
    const char *gc_setting = getenv("TJ_GC_WORKERS");
    tj_gc_auto = !gc_setting || !strcmp(gc_setting, "auto");
    size_t gc_workers = tj_gc_env_size("TJ_GC_WORKERS", 1);
    tj_gc_workers = gc_workers < 1 ? 1 : gc_workers > 16 ? 16 : (unsigned)gc_workers;
    long online = sysconf(_SC_NPROCESSORS_ONLN);
#ifdef __linux__
    cpu_set_t available;
    if (!sched_getaffinity(0, sizeof(available), &available)) {
        int n = CPU_COUNT(&available);
        if (n > 0)
            online = n;
    }
#endif
    size_t cap = tj_gc_env_size("TJ_GC_AUTO_MAX_WORKERS", 8);
    if (cap < 1)
        cap = 1;
    if (cap > 16)
        cap = 16;
    tj_gc_auto_max = (unsigned)(online < 1                    ? 1
                                : (unsigned long)online < cap ? (unsigned long)online
                                                              : cap);
    tj_gc_parallel_min = tj_gc_env_size("TJ_GC_PARALLEL_MIN_OBJECTS", 16384);
    tj_gc_adaptive = tj_gc_env_size("TJ_GC_ADAPTIVE", 0) != 0;
    tj_gc_precise = tj_gc_env_size("TJ_GC_PRECISE", 1) != 0;
    tj_gc_local_mark = tj_gc_env_size("TJ_GC_LOCAL_MARK", 1) != 0;
    tj_gc_batch_refs = tj_gc_env_size("TJ_GC_BATCH_REFS", 1) != 0;
    tj_gc_batch_roots = tj_gc_env_size("TJ_GC_BATCH_ROOTS", 1) != 0;
    tj_gc_adaptive_index = tj_gc_env_size("TJ_GC_ADAPTIVE_INDEX", 1) != 0;
    tj_gc_tune = tj_gc_env_size("TJ_GC_TUNE", 1) != 0;
    const char *fibers = getenv("TJ_ENABLE_FIBERS");
    if (tj_parallel_mode && (!fibers || !strcmp(fibers, "auto") || !strcmp(fibers, "1"))) {
        if (!TJ_FIBER_SUPPORTED && fibers && !strcmp(fibers, "1")) {
            fputs("TJ: lightweight task ABI unsupported in this runtime build\n", stderr);
            exit(2);
        }
        tj_fibers_enabled = TJ_FIBER_SUPPORTED;
    }
    tj_fiber_migration = tj_fibers_enabled && tj_gc_env_size("TJ_MIGRATE_FIBERS", 0) != 0;
    const char *backend = getenv("TJ_IO_BACKEND");
    tj_io_trace = tj_gc_env_size("TJ_IO_TRACE", 0) != 0;
#if defined(__linux__)
    tj_io_native = !backend || !strcmp(backend, "native") || !strcmp(backend, "epoll") ||
                   !strcmp(backend, "auto");
#elif defined(__APPLE__)
    tj_io_native = !backend || !strcmp(backend, "native") || !strcmp(backend, "kqueue") ||
                   !strcmp(backend, "auto");
#endif
    size_t initial = tj_gc_env_size("TJ_POOL_INITIAL_WORKERS", tj_fibers_enabled ? 4 : 1);
    tj_pool_initial = initial < 1 ? 1 : initial > TJ_POOL_LIMIT ? TJ_POOL_LIMIT : (unsigned)initial;
    const char *status = getenv("TJ_GC_STATUS");
    if (status && !strcmp(status, "1"))
        fprintf(stderr, "TJ allocator: %s\n",
                tj_gc_disabled       ? "native (collection disabled)"
                : tj_gc_generational ? "native generational mark/sweep GC (compiler roots)"
                                     : "native mark/sweep GC (compiler roots)");
}
/* Compiler-certified scalar leaf regions have no managed values or calls.
 * Their caller's shadow frame remains stable while the token is released.
 * In the multi-mutator runtime these regions simply park their roots. */
static unsigned tj_scalar_parallel_active, tj_scalar_parallel_peak, tj_scalar_gc_overlap_reported;
void tj_scalar_enter(void) {
    tj_gc_setup();
    TJMutator *m = tj_current_mutator;
    if (m->scalar_active)
        abort();
    m->scalar_active = 1;
    if (tj_parallel_mode) {
        pthread_mutex_lock(&tj_world_lock);
        m->scalar_parked = 1;
        unsigned n = ++tj_scalar_parallel_active;
        if (n > tj_scalar_parallel_peak) {
            tj_scalar_parallel_peak = n;
            const char *trace = getenv("TJ_PARALLEL_TRACE");
            if (trace && !strcmp(trace, "1"))
                fprintf(stderr, "TJ scalar regions active=%u\n", n);
        }
        tj_active_remove(m);
        pthread_mutex_unlock(&tj_world_lock);
        return;
    }
    if (tj_tasks_running) {
        m->scalar_parked = 1;
        unsigned n = ++tj_scalar_parallel_active;
        if (n > tj_scalar_parallel_peak) {
            tj_scalar_parallel_peak = n;
            const char *trace = getenv("TJ_PARALLEL_TRACE");
            if (trace && !strcmp(trace, "1"))
                fprintf(stderr, "TJ scalar regions active=%u\n", n);
        }
        tj_mutator_release();
    }
}
void tj_scalar_leave(void) {
    TJMutator *m = tj_current_mutator;
    if (!m || !m->scalar_active)
        abort();
    if (tj_parallel_mode) {
        pthread_mutex_lock(&tj_world_lock);
        while (tj_gc_requested)
            pthread_cond_wait(&tj_world_changed, &tj_world_lock);
        --tj_scalar_parallel_active;
        m->scalar_parked = 0;
        tj_active_add(m);
        pthread_mutex_unlock(&tj_world_lock);
    } else if (m->scalar_parked) {
        tj_mutator_acquire();
        --tj_scalar_parallel_active;
        m->scalar_parked = 0;
    }
    m->scalar_active = 0;
    m->slice_started_ns = tj_slice_clock();
}
/* LLVM reserves three pointer-sized words for this structure. The generated
 * root storage and frame are valid until the matching function return. */
_Static_assert(sizeof(TJGCFrame) == 3 * sizeof(void *), "unexpected TJ GC frame ABI");
void tj_gc_enter(void *storage, void **roots, size_t count) {
    tj_gc_setup();
    TJGCFrame *frame = storage;
    frame->prev = tj_gc_frames;
    frame->roots = roots;
    frame->count = count;
    tj_gc_frames = frame;
}
void tj_gc_leave(void *storage) {
    TJGCFrame *frame = storage;
    if (tj_gc_frames != frame) {
        fputs("TJ: unbalanced GC shadow frame\n", stderr);
        abort();
    }
    tj_gc_frames = frame->prev;
}
static int tj_heap_cmp(const void *a, const void *b) {
    uintptr_t x = (uintptr_t) * (TJHeap *const *)a, y = (uintptr_t) * (TJHeap *const *)b;
    return (x > y) - (x < y);
}
typedef struct {
    TJHeap **index, **queue;
    size_t count, used;
    uintptr_t low, high;
    uint64_t generation;
    /* The index is immutable after construction. Only the winning marker
     * enqueues an object. Queue state and termination are mutex protected. */
    pthread_mutex_t mark_lock;
    pthread_cond_t mark_ready;
    size_t head;
    unsigned active;
    _Atomic unsigned idle;
    int parallel, done;
} TJTrace;
#define TJ_MARK_BATCH 64
#define TJ_MARK_LOCAL_CAP 256
/* Each worker owns its local LIFO queue. The shared queue is only a
 * source of initial work and a donation inbox. An active worker remains
 * counted until all private work has been scanned or donated, preventing
 * premature global termination. No managed allocations occur here. */
static _Thread_local TJHeap *tj_mark_pending[TJ_MARK_LOCAL_CAP];
static _Thread_local unsigned tj_mark_pending_count;
static _Thread_local size_t tj_mark_local_count, tj_mark_batch_count;
static void tj_mark_donate(TJTrace *t, unsigned n) {
    if (!n)
        return;
    pthread_mutex_lock(&t->mark_lock);
    if (n > t->count - t->used)
        abort();
    memcpy(t->queue + t->used, tj_mark_pending, n * sizeof(*t->queue));
    t->used += n;
    tj_mark_pending_count -= n;
    memmove(tj_mark_pending, tj_mark_pending + n, tj_mark_pending_count * sizeof(*t->queue));
    tj_mark_batch_count++;
    if (atomic_load_explicit(&t->idle, memory_order_relaxed))
        pthread_cond_broadcast(&t->mark_ready);
    pthread_mutex_unlock(&t->mark_lock);
}
/* Sparse page-local search cache. It never expands a large allocation
 * across all its pages. A miss resolves the page by two binary searches;
 * the predecessor covers interior pointers into objects spanning pages.
 * A generation invalidates stale entries on every index update. Cache
 * state is collector-thread-local, so marking needs no lookup lock. */
#define TJ_GC_PAGE_SHIFT 12
#define TJ_GC_PAGE_CACHE 1024
#define TJ_GC_PAGE_MASK (((uintptr_t)1 << TJ_GC_PAGE_SHIFT) - 1)
typedef struct {
    uint64_t generation;
    uintptr_t page;
    size_t lo, hi;
    TJHeap *last;
} TJPageCache;
static _Thread_local TJPageCache tj_gc_pages[TJ_GC_PAGE_CACHE];
/* Resolve TLS once per collector worker, not once per scanned reference. */
typedef struct {
    size_t precise, batches;
    TJPageCache *pages;
} TJScanStats;
static size_t tj_index_upper(TJHeap **index, size_t lo, size_t hi, uintptr_t p) {
    while (lo < hi) {
        size_t m = lo + (hi - lo) / 2;
        if ((uintptr_t)(index[m] + 1) <= p)
            lo = m + 1;
        else
            hi = m;
    }
    return lo;
}
static inline TJHeap *tj_index_lookup_cached(TJTrace *t, uintptr_t p, TJPageCache *pages) {
    if (p < t->low || p > t->high)
        return NULL;
    uintptr_t page = p >> TJ_GC_PAGE_SHIFT;
    TJPageCache *c = &pages[(page ^ (page >> 10) ^ (page >> 20)) & (TJ_GC_PAGE_CACHE - 1)];
    if (c->generation != t->generation || c->page != page) {
        uintptr_t first = p & ~TJ_GC_PAGE_MASK;
        size_t lo = first ? tj_index_upper(t->index, 0, t->count, first - 1) : 0;
        c->lo = lo ? lo - 1 : 0;
        c->hi = tj_index_upper(t->index, lo, t->count, p | TJ_GC_PAGE_MASK);
        c->page = page;
        c->generation = t->generation;
        c->last = NULL;
    }
    TJHeap *h = c->last;
    if (h) {
        uintptr_t start = (uintptr_t)(h + 1);
        if (p >= start && p - start <= h->h.size)
            return h;
    }
    size_t pos = tj_index_upper(t->index, c->lo, c->hi, p);
    if (pos == c->lo)
        return NULL;
    h = t->index[pos - 1];
    uintptr_t start = (uintptr_t)(h + 1);
    if (p - start > h->h.size)
        return NULL;
    c->last = h;
    return h;
}
static inline TJHeap *tj_index_lookup(TJTrace *t, uintptr_t p) {
    return tj_index_lookup_cached(t, p, tj_gc_pages);
}
/* The remembered-source probe belongs to one marker, not the shared
 * trace. A tracked old owner is clean only if this scan sees no young
 * candidate, including a candidate already marked by another worker. */
static _Thread_local int tj_scan_remembered, tj_scan_has_young;
static inline __attribute__((always_inline)) void tj_mark_heap_mode(TJTrace *t, TJHeap *h,
                                                                    int parallel) {
    if (!h)
        return;
    if (tj_gc_minor) {
        if (tj_gc_old(h))
            return;
        if (tj_scan_remembered)
            tj_scan_has_young = 1;
    }
    if (atomic_load_explicit(&h->h.marked, memory_order_relaxed))
        return;
    if (parallel) {
        if (atomic_exchange_explicit(&h->h.marked, 1, memory_order_relaxed))
            return;
    } else
        atomic_store_explicit(&h->h.marked, 1, memory_order_relaxed);
    if (!h->h.atomic) {
        if (parallel) {
            tj_mark_pending[tj_mark_pending_count++] = h;
            if (!tj_gc_local_mark) {
                if (tj_mark_pending_count == TJ_MARK_BATCH)
                    tj_mark_donate(t, TJ_MARK_BATCH);
            } else if (tj_mark_pending_count == TJ_MARK_LOCAL_CAP ||
                       (tj_mark_pending_count >= TJ_MARK_BATCH &&
                        atomic_load_explicit(&t->idle, memory_order_relaxed)))
                tj_mark_donate(t, tj_mark_pending_count / 2);
        } else {
            if (t->used >= t->count)
                abort();
            t->queue[t->used++] = h;
        }
    }
}
static inline void tj_mark_candidate(TJTrace *t, uintptr_t p) {
    tj_mark_heap_mode(t, tj_index_lookup(t, p), t->parallel);
}
/* Resolve wide blocks in independent batches, then claim mark bits. This
 * separates address search from mark-bit writes and permits hardware to
 * overlap header fetches. Deduplicate adjacent aliases before claiming. */
#define TJ_REF_BATCH 16
static inline void tj_scan_words(TJTrace *t, const void *ptr, size_t n, TJScanStats *stats,
                                 int parallel) {
    const unsigned char *p = ptr;
    size_t words = n / sizeof(uintptr_t), i = 0;
    if (tj_gc_batch_refs && words >= TJ_REF_BATCH) {
        for (; words - i >= TJ_REF_BATCH; i += TJ_REF_BATCH) {
            TJHeap *found[TJ_REF_BATCH];
            unsigned used = 0;
            for (unsigned j = 0; j < TJ_REF_BATCH; j++) {
                uintptr_t v;
                memcpy(&v, p + (i + j) * sizeof(v), sizeof(v));
                if (v < t->low || v > t->high)
                    continue;
                TJHeap *h = tj_index_lookup_cached(t, v, stats->pages);
                if (!h || (used && found[used - 1] == h))
                    continue;
                __builtin_prefetch(h, 0, 1);
                found[used++] = h;
            }
            for (unsigned j = 0; j < used; j++)
                tj_mark_heap_mode(t, found[j], parallel);
            stats->batches++;
        }
    }
    for (; i < words; i++) {
        uintptr_t v;
        memcpy(&v, p + i * sizeof(v), sizeof(v));
        if (v >= t->low && v <= t->high)
            tj_mark_heap_mode(t, tj_index_lookup_cached(t, v, stats->pages), parallel);
    }
}
typedef struct {
    unsigned char *p;
    size_t n, cap;
} Bytes;
typedef struct V V;
/* Compiler-assigned module slots are process-wide GC roots. Slot table
 * storage is unmanaged; mutators cannot safepoint while holding its lock. */
static V **tj_module_globals;
static size_t tj_module_global_capacity;
static pthread_mutex_t tj_module_global_lock = PTHREAD_MUTEX_INITIALIZER;
#define TJ_MODULE_GLOBAL_LIMIT (1u << 20)

typedef struct {
    union {
        V **a;
        void *data;
        int64_t *ints;
        double *floats;
        unsigned char *bools;
    };
    int n, cap, kind; /* N: boxed, I/F/B: atomic contiguous storage */
} Arr;
typedef struct {
    V **k, **v;
    int n, cap, slots_cap, used; /* used includes cleared ordered entries */
    int *slots;
} Map;
typedef struct {
    int tag; /* N means the corresponding traced pointer is authoritative. */
    union {
        int64_t i;
        double f;
        int b;
    } value;
} TJScalarField;
typedef struct {
    char **names;
    V **vals;
    int n;
    _Atomic int field_hint;
    char *type;
    TJScalarField *scalars;
} Obj;
struct V {
    uint16_t tag;
    uint16_t flags;
    _Atomic uint32_t text_chars;
    size_t text_len;
    union {
        long long i;
        double f;
        int b;
        char *s;
        struct {
            char *p;
            _Atomic uint64_t cursor;
            _Atomic uint64_t hash;
        } text;
        Arr a;
        Map m;
        Obj o;
        Bytes bytes;
        struct {
            void *address;
            size_t size;
            unsigned kind, pins;
        } ffi;
        struct {
            V *code;
            V *message;
        } error;
    } x;
};
V *tj_throw(V *value);
enum { N, B, I, F, S, A, M, O, Y, Z, TJ_TASK_HANDLE, TJ_ERROR_VALUE, TJ_FFI_TOKEN };
enum { TJ_VALUE_SEALED = 1u, TJ_VALUE_SHALLOW_SEALED = 2u };
/* Checked element capacity. Zero means the requested byte size is impossible. */
static size_t tj_grow_cap(size_t cap, size_t need, size_t elem_size) {
    if (!elem_size || need > SIZE_MAX / elem_size || cap > SIZE_MAX / elem_size)
        return 0;
    if (!cap)
        cap = 1;
    while (cap < need) {
        if (cap > SIZE_MAX / elem_size / 2)
            return need;
        cap *= 2;
    }
    return cap;
}
/* Bounded compiler-only immutable value cache. Entries remain managed and
 * explicitly rooted. With workers active the cache is read-only. */
#define TJ_COMPILER_INT_CACHE 16384u
#define TJ_COMPILER_DENSE_INT_CACHE 16384u
#define TJ_COMPILER_LEGACY_DENSE_INT_CACHE 4096u
static V *tj_compiler_dense_int_cache[TJ_COMPILER_DENSE_INT_CACHE];
#define TJ_COMPILER_TEXT_CACHE 8192u
static V *tj_compiler_int_cache[TJ_COMPILER_INT_CACHE];
static V *tj_compiler_text_cache[TJ_COMPILER_TEXT_CACHE];
/* Process-wide boxes for immutable booleans and binary octets. These are
 * normal managed scalar objects and remain pointed to by exact GC roots. */
static _Atomic(V *) tj_bool_boxes[2], tj_byte_boxes[256];
static _Atomic int tj_byte_boxes_used;
/* Immutable schema metadata is shared by compiler objects only. The fixed
 * table bounds retention; exact names are checked on every hit. Writes stop
 * before worker admission, just as for the immutable text cache. */
#define TJ_COMPILER_SCHEMA_CACHE 1024u
typedef struct {
    char **names;
    size_t count;
} TJCompilerSchema;
static TJCompilerSchema tj_compiler_schemas[TJ_COMPILER_SCHEMA_CACHE];
static _Atomic size_t tj_compiler_int_hits, tj_compiler_text_hits, tj_compiler_simple_hits;
static _Atomic size_t tj_compiler_local_int_hits, tj_compiler_local_text_hits;
static void tj_compiler_cache_report(void) {
    if (tj_compiler_cache_enabled)
        fprintf(stderr, "TJ compiler cache: int_hits=%zu text_hits=%zu simple_hits=%zu\n",
                atomic_load(&tj_compiler_int_hits), atomic_load(&tj_compiler_text_hits),
                atomic_load(&tj_compiler_simple_hits));
    if (tj_compiler_r7_local_cache)
        fprintf(stderr, "TJ compiler local cache: int_hits=%zu text_hits=%zu\n",
                atomic_load(&tj_compiler_local_int_hits),
                atomic_load(&tj_compiler_local_text_hits));
}

/* Exact, allocation-time pointer bitmaps for boxed values. A bit means
 * that the pointer-sized payload word is a managed-reference candidate.
 * No pointer is dereferenced until the immutable heap index validates it.
 * Scalar boxes remain atomic; unknown blocks keep conservative scanning. */
_Static_assert(sizeof(V) <= 16 * sizeof(uintptr_t), "boxed GC bitmap capacity");
#define TJ_PTR_BIT(field) ((uint16_t)(1u << (offsetof(V, field) / sizeof(uintptr_t))))
#define TJ_PTR_ALIGNED(field)                                                                      \
    _Static_assert(offsetof(V, field) % sizeof(uintptr_t) == 0, "unaligned GC pointer field")
TJ_PTR_ALIGNED(x.s);
TJ_PTR_ALIGNED(x.a.a);
TJ_PTR_ALIGNED(x.m.k);
TJ_PTR_ALIGNED(x.m.v);
TJ_PTR_ALIGNED(x.m.slots);
TJ_PTR_ALIGNED(x.o.names);
TJ_PTR_ALIGNED(x.o.vals);
TJ_PTR_ALIGNED(x.o.type);
TJ_PTR_ALIGNED(x.o.scalars);
TJ_PTR_ALIGNED(x.bytes.p);
TJ_PTR_ALIGNED(x.error.code);
TJ_PTR_ALIGNED(x.error.message);
static const uint16_t tj_value_layouts[] = {
    [S] = TJ_PTR_BIT(x.s),
    [A] = TJ_PTR_BIT(x.a.a),
    [M] = TJ_PTR_BIT(x.m.k) | TJ_PTR_BIT(x.m.v) | TJ_PTR_BIT(x.m.slots),
    [O] = TJ_PTR_BIT(x.o.names) | TJ_PTR_BIT(x.o.vals) | TJ_PTR_BIT(x.o.type) |
          TJ_PTR_BIT(x.o.scalars),
    [Y] = TJ_PTR_BIT(x.bytes.p),
    [Z] = TJ_PTR_BIT(x.bytes.p),
    [TJ_ERROR_VALUE] = TJ_PTR_BIT(x.error.code) | TJ_PTR_BIT(x.error.message),
    [TJ_FFI_TOKEN] = 0};
/* High bit reserved for an exact traced reference tail in compiler structs.
 * The tail belongs to the same heap object, so its write barrier uses the
 * object base. No interior pointer is passed to the allocation/barrier API. */
#define TJ_LAYOUT_INLINE_FIELDS UINT16_C(0x8000)
#define TJ_LAYOUT_INLINE_VECTOR UINT16_C(0x4000)
_Static_assert(sizeof(V) <= 14 * sizeof(uintptr_t), "inline layout flag overlaps bitmap");
static inline void tj_scan_object_payload(TJTrace *t, TJHeap *h, TJScanStats *stats, int parallel) {
    unsigned bits = h->h.layout;
    if (!tj_gc_precise || !bits) {
        tj_scan_words(t, h + 1, h->h.size, stats, parallel);
        return;
    }
    if (bits & TJ_LAYOUT_INLINE_FIELDS) {
        const V *v = (const V *)(h + 1);
        if (v->tag != O || v->x.o.n < 0 || h->h.size < sizeof(V) ||
            (size_t)v->x.o.n > (h->h.size - sizeof(V)) / sizeof(V *) ||
            v->x.o.vals != (V **)(v + 1))
            abort();
        tj_scan_words(t, v->x.o.vals, (size_t)v->x.o.n * sizeof(V *), stats, parallel);
        bits &= ~(TJ_LAYOUT_INLINE_FIELDS | TJ_PTR_BIT(x.o.vals));
    } else if (bits & TJ_LAYOUT_INLINE_VECTOR) {
        const V *v = (const V *)(h + 1);
        if (h->h.size < sizeof(V) || (v->tag != A && v->tag != Z))
            abort();
        if (v->tag == A && v->x.a.data == (const void *)(v + 1)) {
            if (v->x.a.n < 0 || v->x.a.cap < v->x.a.n ||
                (size_t)v->x.a.cap > (h->h.size - sizeof(V)) / (v->x.a.kind == B ? 1 : 8))
                abort();
            if (!v->x.a.kind)
                tj_scan_words(t, v->x.a.a, (size_t)v->x.a.n * sizeof(V *), stats, parallel);
            bits &= ~TJ_PTR_BIT(x.a.a);
        } else if (v->tag == Z && v->x.bytes.p == (const unsigned char *)(v + 1)) {
            if (v->x.bytes.n > v->x.bytes.cap || v->x.bytes.cap > h->h.size - sizeof(V))
                abort();
            bits &= ~TJ_PTR_BIT(x.bytes.p);
        }
        bits &= ~TJ_LAYOUT_INLINE_VECTOR;
    } else if (h->h.size != sizeof(V))
        abort();
    stats->precise++;
    const unsigned char *p = (const unsigned char *)(h + 1);
    if (bits == TJ_PTR_BIT(x.s)) {
        uintptr_t value;
        memcpy(&value, p + offsetof(V, x.s), sizeof(value));
        tj_mark_heap_mode(t, tj_index_lookup_cached(t, value, stats->pages), parallel);
        return;
    }
    while (bits) {
        unsigned i = (unsigned)__builtin_ctz(bits);
        uintptr_t value;
        memcpy(&value, p + i * sizeof(value), sizeof(value));
        tj_mark_heap_mode(t, tj_index_lookup_cached(t, value, stats->pages), parallel);
        bits &= bits - 1;
    }
}
static inline void tj_scan_object(TJTrace *t, TJHeap *h, TJScanStats *stats, int parallel) {
    if (tj_gc_minor && tj_gc_old(h) && h->h.tracked) {
        tj_scan_remembered = 1;
        tj_scan_has_young = 0;
        tj_scan_object_payload(t, h, stats, parallel);
        h->h.clean_candidate = !tj_scan_has_young;
        tj_scan_remembered = 0;
    } else
        tj_scan_object_payload(t, h, stats, parallel);
}
static void tj_unlink_heap(TJHeap *h) {
    if (tj_gen_detach(h))
        tj_gen_subtract(h->h.size, 1);
    tj_index_forget(h);
    if (h->h.prev)
        h->h.prev->h.next = h->h.next;
    else
        tj_heap_heads[h->h.shard] = h->h.next;
    if (h->h.next)
        h->h.next->h.prev = h->h.prev;
    if (tj_parallel_mode) {
        atomic_fetch_sub_explicit(&tj_published_bytes, h->h.size, memory_order_relaxed);
        atomic_fetch_sub_explicit(&tj_heap_stats[h->h.shard].bytes, h->h.size,
                                  memory_order_relaxed);
        atomic_fetch_sub_explicit(&tj_heap_stats[h->h.shard].count, 1, memory_order_relaxed);
    } else {
        tj_heap_bytes -= h->h.size;
        tj_heap_count--;
    }
    tj_storage_free(h);
}
/* No collector worker may allocate managed objects, enter a mutator frame,
 * or acquire the mutator world lock. Completion of the pool dispatch is the phase barrier. */
static void *tj_gc_mark_worker(void *arg) {
    TJTrace *t = arg;
    if (tj_mark_pending_count)
        abort();
    tj_mark_local_count = tj_mark_batch_count = 0;
    TJScanStats stats = {.pages = tj_gc_pages};
    pthread_mutex_lock(&t->mark_lock);
    for (;;) {
        while (t->head == t->used && !t->done) {
            if (!t->active) {
                t->done = 1;
                pthread_cond_broadcast(&t->mark_ready);
                break;
            }
            atomic_fetch_add_explicit(&t->idle, 1, memory_order_relaxed);
            pthread_cond_wait(&t->mark_ready, &t->mark_lock);
            atomic_fetch_sub_explicit(&t->idle, 1, memory_order_relaxed);
        }
        if (t->done)
            break;
        size_t begin = t->head,
               end = begin + (t->used - begin > TJ_MARK_BATCH ? TJ_MARK_BATCH : t->used - begin);
        t->head = end;
        t->active++;
        pthread_mutex_unlock(&t->mark_lock);
        for (size_t i = begin; i < end; i++)
            tj_scan_object(t, t->queue[i], &stats, 1);
        if (tj_gc_local_mark) {
            while (tj_mark_pending_count) {
                TJHeap *h = tj_mark_pending[--tj_mark_pending_count];
                tj_mark_local_count++;
                tj_scan_object(t, h, &stats, 1);
            }
        } else
            tj_mark_donate(t, tj_mark_pending_count);
        pthread_mutex_lock(&t->mark_lock);
        t->active--;
        if (t->head == t->used && !t->active) {
            t->done = 1;
            pthread_cond_broadcast(&t->mark_ready);
        }
    }
    pthread_mutex_unlock(&t->mark_lock);
    if (tj_profile_enabled) {
        atomic_fetch_add_explicit(&tj_mark_local_scans, tj_mark_local_count, memory_order_relaxed);
        atomic_fetch_add_explicit(&tj_mark_shared_batches, tj_mark_batch_count,
                                  memory_order_relaxed);
        atomic_fetch_add_explicit(&tj_precise_scans, stats.precise, memory_order_relaxed);
        atomic_fetch_add_explicit(&tj_ref_batches, stats.batches, memory_order_relaxed);
    }
    return NULL;
}
/* Lazily grown collector-only pool. Each phase is a single dispatch,
 * and the coordinator is a participant. All helpers finish before the
 * phase argument (often a stack object) can expire. No helper enters the
 * managed runtime or waits on the mutator-world lock. */
typedef struct {
    pthread_t thread;
    uint64_t seen;
    unsigned id;
} TJGCWorker;
static TJGCWorker tj_gc_pool[15];
static unsigned tj_gc_pool_size, tj_gc_pool_pending, tj_gc_pool_participants;
static uint64_t tj_gc_pool_epoch;
static int tj_gc_pool_stop;
static pthread_mutex_t tj_gc_pool_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t tj_gc_pool_ready = PTHREAD_COND_INITIALIZER,
                      tj_gc_pool_done = PTHREAD_COND_INITIALIZER;
static void *(*tj_gc_pool_fn)(void *);
static void *tj_gc_pool_arg;
static void *tj_gc_pool_main(void *arg) {
    TJGCWorker *w = arg;
    pthread_mutex_lock(&tj_gc_pool_lock);
    for (;;) {
        while (!tj_gc_pool_stop && w->seen == tj_gc_pool_epoch)
            pthread_cond_wait(&tj_gc_pool_ready, &tj_gc_pool_lock);
        if (tj_gc_pool_stop)
            break;
        w->seen = tj_gc_pool_epoch;
        if (w->id >= tj_gc_pool_participants)
            continue;
        void *(*fn)(void *) = tj_gc_pool_fn;
        void *data = tj_gc_pool_arg;
        pthread_mutex_unlock(&tj_gc_pool_lock);
        fn(data);
        pthread_mutex_lock(&tj_gc_pool_lock);
        if (!--tj_gc_pool_pending)
            pthread_cond_broadcast(&tj_gc_pool_done);
    }
    pthread_mutex_unlock(&tj_gc_pool_lock);
    return NULL;
}
static void tj_gc_pool_shutdown(void) {
    pthread_mutex_lock(&tj_gc_pool_lock);
    while (tj_gc_pool_pending)
        pthread_cond_wait(&tj_gc_pool_done, &tj_gc_pool_lock);
    tj_gc_pool_stop = 1;
    pthread_cond_broadcast(&tj_gc_pool_ready);
    unsigned n = tj_gc_pool_size;
    pthread_mutex_unlock(&tj_gc_pool_lock);
    for (unsigned i = 0; i < n; i++)
        if (pthread_join(tj_gc_pool[i].thread, NULL))
            abort();
}
static unsigned tj_gc_run_workers(unsigned requested, void *(*fn)(void *), void *arg) {
    if (requested <= 1) {
        fn(arg);
        return 1;
    }
    pthread_mutex_lock(&tj_gc_pool_lock);
    if (tj_gc_pool_pending || tj_gc_pool_stop)
        abort();
    while (tj_gc_pool_size + 1 < requested) {
        TJGCWorker *w = &tj_gc_pool[tj_gc_pool_size];
        w->id = tj_gc_pool_size;
        w->seen = tj_gc_pool_epoch;
        if (pthread_create(&w->thread, NULL, tj_gc_pool_main, w))
            break;
        tj_gc_pool_size++;
        atomic_fetch_add_explicit(&tj_gc_helper_creations, 1, memory_order_relaxed);
    }
    unsigned n = requested - 1;
    if (n > tj_gc_pool_size)
        n = tj_gc_pool_size;
    if (n) {
        tj_gc_pool_fn = fn;
        tj_gc_pool_arg = arg;
        tj_gc_pool_participants = n;
        tj_gc_pool_pending = n;
        atomic_fetch_add_explicit(&tj_gc_phase_dispatches, 1, memory_order_relaxed);
        tj_gc_pool_epoch++;
        pthread_cond_broadcast(&tj_gc_pool_ready);
    }
    pthread_mutex_unlock(&tj_gc_pool_lock);
    fn(arg);
    pthread_mutex_lock(&tj_gc_pool_lock);
    while (tj_gc_pool_pending)
        pthread_cond_wait(&tj_gc_pool_done, &tj_gc_pool_lock);
    tj_gc_pool_fn = NULL;
    tj_gc_pool_arg = NULL;
    pthread_mutex_unlock(&tj_gc_pool_lock);
    return n + 1;
}
/* Auto is deliberately conservative: modest heaps use two workers,
 * large heaps grow to four/eight only if recent survival or sweep volume
 * justifies it. The explicit setting remains an exact upper request. */
static unsigned tj_gc_heuristic_workers(size_t count) {
    /* Compiler-owned, read-only marking can overlap on helper threads even
     * before the mutator pool is enabled. Serial sweep still owns shard 0.
     * Opt-in only, and only for major collections. */
    if ((!tj_parallel_mode &&
         ((!tj_compiler_policy && !tj_compiler_parallel_sweep) || tj_gc_minor)) ||
        count < tj_gc_parallel_min)
        return 1;
    if (!tj_gc_auto)
        return tj_gc_workers;
    size_t min = tj_gc_parallel_min ? tj_gc_parallel_min : 1;
    size_t scale = count / min;
    size_t prev = tj_gc_minor ? tj_gc_previous_minor_count : tj_gc_previous_count;
    size_t live = tj_gc_minor ? tj_gc_previous_minor_live : tj_gc_previous_live;
    if (scale < 2 || (prev && live < prev / 8 && scale < 4))
        return 1;
    size_t tier = min < 16384 ? 16384 : min;
    size_t volume = count / tier;
    unsigned n = volume >= 32 ? 8 : volume >= 8 ? 4 : 2;
    unsigned cap = tj_gc_auto_max;
    if (tj_scalar_parallel_active >= cap)
        cap = 1;
    else
        cap -= tj_scalar_parallel_active;
    if (n > cap)
        n = cap;
    return n ? n : 1;
}
static unsigned tj_gc_select_workers(size_t count) {
    unsigned n = tj_gc_heuristic_workers(count);
    tj_gc_tune_current = NULL;
    size_t prev = tj_gc_minor ? tj_gc_previous_minor_count : tj_gc_previous_count;
    size_t live = tj_gc_minor ? tj_gc_previous_minor_live : tj_gc_previous_live;
    if (!tj_gc_auto || !tj_gc_tune || n < 2 || !prev)
        return n;
    unsigned bucket = 0;
    for (size_t v = count; v > 1; v >>= 1)
        bucket++;
    unsigned survival = live < prev / 4 ? 0 : live < prev - prev / 4 ? 1 : 2;
    TJGCTune *t = &tj_gc_tuning[!!tj_gc_minor][bucket][survival];
    tj_gc_tune_current = t;
    unsigned candidates[3] = {n, n / 2, n * 2};
    unsigned cap = tj_gc_auto_max;
    if (tj_scalar_parallel_active >= cap)
        cap = 1;
    else
        cap -= tj_scalar_parallel_active;
    if (candidates[2] > cap)
        candidates[2] = n;
    unsigned visit = ++t->visits, best = n;
    /* Warm up the heuristic, then sample alternatives occasionally. Keep
     * stable choices between probes; compare normalized mark+sweep cost. */
    if (visit <= 4)
        return n;
    for (unsigned i = 0; i < 3; i++) {
        unsigned k = candidates[i];
        if (t->samples[k] < 3)
            return k;
    }
    for (unsigned i = 0; i < 3; i++) {
        unsigned k = candidates[i];
        if (t->cost[k] < t->cost[best] * 0.95)
            best = k;
    }
    if (visit % 32 == 0)
        return candidates[(visit / 32) % 3];
    return best;
}
static void tj_gc_record_timing(unsigned workers, size_t count, uint64_t elapsed) {
    TJGCTune *t = tj_gc_tune_current;
    if (!t || !count || !elapsed || workers > 16)
        return;
    double cost = (double)elapsed / (double)count;
    if (!t->samples[workers])
        t->cost[workers] = cost;
    else
        t->cost[workers] = t->cost[workers] * 0.875 + cost * 0.125;
    if (t->samples[workers] < UINT_MAX)
        t->samples[workers]++;
    if (tj_profile_enabled)
        atomic_fetch_add_explicit(&tj_tune_samples, 1, memory_order_relaxed);
}
static void tj_gc_sweep_shard(unsigned shard) {
    size_t reclaimed = 0, dead = 0, slab_releases = 0, promoted = 0, young_bytes = 0,
           young_count = 0, visited = 0, cleaned = 0;
    TJSlab *slab = NULL;
    /* All marking workers have joined. Only this shard's sweep worker
     * now modifies these lists; no cross-shard lock or shared clean queue. */
    if (tj_gc_minor)
        for (TJHeap *h = tj_remembered_heads[shard], *next; h; h = next) {
            next = h->h.gen_next;
            if (h->h.clean_candidate) {
                tj_gen_forget(h);
                cleaned++;
            }
        }
    if (cleaned)
        atomic_fetch_add_explicit(&tj_gc_cleaned, cleaned, memory_order_relaxed);
    for (TJHeap *h = tj_gc_minor ? tj_young_heads[shard] : tj_heap_heads[shard], *next; h;
         h = next) {
        next = tj_gc_minor ? h->h.gen_next : h->h.next;
        visited++;
        if (atomic_load_explicit(&h->h.marked, memory_order_relaxed)) {
            atomic_store_explicit(&h->h.marked, 0, memory_order_relaxed);
            if (tj_gc_generational && !tj_gc_old(h) && ++h->h.age >= tj_gc_promotion_age) {
                h->h.age = 255;
                tj_gen_unlink(&tj_young_heads[shard], h);
                young_bytes += h->h.size;
                young_count++;
                promoted++;
                if (!h->h.atomic)
                    tj_gen_remember(h);
                else
                    atomic_store_explicit(&h->h.remembered, 0, memory_order_relaxed);
            }
            continue;
        }
        if (!tj_parallel_mode && !tj_gc_batch_serial_sweep) {
            tj_unlink_heap(h);
            continue;
        }
        if (tj_gen_detach(h)) {
            young_bytes += h->h.size;
            young_count++;
        }
        tj_index_forget(h);
        /* `next` is the nursery successor during a minor sweep. The
         * primary heap list must instead use its own successor. */
        TJHeap *heap_next = h->h.next;
        if (h->h.prev)
            h->h.prev->h.next = heap_next;
        else
            tj_heap_heads[shard] = heap_next;
        if (heap_next)
            heap_next->h.prev = h->h.prev;
        reclaimed += h->h.size;
        dead++;
        TJSlab *backing = tj_heap_slab(h);
        if (backing) {
            if (backing != slab) {
                tj_slab_release_n(slab, slab_releases);
                slab = backing;
                slab_releases = 0;
            }
            slab_releases++;
        } else
            tj_storage_free(h);
    }
    tj_slab_release_n(slab, slab_releases);
    tj_gen_subtract(young_bytes, young_count);
    if (tj_gc_generational)
        atomic_fetch_add_explicit(tj_gc_minor ? &tj_gc_minor_swept : &tj_gc_major_swept, visited,
                                  memory_order_relaxed);
    if (promoted)
        atomic_fetch_add_explicit(&tj_gc_promoted, promoted, memory_order_relaxed);
    if (dead) {
        if (tj_parallel_mode) {
            atomic_fetch_sub_explicit(&tj_heap_stats[shard].bytes, reclaimed, memory_order_relaxed);
            atomic_fetch_sub_explicit(&tj_heap_stats[shard].count, dead, memory_order_relaxed);
            atomic_fetch_sub_explicit(&tj_published_bytes, reclaimed, memory_order_relaxed);
        } else {
            tj_heap_bytes -= reclaimed;
            tj_heap_count -= dead;
        }
    }
}
/* Marking and sweeping have different work distributions.  Limit sweep
 * fanout independently by live heap volume and occupied shards. Small
 * heaps avoid the dispatch entirely; explicit reference mode is unchanged. */
static unsigned tj_gc_choose_sweep(size_t count, unsigned marking) {
    if (marking < 2 || (!tj_parallel_mode &&
                        (!tj_compiler_parallel_sweep || tj_gc_minor || !tj_gc_batch_serial_sweep)))
        return 1;
    if (!tj_gc_sweep_adaptive || tj_gc_minor)
        return marking;
    if (count < tj_gc_sweep_min)
        return 1;
    size_t volume = count / tj_gc_sweep_min;
    unsigned cap = volume >= 8 ? 8 : volume >= 4 ? 4 : 2;
    unsigned occupied = 0;
    for (unsigned shard = 0; shard < TJ_HEAP_SHARDS; shard++)
        if (tj_heap_heads[shard])
            occupied++;
    if (cap > occupied)
        cap = occupied;
    if (cap > marking)
        cap = marking;
    return cap ? cap : 1;
}
typedef struct {
    _Atomic unsigned next;
} TJSweepWork;
static void *tj_gc_sweep_worker(void *arg) {
    TJSweepWork *w = arg;
    unsigned shard;
    while ((shard = atomic_fetch_add_explicit(&w->next, 1, memory_order_relaxed)) < TJ_HEAP_SHARDS)
        tj_gc_sweep_shard(shard);
    return NULL;
}
static size_t tj_gc_next_threshold(size_t live, size_t before) {
    /* Optional bounded survival-based growth. Avoid overflow, retain a
     * minimum allocation budget, and never change forced-stress semantics. */
    size_t extra = live;
    if (tj_gc_adaptive && before) {
        if (live < before / 2)
            extra = live / 2;
        else if (live > before - before / 4)
            extra = live > SIZE_MAX / 2 ? SIZE_MAX : live * 2;
        if (extra < tj_gc_min / 2)
            extra = tj_gc_min / 2;
    }
    size_t threshold = extra > SIZE_MAX - live ? SIZE_MAX : live + extra;
    return threshold < tj_gc_min ? tj_gc_min : threshold;
}
/* Sort just the new allocation suffix. Keep scratch capacity across
 * collections; allocation failure leaves the old index valid. */
static void tj_index_sort(TJHeap **index, TJHeap **scratch, size_t count) {
    if (count < 128) {
        if (count > 1)
            qsort(index, count, sizeof(*index), tj_heap_cmp);
        return;
    }
    /* Only inspect address digits that actually vary. Slab-backed transient
     * allocations typically vary across a small part of the virtual address
     * space; 11-bit digits reduce passes over the pointer arrays. The exact
     * variation OR also lets us skip invariant middle digits safely. */
    uintptr_t first = (uintptr_t)index[0], variation = 0;
    for (size_t j = 1; j < count; j++)
        variation |= first ^ (uintptr_t)index[j];
    if (!variation)
        return;
    unsigned shift = (unsigned)__builtin_ctzll((unsigned long long)variation);
    const unsigned digit = count < 4096 ? 8 : 11;
    const unsigned bins_count = 1u << digit;
    const uintptr_t mask = ((uintptr_t)1 << digit) - 1;
    TJHeap **src = index, **dst = scratch;
    for (; shift < sizeof(uintptr_t) * CHAR_BIT && (variation >> shift); shift += digit) {
        if (!((variation >> shift) & mask))
            continue;
        size_t bins[2048];
        memset(bins, 0, bins_count * sizeof(*bins));
        for (size_t j = 0; j < count; j++)
            bins[((uintptr_t)src[j] >> shift) & mask]++;
        size_t pos = 0;
        for (unsigned b = 0; b < bins_count; b++) {
            size_t n = bins[b];
            bins[b] = pos;
            pos += n;
        }
        for (size_t j = 0; j < count; j++)
            dst[bins[((uintptr_t)src[j] >> shift) & mask]++] = src[j];
        TJHeap **tmp = src;
        src = dst;
        dst = tmp;
    }
    if (src != index)
        memcpy(index, src, count * sizeof(*src));
}
/* Opt-in policy: exact hints are a speed optimization, not a tracing
 * invariant. Skip the full header rewrite only for low-churn retained
 * heaps. Reclamation still resolves stale hints by exact lookup. */
static int tj_gc_major_refresh_needed(size_t retained, size_t fresh) {
    if (!tj_gc_major_exact)
        return 0;
    if (!tj_gc_major_auto)
        return 1;
    size_t prior = tj_gc_previous_index_count, live = tj_gc_previous_index_live;
    if (prior && live <= prior && prior - live <= prior / 8 && fresh <= retained / 8)
        return 0;
    return 1;
}
static int tj_index_prepare(TJTrace *t) {
    /* Low-survival heaps have mostly tombstones and almost all-new entries.
     * A direct list snapshot + radix sort avoids compacting an oversized
     * previous index and copying/merging a mostly fresh suffix. */
    if (tj_gc_adaptive_index && tj_trace_index_count >= 4096 && t->count >= 4096 &&
        tj_gc_previous_index_count && tj_gc_previous_index_live < tj_gc_previous_index_count / 8 &&
        tj_gc_previous_index_live < t->count / 8 && t->count <= tj_trace_capacity &&
        t->count >= tj_trace_capacity / 4) {
        t->index = tj_trace_index;
        t->queue = tj_trace_queue;
        size_t end = 0;
        for (unsigned shard = 0; shard < TJ_HEAP_SHARDS; shard++)
            for (TJHeap *h = tj_heap_heads[shard]; h; h = h->h.next) {
                if (end >= t->count)
                    abort();
                t->index[end++] = h;
            }
        if (end != t->count)
            abort();
        tj_index_sort(t->index, t->queue, end);
        for (size_t i = 0; i < end; i++)
            t->index[i]->h.index_slot = tj_index_hint(i);
        tj_trace_index_count = end;
        atomic_fetch_add_explicit(&tj_index_rebuilds, 1, memory_order_relaxed);
        if (tj_profile_enabled) {
            atomic_fetch_add_explicit(&tj_index_new_total, end, memory_order_relaxed);
        }
        t->generation = ++tj_trace_generation;
        if (!t->generation)
            abort();
        t->low = (uintptr_t)(t->index[0] + 1);
        t->high = (uintptr_t)(t->index[end - 1] + 1) + t->index[end - 1]->h.size;
        return 1;
    }
    /* In a high-survival heap, avoid writing all retained headers. The
     * hint remains nonzero and exact lookup is available at reclamation. */
    int lazy = tj_gc_previous_index_count &&
               tj_gc_previous_index_live >= tj_gc_previous_index_count / 2 &&
               tj_trace_index_count >= 4096;
    size_t retained = 0;
    for (size_t i = 0; i < tj_trace_index_count; i++) {
        TJHeap *h = tj_trace_index[i];
        if (tj_index_dead(h))
            continue;
        if (retained != i) {
            tj_trace_index[retained] = h;
            if (!lazy)
                h->h.index_slot = tj_index_hint(retained);
        }
        retained++;
    }
    tj_trace_index_count = retained;
    if (retained > t->count)
        abort();
    if (t->count > SIZE_MAX / sizeof(TJHeap *)) {
        for (size_t i = 0; i < retained; i++)
            tj_trace_index[i]->h.index_slot = tj_index_hint(i);
        return 0;
    }
    if (t->count > tj_trace_capacity ||
        (tj_trace_capacity > 4096 && t->count < tj_trace_capacity / 4)) {
        size_t cap = 256;
        while (cap < t->count) {
            if (cap > SIZE_MAX / 2 / sizeof(TJHeap *)) {
                cap = t->count;
                break;
            }
            cap *= 2;
        }
        TJHeap **index = tj_libc_malloc(cap * sizeof(*index)),
               **queue = tj_libc_malloc(cap * sizeof(*queue));
        if (!index || !queue) {
            tj_libc_free(index);
            tj_libc_free(queue);
            if (t->count > tj_trace_capacity) {
                for (size_t i = 0; i < retained; i++)
                    tj_trace_index[i]->h.index_slot = tj_index_hint(i);
                return 0;
            }
        } else {
            if (retained)
                memcpy(index, tj_trace_index, retained * sizeof(*index));
            tj_libc_free(tj_trace_index);
            tj_libc_free(tj_trace_queue);
            tj_trace_index = index;
            tj_trace_queue = queue;
            tj_trace_capacity = cap;
        }
    }
    t->index = tj_trace_index;
    t->queue = tj_trace_queue;
    size_t end = retained;
    for (unsigned shard = 0; shard < TJ_HEAP_SHARDS; shard++) {
        for (TJHeap *h = tj_heap_heads[shard]; h && !h->h.index_slot; h = h->h.next) {
            if (end >= t->count)
                abort();
            t->index[end++] = h;
        }
    }
    if (end != t->count)
        abort();
    size_t fresh = end - retained;
    if (fresh) {
        tj_index_sort(t->index + retained, t->queue, fresh);
        if (retained) {
            memcpy(t->queue, t->index + retained, fresh * sizeof(*t->queue));
            size_t a = retained, b = fresh, d = end;
            while (b) {
                TJHeap *h;
                int old = a && (uintptr_t)t->index[a - 1] > (uintptr_t)t->queue[b - 1];
                if (old)
                    h = t->index[--a];
                else
                    h = t->queue[--b];
                t->index[--d] = h;
                if (!old || !lazy)
                    h->h.index_slot = tj_index_hint(d);
            }
        } else
            for (size_t i = 0; i < end; i++)
                t->index[i]->h.index_slot = tj_index_hint(i);
    }
    tj_trace_index_count = end;
    if (lazy && tj_gc_generational && !tj_gc_minor && tj_gc_major_refresh_needed(retained, fresh)) {
        for (size_t i = 0; i < end; i++)
            t->index[i]->h.index_slot = tj_index_hint(i);
        tj_gc_major_hint_refresh++;
    }
    if (tj_profile_enabled) {
        atomic_fetch_add_explicit(&tj_index_reused_total, retained, memory_order_relaxed);
        atomic_fetch_add_explicit(&tj_index_new_total, fresh, memory_order_relaxed);
    }
    t->generation = ++tj_trace_generation;
    if (!t->generation)
        abort();
    t->low = (uintptr_t)(t->index[0] + 1);
    t->high = (uintptr_t)(t->index[end - 1] + 1) + t->index[end - 1]->h.size;
    return 1;
}
/* Only stopped-world minor collections provide a young survival sample.
 * Throughput alone is not a reason to expand the nursery: ephemeral objects
 * benefit from small collections even when their allocation rate is high.
 * Two consecutive useful samples are required before changing the budget. */
static void tj_gc_update_nursery(size_t before, size_t after, size_t young_before,
                                 size_t young_after) {
    if (!tj_gc_nursery_adaptive || tj_gc_stress_every)
        return;
    size_t added = young_before > tj_gc_last_young ? young_before - tj_gc_last_young : 0;
    tj_gc_last_young = young_after;
    if (!tj_gc_minor) {
        tj_gc_last_old = after >= young_after ? after - young_after : 0;
        tj_gc_high_survival_streak = tj_gc_low_survival_streak = 0;
        return;
    }
    if (added < tj_gc_nursery / 2 || !young_before)
        return;
    size_t reclaimed = before > after ? before - after : 0;
    size_t survived = reclaimed < young_before ? young_before - reclaimed : 0;
    tj_gc_policy_young_before = young_before;
    tj_gc_policy_survived = survived;
    tj_gc_policy_retained = young_after;
    /* Count retained young bytes separately from promoted survivors. Growing
     * for already promoted objects buys no room in the nursery. */
    int high = survived > young_before / 2 && young_after > young_before / 4;
    int low = survived <= young_before / 8;
    tj_gc_high_survival_streak = high ? tj_gc_high_survival_streak + 1 : 0;
    tj_gc_low_survival_streak = low ? tj_gc_low_survival_streak + 1 : 0;
    size_t budget = tj_gc_nursery;
    unsigned age = tj_gc_promotion_age;
    if (tj_gc_high_survival_streak >= 2) {
        size_t step = budget / 4;
        budget = budget > SIZE_MAX - step ? SIZE_MAX : budget + step;
        if (tj_gc_age_adaptive && survived > young_before - young_before / 4 && age > 1)
            age--;
        tj_gc_high_survival_streak = 0;
    } else if (tj_gc_low_survival_streak >= 2) {
        budget -= budget / 4;
        tj_gc_low_survival_streak = 0;
    }
    if (budget < tj_gc_nursery_min)
        budget = tj_gc_nursery_min;
    if (budget > tj_gc_nursery_max)
        budget = tj_gc_nursery_max;
    if (tj_compiler_policy) {
        size_t mb = tj_compiler_memory_budget();
        size_t cap = mb > SIZE_MAX / (1024u * 1024u) ? SIZE_MAX / 8 : mb * (1024u * 1024u) / 8;
        if (cap < tj_gc_nursery_min)
            cap = tj_gc_nursery_min;
        if (budget > cap)
            budget = cap;
    }
    if (budget > tj_gc_nursery)
        tj_gc_policy_grows++;
    if (budget < tj_gc_nursery)
        tj_gc_policy_shrinks++;
    if (budget != tj_gc_nursery || age != tj_gc_promotion_age)
        tj_gc_policy_changes++;
    tj_gc_nursery = budget;
    tj_gc_promotion_age = age;
}
static void tj_collect_heap(void) {
    tj_stats_snapshot();
    if (tj_gc_disabled || !tj_heap_count || !tj_gc_frames)
        return;
    /* Close the allocating thread's arena epoch; live allocations keep their
     * slab references. Dead slabs are released in bulk by sweep, never reset. */
    if (tj_compiler_arenas)
        tj_slab_retire();
    if (tj_scalar_parallel_active && !tj_scalar_gc_overlap_reported) {
        const char *trace = getenv("TJ_PARALLEL_TRACE");
        if (trace && !strcmp(trace, "1")) {
            fprintf(stderr, "TJ scalar GC overlap active=%u\n", tj_scalar_parallel_active);
            tj_scalar_gc_overlap_reported = 1;
        }
    }
    size_t before = tj_heap_bytes;
    uint64_t phase = tj_profile_start();
    if (tj_profile_enabled) {
        tj_peak_update(&tj_gc_observed_peak_payload, before);
        tj_peak_update(&tj_gc_observed_peak_objects, tj_heap_count);
    }
    size_t young_before = atomic_load_explicit(&tj_young_bytes, memory_order_relaxed);
    size_t young_count_before = atomic_load_explicit(&tj_young_count, memory_order_relaxed);
    tj_gc_minor = tj_gc_generational && tj_gc_minor_streak < tj_gc_major_interval;
    if (tj_gc_minor && tj_gc_nursery_adaptive && tj_gc_minor_streak) {
        size_t old = before - young_before,
               growth = old > tj_gc_last_old ? old - tj_gc_last_old : 0;
        size_t limit = tj_gc_last_old / 2;
        if (limit < tj_gc_nursery)
            limit = tj_gc_nursery;
        if (growth > limit) {
            tj_gc_minor = 0;
            tj_gc_pressure_majors++;
        }
    }
    const char *pause_trace = getenv("TJ_GC_PAUSE_TRACE");
    uint64_t pause_start = pause_trace && !strcmp(pause_trace, "1") ? tj_slice_clock() : 0;
    TJTrace t = {0};
    t.count = tj_heap_count;
    if (!tj_index_prepare(&t)) {
        fputs("TJ: out of memory preparing GC trace index\n", stderr);
        abort();
    }
    tj_profile_end(TJ_PROF_GC_INDEX, phase);
    phase = tj_profile_start();
    TJScanStats root_stats = {.pages = tj_gc_pages};
    for (TJMutator *m = tj_mutators; m; m = m->next) {
        for (TJGCFrame *frame = m->frames; frame; frame = frame->prev) {
            if (tj_gc_batch_roots && frame->count >= TJ_REF_BATCH)
                tj_scan_words(&t, frame->roots, frame->count * sizeof(void *), &root_stats, 0);
            else
                for (size_t j = 0; j < frame->count; j++)
                    tj_mark_candidate(&t, (uintptr_t)frame->roots[j]);
        }
        tj_mark_candidate(&t, (uintptr_t)m->error);
        if (m->compiler_cache) {
            for (size_t j = 0; j < TJ_COMPILER_LOCAL_INT_CACHE; j++)
                if (m->compiler_cache->ints[j])
                    tj_mark_candidate(&t, (uintptr_t)m->compiler_cache->ints[j]);
            for (size_t j = 0; j < TJ_COMPILER_LOCAL_TEXT_CACHE; j++)
                if (m->compiler_cache->texts[j])
                    tj_mark_candidate(&t, (uintptr_t)m->compiler_cache->texts[j]);
        }
    }
    for (size_t j = 0; j < tj_module_global_capacity; j++)
        tj_mark_candidate(&t, (uintptr_t)tj_module_globals[j]);
    if (tj_compiler_cache_enabled) {
        for (size_t i = 0; i < TJ_COMPILER_DENSE_INT_CACHE; i++)
            if (tj_compiler_dense_int_cache[i])
                tj_mark_candidate(&t, (uintptr_t)tj_compiler_dense_int_cache[i]);
        for (size_t i = 0; i < TJ_COMPILER_INT_CACHE; i++)
            if (tj_compiler_int_cache[i])
                tj_mark_candidate(&t, (uintptr_t)tj_compiler_int_cache[i]);
        for (size_t i = 0; i < TJ_COMPILER_TEXT_CACHE; i++)
            if (tj_compiler_text_cache[i])
                tj_mark_candidate(&t, (uintptr_t)tj_compiler_text_cache[i]);
        if (tj_compiler_r4_cache)
            for (size_t i = 0; i < TJ_COMPILER_SCHEMA_CACHE; i++)
                if (tj_compiler_schemas[i].names)
                    tj_mark_candidate(&t, (uintptr_t)tj_compiler_schemas[i].names);
    }
    for (size_t i = 0; i < 2; i++)
        tj_mark_candidate(&t,
                          (uintptr_t)atomic_load_explicit(&tj_bool_boxes[i], memory_order_acquire));
    if (atomic_load_explicit(&tj_byte_boxes_used, memory_order_acquire))
        for (size_t i = 0; i < 256; i++)
            tj_mark_candidate(
                &t, (uintptr_t)atomic_load_explicit(&tj_byte_boxes[i], memory_order_acquire));
    for (size_t j = 0; j < tj_task_slots; j++)
        if (tj_tasks[j].used) {
            tj_mark_candidate(&t, (uintptr_t)tj_tasks[j].arg);
            tj_mark_candidate(&t, (uintptr_t)tj_tasks[j].result);
            tj_mark_candidate(&t, (uintptr_t)tj_tasks[j].error);
        }
    for (size_t j = 0; j < TJ_SYNC_BUCKETS; j++)
        for (TJSync *c = tj_sync[j]; c; c = c->next)
            if (c->kind == TJ_CHANNEL) {
                size_t capacity = c->cap ? c->cap : 1;
                for (size_t k = 0; k < c->count; k++)
                    tj_mark_candidate(&t, (uintptr_t)c->items[(c->head + k) % capacity]);
            }
    pthread_mutex_lock(&tj_net_lock);
    for (size_t j = 0; j < TJ_NET_JOBS; j++)
        for (size_t k = 0; k < 3; k++)
            tj_mark_candidate(&t, (uintptr_t)tj_net_roots[j][k]);
    pthread_mutex_unlock(&tj_net_lock);
    /* Remembered owners are initial mark work, even when unreachable
     * from current roots: a minor collection retains the old generation.
     * Each listed owner appears exactly once; normal young references use
     * mark bits. The combined queue fits in the total heap index capacity. */
    size_t work_count = t.count;
    if (tj_gc_minor) {
        size_t remembered = 0;
        for (unsigned shard = 0; shard < TJ_HEAP_SHARDS; shard++)
            for (TJHeap *h = tj_remembered_heads[shard]; h; h = h->h.gen_next) {
                if (!tj_gc_old(h) || h->h.atomic ||
                    !atomic_load_explicit(&h->h.remembered, memory_order_relaxed) ||
                    t.used >= t.count)
                    abort();
                t.queue[t.used++] = h;
                remembered++;
            }
        tj_gc_remembered_scans += remembered;
        work_count = atomic_load_explicit(&tj_young_count, memory_order_relaxed) + remembered;
    }
    tj_profile_end(TJ_PROF_GC_ROOTS, phase);
    phase = tj_profile_start();
    /* Major tuning uses whole-heap survival history. Minor work has a
     * different survival distribution; use the worker heuristic directly. */
    unsigned requested = tj_gc_select_workers(work_count), mark_workers = 1;
    int parallel = requested > 1;
    uint64_t tune_start = tj_gc_tune_current ? tj_slice_clock() : 0;
    if (parallel) {
        if (pthread_mutex_init(&t.mark_lock, NULL))
            abort();
        if (pthread_cond_init(&t.mark_ready, NULL))
            abort();
        atomic_init(&t.idle, 0);
        t.parallel = 1;
        mark_workers = tj_gc_run_workers(requested, tj_gc_mark_worker, &t);
        pthread_cond_destroy(&t.mark_ready);
        pthread_mutex_destroy(&t.mark_lock);
    } else {
        /* Depth-first traversal keeps a freshly discovered object's children
         * close to the parent in the cache. Mark bits prevent duplicate pushes;
         * the root queue becomes a bounded LIFO stack in serial mode. */
        TJScanStats stats = {.pages = tj_gc_pages};
        while (t.used)
            tj_scan_object(&t, t.queue[--t.used], &stats, 0);
        if (tj_profile_enabled) {
            atomic_fetch_add_explicit(&tj_precise_scans, stats.precise, memory_order_relaxed);
            atomic_fetch_add_explicit(&tj_ref_batches, stats.batches, memory_order_relaxed);
        }
    }
    tj_profile_end(TJ_PROF_GC_MARK, phase);
    phase = tj_profile_start();
    unsigned sweep_request = tj_gc_choose_sweep(work_count, mark_workers), sweep_workers = 1;
    if (sweep_request > 1) {
        TJSweepWork work;
        atomic_init(&work.next, 0);
        sweep_workers = tj_gc_run_workers(sweep_request, tj_gc_sweep_worker, &work);
    } else
        for (unsigned shard = 0; shard < TJ_HEAP_SHARDS; shard++)
            tj_gc_sweep_shard(shard);
    if (sweep_workers > 1 || tj_gc_sweep_adaptive) {
        if (!tj_gc_parallel_reported || tj_gc_last_worker_count != mark_workers ||
            tj_gc_last_sweep_count != sweep_workers) {
            tj_gc_parallel_reported = 1;
            const char *trace = getenv("TJ_GC_TRACE");
            if (trace && !strcmp(trace, "1"))
                fprintf(stderr, "TJ parallel GC: mark_workers=%u sweep_workers=%u\n", mark_workers,
                        sweep_workers);
        }
    }
    tj_gc_last_sweep_count = sweep_workers;
    tj_profile_end(TJ_PROF_GC_RECLAIM, phase);
    if (tune_start)
        tj_gc_record_timing(mark_workers, work_count, tj_slice_clock() - tune_start);
    if (tj_gc_auto && tj_gc_last_worker_count != mark_workers) {
        const char *trace = getenv("TJ_GC_TRACE");
        if (trace && !strcmp(trace, "1"))
            fprintf(stderr, "TJ GC auto: workers=%u objects=%zu pool_helpers=%u\n", mark_workers,
                    t.count, tj_gc_pool_size);
    }
    tj_gc_last_worker_count = mark_workers;
    tj_stats_snapshot();
    tj_gc_previous_index_count = t.count;
    tj_gc_previous_index_live = tj_heap_count;
    if (tj_gc_minor) {
        tj_gc_previous_minor_count = young_count_before;
        size_t dead = t.count - tj_heap_count;
        tj_gc_previous_minor_live = dead < young_count_before ? young_count_before - dead : 0;
    } else {
        tj_gc_previous_count = t.count;
        tj_gc_previous_live = tj_heap_count;
    }
    tj_gc_collections++;
    tj_gc_last_collection = tj_gc_allocations;
    if (tj_gc_generational) {
        if (tj_gc_minor) {
            tj_gc_minors++;
            tj_gc_minor_streak++;
        } else {
            tj_gc_majors++;
            tj_gc_minor_streak = 0;
        }
        /* The next nursery budget is independent of old heap growth. Live
         * young survivors receive an additional allocation budget, avoiding
         * repeated collection without any allocation progress. */
        size_t live = atomic_load_explicit(&tj_young_bytes, memory_order_relaxed);
        if (tj_gc_nursery_adaptive)
            tj_gc_update_nursery(before, tj_heap_bytes, young_before, live);
        tj_gc_threshold = live > SIZE_MAX - tj_gc_nursery ? SIZE_MAX : live + tj_gc_nursery;
    } else
        tj_gc_threshold = tj_gc_next_threshold(tj_heap_bytes, before);
    if (pause_start)
        fprintf(stderr, "TJ GC pause: kind=%s ns=%llu objects=%zu workers=%u\n",
                tj_gc_minor ? "minor" : "major",
                (unsigned long long)(tj_slice_clock() - pause_start), t.count, mark_workers);
    const char *stats = getenv("TJ_GC_TRACE");
    if (stats && !strcmp(stats, "1"))
        fprintf(stderr, "TJ GC: collections=%zu live=%zu allocations=%zu\n", tj_gc_collections,
                tj_heap_bytes, tj_heap_count);
    if (stats && !strcmp(stats, "1") && tj_gc_generational)
        fprintf(stderr,
                "TJ GC generation: kind=%s minor=%zu major=%zu promoted=%zu remembered_scans=%zu "
                "cleaned=%zu\n",
                tj_gc_minor ? "minor" : "major", tj_gc_minors, tj_gc_majors,
                atomic_load(&tj_gc_promoted), tj_gc_remembered_scans, atomic_load(&tj_gc_cleaned));
    if (stats && !strcmp(stats, "1") && tj_gc_adaptive && !tj_gc_generational)
        fprintf(stderr, "TJ GC adaptive: before=%zu live=%zu threshold=%zu\n", before,
                (size_t)tj_heap_bytes, (size_t)tj_gc_threshold);
}
/* Poll only from generated TJ code, after returning from runtime helpers and
 * recording their result. A C helper can allocate any number of temporaries
 * without triggering a collection in the middle of an operation. */
void tj_gc_poll(void) {
    if (!tj_current_mutator || !tj_gc_frames)
        return;
    if (tj_parallel_mode) {
        /* The overwhelmingly common safepoint has no pending collection. The
         * atomic flag is a hint only: the slow path rechecks under the locks. */
        if (!atomic_load_explicit(&tj_gc_requested, memory_order_acquire) &&
            (tj_gc_disabled ||
             (!tj_gc_stress_every && !atomic_load_explicit(&tj_gc_due, memory_order_relaxed))))
            return;
        tj_heap_publish();
        pthread_mutex_lock(&tj_world_lock);
        if (tj_gc_requested) {
            uint64_t waiting = tj_profile_start();
            tj_active_remove(tj_current_mutator);
            while (tj_gc_requested)
                pthread_cond_wait(&tj_world_changed, &tj_world_lock);
            tj_active_add(tj_current_mutator);
            pthread_mutex_unlock(&tj_world_lock);
            tj_profile_end(TJ_PROF_GC_WAIT, waiting);
            return;
        }
        atomic_exchange_explicit(&tj_gc_due, 0, memory_order_relaxed);
        pthread_mutex_lock(&tj_heap_lock);
        int collect =
            !tj_gc_disabled && tj_gc_last_collection != tj_stats_total(2) &&
            ((tj_gc_generational ? atomic_load_explicit(&tj_young_bytes, memory_order_relaxed)
                                 : tj_stats_total(0)) >= tj_gc_threshold ||
             (tj_gc_stress_every && ++tj_gc_polls % tj_gc_stress_every == 0));

        pthread_mutex_unlock(&tj_heap_lock);
        if (collect) {
            unsigned participants = tj_active_mutators;
            uint64_t waiting = tj_profile_start();
            tj_gc_requested = 1;
            while (tj_active_mutators > 1)
                pthread_cond_wait(&tj_world_changed, &tj_world_lock);
            tj_profile_end(TJ_PROF_GC_WAIT, waiting);
            /* All other mutators are now parked. No managed C temporaries are
             * unrooted at their park points, and the heap list is stable. */
            if (participants > 1 && !tj_multi_gc_reported) {
                const char *trace = getenv("TJ_PARALLEL_TRACE");
                if (trace && !strcmp(trace, "1")) {
                    fprintf(stderr,
                            "TJ managed GC barrier participants=%u active_at_collection=%u\n",
                            participants, tj_active_mutators);
                    tj_multi_gc_reported = 1;
                }
            }
            uint64_t collecting = tj_profile_start();
            tj_collect_heap();
            tj_profile_end(TJ_PROF_GC_SWEEP, collecting);
            atomic_store_explicit(&tj_gc_due,
                                  (tj_gc_generational
                                       ? atomic_load_explicit(&tj_young_bytes, memory_order_relaxed)
                                       : tj_heap_bytes) >= tj_gc_threshold,
                                  memory_order_relaxed);
            tj_gc_requested = 0;
            pthread_cond_broadcast(&tj_world_changed);
        }
        pthread_mutex_unlock(&tj_world_lock);
        return;
    }
    if (!tj_gc_disabled && tj_gc_last_collection != tj_gc_allocations &&
        ((tj_gc_generational ? atomic_load_explicit(&tj_young_bytes, memory_order_relaxed)
                             : tj_heap_bytes) >= tj_gc_threshold ||
         (tj_gc_stress_every && ++tj_gc_polls % tj_gc_stress_every == 0))) {
        uint64_t collecting = tj_profile_start();
        tj_collect_heap();
        tj_profile_end(TJ_PROF_GC_SWEEP, collecting);
    }
    if (tj_tasks_running && ++tj_current_mutator->polls % 64 == 0) {
        uint64_t now = tj_slice_clock(), start = tj_current_mutator->slice_started_ns;
        if (!now || !start || now - start >= 1000000ULL) {
            tj_mutator_release();
            tj_mutator_acquire();
            tj_current_mutator->slice_started_ns = tj_slice_clock();
        }
    }
}
static void tj_heap_publish(void) {
    if (!tj_pending_heap_count)
        return;
    unsigned shard = tj_heap_shard;
    size_t bytes = 0, count = 0;
    unsigned canceled = 0;
    tj_profile_shard_lock(shard);
    for (unsigned i = 0; i < tj_pending_heap_count; i++) {
        TJHeap *h = tj_pending_heap[i];
        unsigned char expected = 0;
        if (!atomic_compare_exchange_strong_explicit(&h->h.registration, &expected, 1,
                                                     memory_order_acq_rel, memory_order_acquire)) {
            if (expected != 2)
                abort();
            tj_pending_heap[canceled++] = h;
            continue;
        }
        h->h.next = tj_heap_heads[shard];
        if (h->h.next)
            h->h.next->h.prev = h;
        tj_heap_heads[shard] = h;
        if (tj_gc_generational)
            tj_gen_link(&tj_young_heads[shard], h);
        bytes += h->h.size;
        count++;
    }
    if (tj_gc_generational) {
        atomic_fetch_add_explicit(&tj_young_bytes, bytes, memory_order_relaxed);
        atomic_fetch_add_explicit(&tj_young_count, count, memory_order_relaxed);
    }
    atomic_fetch_add_explicit(&tj_heap_stats[shard].bytes, bytes, memory_order_relaxed);
    atomic_fetch_add_explicit(&tj_heap_stats[shard].count, count, memory_order_relaxed);
    atomic_fetch_add_explicit(&tj_heap_stats[shard].allocations, tj_pending_heap_count,
                              memory_order_relaxed);
    if (tj_profile_enabled || tj_compiler_alloc_trace)
        atomic_fetch_add_explicit(&tj_heap_stats[shard].requested_bytes, tj_pending_heap_bytes,
                                  memory_order_relaxed);
    size_t published =
        atomic_fetch_add_explicit(&tj_published_bytes, bytes, memory_order_relaxed) + bytes;
    pthread_mutex_unlock(&tj_heap_shards[shard]);
    for (unsigned i = 0; i < canceled; i++)
        tj_storage_free(tj_pending_heap[i]);
    tj_pending_heap_count = 0;
    tj_pending_heap_bytes = 0;
    if (!tj_gc_disabled &&
        (tj_gc_generational
             ? atomic_load_explicit(&tj_young_bytes, memory_order_relaxed)
             : published) >= atomic_load_explicit(&tj_gc_threshold, memory_order_relaxed))
        atomic_store_explicit(&tj_gc_due, 1, memory_order_relaxed);
}
enum { TJ_ALLOC_ATOMIC = 1u, TJ_ALLOC_INDIVIDUAL = 2u };

static void *tj_heap_alloc_at(size_t n, unsigned flags, unsigned line, const char *function) {
    tj_gc_setup();
    if (tj_gc_required && !tj_gc_frames) {
        fputs("TJ: GC required but compiler roots are absent\n", stderr);
        abort();
    }
    if (!n)
        n = 1;
    if (n > SIZE_MAX - sizeof(TJHeap))
        return NULL;
    if (tj_parallel_mode && tj_parallel_trace_enabled) {
        unsigned active = atomic_fetch_add(&tj_allocating, 1) + 1,
                 peak = atomic_load(&tj_allocating_peak);
        while (active > peak && !atomic_compare_exchange_weak(&tj_allocating_peak, &peak, active)) {
        }
        if (active > peak) {
            const char *trace = getenv("TJ_PARALLEL_TRACE");
            if (trace && !strcmp(trace, "1"))
                fprintf(stderr, "TJ simultaneous allocations=%u\n", active);
        }
    }
    TJHeap *h = tj_storage_alloc(n, !(flags & TJ_ALLOC_INDIVIDUAL));
    if (tj_parallel_mode && tj_parallel_trace_enabled)
        atomic_fetch_sub(&tj_allocating, 1);
    if (!h)
        return NULL;
    unsigned shard = tj_heap_shard;
    /* Serial compiler allocations are clustered into independent sweep lists.
     * No concurrent mutator access until transition; slab refcounts are atomic. */
    if (!tj_parallel_mode && tj_compiler_parallel_sweep)
        shard = (unsigned)((atomic_load_explicit(&tj_gc_allocations, memory_order_relaxed) / 256) %
                           TJ_HEAP_SHARDS);
    h->h.shard = (unsigned char)shard;
    h->h.size = n;
    h->h.atomic = !!(flags & TJ_ALLOC_ATOMIC);
    h->h.layout = 0;
    h->h.age = 0;
    h->h.tracked = 0;
    h->h.clean_candidate = 0;
    atomic_init(&h->h.remembered, 0);
    h->h.index_slot = 0;
    atomic_init(&h->h.marked, 0);
    atomic_init(&h->h.object_busy, 0);
    atomic_init(&h->h.owner, 0);
    atomic_init(&h->h.registration, 1);
    if (tj_parallel_mode) {
        atomic_store_explicit(&h->h.registration, 0, memory_order_relaxed);
        tj_pending_heap[tj_pending_heap_count++] = h;
        if (n > SIZE_MAX - tj_pending_heap_bytes)
            abort();
        tj_pending_heap_bytes += n;
        if (tj_pending_heap_count == tj_heap_batch_limit ||
            tj_pending_heap_bytes >= tj_heap_batch_bytes || tj_gc_disabled)
            tj_heap_publish();
        tj_alloc_site_record(line, function, n);
        return h + 1;
    }
    size_t bytes = tj_heap_bytes;
    if (n > SIZE_MAX - bytes) {
        tj_storage_free(h);
        return NULL;
    }
    tj_heap_bytes = bytes + n;
    h->h.next = tj_heap_heads[shard];
    if (h->h.next)
        h->h.next->h.prev = h;
    tj_heap_heads[shard] = h;
    tj_heap_count++;
    tj_gc_allocations++;
    if (tj_profile_enabled || tj_compiler_alloc_trace) {
        atomic_fetch_add_explicit(&tj_heap_stats[shard].requested_bytes, n, memory_order_relaxed);
        tj_peak_update(&tj_gc_observed_peak_payload, tj_heap_bytes);
        tj_peak_update(&tj_gc_observed_peak_objects, tj_heap_count);
    }
    if (tj_gc_generational) {
        tj_gen_link(&tj_young_heads[shard], h);
        atomic_fetch_add_explicit(&tj_young_bytes, n, memory_order_relaxed);
        atomic_fetch_add_explicit(&tj_young_count, 1, memory_order_relaxed);
    }
    tj_alloc_site_record(line, function, n);
    return h + 1;
}

static void *tj_heap_malloc_at(size_t n, unsigned line, const char *function) {
    return tj_heap_alloc_at(n, 0, line, function);
}
static void *tj_heap_atomic_at(size_t n, unsigned line, const char *function) {
    return tj_heap_alloc_at(n, TJ_ALLOC_ATOMIC, line, function);
}
static void *tj_heap_calloc_at(size_t n, size_t z, unsigned line, const char *function) {
    if (z && n > SIZE_MAX / z)
        return NULL;
    return tj_heap_malloc_at(n * z, line, function);
}
#define tj_heap_alloc(n, atomic)                                                                   \
    tj_heap_alloc_at((n), (atomic) ? TJ_ALLOC_ATOMIC : 0, __LINE__, __func__)
#define tj_heap_malloc(n) tj_heap_malloc_at((n), __LINE__, __func__)
#define tj_heap_atomic(n) tj_heap_atomic_at((n), __LINE__, __func__)
#define tj_heap_calloc(n, z) tj_heap_calloc_at((n), (z), __LINE__, __func__)
static void tj_heap_free(void *p) {
    if (!p)
        return;
    TJHeap *h = (TJHeap *)p - 1;
    unsigned shard = h->h.shard;
    if (tj_parallel_mode) {
        unsigned char expected = 0;
        if (atomic_compare_exchange_strong_explicit(&h->h.registration, &expected, 2,
                                                    memory_order_acq_rel, memory_order_acquire))
            return;
        if (expected != 1)
            abort();
        tj_profile_shard_lock(shard);
    }
    tj_unlink_heap(h);
    if (tj_parallel_mode)
        pthread_mutex_unlock(&tj_heap_shards[shard]);
}
static void *tj_heap_realloc_at(void *p, size_t n, unsigned line, const char *function) {
    if (!p)
        return tj_heap_malloc_at(n, line, function);
    if (!n)
        n = 1;
    void *volatile root = p;
    TJHeap *h = (TJHeap *)p - 1;
    size_t old = h->h.size;
    void *q = tj_heap_alloc_at(n, h->h.atomic ? TJ_ALLOC_ATOMIC : 0, line, function);
    if (!q)
        return NULL;
    memcpy(q, root, n < old ? n : old);
    tj_heap_free(root);
    return q;
}
#define tj_heap_realloc(p, n) tj_heap_realloc_at((p), (n), __LINE__, __func__)
/* A bounded, lazy native pool for calls without a readiness API (disk,
 * resolver, child processes). Jobs own unmanaged snapshots; the waiting
 * fiber/stack lives until the release/acquire completion handshake. */
static pthread_mutex_t tj_blocking_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t tj_blocking_ready = PTHREAD_COND_INITIALIZER;
static TJBlockingJob *tj_blocking_head, **tj_blocking_tail = &tj_blocking_head;
static unsigned tj_blocking_workers, tj_blocking_active;
static size_t tj_blocking_queued;
static pthread_t tj_blocking_threads[16];
static int tj_blocking_stop;
static _Atomic size_t tj_blocking_jobs;
static void *tj_blocking_worker(void *unused) {
    (void)unused;
    for (;;) {
        pthread_mutex_lock(&tj_blocking_lock);
        while (!tj_blocking_head && !tj_blocking_stop)
            pthread_cond_wait(&tj_blocking_ready, &tj_blocking_lock);
        if (tj_blocking_stop && !tj_blocking_head) {
            pthread_mutex_unlock(&tj_blocking_lock);
            break;
        }
        TJBlockingJob *job = tj_blocking_head;
        tj_blocking_queued--;
        tj_blocking_active++;
        tj_blocking_head = job->next;
        if (!tj_blocking_head)
            tj_blocking_tail = &tj_blocking_head;
        pthread_mutex_unlock(&tj_blocking_lock);
        errno = 0;
        job->run(job->arg);
        job->error = errno;
        atomic_store_explicit(&job->done, 1, memory_order_release);
        /* Do not access job after publishing completion: its fiber may resume. */
        pthread_mutex_lock(&tj_blocking_lock);
        tj_blocking_active--;
        pthread_mutex_unlock(&tj_blocking_lock);
        tj_fiber_wake();
    }
    return NULL;
}
/* Caller holds tj_blocking_lock. Count queued demand as well as active jobs:
 * a signaled but not yet scheduled worker cannot service two jobs at once. */
static int tj_blocking_submit_locked(TJBlockingJob *job) {
    unsigned max = (unsigned)tj_gc_env_size("TJ_BLOCKING_WORKERS", 4);
    if (max < 1)
        max = 1;
    if (max > 16)
        max = 16;
    if (tj_blocking_workers < max &&
        (size_t)tj_blocking_active + tj_blocking_queued >= tj_blocking_workers) {
        if (!pthread_create(&tj_blocking_threads[tj_blocking_workers], NULL, tj_blocking_worker,
                            NULL))
            tj_blocking_workers++;
    }
    if (!tj_blocking_workers)
        return 0;
    job->next = NULL;
    *tj_blocking_tail = job;
    tj_blocking_tail = &job->next;
    tj_blocking_queued++;
    atomic_fetch_add_explicit(&tj_blocking_jobs, 1, memory_order_relaxed);
    pthread_cond_signal(&tj_blocking_ready);
    return 1;
}
static int tj_blocking_submit(TJBlockingJob *job) {
    pthread_mutex_lock(&tj_blocking_lock);
    int submitted = tj_blocking_submit_locked(job);
    pthread_mutex_unlock(&tj_blocking_lock);
    return submitted;
}
/* The parallel compiler calls the affected ABI helpers under the writer
 * gate. Copy all managed inputs before this call, and do not allocate or
 * mutate managed values until the gate is reacquired. Main/pthread callers
 * park their own mutator; stackful callers park only their fiber. */
static void tj_blocking_run(void (*run)(void *), void *arg) {
    if (!tj_parallel_mode) {
        run(arg);
        return;
    }
    if (tj_running_fiber) {
        TJBlockingJob job = {.run = run, .arg = arg};
        atomic_init(&job.done, 0);
        if (tj_blocking_submit(&job)) {
            if (!atomic_load_explicit(&job.done, memory_order_acquire))
                tj_fiber_wait_blocking(&job);
            if (!atomic_load_explicit(&job.done, memory_order_acquire))
                abort();
            errno = job.error;
            return;
        }
    }
    tj_rt_unlock();
    tj_world_park();
    run(arg);
    int error = errno;
    tj_world_resume();
    tj_rt_lock();
    errno = error;
}

static char *tj_heap_strdup_at(const char *s, unsigned line, const char *function) {
    size_t n = strlen(s) + 1;
    char *p = tj_heap_atomic_at(n, line, function);
    if (p)
        memcpy(p, s, n);
    return p;
}

#define tj_heap_strdup(s) tj_heap_strdup_at((s), __LINE__, __func__)

extern char **environ;
static int tj_mutable_tag(int t) {
    return t == A || t == M || t == O || t == Z;
}
static V *tj_make_at(int t, unsigned flags, unsigned line, const char *function) {
    if (t == N || t == B || t == I || t == F || t == TJ_TASK_HANDLE)
        flags |= TJ_ALLOC_ATOMIC;
    V *v = tj_heap_alloc_at(sizeof(V), flags, line, function);
    if (!v) {
        fputs("TJ: out of memory allocating boxed value\n", stderr);
        abort();
    }
    v->tag = t;
    if (t == O)
        atomic_init(&v->x.o.field_hint, 0);
    ((TJHeap *)v - 1)->h.layout = tj_value_layouts[t];
    if (tj_ownership_enabled && tj_mutable_tag(t))
        atomic_store_explicit(&((TJHeap *)v - 1)->h.owner, tj_owner_id, memory_order_relaxed);
    return v;
}
#define make(t) tj_make_at((t), 0, __LINE__, __func__)
/* Published scalar cache entries outlive function and compiler scratch slabs. */
#define tj_make_cached_scalar(t) tj_make_at((t), TJ_ALLOC_INDIVIDUAL, __LINE__, __func__)
/* Null has no payload or identity. It never needs a managed allocation. */
V *tj_null(void) {
    static V null_value = {.tag = N};
    return &null_value;
}
