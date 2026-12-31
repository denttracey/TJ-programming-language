#define TJ_COUNT(a) (sizeof(a) / sizeof((a)[0]))
static uint32_t tj_utf8_code(const unsigned char *p, size_t n, size_t *width) {
    size_t w = tj_utf8_width(p, n);
    *width = w;
    if (!w)
        return 0;
    if (w == 1)
        return p[0] < 128 ? p[0] : 0xfffd;
    uint32_t code = p[0] & (0x7f >> w);
    for (size_t i = 1; i < w; i++)
        code = (code << 6) | (p[i] & 0x3f);
    return code;
}
static int tj_unicode_in(uint32_t code, const TJUnicodeRange *a, size_t n) {
    size_t lo = 0, hi = n;
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        if (a[mid].hi < code)
            lo = mid + 1;
        else
            hi = mid;
    }
    return lo < n && a[lo].lo <= code;
}
static int tj_unicode_digit(uint32_t c) {
    return c < 128 ? (c >= '0' && c <= '9') : tj_unicode_in(c, tj_u_digit, TJ_COUNT(tj_u_digit));
}
static int tj_unicode_letter(uint32_t c) {
    return c < 128 ? ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z'))
                   : tj_unicode_in(c, tj_u_letter, TJ_COUNT(tj_u_letter));
}
static int tj_unicode_space(uint32_t c) {
    return c < 128 ? (c == 32 || (c >= 9 && c <= 13))
                   : tj_unicode_in(c, tj_u_space, TJ_COUNT(tj_u_space));
}
static const TJUnicodeCase *tj_unicode_case(uint32_t code, const TJUnicodeCase *a, size_t n) {
    size_t lo = 0, hi = n;
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        if (a[mid].code < code)
            lo = mid + 1;
        else
            hi = mid;
    }
    return lo < n && a[lo].code == code ? &a[lo] : NULL;
}
V *tj_ord(V *v) {
    size_t w;
    return tj_int(v && v->tag == S ? tj_utf8_code((const unsigned char *)v->x.s, v->text_len, &w)
                                   : 0);
}
V *tj_is_digit(V *v) {
    size_t w;
    return tj_bool(v && v->tag == S && v->text_len &&
                   tj_unicode_digit(tj_utf8_code((const unsigned char *)v->x.s, v->text_len, &w)));
}
V *tj_is_letter(V *v) {
    size_t w;
    return tj_bool(v && v->tag == S && v->text_len &&
                   tj_unicode_letter(tj_utf8_code((const unsigned char *)v->x.s, v->text_len, &w)));
}
V *tj_is_space(V *v) {
    size_t w;
    return tj_bool(v && v->tag == S && v->text_len &&
                   tj_unicode_space(tj_utf8_code((const unsigned char *)v->x.s, v->text_len, &w)));
}
V *tj_int_string(V *v) {
    char b[64];
    snprintf(b, sizeof b, "%lld", (long long)num(v));
    return tj_string(b);
}
V *tj_push(V *a, V *x) {
    if (!a || a->tag != A)
        return tj_null();
    if (tj_compiler_sealed(a))
        return tj_throw(tj_string("compiler-sealed object is read-only"));
    int n = a->x.a.n;
    if (n == INT_MAX)
        return tj_throw(tj_string("array capacity exceeded"));
    if (tj_unboxed_arrays && !n && !a->x.a.cap && !a->x.a.kind) {
        int kind = tj_array_scalar_kind(x);
        if (kind) {
            /* Noncompact empty arrays can own a zero-capacity boxed buffer. */
            tj_heap_free(a->x.a.data);
            a->x.a.data = NULL;
            a->x.a.kind = kind;
        }
    }
    if (!tj_array_accept(a, x) || !tj_array_reserve(a, n + 1))
        return tj_throw(tj_string("array allocation failed"));
    if (!a->x.a.kind) {
        tj_publish_edge(a, x);
        tj_array_remember(a);
    }
    tj_array_store_scalar(&a->x.a, n, x);
    a->x.a.n = n + 1;
    return tj_null();
}

/* Scope stacks are compiler-private mutable vectors. Clear discarded edges
 * even when retaining backing capacity; the collector scans capacity. */
