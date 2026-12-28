/* Native Python-like string instance methods exposed by TJ. */
/* Borrow immutable string storage instead of formatting/copying it for
   every read-only method call. Non-string receivers retain the old coercion. */
static const char *tj_text_view(V *v) {
    return v && v->tag == S ? v->x.s : str(v);
}
static size_t tj_text_view_len(V *v, const char *s) {
    return v && v->tag == S ? v->text_len : strlen(s);
}
static V *tj_str_unary(V *v, int mode) {
    const char *s = tj_text_view(v);
    size_t n = tj_text_view_len(v, s), lo = 0, hi = n;
    if (mode <= 2) {
        if (mode != 2)
            while (lo < n) {
                size_t w;
                uint32_t cp = tj_utf8_code((const unsigned char *)s + lo, n - lo, &w);
                if (!tj_unicode_space(cp))
                    break;
                lo += w;
            }
        if (mode != 1) {
            hi = lo;
            for (size_t i = lo; i < n;) {
                size_t w;
                uint32_t cp = tj_utf8_code((const unsigned char *)s + i, n - i, &w);
                i += w;
                if (!tj_unicode_space(cp))
                    hi = i;
            }
        }
        if (lo == 0 && hi == n && v && v->tag == S)
            return v;
        return tj_string_copy(s + lo, hi - lo);
    }
    if (n > (SIZE_MAX - 1) / 4)
        return tj_throw(tj_string("text too large"));
    char *b = tj_heap_atomic(n * 4 + 1);
    if (!b)
        return tj_throw(tj_string("text allocation failed"));
    size_t z = 0;
    for (size_t i = 0; i < n;) {
        size_t w;
        uint32_t cp = tj_utf8_code((const unsigned char *)s + i, n - i, &w);
        const TJUnicodeCase *m = NULL;
        if (cp < 128) {
            unsigned char ch = (unsigned char)cp;
            int upper = mode == 4 || (mode == 5 && i == 0);
            if (upper && ch >= 'a' && ch <= 'z')
                ch -= 32;
            if (!upper && ch >= 'A' && ch <= 'Z')
                ch += 32;
            b[z++] = (char)ch;
        } else {
            if (mode == 4)
                m = tj_unicode_case(cp, tj_u_upper, TJ_COUNT(tj_u_upper));
            else if (mode == 5 && i == 0)
                m = tj_unicode_case(cp, tj_u_title, TJ_COUNT(tj_u_title));
            else if (mode == 6)
                m = tj_unicode_case(cp, tj_u_casefold, TJ_COUNT(tj_u_casefold));
            else
                m = tj_unicode_case(cp, tj_u_lower, TJ_COUNT(tj_u_lower));
            if (m) {
                memcpy(b + z, m->text, m->n);
                z += m->n;
            } else if (w == 1) {
                memcpy(b + z, "\xef\xbf\xbd", 3);
                z += 3;
            } else {
                memcpy(b + z, s + i, w);
                z += w;
            }
        }
        i += w;
    }
    b[z] = 0;
    return tj_string_owned(b, z);
}
V *tj_str_strip(V *v) {
    return tj_str_unary(v, 0);
}
V *tj_str_lstrip(V *v) {
    return tj_str_unary(v, 1);
}
V *tj_str_rstrip(V *v) {
    return tj_str_unary(v, 2);
}
V *tj_str_lower(V *v) {
    return tj_str_unary(v, 3);
}
V *tj_str_upper(V *v) {
    return tj_str_unary(v, 4);
}
V *tj_str_capitalize(V *v) {
    return tj_str_unary(v, 5);
}
V *tj_str_casefold(V *v) {
    return tj_str_unary(v, 6);
}
V *tj_str_startswith(V *v, V *a) {
    const char *s = tj_text_view(v), *t = tj_text_view(a);
    size_t n = tj_text_view_len(v, s), m = tj_text_view_len(a, t);
    return tj_bool(n >= m && memcmp(s, t, m) == 0);
}
V *tj_str_endswith(V *v, V *a) {
    const char *s = tj_text_view(v), *t = tj_text_view(a);
    size_t n = tj_text_view_len(v, s), m = tj_text_view_len(a, t);
    return tj_bool(n >= m && memcmp(s + n - m, t, m) == 0);
}
V *tj_str_count(V *v, V *a) {
    const char *s = tj_text_view(v), *sub = tj_text_view(a), *p;
    size_t left = tj_text_view_len(v, s), m = tj_text_view_len(a, sub);
    long n = 0;
    if (!m)
        return tj_int((long)tj_utf8_count(s, left) + 1);
    while ((p = tj_text_find_bytes(s, left, sub, m))) {
        n++;
        left -= (size_t)(p - s) + m;
        s = p + m;
    }
    return tj_int(n);
}
V *tj_str_find(V *v, V *a) {
    const char *base = tj_text_view(v), *sub = tj_text_view(a);
    const char *p =
        tj_text_find_bytes(base, tj_text_view_len(v, base), sub, tj_text_view_len(a, sub));
    return tj_int(p ? (long)tj_utf8_count(base, (size_t)(p - base)) : -1);
}
static V *tj_str_pred(V *v, int mode) {
    const unsigned char *s = (const unsigned char *)tj_text_view(v);
    size_t n = tj_text_view_len(v, (const char *)s);
    if (!n)
        return tj_bool(0);
    for (size_t i = 0; i < n;) {
        size_t w;
        uint32_t cp = tj_utf8_code(s + i, n - i, &w);
        i += w;
        int ok = mode == 0   ? tj_unicode_digit(cp)
                 : mode == 1 ? tj_unicode_letter(cp)
                 : mode == 2 ? (tj_unicode_letter(cp) || tj_unicode_digit(cp))
                             : tj_unicode_space(cp);
        if (!ok)
            return tj_bool(0);
    }
    return tj_bool(1);
}
V *tj_str_isdigit(V *v) {
    return tj_str_pred(v, 0);
}
V *tj_str_isalpha(V *v) {
    return tj_str_pred(v, 1);
}
V *tj_str_isalnum(V *v) {
    return tj_str_pred(v, 2);
}
V *tj_str_isspace(V *v) {
    return tj_str_pred(v, 3);
}

