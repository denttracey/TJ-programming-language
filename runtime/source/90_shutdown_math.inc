/* Quiescent process-exit cleanup. A task or foreign operation that remains
 * live at exit retains the old process-exit semantics; do not free its roots
 * or join potentially unbounded operations. */
static int tj_shutdown_complete;
static void tj_runtime_shutdown(void) {
    if (tj_shutdown_complete || !tj_gc_initialized)
        return;
    int trace = tj_gc_env_size("TJ_SHUTDOWN_TRACE", 0) != 0;
    if (tj_current_mutator != &tj_main_mutator || tj_main_mutator.frames ||
        !pthread_equal(pthread_self(), tj_gc_owner)) {
        if (trace)
            fprintf(stderr, "TJ runtime shutdown: skipped active frames or foreign owner\n");
        return;
    }
    if (tj_parallel_mode) {
        if (pthread_mutex_trylock(&tj_object_lock)) {
            if (trace)
                fprintf(stderr, "TJ runtime shutdown: skipped busy writer\n");
            return;
        }
    }
    if (tj_tasks_running) {
        if (tj_parallel_mode)
            pthread_mutex_unlock(&tj_object_lock);
        if (trace)
            fprintf(stderr, "TJ runtime shutdown: skipped live tasks\n");
        return;
    }
    pthread_mutex_lock(&tj_net_lock);
    for (unsigned i = 0; i < TJ_NET_JOBS; i++)
        if (tj_net_jobs[i].id && !tj_net_jobs[i].done) {
            pthread_mutex_unlock(&tj_net_lock);
            if (tj_parallel_mode)
                pthread_mutex_unlock(&tj_object_lock);
            if (trace)
                fprintf(stderr, "TJ runtime shutdown: skipped active network jobs\n");
            return;
        }
    for (unsigned i = 0; i < TJ_NET_JOBS; i++)
        if (tj_net_jobs[i].id)
            tj_net_clear(&tj_net_jobs[i]);
    pthread_mutex_unlock(&tj_net_lock);
    if (tj_parallel_mode)
        pthread_mutex_unlock(&tj_object_lock);
    if (tj_parallel_mode) {
        pthread_mutex_lock(&tj_pool_lock);
        tj_pool_stop = 1;
        atomic_fetch_add(&tj_fiber_epoch, 1);
        tj_pool_notify_locked(1);
        unsigned workers = atomic_load(&tj_pool_workers);
        pthread_mutex_unlock(&tj_pool_lock);
        for (unsigned i = 0; i < workers; i++) {
            if (pthread_join(tj_pool_threads[i], NULL))
                abort();
            pthread_mutex_destroy(&tj_pool_queues[i].lock);
        }
        pthread_mutex_lock(&tj_blocking_lock);
        tj_blocking_stop = 1;
        pthread_cond_broadcast(&tj_blocking_ready);
        pthread_mutex_unlock(&tj_blocking_lock);
        for (unsigned i = 0; i < tj_blocking_workers; i++)
            if (pthread_join(tj_blocking_threads[i], NULL))
                abort();
    } else {
        tj_mutator_release();
        for (size_t i = 0; i < tj_task_slots; i++)
            if (tj_tasks[i].used && pthread_join(tj_tasks[i].thread, NULL))
                abort();
        tj_mutator_acquire();
    }
    tj_gc_pool_shutdown();
    /* Foreign state is only touched after task/helper completion. */
    tj_async_seed_clear();
    if (tj_curl_lib) {
        tj_curl_easy_cleanup_fn easy =
            (tj_curl_easy_cleanup_fn)dlsym(tj_curl_lib, "curl_easy_cleanup");
        int (*multi)(void *) = dlsym(tj_curl_lib, "curl_multi_cleanup");
        if (easy && tj_seed_cached_easy)
            easy(tj_seed_cached_easy);
        tj_seed_cached_easy = NULL;
        if (multi && tj_seed_cached_multi)
            multi(tj_seed_cached_multi);
        tj_seed_cached_multi = NULL;
        if (multi && tj_async_seed.multi)
            multi(tj_async_seed.multi);
        tj_async_seed.multi = NULL;
        /* Keep the dynamic library loaded until OS teardown: a platform resolver
         * may own TLS beyond an easy-handle cleanup. */
    }
    tj_gui_os_close();
    tj_heap_publish();
    tj_slab_retire();
    if (tj_profile_enabled) {
        tj_stats_snapshot();
        tj_peak_update(&tj_gc_observed_peak_payload, tj_heap_bytes);
        tj_peak_update(&tj_gc_observed_peak_objects, tj_heap_count);
    }
    for (unsigned i = 0; i < TJ_SYNC_BUCKETS; i++) {
        TJSync *s = tj_sync[i];
        while (s) {
            TJSync *next = s->next;
            tj_libc_free(s->items);
            tj_libc_free(s);
            s = next;
        }
        tj_sync[i] = NULL;
    }
    tj_libc_free(tj_module_globals);
    tj_module_globals = NULL;
    tj_module_global_capacity = 0;
    for (unsigned i = 0; i < TJ_HEAP_SHARDS; i++) {
        TJHeap *h = tj_heap_heads[i];
        while (h) {
            TJHeap *next = h->h.next;
            tj_storage_free(h);
            h = next;
        }
        tj_heap_heads[i] = NULL;
        tj_young_heads[i] = tj_remembered_heads[i] = NULL;
    }
    atomic_store(&tj_young_bytes, 0);
    atomic_store(&tj_young_count, 0);
    tj_libc_free(tj_trace_index);
    tj_libc_free(tj_trace_queue);
    tj_trace_index = tj_trace_queue = NULL;
    tj_trace_capacity = tj_trace_index_count = 0;
    memset(tj_tasks, 0, sizeof(tj_tasks));
    tj_libc_free(tj_main_mutator.compiler_cache);
    tj_main_mutator.compiler_cache = NULL;
    tj_compiler_final_read_region = 0;
    tj_main_mutator.error = NULL;
    tj_pending_error = NULL;
    atomic_store(&tj_pool_workers, 0);
    tj_blocking_workers = 0;
    tj_gc_pool_size = 0;
    tj_heap_count = 0;
    tj_heap_bytes = 0;
    atomic_store(&tj_published_bytes, 0);
    for (unsigned i = 0; i < TJ_HEAP_SHARDS; i++) {
        atomic_store(&tj_heap_stats[i].bytes, 0);
        atomic_store(&tj_heap_stats[i].count, 0);
    }
    tj_shutdown_complete = 1;
    if (trace)
        fprintf(stderr, "TJ runtime shutdown: quiescent cleanup complete\n");
}
/* Phase G: boxed native libm bridge. Public wrappers translate failures. */
static int tj_math_number(V *v, double *out) {
    if (!v || (v->tag != F && v->tag != I))
        return 0;
    *out = v->tag == F ? v->x.f : (double)v->x.i;
    return 1;
}
static V *tj_math_bad(void) {
    return tj_throw(tj_string("domain"));
}
static V *tj_math_range(void) {
    return tj_throw(tj_string("overflow"));
}
static V *tj_math_result(double r, int nan_input, int finite_input) {
    if (isnan(r) && !nan_input)
        return tj_math_bad();
    if (isinf(r) && finite_input)
        return tj_math_range();
    return tj_float(r);
}
V *tj_math_unary(V *op, V *v) {
    double x, r;
    if (!op || op->tag != I || !tj_math_number(v, &x))
        return tj_math_bad();
    switch (op->x.i) {
    case 0:
        return tj_float(fabs(x));
    case 1:
        r = sqrt(x);
        break;
    case 2:
        r = cbrt(x);
        break;
    case 3:
        r = exp(x);
        break;
    case 4:
        r = expm1(x);
        break;
    case 5:
        if (x <= 0)
            return tj_math_bad();
        r = log(x);
        break;
    case 6:
        if (x <= 0)
            return tj_math_bad();
        r = log2(x);
        break;
    case 7:
        if (x <= 0)
            return tj_math_bad();
        r = log10(x);
        break;
    case 8:
        if (x <= -1)
            return tj_math_bad();
        r = log1p(x);
        break;
    case 9:
        r = sin(x);
        break;
    case 10:
        r = cos(x);
        break;
    case 11:
        r = tan(x);
        break;
    case 12:
        r = asin(x);
        break;
    case 13:
        r = acos(x);
        break;
    case 14:
        r = atan(x);
        break;
    case 15:
        r = sinh(x);
        break;
    case 16:
        r = cosh(x);
        break;
    case 17:
        r = tanh(x);
        break;
    case 18:
        r = asinh(x);
        break;
    case 19:
        r = acosh(x);
        break;
    case 20:
        if (fabs(x) >= 1)
            return tj_math_bad();
        r = atanh(x);
        break;
    case 21:
        if (x <= 0 && x == trunc(x))
            return tj_math_bad();
        r = tgamma(x);
        break;
    case 22: {
        if (isfinite(x) && x <= 0 && x == trunc(x))
            return tj_math_bad();
        int sign = 0;
        r = lgamma_r(x, &sign);
        break;
    }
    case 23:
        r = erf(x);
        break;
    case 24:
        r = erfc(x);
        break;
    case 25: {
        double i;
        return tj_float(modf(x, &i));
    }
    case 26: {
        double i;
        modf(x, &i);
        return tj_float(i);
    }
    case 27: {
        int e = 0;
        return tj_float(frexp(x, &e));
    }
    case 28:
        if (isnan(x) || isinf(x))
            return tj_float(fabs(x));
        x = fabs(x);
        r = nextafter(x, INFINITY);
        return tj_float(isinf(r) ? x - nextafter(x, 0) : r - x);
    case 29:
        return tj_float(INFINITY);
    case 30:
        return tj_float(NAN);
    case 31:
        r = exp2(x);
        break;
    default:
        return tj_math_bad();
    }
    return tj_math_result(r, isnan(x), isfinite(x));
}
V *tj_math_binary(V *op, V *a, V *b) {
    double x, y, r;
    if (!op || op->tag != I || !tj_math_number(a, &x) || !tj_math_number(b, &y))
        return tj_math_bad();
    switch (op->x.i) {
    case 0:
        if (x == 0 && y < 0 && isfinite(y))
            return tj_math_bad();
        r = pow(x, y);
        break;
    case 1:
        r = atan2(x, y);
        break;
    case 2:
        r = hypot(x, y);
        break;
    case 3:
        if (y == 0 && !isnan(x))
            return tj_math_bad();
        r = fmod(x, y);
        break;
    case 4:
        if (y == 0 && !isnan(x))
            return tj_math_bad();
        r = remainder(x, y);
        break;
    case 5:
        return tj_float(copysign(x, y));
    case 6:
        return tj_float(nextafter(x, y));
    case 7:
        return tj_float(fmin(x, y));
    case 8:
        return tj_float(fmax(x, y));
    default:
        return tj_math_bad();
    }
    return tj_math_result(r, isnan(x) || isnan(y), isfinite(x) && isfinite(y));
}
V *tj_math_fma(V *a, V *b, V *c) {
    double x, y, z;
    if (!tj_math_number(a, &x) || !tj_math_number(b, &y) || !tj_math_number(c, &z))
        return tj_math_bad();
    return tj_math_result(fma(x, y, z), isnan(x) || isnan(y) || isnan(z),
                          isfinite(x) && isfinite(y) && isfinite(z));
}
V *tj_math_predicate(V *op, V *v) {
    double x;
    if (!op || op->tag != I || !tj_math_number(v, &x))
        return tj_math_bad();
    switch (op->x.i) {
    case 0:
        return tj_bool(isfinite(x));
    case 1:
        return tj_bool(isnan(x));
    case 2:
        return tj_bool(isinf(x));
    case 3:
        return tj_bool(signbit(x));
    default:
        return tj_math_bad();
    }
}
V *tj_math_round(V *op, V *v) {
    double x, r;
    if (!op || op->tag != I || !tj_math_number(v, &x))
        return tj_math_bad();
    if (op->x.i == 4) {
        int e = 0;
        if (isfinite(x))
            frexp(x, &e);
        return tj_int(e);
    }
    if (isnan(x))
        return tj_math_bad();
    if (!isfinite(x))
        return tj_math_range();
    switch (op->x.i) {
    case 0:
        r = ceil(x);
        break;
    case 1:
        r = floor(x);
        break;
    case 2:
        r = trunc(x);
        break;
    case 3: {
        double lo = floor(x), f = x - lo;
        r = f < 0.5 ? lo : f > 0.5 ? lo + 1 : (fmod(lo, 2) == 0 ? lo : lo + 1);
        break;
    }
    default:
        return tj_math_bad();
    }
    if (r < -0x1p63 || r >= 0x1p63)
        return tj_math_range();
    return tj_int((int64_t)r);
}
V *tj_math_ldexp(V *v, V *e) {
    double x;
    if (!tj_math_number(v, &x) || !e || e->tag != I)
        return tj_math_bad();
    if (!isfinite(x) || x == 0)
        return tj_float(x);
    if (e->x.i > INT_MAX)
        return tj_math_range();
    if (e->x.i < INT_MIN)
        return tj_float(copysign(0, x));
    return tj_math_result(ldexp(x, (int)e->x.i), 0, 1);
}
static uint64_t tj_math_mag(int64_t x) {
    return x < 0 ? 0 - (uint64_t)x : (uint64_t)x;
}
static uint64_t tj_math_gcd(uint64_t a, uint64_t b) {
    while (b) {
        uint64_t r = a % b;
        a = b;
        b = r;
    }
    return a;
}
V *tj_math_integer(V *op, V *a, V *b) {
    if (!op || op->tag != I || !a || a->tag != I || !b || b->tag != I)
        return tj_math_bad();
    int64_t n = a->x.i, k = b->x.i;
    uint64_t r = 1;
    switch (op->x.i) {
    case 0:
        r = tj_math_gcd(tj_math_mag(n), tj_math_mag(k));
        break;
    case 1: {
        uint64_t x = tj_math_mag(n), y = tj_math_mag(k);
        if (!x || !y)
            return tj_int(0);
        x /= tj_math_gcd(x, y);
        if (x > (uint64_t)INT64_MAX / y)
            return tj_math_range();
        r = x * y;
        break;
    }
    case 2:
        if (n < 0)
            return tj_math_bad();
        if (n > 20)
            return tj_math_range();
        for (int64_t i = 2; i <= n; i++)
            r *= i;
        break;
    case 3: {
        if (n < 0)
            return tj_math_bad();
        uint64_t lo = 0, hi = UINT64_C(3037000500);
        while (lo + 1 < hi) {
            uint64_t mid = (lo + hi) / 2;
            if (mid <= (uint64_t)n / mid)
                lo = mid;
            else
                hi = mid;
        }
        r = lo;
        break;
    }
    case 4:
    case 5: {
        if (n < 0 || k < 0)
            return tj_math_bad();
        if (k > n)
            return tj_int(0);
        if (op->x.i == 4 && k > n - k)
            k = n - k;
        for (int64_t i = 1; i <= k; i++) {
            uint64_t x = (uint64_t)(n - i + 1), d = op->x.i == 4 ? (uint64_t)i : 1;
            uint64_t g = tj_math_gcd(x, d);
            x /= g;
            d /= g;
            g = tj_math_gcd(r, d);
            r /= g;
            d /= g;
            if (d != 1 || r > (uint64_t)INT64_MAX / x)
                return tj_math_range();
            r *= x;
        }
        break;
    }
    case 6:
        r = tj_math_mag(n);
        break;
    default:
        return tj_math_bad();
    }
    if (r > INT64_MAX)
        return tj_math_range();
    return tj_int((int64_t)r);
}
/* Accurate partials summation, bounded by binary64 exponent range. */
V *tj_math_fsum(V *a) {
    if (!a || a->tag != A)
        return tj_math_bad();
    double partials[2048];
    size_t n = 0;
    int pos = 0, neg = 0, nan = 0;
    for (int j = 0; j < a->x.a.n; j++) {
        double x;
        V scalar = {0};
        if (!tj_math_number(tj_array_view(&a->x.a, j, &scalar), &x))
            return tj_math_bad();
        if (isnan(x)) {
            nan = 1;
            continue;
        }
        if (isinf(x)) {
            if (x > 0)
                pos = 1;
            else
                neg = 1;
            continue;
        }
        size_t k = 0;
        for (size_t i = 0; i < n; i++) {
            double y = partials[i];
            if (fabs(x) < fabs(y)) {
                double t = x;
                x = y;
                y = t;
            }
            double hi = x + y;
            if (!isfinite(hi))
                return tj_math_range();
            double lo = y - (hi - x);
            if (lo != 0)
                partials[k++] = lo;
            x = hi;
        }
        if (k >= 2048)
            return tj_math_range();
        partials[k++] = x;
        n = k;
    }
    if (pos && neg)
        return tj_math_bad();
    if (nan)
        return tj_float(NAN);
    if (pos || neg)
        return tj_float(pos ? INFINITY : -INFINITY);
    double hi = 0, lo = 0;
    while (n) {
        double x = hi, y = partials[--n];
        hi = x + y;
        lo = y - (hi - x);
        if (lo != 0)
            break;
    }
    if (n && ((lo < 0 && partials[n - 1] < 0) || (lo > 0 && partials[n - 1] > 0))) {
        double y = lo * 2, x = hi + y;
        if (y == x - hi)
            hi = x;
    }
    return tj_math_result(hi, 0, 1);
}