V *tj_compiler_array_truncate(V *a, V *count) {
    if (!a || a->tag != A || !count || count->tag != I || count->x.i < 0 || count->x.i > INT_MAX)
        return tj_throw(tj_string("invalid compiler scope truncation"));
    int lock = tj_parallel_mode &&
               !(tj_compiler_r5_fast && !tj_parallel_trace_enabled && tj_object_private(a));
    if (lock)
        tj_object_enter(a);
    int n = (int)count->x.i;
    int ok = !tj_compiler_sealed(a) && n <= a->x.a.n;
    if (ok) {
        if (n < a->x.a.n)
            memset((unsigned char *)a->x.a.data + (size_t)n * tj_array_stride(a->x.a.kind), 0,
                   (size_t)(a->x.a.n - n) * tj_array_stride(a->x.a.kind));
        a->x.a.n = n;
    }
    if (lock)
        tj_object_leave(a);
    return ok ? tj_bool(1) : tj_throw(tj_string("invalid compiler scope truncation"));
}

/* Compiler-only bulk shallow vector append. Private destinations do not
 * need a writer gate. Shared destinations preserve recursive publication
 * under the legacy gate. Source may alias destination; use memmove. */
V *tj_compiler_array_extend(V *dst, V *src) {
    if (!dst || !src || dst->tag != A || src->tag != A)
        return tj_throw(tj_string("invalid compiler array extension"));
    int writer = tj_parallel_mode && !tj_object_private(dst);
    int reader = tj_parallel_mode && !writer && src != dst && !tj_compiler_sealed(src) &&
                 !tj_object_private(src);
    if (writer)
        tj_rt_lock();
    else if (reader)
        tj_object_read_enter(src);
    int old = dst->x.a.n, add = src->x.a.n;
    int ok = !tj_compiler_sealed(dst) && old >= 0 && add >= 0 && add <= INT_MAX - old;
    if (ok && add) {
        int need = old + add;
        if (dst->x.a.kind && dst->x.a.kind != src->x.a.kind)
            ok = tj_array_promote(dst);
        if (ok)
            ok = tj_array_reserve(dst, need);
        if (ok) {
            if (dst->x.a.kind == src->x.a.kind) {
                size_t stride = tj_array_stride(dst->x.a.kind);
                if (!dst->x.a.kind) {
                    if (writer)
                        tj_publish_values(src->x.a.a, (size_t)add);
                    tj_array_remember(dst);
                }
                memmove((unsigned char *)dst->x.a.data + (size_t)old * stride, src->x.a.data,
                        (size_t)add * stride);
            } else {
                tj_array_remember(dst);
                for (int i = 0; i < add; i++)
                    dst->x.a.a[old + i] = tj_array_box(&src->x.a, i);
            }
            dst->x.a.n = need;
        }
    }
    if (writer)
        tj_rt_unlock();
    else if (reader)
        tj_object_read_leave(src);
    return ok ? tj_bool(1) : tj_throw(tj_string("invalid compiler array extension"));
}

/* Generated calls to single-object helpers use these guarded entry points.
 * Internal C calls use the original helpers under their enclosing guard. */