/* Compiler text helpers have immutable scalar fast paths. A dynamic
 * aggregate can still reach the legacy recursive formatter, so retain the
 * writer gate for that case. A sealed parent may contain a mutable buffer. */
static int tj_text_scalar(const V *v) {
    return !v || (v->tag != A && v->tag != M && v->tag != O && v->tag != Z);
}
V *tj_parallel_to_string(V *a) {
    if (!tj_parallel_mode || (tj_text_scalar(a)))
        return tj_to_string(a);
    tj_rt_lock();
    V *v = tj_to_string(a);
    tj_rt_unlock();
    return v;
}
V *tj_parallel_split(V *a, V *b) {
    if (!tj_parallel_mode || (tj_text_scalar(a) && tj_text_scalar(b)))
        return tj_split(a, b);
    tj_rt_lock();
    V *v = tj_split(a, b);
    tj_rt_unlock();
    return v;
}
V *tj_parallel_char_at(V *a, V *b) {
    return tj_parallel_index(a, b);
}
V *tj_parallel_lower(V *a) {
    if (!tj_parallel_mode || (tj_text_scalar(a)))
        return tj_lower(a);
    tj_rt_lock();
    V *v = tj_lower(a);
    tj_rt_unlock();
    return v;
}
V *tj_parallel_upper(V *a) {
    if (!tj_parallel_mode || (tj_text_scalar(a)))
        return tj_upper(a);
    tj_rt_lock();
    V *v = tj_upper(a);
    tj_rt_unlock();
    return v;
}
V *tj_parallel_str_strip(V *a) {
    if (!tj_parallel_mode || (tj_text_scalar(a)))
        return tj_str_strip(a);
    tj_rt_lock();
    V *v = tj_str_strip(a);
    tj_rt_unlock();
    return v;
}
V *tj_parallel_str_lstrip(V *a) {
    if (!tj_parallel_mode || (tj_text_scalar(a)))
        return tj_str_lstrip(a);
    tj_rt_lock();
    V *v = tj_str_lstrip(a);
    tj_rt_unlock();
    return v;
}
V *tj_parallel_str_rstrip(V *a) {
    if (!tj_parallel_mode || (tj_text_scalar(a)))
        return tj_str_rstrip(a);
    tj_rt_lock();
    V *v = tj_str_rstrip(a);
    tj_rt_unlock();
    return v;
}
V *tj_parallel_str_lower(V *a) {
    if (!tj_parallel_mode || (tj_text_scalar(a)))
        return tj_str_lower(a);
    tj_rt_lock();
    V *v = tj_str_lower(a);
    tj_rt_unlock();
    return v;
}
V *tj_parallel_str_upper(V *a) {
    if (!tj_parallel_mode || (tj_text_scalar(a)))
        return tj_str_upper(a);
    tj_rt_lock();
    V *v = tj_str_upper(a);
    tj_rt_unlock();
    return v;
}
V *tj_parallel_str_capitalize(V *a) {
    if (!tj_parallel_mode || (tj_text_scalar(a)))
        return tj_str_capitalize(a);
    tj_rt_lock();
    V *v = tj_str_capitalize(a);
    tj_rt_unlock();
    return v;
}
V *tj_parallel_str_startswith(V *a, V *b) {
    if (!tj_parallel_mode || (tj_text_scalar(a) && tj_text_scalar(b)))
        return tj_str_startswith(a, b);
    tj_rt_lock();
    V *v = tj_str_startswith(a, b);
    tj_rt_unlock();
    return v;
}
V *tj_parallel_str_endswith(V *a, V *b) {
    if (!tj_parallel_mode || (tj_text_scalar(a) && tj_text_scalar(b)))
        return tj_str_endswith(a, b);
    tj_rt_lock();
    V *v = tj_str_endswith(a, b);
    tj_rt_unlock();
    return v;
}
V *tj_parallel_str_count(V *a, V *b) {
    if (!tj_parallel_mode || (tj_text_scalar(a) && tj_text_scalar(b)))
        return tj_str_count(a, b);
    tj_rt_lock();
    V *v = tj_str_count(a, b);
    tj_rt_unlock();
    return v;
}
V *tj_parallel_str_find(V *a, V *b) {
    if (!tj_parallel_mode || (tj_text_scalar(a) && tj_text_scalar(b)))
        return tj_str_find(a, b);
    tj_rt_lock();
    V *v = tj_str_find(a, b);
    tj_rt_unlock();
    return v;
}
V *tj_parallel_str_isdigit(V *a) {
    if (!tj_parallel_mode || (tj_text_scalar(a)))
        return tj_str_isdigit(a);
    tj_rt_lock();
    V *v = tj_str_isdigit(a);
    tj_rt_unlock();
    return v;
}
V *tj_parallel_str_isalpha(V *a) {
    if (!tj_parallel_mode || (tj_text_scalar(a)))
        return tj_str_isalpha(a);
    tj_rt_lock();
    V *v = tj_str_isalpha(a);
    tj_rt_unlock();
    return v;
}
V *tj_parallel_str_isalnum(V *a) {
    if (!tj_parallel_mode || (tj_text_scalar(a)))
        return tj_str_isalnum(a);
    tj_rt_lock();
    V *v = tj_str_isalnum(a);
    tj_rt_unlock();
    return v;
}
V *tj_parallel_str_isspace(V *a) {
    if (!tj_parallel_mode || (tj_text_scalar(a)))
        return tj_str_isspace(a);
    tj_rt_lock();
    V *v = tj_str_isspace(a);
    tj_rt_unlock();
    return v;
}