V *tj_parallel_push(V *a, V *b) {
    if (!tj_parallel_mode ||
        (tj_compiler_r5_fast && !tj_parallel_trace_enabled && tj_object_private(a)))
        return tj_push(a, b);
    tj_object_enter(a);
    V *value = tj_push(a, b);
    tj_object_leave(a);
    return value;
}
V *tj_parallel_index(V *a, V *b) {
    if (!tj_parallel_mode || tj_immutable_value(a) ||
        (tj_compiler_r5_fast && !tj_parallel_trace_enabled && tj_object_private(a)))
        return tj_index(a, b);
    tj_object_read_enter(a);
    V *value = tj_index(a, b);
    tj_object_read_leave(a);
    return value;
}
long long tj_parallel_index_int(V *a, V *b) {
    if (!tj_parallel_mode || tj_immutable_value(a) ||
        (tj_compiler_r5_fast && !tj_parallel_trace_enabled && tj_object_private(a)))
        return tj_index_int(a, b);
    tj_object_read_enter(a);
    long long value = tj_index_int(a, b);
    tj_object_read_leave(a);
    return value;
}
double tj_parallel_index_float(V *a, V *b) {
    if (!tj_parallel_mode || tj_immutable_value(a) ||
        (tj_compiler_r5_fast && !tj_parallel_trace_enabled && tj_object_private(a)))
        return tj_index_float(a, b);
    tj_object_read_enter(a);
    double value = tj_index_float(a, b);
    tj_object_read_leave(a);
    return value;
}
_Bool tj_parallel_index_bool(V *a, V *b) {
    if (!tj_parallel_mode || tj_immutable_value(a) ||
        (tj_compiler_r5_fast && !tj_parallel_trace_enabled && tj_object_private(a)))
        return tj_index_bool(a, b);
    tj_object_read_enter(a);
    _Bool value = tj_index_bool(a, b);
    tj_object_read_leave(a);
    return value;
}
V *tj_parallel_field(V *a, char *b) {
    if (!tj_parallel_mode || tj_compiler_sealed(a) ||
        (tj_compiler_r5_fast && !tj_parallel_trace_enabled && tj_object_private(a)))
        return tj_field(a, b);
    V scratch = {0};
    tj_object_read_enter(a);
    int i = tj_field_position(a, b);
    V *value = i >= 0 ? tj_field_view_at(&a->x.o, i, &scratch) : NULL;
    tj_object_read_leave(a);
    if (i < 0)
        return tj_throw(tj_string("invalid or missing object field"));
    return tj_field_materialize(value, &scratch);
}
long long tj_parallel_field_int(V *a, char *b) {
    if (!tj_parallel_mode || tj_compiler_sealed(a) ||
        (tj_compiler_r5_fast && !tj_parallel_trace_enabled && tj_object_private(a)))
        return tj_field_int(a, b);
    tj_object_read_enter(a);
    long long value = tj_field_int(a, b);
    tj_object_read_leave(a);
    return value;
}
double tj_parallel_field_float(V *a, char *b) {
    if (!tj_parallel_mode || tj_compiler_sealed(a) ||
        (tj_compiler_r5_fast && !tj_parallel_trace_enabled && tj_object_private(a)))
        return tj_field_float(a, b);
    tj_object_read_enter(a);
    double value = tj_field_float(a, b);
    tj_object_read_leave(a);
    return value;
}
_Bool tj_parallel_field_bool(V *a, char *b) {
    if (!tj_parallel_mode || tj_compiler_sealed(a) ||
        (tj_compiler_r5_fast && !tj_parallel_trace_enabled && tj_object_private(a)))
        return tj_field_bool(a, b);
    tj_object_read_enter(a);
    _Bool value = tj_field_bool(a, b);
    tj_object_read_leave(a);
    return value;
}
V *tj_parallel_setindex(V *a, V *b, V *c) {
    if (!tj_parallel_mode)
        return tj_setindex(a, b, c);
    tj_object_enter(a);
    V *value = tj_setindex(a, b, c);
    tj_object_leave(a);
    return value;
}
/* Unboxed typed operations retain the same checked-error and shared-object
 * synchronization contract as the boxed ABI. A boxed array may reach a typed
 * function across a dynamic/compatibility boundary; preserve that representation. */
/* Exact-kind scalar reads need neither a boxed key nor a temporary scalar V.
 * Keep the shared read guard and use the existing checked fallback for
 * mismatched storage, invalid bounds and pending exception state. */
#define TJ_ARRAY_RAW_READ(FN, TYPE, TAG, MEMBER, FALLBACK)                                         \
    TJ_LTO_INLINE TYPE FN(V *a, long long index) {                                                 \
        int lock = tj_parallel_mode && !tj_immutable_value(a);                                     \
        if (lock)                                                                                  \
            tj_object_read_enter(a);                                                               \
        TYPE value;                                                                                \
        if (!tj_has_error() && a && a->tag == A && a->x.a.kind == TAG && index >= 0 &&             \
            index < a->x.a.n) {                                                                    \
            value = a->x.a.MEMBER[(size_t)index];                                                  \
        } else {                                                                                   \
            V key = {.tag = I, .x.i = index};                                                      \
            value = FALLBACK(a, &key);                                                             \
        }                                                                                          \
        if (lock)                                                                                  \
            tj_object_read_leave(a);                                                               \
        return value;                                                                              \
    }
TJ_ARRAY_RAW_READ(tj_array_index_int_raw, long long, I, ints, tj_index_int)
TJ_ARRAY_RAW_READ(tj_array_index_float_raw, double, F, floats, tj_index_float)
TJ_ARRAY_RAW_READ(tj_array_index_bool_raw, _Bool, B, bools, tj_index_bool)
#undef TJ_ARRAY_RAW_READ
/* Typed reference arrays need no managed integer key. The stack key never
 * escapes: restrict to arrays before calling the checked, synchronized path. */
V *tj_array_index_ref_raw(V *a, long long index) {
    if (!a || a->tag != A)
        return tj_throw(tj_string("invalid index type"));
    V key = {.tag = I, .x.i = index};
    return tj_parallel_index(a, &key);
}
void tj_array_set_ref_raw(V *a, long long index, V *value) {
    if (!a || a->tag != A) {
        tj_throw(tj_string("invalid index assignment"));
        return;
    }
    V key = {.tag = I, .x.i = index};
    (void)tj_parallel_setindex(a, &key, value);
}
static void tj_array_set_raw(V *a, long long index, V *scalar) {
    if (!a || a->tag != A) {
        tj_throw(tj_string("invalid index assignment"));
        return;
    }
    if (tj_parallel_mode)
        tj_object_enter(a);
    if (tj_compiler_sealed(a))
        tj_throw(tj_string("compiler-sealed object is read-only"));
    else if (index < 0 || index >= a->x.a.n)
        tj_throw(tj_string("array index out of range"));
    else if (a->x.a.kind == scalar->tag)
        tj_array_store_scalar(&a->x.a, (int)index, scalar);
    else {
        V key = {.tag = I, .x.i = index};
        V *box = scalar->tag == I   ? tj_int(scalar->x.i)
                 : scalar->tag == F ? tj_float(scalar->x.f)
                                    : tj_bool(scalar->x.b);
        /* Never store the unmanaged stack scalar in a traced buffer. */
        (void)tj_setindex(a, &key, box);
    }
    if (tj_parallel_mode)
        tj_object_leave(a);
}
TJ_LTO_INLINE void tj_array_set_int_raw(V *a, long long index, long long x) {
    V scalar = {.tag = I, .x.i = x};
    tj_array_set_raw(a, index, &scalar);
}
TJ_LTO_INLINE void tj_array_set_float_raw(V *a, long long index, double x) {
    V scalar = {.tag = F, .x.f = x};
    tj_array_set_raw(a, index, &scalar);
}
TJ_LTO_INLINE void tj_array_set_bool_raw(V *a, long long index, _Bool x) {
    V scalar = {.tag = B, .x.b = x};
    tj_array_set_raw(a, index, &scalar);
}
/* Direct setters accept native values and never publish their stack scratch.
 * A receiver from the boxed ABI still gets a managed copy. Shared receivers
 * use the same object lock and sealed-object check as the ordinary setter. */
static void tj_field_set_raw(V *a, char *name, V *scalar) {
    if (!a || a->tag != O) {
        tj_throw(tj_string("invalid or missing object field"));
        return;
    }
    if (tj_parallel_mode)
        tj_object_enter(a);
    int i = tj_field_position(a, name);
    if (tj_compiler_sealed(a))
        tj_throw(tj_string("compiler-sealed object is read-only"));
    else if (i < 0)
        tj_throw(tj_string("invalid or missing object field"));
    else if (!tj_field_store_scalar(&a->x.o, i, scalar)) {
        V *box = scalar->tag == I   ? tj_int(scalar->x.i)
                 : scalar->tag == F ? tj_float(scalar->x.f)
                                    : tj_bool(scalar->x.b);
        tj_publish_edge(a, box);
        tj_struct_remember(a);
        a->x.o.vals[i] = box;
    }
    if (tj_parallel_mode)
        tj_object_leave(a);
}
TJ_LTO_INLINE void tj_field_set_int_raw(V *a, char *name, long long x) {
    V scalar = {.tag = I, .x.i = x};
    tj_field_set_raw(a, name, &scalar);
}
TJ_LTO_INLINE void tj_field_set_float_raw(V *a, char *name, double x) {
    V scalar = {.tag = F, .x.f = x};
    tj_field_set_raw(a, name, &scalar);
}
TJ_LTO_INLINE void tj_field_set_bool_raw(V *a, char *name, _Bool x) {
    V scalar = {.tag = B, .x.b = x};
    tj_field_set_raw(a, name, &scalar);
}
static V *tj_array_push_raw(V *a, V *scalar) {
    if (!a || a->tag != A)
        return tj_null();
    if (tj_parallel_mode)
        tj_object_enter(a);
    V *result;
    if (a->x.a.kind == scalar->tag ||
        (tj_unboxed_arrays && !a->x.a.n && !a->x.a.cap && !a->x.a.kind)) {
        /* Matching scalar storage, or the empty-vector transition in
         * tj_push, cannot retain the unmanaged argument. */
        result = tj_push(a, scalar);
    } else {
        V *box = scalar->tag == I   ? tj_int(scalar->x.i)
                 : scalar->tag == F ? tj_float(scalar->x.f)
                                    : tj_bool(scalar->x.b);
        result = tj_push(a, box);
    }
    if (tj_parallel_mode)
        tj_object_leave(a);
    return result;
}
TJ_LTO_INLINE V *tj_array_push_int_raw(V *a, long long x) {
    V v = {.tag = I, .x.i = x};
    return tj_array_push_raw(a, &v);
}
TJ_LTO_INLINE V *tj_array_push_float_raw(V *a, double x) {
    V v = {.tag = F, .x.f = x};
    return tj_array_push_raw(a, &v);
}
TJ_LTO_INLINE V *tj_array_push_bool_raw(V *a, _Bool x) {
    V v = {.tag = B, .x.b = x};
    return tj_array_push_raw(a, &v);
}
V *tj_parallel_setfield(V *a, char *b, V *c) {
    if (!tj_parallel_mode ||
        (tj_compiler_r5_fast && !tj_parallel_trace_enabled && tj_object_private(a)))
        return tj_setfield(a, b, c);
    tj_object_enter(a);
    V *value = tj_setfield(a, b, c);
    tj_object_leave(a);
    return value;
}
/* Only mutable containers have a length that can change. Keep their read
 * guard, but do not hold it across boxing or allocator publication. */
TJ_LTO_INLINE long long tj_len_raw(V *a) {
    if (!tj_parallel_mode || (a->tag != A && a->tag != M && a->tag != Z) || tj_immutable_value(a) ||
        (tj_compiler_r5_fast && !tj_parallel_trace_enabled && tj_object_private(a)))
        return tj_len_count(a);
    tj_object_read_enter(a);
    long long count = tj_len_count(a);
    tj_object_read_leave(a);
    return count;
}
V *tj_parallel_len(V *a) {
    return tj_int(tj_len_raw(a));
}

/* Text values are immutable and their cached length excludes the terminating
   NUL; text values preserve explicit byte lengths. */
V *tj_split(V *v, V *sep) {
    if (v->tag != S || sep->tag != S || !sep->text_len)
        return tj_array(1, v);
    const char *p = v->x.s, *q, *d = sep->x.s;
    size_t dn = sep->text_len, left = v->text_len;
    V *out = make(A);
    while ((q = tj_text_find_bytes(p, left, d, dn)) != NULL) {
        size_t n = (size_t)(q - p);
        tj_push(out, tj_string_copy(p, n));
        p = q + dn;
        left -= n + dn;
    }
    tj_push(out, tj_string_copy(p, left));
    return out;
}

V *tj_to_string(V *v) {
    if (v && v->tag == TJ_ERROR_VALUE)
        return v->x.error.message;
    if (v && v->tag == S)
        return v;
    char *tmp = str(v);
    return tj_string_owned(tmp, strlen(tmp));
}
/* Linear-time join for compiler output and other large string sequences. */
V *tj_join_strings(V *parts, V *separator) {
    if (!parts || parts->tag != A || !separator || separator->tag != S)
        return tj_throw(tj_string("joinStrings expects ([]string, string)"));
    if (tj_compact_values) {
        size_t n = 0, d = separator->text_len;
        for (int i = 0; i < parts->x.a.n; i++) {
            V *item = tj_array_box(&parts->x.a, (int)(i));
            if (!item || item->tag != S)
                return tj_throw(tj_string("joinStrings array must contain strings"));
            size_t z = item->text_len;
            if (z > SIZE_MAX - n || (i && d > SIZE_MAX - n - z))
                return tj_throw(tj_string("string too large"));
            n += z + (i ? d : 0);
        }
        if (tj_compiler_r4_cache && parts->x.a.n == 1)
            return tj_array_box(&parts->x.a, 0);
        char small[64];
        int cached = tj_compiler_r4_cache && n <= sizeof small;
        V *v = cached ? NULL : tj_string_buffer(n);
        char *p = cached ? small : v->x.s;
        for (int i = 0; i < parts->x.a.n; i++) {
            if (i) {
                memcpy(p, separator->x.s, d);
                p += d;
            }
            V *item = tj_array_box(&parts->x.a, (int)(i));
            size_t z = item->text_len;
            memcpy(p, item->x.s, z);
            p += z;
        }
        return cached ? tj_string_copy(small, n) : v;
    }
    StrBuf b = {0};
    for (int i = 0; i < parts->x.a.n; i++) {
        V *item = tj_array_box(&parts->x.a, (int)(i));
        if (!item || item->tag != S) {
            tj_heap_free(b.p);
            return tj_throw(tj_string("joinStrings array must contain strings"));
        }
        if (i)
            sb_addn(&b, separator->x.s, separator->text_len);
        sb_addn(&b, item->x.s, item->text_len);
    }
    return b.p ? tj_string_owned(b.p, b.n) : tj_string("");
}

/* Compiler-only text span formatter. The compiler owns the template grammar
 * and all instruction semantics. $0..$9/$a..$f reference fields relative to
 * start; $v is an explicit replacement value, $$ emits a literal dollar.
 * No C strings are inferred from operand contents: byte lengths are exact. */
static V *tj_compiler_format_span_impl(V *fields, int64_t start, int64_t stop, V *pattern,
                                       V *replacement, FILE *stream) {
    if (!fields || fields->tag != A || !pattern || pattern->tag != S || !replacement ||
        replacement->tag != S || start < 0 || stop < start || stop > fields->x.a.n)
        return tj_throw(tj_string("invalid compiler text span"));
    /* The compiler's ordinary writer guard protects fields during the two
     * passes. Inputs remain rooted by the calling IR's GC frame. */
    const size_t base = (size_t)start, count = (size_t)(stop - start);
    size_t total = 0;
    V *operands[16] = {0};
    for (int pass = 0; pass < 2; pass++) {
        /* Allocate exactly once after all pattern and operand checks pass. */
        if (pass == 1) {
            char small[65], direct[2048];
            int cached = !stream && tj_compiler_r5_fast && total < sizeof small;
            V *out = !stream && !cached && tj_compact_values ? tj_string_buffer(total) : NULL;
            char *buf = stream   ? (total < sizeof direct ? direct : tj_libc_malloc(total + 1))
                        : cached ? small
                        : out    ? out->x.s
                                 : tj_heap_malloc(total + 1);
            if (!buf)
                abort();
            char *dest = buf;
            for (size_t i = 0; i < pattern->text_len; i++) {
                unsigned char c = (unsigned char)pattern->x.s[i];
                if (c != '$') {
                    *dest++ = (char)c;
                    continue;
                }
                c = (unsigned char)pattern->x.s[++i];
                if (c == '$') {
                    *dest++ = '$';
                    continue;
                }
                V *item = c == 'v' ? replacement : operands[c <= '9' ? c - '0' : c - 'a' + 10];
                memcpy(dest, item->x.s, item->text_len);
                dest += item->text_len;
            }
            *dest = 0;
            if (stream) {
                int ok = fwrite(buf, 1, total, stream) == total && fputc('\n', stream) != EOF;
                if (buf != direct)
                    tj_libc_free(buf);
                return tj_bool(ok);
            }
            return cached ? tj_string_copy(small, total) : out ? out : tj_string_owned(buf, total);
        }
        for (size_t i = 0; i < pattern->text_len; i++) {
            unsigned char c = (unsigned char)pattern->x.s[i];
            size_t n = 1;
            if (c == '$') {
                if (++i == pattern->text_len)
                    return tj_throw(tj_string("invalid compiler text template"));
                c = (unsigned char)pattern->x.s[i];
                if (c != '$') {
                    V *item = replacement;
                    if (c != 'v') {
                        int index = c >= '0' && c <= '9'   ? c - '0'
                                    : c >= 'a' && c <= 'f' ? c - 'a' + 10
                                                           : -1;
                        if (index < 0 || (size_t)index >= count)
                            return tj_throw(tj_string("invalid compiler text operand"));
                        item = operands[index];
                        if (!item) {
                            item = tj_array_box(&fields->x.a, (int)(base + (size_t)index));
                            operands[index] = item;
                        }
                    }
                    if (!item || item->tag != S)
                        return tj_throw(tj_string("invalid compiler text operand"));
                    n = item->text_len;
                }
            }
            if (n > SIZE_MAX - total - offsetof(V, x) - sizeof(char *) - 1)
                return tj_throw(tj_string("compiler text span too large"));
            total += n;
        }
    }
    abort();
}
V *tj_compiler_format_span_raw(V *fields, int64_t start, int64_t stop, V *pattern, V *replacement) {
    return tj_compiler_format_span_impl(fields, start, stop, pattern, replacement, NULL);
}
V *tj_compiler_format_span(V *fields, V *start, V *stop, V *pattern, V *replacement) {
    if (!start || start->tag != I || !stop || stop->tag != I)
        return tj_throw(tj_string("invalid compiler text span"));
    return tj_compiler_format_span_raw(fields, start->x.i, stop->x.i, pattern, replacement);
}

V *tj_throw(V *value);
V *tj_push(V *a, V *x);
