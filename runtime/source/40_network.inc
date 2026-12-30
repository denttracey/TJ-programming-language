/* Socket descriptors must be close-on-exec from creation. On Darwin the
 * fallback is serialized with TJ process launch; child spawn also closes
 * unlisted descriptors. */
static pthread_mutex_t tj_spawn_fd_lock = PTHREAD_MUTEX_INITIALIZER;
static int tj_cloexec_fd(int fd) {
    if (fd >= 0 && fcntl(fd, F_SETFD, FD_CLOEXEC) < 0) {
        int saved = errno;
        close(fd);
        errno = saved;
        return -1;
    }
    return fd;
}
static int tj_socket_cloexec(int family, int type, int protocol) {
#ifdef __linux__
    int fd = socket(family, type | SOCK_CLOEXEC, protocol);
    if (fd >= 0 || errno != EINVAL)
        return fd;
#endif
    pthread_mutex_lock(&tj_spawn_fd_lock);
    int result = tj_cloexec_fd(socket(family, type, protocol));
    int saved = errno;
    pthread_mutex_unlock(&tj_spawn_fd_lock);
    errno = saved;
    return result;
}
static int tj_accept_cloexec(int listener) {
#ifdef __linux__
    int fd = accept4(listener, NULL, NULL, SOCK_CLOEXEC | SOCK_NONBLOCK);
    if (fd >= 0 || (errno != ENOSYS && errno != EINVAL))
        return fd;
#endif
    pthread_mutex_lock(&tj_spawn_fd_lock);
    int result = tj_cloexec_fd(accept(listener, NULL, NULL));
    int saved = errno;
    pthread_mutex_unlock(&tj_spawn_fd_lock);
    errno = saved;
    return result;
}
static int tj_privileged_process(void) {
#ifdef __APPLE__
    if (issetugid())
        return 1;
#elif defined(__linux__)
    if (getauxval(AT_SECURE))
        return 1;
#endif
    return geteuid() == 0 || getuid() != geteuid() || getgid() != getegid();
}
/* HTTPS tracker transport. libcurl is loaded dynamically so TJ's runtime does
   not require a link-time curl dependency. TLS peer and hostname verification
   remain enabled (libcurl defaults, also set explicitly below). */
typedef struct {
    unsigned char *data;
    size_t len;
    size_t cap;
    size_t limit;
    int failed;
} tj_curl_buf;
typedef void *tj_curl_handle;
/* Stable libcurl ABI constants; no compile-time curl header dependency. */
enum {
    TJ_CURLOPT_URL = 10002,
    TJ_CURLOPT_RANGE = 10007,
    TJ_CURLOPT_FOLLOWLOCATION = 52,
    TJ_CURLOPT_MAXREDIRS = 68,
    TJ_CURLOPT_REDIR_PROTOCOLS = 182,
    TJ_CURLOPT_WRITEFUNCTION = 20011,
    TJ_CURLOPT_WRITEDATA = 10001,
    TJ_CURLOPT_USERAGENT = 10018,
    TJ_CURLOPT_ERRORBUFFER = 10010,
    TJ_CURLOPT_TIMEOUT_MS = 155,
    TJ_CURLOPT_CONNECTTIMEOUT_MS = 156,
    TJ_CURLOPT_NOSIGNAL = 99,
    TJ_CURLOPT_SSL_VERIFYPEER = 64,
    TJ_CURLOPT_SSL_VERIFYHOST = 81,
    TJ_CURLOPT_CAINFO = 10065,
    TJ_CURLINFO_RESPONSE_CODE = 0x200002
};
typedef int (*tj_curl_easy_setopt_fn)(tj_curl_handle, int, ...);
typedef int (*tj_curl_easy_perform_fn)(tj_curl_handle);
typedef void (*tj_curl_easy_cleanup_fn)(tj_curl_handle);
typedef void (*tj_curl_easy_reset_fn)(tj_curl_handle);
typedef tj_curl_handle (*tj_curl_easy_init_fn)(void);
typedef int (*tj_curl_global_init_fn)(long);
typedef int (*tj_curl_easy_getinfo_fn)(tj_curl_handle, int, ...);
static size_t tj_curl_write_cb(char *ptr, size_t size, size_t nmemb, void *userdata) {
    tj_curl_buf *b = (tj_curl_buf *)userdata;
    if (size && nmemb > SIZE_MAX / size) {
        if (b)
            b->failed = 1;
        return 0;
    }
    size_t n = size * nmemb;
    size_t limit = b && b->limit ? b->limit : 4u * 1024u * 1024u;
    if (!b || b->len > limit || n > limit - b->len) {
        if (b)
            b->failed = 1;
        return 0;
    }
    if (b->len + n > b->cap) {
        size_t cap = tj_grow_cap(b->cap ? b->cap : 4096, b->len + n, 1);
        if (!cap) {
            b->failed = 1;
            return 0;
        }
        unsigned char *q =
            b->data ? (unsigned char *)tj_heap_realloc(b->data, cap) : tj_heap_atomic(cap);
        if (!q) {
            b->failed = 1;
            return 0;
        }
        b->data = q;
        b->cap = cap;
    }
    if (n)
        memcpy(b->data + b->len, ptr, n);
    b->len += n;
    return n;
}
static void *tj_curl_lib;
static int tj_curl_initialized;
static tj_curl_handle tj_seed_cached_easy;
static void *tj_curl_library(void) {
    void *lib = tj_curl_lib;
    if (!lib) {
#if defined(__APPLE__)
        lib = dlopen("/usr/lib/libcurl.4.dylib", RTLD_NOW | RTLD_LOCAL);
        if (!lib)
            lib = dlopen("/opt/homebrew/opt/curl/lib/libcurl.4.dylib", RTLD_NOW | RTLD_LOCAL);
        if (!lib)
            lib = dlopen("libcurl.4.dylib", RTLD_NOW | RTLD_LOCAL);
        if (!lib)
            lib = dlopen("libcurl.dylib", RTLD_NOW | RTLD_LOCAL);
#else
        lib = dlopen("libcurl.so.4", RTLD_NOW | RTLD_LOCAL);
        if (!lib)
            lib = dlopen("libcurl.so", RTLD_NOW | RTLD_LOCAL);
#endif
    }
    tj_curl_lib = lib;
    return lib;
}
static int tj_curl_ready(void *lib) {
    if (!tj_curl_initialized) {
        tj_curl_global_init_fn init = (tj_curl_global_init_fn)dlsym(lib, "curl_global_init");
        if (init && init(3L) != 0)
            return 0;
        tj_curl_initialized = 1;
    }
    return 1;
}
static size_t tj_curl_unmanaged_write(char *ptr, size_t size, size_t count, void *opaque) {
    tj_curl_buf *b = opaque;
    if (size && count > SIZE_MAX / size) {
        b->failed = 1;
        return 0;
    }
    size_t n = size * count;
    size_t limit = b->limit ? b->limit : 4u * 1024u * 1024u;
    if (b->len > limit || n > limit - b->len) {
        b->failed = 1;
        return 0;
    }
    if (b->len + n > b->cap) {
        size_t cap = tj_grow_cap(b->cap ? b->cap : 4096, b->len + n, 1);
        if (!cap) {
            b->failed = 1;
            return 0;
        }
        void *p = tj_libc_realloc(b->data, cap);
        if (!p) {
            b->failed = 1;
            return 0;
        }
        b->data = p;
        b->cap = cap;
    }
    if (n)
        memcpy(b->data + b->len, ptr, n);
    b->len += n;
    return n;
}
typedef struct {
    tj_curl_handle h;
    tj_curl_easy_perform_fn perform;
    int result;
} TJHTTPPerform;
static void tj_http_perform_raw(void *ptr) {
    TJHTTPPerform *j = ptr;
    j->result = j->perform(j->h);
}
/* A generic process-level default; applications can supply their own via environment. */
static int tj_http_agent_valid(const char *value) {
    size_t n = strlen(value);
    if (n > 1024)
        return 0;
    for (size_t i = 0; i < n; i++) {
        unsigned char c = (unsigned char)value[i];
        if (c < 32 || c == 127)
            return 0;
    }
    return 1;
}
static const char *tj_http_user_agent(void) {
    const char *value = getenv("TJ_HTTP_USER_AGENT");
    return value && value[0] && tj_http_agent_valid(value) ? value : "TJ-HTTP/1.0";
}
/* Keep the existing status|hex ABI, but produce all failures consistently. */
static V *tj_http_error(const char *message) {
    size_t n = strlen(message);
    if (n > (SIZE_MAX - 3) / 2)
        return tj_string("0|");
    char *hex = tj_tohex((const unsigned char *)message, n);
    if (!hex)
        return tj_string("0|");
    char *result = tj_heap_atomic(2 * n + 3);
    if (!result) {
        tj_heap_free(hex);
        return tj_string("0|");
    }
    result[0] = '0';
    result[1] = '|';
    memcpy(result + 2, hex, 2 * n + 1);
    tj_heap_free(hex);
    return tj_string_owned(result, 2 * n + 2);
}
/* Raw transport returns plain error text; legacy callers retain wire compatibility. */
static V *tj_http_failure(tj_curl_buf *raw, const char *message) {
    return raw ? tj_string_n(message, (int64_t)strlen(message)) : tj_http_error(message);
}
static V *tj_http_get_range(V *urlv, const char *agent, const char *range, tj_curl_buf *raw,
                            long *raw_status) {
    if (tj_text_has_nul(urlv))
        return tj_throw(tj_string("embedded NUL in external text argument"));

    if (!urlv || urlv->tag != S ||
        (strncmp(urlv->x.s, "https://", 8) != 0 && strncmp(urlv->x.s, "http://", 7) != 0))
        return tj_http_failure(raw, "unsupported HTTP URL");
    void *lib = tj_curl_library();
    if (!lib)
        return tj_http_failure(raw, "libcurl library not found");
    tj_curl_easy_init_fn easy_init = (tj_curl_easy_init_fn)dlsym(lib, "curl_easy_init");
    tj_curl_easy_setopt_fn setopt = (tj_curl_easy_setopt_fn)dlsym(lib, "curl_easy_setopt");
    tj_curl_easy_perform_fn perform = (tj_curl_easy_perform_fn)dlsym(lib, "curl_easy_perform");
    tj_curl_easy_cleanup_fn cleanup = (tj_curl_easy_cleanup_fn)dlsym(lib, "curl_easy_cleanup");
    tj_curl_easy_getinfo_fn getinfo = (tj_curl_easy_getinfo_fn)dlsym(lib, "curl_easy_getinfo");
    if (!easy_init || !setopt || !perform || !cleanup || !getinfo)
        return tj_http_failure(raw, "libcurl symbol missing");
    tj_curl_easy_reset_fn reset = (tj_curl_easy_reset_fn)dlsym(lib, "curl_easy_reset");
    if (!tj_curl_ready(lib))
        return tj_http_failure(raw, "curl global init failed");
    int offload = tj_parallel_mode;
    tj_curl_handle h =
        !offload && range && reset && tj_seed_cached_easy ? tj_seed_cached_easy : easy_init();
    if (!offload && range && reset)
        tj_seed_cached_easy = NULL;
    if (!h)
        return tj_http_failure(raw, "curl init failed");
    tj_curl_buf b = {0};
    long status = 0;
    char error_buffer[256] = {0};
    /* CURLOPT_* numeric values are stable public libcurl ABI constants. */
    int ok = 1;
    ok &= setopt(h, TJ_CURLOPT_URL, urlv->x.s) == 0; /* URL */
    if (range) {
        ok &= setopt(h, TJ_CURLOPT_RANGE, range) == 0;       /* RANGE */
        ok &= setopt(h, TJ_CURLOPT_FOLLOWLOCATION, 1L) == 0; /* FOLLOWLOCATION */
        ok &= setopt(h, TJ_CURLOPT_MAXREDIRS, 3L) == 0;      /* MAXREDIRS */
        ok &= setopt(h, TJ_CURLOPT_REDIR_PROTOCOLS,
                     strncmp(urlv->x.s, "https://", 8) == 0 ? 2L : 3L) ==
              0; /* REDIR_PROTOCOLS: HTTP/S only, no HTTPS downgrade */
    }
    ok &= setopt(h, TJ_CURLOPT_WRITEFUNCTION,
                 offload ? tj_curl_unmanaged_write : tj_curl_write_cb) == 0; /* WRITEFUNCTION */
    ok &= setopt(h, TJ_CURLOPT_WRITEDATA, &b) == 0;                          /* WRITEDATA */
    ok &= setopt(h, TJ_CURLOPT_USERAGENT, agent) == 0;                       /* USERAGENT */
    ok &= setopt(h, TJ_CURLOPT_ERRORBUFFER, error_buffer) == 0;              /* ERRORBUFFER */
    ok &= setopt(h, TJ_CURLOPT_TIMEOUT_MS, 20000L) == 0;                     /* TIMEOUT_MS */
    ok &= setopt(h, TJ_CURLOPT_CONNECTTIMEOUT_MS, 8000L) == 0;               /* CONNECTTIMEOUT_MS */
    ok &= setopt(h, TJ_CURLOPT_NOSIGNAL, 1L) == 0;                           /* NOSIGNAL */
    ok &= setopt(h, TJ_CURLOPT_SSL_VERIFYPEER, 1L) == 0;                     /* SSL_VERIFYPEER */
    ok &= setopt(h, TJ_CURLOPT_SSL_VERIFYHOST, 2L) == 0;                     /* SSL_VERIFYHOST */
    const char *ca = getenv("CURL_CA_BUNDLE");
    if (!ca || !ca[0])
        ca = getenv("SSL_CERT_FILE");
    if (ca && ca[0])
        ok &= setopt(h, TJ_CURLOPT_CAINFO, ca) == 0; /* CAINFO, optional explicit trust bundle */
    /* Tracker requests do not follow redirects; web seeds use restricted redirects. */
    if (!ok) {
        cleanup(h);
        return tj_http_failure(raw, "curl setopt failed");
    }
    TJHTTPPerform job = {.h = h, .perform = perform};
    tj_blocking_run(tj_http_perform_raw, &job);
    int rc = job.result;
    if (rc == 0 && !b.failed)
        (void)getinfo(h, TJ_CURLINFO_RESPONSE_CODE, &status); /* RESPONSE_CODE */
    if (!offload && range && reset && rc == 0 && !b.failed) {
        reset(h);
        tj_seed_cached_easy = h;
    } else
        cleanup(h);
    if (rc != 0 || b.failed || status < 100 || status > 599) {
        if (offload)
            tj_libc_free(b.data);
        else
            tj_heap_free(b.data);
        return tj_http_failure(raw, error_buffer[0] ? error_buffer : "HTTP transfer failed");
    }
    if (raw && raw_status) {
        if (offload && b.data) {
            unsigned char *managed = tj_heap_atomic(b.len ? b.len : 1);
            if (!managed) {
                tj_libc_free(b.data);
                return tj_http_failure(raw, "HTTP response allocation failed");
            }
            memcpy(managed, b.data, b.len);
            tj_libc_free(b.data);
            b.data = managed;
            b.cap = b.len;
        }
        *raw = b;
        *raw_status = status;
        return NULL;
    }
    char *body = tj_tohex(b.data, b.len);
    if (offload)
        tj_libc_free(b.data);
    else
        tj_heap_free(b.data);
    if (!body)
        return tj_http_failure(raw, "HTTP response allocation failed");
    size_t n = strlen(body) + 32;
    char *result = (char *)tj_heap_atomic(n);
    if (!result) {
        tj_heap_free(body);
        return tj_http_failure(raw, "HTTP response allocation failed");
    }
    snprintf(result, n, "%ld|%s", status, body);
    tj_heap_free(body);
    return tj_string_owned(result, strlen(result));
}

V *tj_https_get_hex(V *urlv) {
    return tj_http_get_range(urlv, tj_http_user_agent(), NULL, NULL, NULL);
}
V *tj_https_get_hex_with_agent(V *urlv, V *agent) {
    if (tj_text_has_nul(agent))
        return tj_throw(tj_string("embedded NUL in external text argument"));
    if (!agent || agent->tag != S || !tj_http_agent_valid(agent->x.s))
        return tj_http_error("invalid HTTP user agent");
    return tj_http_get_range(urlv, agent->x.s[0] ? agent->x.s : tj_http_user_agent(), NULL, NULL,
                             NULL);
}

/* Fixed native result pair: [HTTP status:int, body:bytes]. Transport errors
 * use the language exception channel, never an encoded sentinel. */
V *tj_https_get_raw(V *url, V *agent) {
    if (tj_text_has_nul(agent) || !agent || agent->tag != S || !tj_http_agent_valid(agent->x.s))
        return tj_throw(tj_string("invalid HTTP user agent"));
    tj_curl_buf raw = {0};
    long status = 0;
    V *error = tj_http_get_range(url, agent->x.s[0] ? agent->x.s : tj_http_user_agent(), NULL, &raw,
                                 &status);
    if (tj_has_error())
        return tj_null();
    if (error)
        return tj_throw(error);
    V *body = raw.data ? tj_bytes_owned(raw.data, raw.len) : tj_bytes_copy(NULL, 0);
    if (tj_has_error())
        return tj_null();
    return tj_array(2, tj_int(status), body);
}

/* BitTorrent primitives. Binary protocol payloads are represented as hex strings. */
static int tj_hv(char c) {
    if (c >= '0' && c <= '9')
        return c - '0';
    if (c >= 'a' && c <= 'f')
        return c - 'a' + 10;
    if (c >= 'A' && c <= 'F')
        return c - 'A' + 10;
    return -1;
}
V *tj_hex_byte(V *x, V *at) {
    if (x->tag != S || at->tag != I || at->x.i < 0)
        return tj_int(-1);
    size_t i = (size_t)at->x.i, n = x->text_len;
    if (i >= n || n - i < 2)
        return tj_int(-1);
    int a = tj_hv(x->x.s[i]), b = tj_hv(x->x.s[i + 1]);
    return tj_int(a < 0 || b < 0 ? -1 : a * 16 + b);
}
static unsigned char *tj_unhex(const char *s, size_t *n) {
    size_t z = strlen(s);
    if (z % 2)
        return NULL;
    unsigned char *b = tj_heap_atomic(z / 2 ? z / 2 : 1);
    if (!b)
        return NULL;
    for (size_t i = 0; i < z; i += 2) {
        int a = tj_hv(s[i]), c = tj_hv(s[i + 1]);
        if (a < 0 || c < 0) {
            tj_heap_free(b);
            return NULL;
        }
        b[i / 2] = (unsigned char)(a * 16 + c);
    }
    *n = z / 2;
    return b;
}
static char *tj_tohex(const unsigned char *b, size_t n) {
    static const char h[] = "0123456789abcdef";
    if (n > (SIZE_MAX - 1) / 2 || (n && !b))
        return NULL;
    char *s = tj_heap_atomic(n * 2 + 1);
    if (!s)
        return NULL;
    for (size_t i = 0; i < n; i++) {
        s[2 * i] = h[b[i] >> 4];
        s[2 * i + 1] = h[b[i] & 15];
    }
    s[n * 2] = 0;
    return s;
}
/* Checked decimal conversion: syntax and range failures are never zero. */
static int tj_decimal_i64(V *x, int64_t *out) {
    if (!x || x->tag != S || !x->text_len)
        return 0;
    size_t i = (x->x.s[0] == '-' || x->x.s[0] == '+');
    if (i == x->text_len)
        return 0;
    for (; i < x->text_len; i++)
        if (x->x.s[i] < '0' || x->x.s[i] > '9')
            return 0;
    char *end = NULL;
    errno = 0;
    long long n = strtoll(x->x.s, &end, 10);
    if (errno == ERANGE)
        return -1;
    if (errno || end != x->x.s + x->text_len)
        return 0;
    *out = (int64_t)n;
    return 1;
}
V *tj_parse_int_checked(V *x) {
    int64_t n = 0;
    int status = tj_decimal_i64(x, &n);
    if (status != 1)
        return status < 0 ? tj_builtin_error("IntegerRange", "decimal integer out of range")
                          : tj_builtin_error("InvalidInteger", "invalid decimal integer");
    return tj_int(n);
}
V *tj_to_int(V *x) {
    return tj_parse_int_checked(x);
}
/* Missing and malformed map values are distinct from a valid zero. Check
 * under the map's read guard, then release it before allocating an error. */
long long tj_map_int_i64(V *map, V *key) {
    if (!map || map->tag != M || !key || key->tag != S) {
        tj_builtin_error("TypeMismatch", "mapInt requires a string-keyed map");
        return 0;
    }
    int guard = tj_parallel_mode && !tj_compiler_sealed(map);
    if (guard)
        tj_object_read_enter(map);
    int at = map_lookup(&map->x.m, key);
    V *v = at < 0 ? NULL : map->x.m.v[at];
    int64_t n = 0;
    int status = 0;
    if (v && v->tag == I) {
        n = v->x.i;
        status = 1;
    } else if (v && v->tag == S)
        status = tj_decimal_i64(v, &n);
    if (guard)
        tj_object_read_leave(map);
    if (at < 0)
        tj_builtin_error("MissingKey", "mapInt key does not exist");
    else if (status < 0)
        tj_builtin_error("IntegerRange", "mapInt decimal out of range");
    else if (status == 0)
        tj_builtin_error("InvalidInteger", "mapInt value is not an integer");
    return n;
}
V *tj_map_int(V *map, V *key) {
    return tj_int(tj_map_int_i64(map, key));
}

static int tj_tcp_configure_no_sigpipe(int fd) {
    (void)fd;
#ifdef SO_NOSIGPIPE
    int enabled = 1;
    if (setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &enabled, sizeof(enabled)) < 0)
        return 0;
#endif
    return 1;
}
static int tj_tcp_send_flags(void) {
#ifdef MSG_NOSIGNAL
    return MSG_NOSIGNAL;
#else
    return 0;
#endif
}

/* Local development listener; no public bind or implicit network exposure. */
static int tj_tcp_server_flags(int fd) {
    int flags = fcntl(fd, F_GETFL, 0), clo = fcntl(fd, F_GETFD, 0);
    return flags >= 0 && clo >= 0 && fcntl(fd, F_SETFL, flags | O_NONBLOCK) == 0 &&
           fcntl(fd, F_SETFD, clo | FD_CLOEXEC) == 0 && tj_tcp_configure_no_sigpipe(fd);
}
V *tj_tcp_listen_local(V *p, V *b) {
    if (!p || p->tag != I || p->x.i < 0 || p->x.i > 65535 || !b || b->tag != I || b->x.i < 1 ||
        b->x.i > 128)
        return tj_int(-1);
    int fd = tj_socket_cloexec(AF_INET, SOCK_STREAM, 0);
    if (fd < 0)
        return tj_int(-1);
    int one = 1;
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    struct sockaddr_in a = {0};
    a.sin_family = AF_INET;
    a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    a.sin_port = htons((uint16_t)p->x.i);
    if (!tj_tcp_server_flags(fd) || bind(fd, (struct sockaddr *)&a, sizeof a) < 0 ||
        listen(fd, (int)b->x.i) < 0) {
        close(fd);
        return tj_int(-1);
    }
    tj_io_fd_changed();
    return tj_int(fd);
}
/* -2 means would block, -1 means failure; descriptor zero is valid. */
V *tj_tcp_accept_ready(V *f) {
    if (!f || f->tag != I || f->x.i < 0 || f->x.i > INT_MAX)
        return tj_int(-1);
    int flags = fcntl((int)f->x.i, F_GETFL, 0);
    if (flags < 0 || !(flags & O_NONBLOCK))
        return tj_int(-1);
    int fd = tj_accept_cloexec((int)f->x.i);
    if (fd < 0)
        return tj_int(TJ_ERRNO_WOULD_BLOCK(errno) || errno == EINTR ? -2 : -1);
    if (!tj_tcp_server_flags(fd)) {
        close(fd);
        return tj_int(-1);
    }
    tj_io_fd_changed();
    return tj_int(fd);
}
V *tj_tcp_local_port(V *f) {
    if (!f || f->tag != I || f->x.i < 0 || f->x.i > INT_MAX)
        return tj_int(-1);
    struct sockaddr_in a = {0};
    socklen_t n = sizeof a;
    if (getsockname((int)f->x.i, (struct sockaddr *)&a, &n) < 0 || a.sin_family != AF_INET)
        return tj_int(-1);
    return tj_int(ntohs(a.sin_port));
}

/* Numeric endpoint only: DNS is deliberately excluded from the event loop. */
V *tj_tcp_connect_start(V *h, V *p) {
    if (tj_text_has_nul(h))
        return tj_throw(tj_string("embedded NUL in external text argument"));

    if (!h || h->tag != S || !p || p->tag != I || p->x.i < 1 || p->x.i > 65535)
        return tj_int(-1);
    char port[20];
    snprintf(port, sizeof port, "%lld", p->x.i);
    struct addrinfo hints = {0}, *r = NULL;
    hints.ai_socktype = SOCK_STREAM;
    hints.ai_family = AF_UNSPEC;
    hints.ai_flags = AI_NUMERICHOST | AI_NUMERICSERV;
    if (getaddrinfo(h->x.s, port, &hints, &r))
        return tj_int(-1);
    int fd = tj_socket_cloexec(r->ai_family, r->ai_socktype, r->ai_protocol);
    if (fd >= 0) {
        if (!tj_tcp_server_flags(fd)) {
            close(fd);
            fd = -1;
        } else if (connect(fd, r->ai_addr, r->ai_addrlen) < 0 && errno != EINPROGRESS &&
                   errno != EWOULDBLOCK) {
            close(fd);
            fd = -1;
        }
    }
    freeaddrinfo(r);
    if (fd >= 0)
        tj_io_fd_changed();
    return tj_int(fd);
}
V *tj_tcp_connect_status(V *f) {
    if (!f || f->tag != I || f->x.i < 0 || f->x.i > INT_MAX)
        return tj_int(-1);
    struct pollfd pf = {(int)f->x.i, POLLOUT, 0};
    int r = poll(&pf, 1, 0);
    if (r < 0 && errno == EINTR)
        return tj_int(0);
    if (r < 0)
        return tj_int(-1);
    if (!r)
        return tj_int(0);
    int err = 0;
    socklen_t n = sizeof err;
    if (getsockopt(pf.fd, SOL_SOCKET, SO_ERROR, &err, &n) < 0 || err ||
        pf.revents & (POLLERR | POLLHUP | POLLNVAL))
        return tj_int(-1);
    return tj_int((pf.revents & POLLOUT) ? 1 : 0);
}
/* >0 progress; 0 would block; -1 failure/EOF. Caller owns offsets/deadline. */
V *tj_tcp_send_some_bytes(V *f, V *x, V *o) {
    if (!f || f->tag != I || f->x.i < 0 || f->x.i > INT_MAX || !tj_is_binary(x) || !o ||
        o->tag != I || o->x.i < 0 || (uint64_t)o->x.i > x->x.bytes.n)
        return tj_int(-1);
    size_t n = x->x.bytes.n - (size_t)o->x.i;
    if (!n)
        return tj_int(0);
    ssize_t z = send((int)f->x.i, x->x.bytes.p + o->x.i, n, tj_tcp_send_flags() | MSG_DONTWAIT);
    if (z < 0 && (TJ_ERRNO_WOULD_BLOCK(errno) || errno == EINTR))
        return tj_int(0);
    return tj_int(z > 0 ? z : -1);
}
V *tj_tcp_recv_into(V *f, V *b, V *m) {
    if (!f || f->tag != I || f->x.i < 0 || f->x.i > INT_MAX || !b || b->tag != Z || !m ||
        m->tag != I || m->x.i < 1 || m->x.i > 1048576)
        return tj_int(-1);
    size_t n = (size_t)m->x.i, old = b->x.bytes.n;
    if (n > TJ_BYTEARRAY_LIMIT - old || !tj_buffer_reserve(b, old + n))
        return tj_int(-1);
    ssize_t z = recv((int)f->x.i, b->x.bytes.p + old, n, MSG_DONTWAIT);
    if (z < 0 && (TJ_ERRNO_WOULD_BLOCK(errno) || errno == EINTR))
        return tj_int(0);
    if (z <= 0)
        return tj_int(-1);
    b->x.bytes.n = old + (size_t)z;
    return tj_int(z);
}

/* Optional OpenSSL 3 provider: only native TLS users load it. All socket I/O
 * is nonblocking; the TJ caller performs readiness waits and owns deadlines.
 * Contexts and sessions live outside the managed heap and have explicit,
 * generation-safe integer handles. The bounded table serializes short calls. */
typedef struct ssl_st TJSSL;
typedef struct ssl_ctx_st TJSSLCTX;
typedef struct ssl_session_st TJSSLSESSION;
typedef struct ssl_method_st TJSSLMETHOD;
typedef struct x509_verify_param_st TJX509PARAM;
typedef struct x509_store_ctx_st TJX509STORE;
static struct {
    void *lib;
    const TJSSLMETHOD *(*TLS_client_method)(void), *(*TLS_server_method)(void);
    TJSSLCTX *(*SSL_CTX_new)(const TJSSLMETHOD *);
    void (*SSL_CTX_free)(TJSSLCTX *);
    int (*SSL_CTX_up_ref)(TJSSLCTX *);
    int (*SSL_CTX_set_session_id_context)(TJSSLCTX *, const unsigned char *, unsigned int);
    TJSSLSESSION *(*SSL_get1_session)(TJSSL *);
    void (*SSL_SESSION_free)(TJSSLSESSION *);
    int (*SSL_SESSION_is_resumable)(const TJSSLSESSION *);
    int (*SSL_set_session)(TJSSL *, TJSSLSESSION *);
    int (*SSL_session_reused)(const TJSSL *);
    long (*SSL_CTX_ctrl)(TJSSLCTX *, int, long, void *);
    uint64_t (*SSL_CTX_set_options)(TJSSLCTX *, uint64_t);
    void (*SSL_CTX_set_verify)(TJSSLCTX *, int, int (*)(int, TJX509STORE *));
    int (*SSL_CTX_set_default_verify_paths)(TJSSLCTX *);
    int (*SSL_CTX_load_verify_locations)(TJSSLCTX *, const char *, const char *);
    void (*SSL_CTX_set_default_passwd_cb)(TJSSLCTX *, int (*)(char *, int, int, void *));
    int (*SSL_CTX_use_certificate_chain_file)(TJSSLCTX *, const char *);
    int (*SSL_CTX_use_PrivateKey_file)(TJSSLCTX *, const char *, int);
    int (*SSL_CTX_check_private_key)(const TJSSLCTX *);
    TJSSL *(*SSL_new)(TJSSLCTX *);
    void (*SSL_free)(TJSSL *);
    int (*SSL_set_fd)(TJSSL *, int);
    long (*SSL_ctrl)(TJSSL *, int, long, void *);
    int (*SSL_set1_host)(TJSSL *, const char *);
    TJX509PARAM *(*SSL_get0_param)(TJSSL *);
    int (*X509_VERIFY_PARAM_set1_ip_asc)(TJX509PARAM *, const char *);
    int (*SSL_connect)(TJSSL *), (*SSL_accept)(TJSSL *);
    long (*SSL_get_verify_result)(const TJSSL *);
    int (*SSL_get_error)(const TJSSL *, int);
    int (*SSL_read)(TJSSL *, void *, int), (*SSL_write)(TJSSL *, const void *, int);
    int (*SSL_shutdown)(TJSSL *);
    void (*ERR_clear_error)(void);
    int ready;
} tj_tls;
static pthread_once_t tj_tls_once = PTHREAD_ONCE_INIT;
static void tj_tls_load(void) {
    const char *custom = tj_privileged_process() ? NULL : getenv("TJ_TLS_LIBRARY");
    if (custom && *custom) {
        if (custom[0] != '/')
            return;
        tj_tls.lib = dlopen(custom, RTLD_NOW | RTLD_LOCAL);
    } else {
#ifdef __APPLE__
        const char *names[] = {"/opt/homebrew/opt/openssl@3/lib/libssl.3.dylib",
                               "/usr/local/opt/openssl@3/lib/libssl.3.dylib", NULL};
#else
        const char *names[] = {"/usr/lib/x86_64-linux-gnu/libssl.so.3",
                               "/usr/lib/aarch64-linux-gnu/libssl.so.3",
                               "/usr/lib64/libssl.so.3",
                               "/usr/lib/libssl.so.3",
                               "/lib64/libssl.so.3",
                               NULL};
#endif
#ifdef __APPLE__
        /* Homebrew prefixes can be user-writable. Do not load these in a privileged process. */
        if (tj_privileged_process())
            return;
#endif
        for (int i = 0; names[i] && !tj_tls.lib; i++)
            tj_tls.lib = dlopen(names[i], RTLD_NOW | RTLD_LOCAL);
    }
    if (!tj_tls.lib)
        return;
#define TJ_SSL_LOAD(n)                                                                             \
    do {                                                                                           \
        *(void **)(&tj_tls.n) = dlsym(tj_tls.lib, #n);                                             \
        if (!tj_tls.n)                                                                             \
            goto failed;                                                                           \
    } while (0)
    TJ_SSL_LOAD(TLS_client_method);
    TJ_SSL_LOAD(TLS_server_method);
    TJ_SSL_LOAD(SSL_CTX_new);
    TJ_SSL_LOAD(SSL_CTX_free);
    TJ_SSL_LOAD(SSL_CTX_up_ref);
    TJ_SSL_LOAD(SSL_CTX_set_session_id_context);
    TJ_SSL_LOAD(SSL_get1_session);
    TJ_SSL_LOAD(SSL_SESSION_free);
    TJ_SSL_LOAD(SSL_SESSION_is_resumable);
    TJ_SSL_LOAD(SSL_set_session);
    TJ_SSL_LOAD(SSL_session_reused);
    TJ_SSL_LOAD(SSL_CTX_ctrl);
    TJ_SSL_LOAD(SSL_CTX_set_options);
    TJ_SSL_LOAD(SSL_CTX_set_verify);
    TJ_SSL_LOAD(SSL_CTX_set_default_verify_paths);
    TJ_SSL_LOAD(SSL_CTX_load_verify_locations);
    TJ_SSL_LOAD(SSL_CTX_set_default_passwd_cb);
    TJ_SSL_LOAD(SSL_CTX_use_certificate_chain_file);
    TJ_SSL_LOAD(SSL_CTX_use_PrivateKey_file);
    TJ_SSL_LOAD(SSL_CTX_check_private_key);
    TJ_SSL_LOAD(SSL_new);
    TJ_SSL_LOAD(SSL_free);
    TJ_SSL_LOAD(SSL_set_fd);
    TJ_SSL_LOAD(SSL_ctrl);
    TJ_SSL_LOAD(SSL_set1_host);
    TJ_SSL_LOAD(SSL_get0_param);
    TJ_SSL_LOAD(X509_VERIFY_PARAM_set1_ip_asc);
    TJ_SSL_LOAD(SSL_connect);
    TJ_SSL_LOAD(SSL_accept);
    TJ_SSL_LOAD(SSL_get_verify_result);
    TJ_SSL_LOAD(SSL_get_error);
    TJ_SSL_LOAD(SSL_read);
    TJ_SSL_LOAD(SSL_write);
    TJ_SSL_LOAD(SSL_shutdown);
    TJ_SSL_LOAD(ERR_clear_error);
#undef TJ_SSL_LOAD
    tj_tls.ready = 1;
    return;
failed:
    dlclose(tj_tls.lib);
    tj_tls.lib = NULL;
}
#define TJ_TLS_LIMIT 256
static struct TJTLSHandle {
    TJSSL *ssl;
    TJSSLCTX *ctx;
    int64_t id;
    int server;
    int established;
    int require_peer;
    int64_t context_id;
} tj_tls_handles[TJ_TLS_LIMIT];
static pthread_mutex_t tj_tls_mu = PTHREAD_MUTEX_INITIALIZER;
static int64_t tj_tls_next = 1;
#define TJ_TLS_CONTEXT_LIMIT 64
static struct TJTLSContext {
    TJSSLCTX *ctx;
    TJSSLSESSION *session;
    int64_t id;
    int server;
    int require_peer;
    char name[254];
} tj_tls_contexts[TJ_TLS_CONTEXT_LIMIT];
static struct TJTLSContext *tj_tls_context_lookup(int64_t id) {
    if (id <= 0)
        return NULL;
    for (int i = 0; i < TJ_TLS_CONTEXT_LIMIT; i++)
        if (tj_tls_contexts[i].id == id)
            return &tj_tls_contexts[i];
    return NULL;
}
static struct TJTLSHandle *tj_tls_lookup(V *id) {
    if (!id || id->tag != I || id->x.i < 1)
        return NULL;
    for (int i = 0; i < TJ_TLS_LIMIT; i++)
        if (tj_tls_handles[i].id == id->x.i)
            return &tj_tls_handles[i];
    return NULL;
}
static int tj_tls_text(V *v) {
    return v && v->tag == S && !tj_text_has_nul(v);
}
V *tj_tls_available(void) {
    pthread_once(&tj_tls_once, tj_tls_load);
    return tj_bool(tj_tls.ready);
}
static int tj_tls_no_password(char *buf, int size, int rw, void *arg) {
    (void)buf;
    (void)size;
    (void)rw;
    (void)arg;
    return 0;
}
/* Configuration is immutable for the lifetime of an explicit context.
 * Client cache scope includes identity/trust/client credentials; no reuse
 * between contexts or after a context is closed. */
static TJSSLCTX *tj_tls_new_context(int server, int require_peer, V *name, V *ca, V *cert, V *key) {
    if (!tj_tls_text(name) || !tj_tls_text(ca) || !tj_tls_text(cert) || !tj_tls_text(key))
        return NULL;
    if ((!server && (!name->text_len || name->text_len > 253)) || (server && name->text_len) ||
        (!server && require_peer) || (server && require_peer && !ca->text_len) ||
        (server && !require_peer && ca->text_len) || (!!cert->text_len != !!key->text_len) ||
        (server && !cert->text_len))
        return NULL;
    TJSSLCTX *ctx =
        tj_tls.SSL_CTX_new(server ? tj_tls.TLS_server_method() : tj_tls.TLS_client_method());
    if (!ctx)
        return NULL;
    /* SSL_CTRL_SET_MIN_PROTO_VERSION, TLS1_2_VERSION; SSL_OP_NO_COMPRESSION. */
    if (!(tj_tls.SSL_CTX_set_options(ctx, UINT64_C(1) << 17) & (UINT64_C(1) << 17)) ||
        tj_tls.SSL_CTX_ctrl(ctx, 123, 0x0303, NULL) != 1)
        goto fail;
    if (cert->text_len) {
        tj_tls.SSL_CTX_set_default_passwd_cb(ctx, tj_tls_no_password);
        if (tj_tls.SSL_CTX_use_certificate_chain_file(ctx, cert->x.s) != 1 ||
            tj_tls.SSL_CTX_use_PrivateKey_file(ctx, key->x.s, 1) != 1 ||
            tj_tls.SSL_CTX_check_private_key(ctx) != 1)
            goto fail;
    }
    if (!server || require_peer) {
        tj_tls.SSL_CTX_set_verify(ctx, server ? 3 : 1, NULL);
        if (ca->text_len) {
            if (tj_tls.SSL_CTX_load_verify_locations(ctx, ca->x.s, NULL) != 1)
                goto fail;
        } else if (tj_tls.SSL_CTX_set_default_verify_paths(ctx) != 1)
            goto fail;
    }
    /* SSL_CTRL_SET_SESS_CACHE_MODE=44. Each server has independent ticket
     * keys and session cache. Bound the stateful cache (42 = SET_SESS_CACHE_SIZE). */
    tj_tls.SSL_CTX_ctrl(ctx, 44, server ? 2 : 1, NULL);
    tj_tls.SSL_CTX_ctrl(ctx, 42, 128, NULL);
    if (server) {
        const unsigned char sid[] = "TJ TLS server";
        if (tj_tls.SSL_CTX_set_session_id_context(ctx, sid, sizeof sid - 1) != 1)
            goto fail;
    }
    return ctx;
fail:
    tj_tls.SSL_CTX_free(ctx);
    return NULL;
}
static int64_t tj_tls_open_locked(int fd, TJSSLCTX *ctx, int server, int require_peer,
                                  const char *name, struct TJTLSContext *owner) {
    int flags = fcntl(fd, F_GETFL, 0);
    if (flags < 0 || !(flags & O_NONBLOCK))
        return -1;
    int slot = -1;
    for (int i = 0; i < TJ_TLS_LIMIT; i++)
        if (!tj_tls_handles[i].id) {
            slot = i;
            break;
        }
    if (slot < 0 || tj_tls_next == INT64_MAX)
        return -1;
    TJSSL *ssl = tj_tls.SSL_new(ctx);
    if (!ssl)
        return -1;
    if (tj_tls.SSL_set_fd(ssl, fd) != 1)
        goto fail;
    if (!server) {
        unsigned char ip[16];
        if (inet_pton(AF_INET, name, ip) == 1 || inet_pton(AF_INET6, name, ip) == 1) {
            if (tj_tls.X509_VERIFY_PARAM_set1_ip_asc(tj_tls.SSL_get0_param(ssl), name) != 1)
                goto fail;
        } else if (tj_tls.SSL_set1_host(ssl, name) != 1 ||
                   tj_tls.SSL_ctrl(ssl, 55, 0, (void *)name) != 1)
            goto fail;
        if (owner && owner->session && tj_tls.SSL_SESSION_is_resumable(owner->session)) {
            /* An expired or unusable cached session must not disable full handshake. */
            if (tj_tls.SSL_set_session(ssl, owner->session) != 1) {
                tj_tls.SSL_SESSION_free(owner->session);
                owner->session = NULL;
                tj_tls.ERR_clear_error();
            }
        }
    }
    if (tj_tls.SSL_CTX_up_ref(ctx) != 1)
        goto fail;
    int64_t id = tj_tls_next++;
    tj_tls_handles[slot] =
        (struct TJTLSHandle){ssl, ctx, id, server, 0, require_peer, owner ? owner->id : 0};
    return id;
fail:
    tj_tls.SSL_free(ssl);
    return -1;
}
V *tj_tls_context_create(V *server, V *required, V *name, V *ca, V *cert, V *key) {
    pthread_once(&tj_tls_once, tj_tls_load);
    if (!tj_tls.ready || !server || server->tag != B || !required || required->tag != B)
        return tj_throw(tj_string("TLS context provider or configuration unavailable"));
    int s = tj_truth(server), r = tj_truth(required);
    TJSSLCTX *ctx = tj_tls_new_context(s, r, name, ca, cert, key);
    if (!ctx)
        return tj_throw(tj_string("TLS context configuration failed"));
    pthread_mutex_lock(&tj_tls_mu);
    int slot = -1;
    for (int i = 0; i < TJ_TLS_CONTEXT_LIMIT; i++)
        if (!tj_tls_contexts[i].id) {
            slot = i;
            break;
        }
    int64_t id = -1;
    if (slot >= 0 && tj_tls_next < INT64_MAX) {
        id = tj_tls_next++;
        tj_tls_contexts[slot] =
            (struct TJTLSContext){.ctx = ctx, .id = id, .server = s, .require_peer = r};
        memcpy(tj_tls_contexts[slot].name, name->x.s, name->text_len + 1);
    }
    pthread_mutex_unlock(&tj_tls_mu);
    if (id < 0) {
        tj_tls.SSL_CTX_free(ctx);
        return tj_throw(tj_string("TLS context limit"));
    }
    return tj_int(id);
}
V *tj_tls_context_open(V *context, V *fd) {
    if (!context || context->tag != I || !fd || fd->tag != I || fd->x.i < 0 || fd->x.i > INT_MAX)
        return tj_throw(tj_string("invalid TLS context or socket"));
    pthread_mutex_lock(&tj_tls_mu);
    struct TJTLSContext *c = tj_tls_context_lookup(context->x.i);
    int64_t id =
        c ? tj_tls_open_locked((int)fd->x.i, c->ctx, c->server, c->require_peer, c->name, c) : -1;
    pthread_mutex_unlock(&tj_tls_mu);
    if (id < 0)
        return tj_throw(tj_string("TLS context open failed"));
    return tj_int(id);
}
V *tj_tls_context_close(V *context) {
    pthread_mutex_lock(&tj_tls_mu);
    struct TJTLSContext *c =
        context && context->tag == I ? tj_tls_context_lookup(context->x.i) : NULL;
    if (c) {
        if (c->session)
            tj_tls.SSL_SESSION_free(c->session);
        tj_tls.SSL_CTX_free(c->ctx);
        memset(c, 0, sizeof *c);
    }
    pthread_mutex_unlock(&tj_tls_mu);
    return tj_null();
}
V *tj_tls_resumed(V *id) {
    pthread_mutex_lock(&tj_tls_mu);
    struct TJTLSHandle *h = tj_tls_lookup(id);
    int reused = h && h->established && tj_tls.SSL_session_reused(h->ssl);
    pthread_mutex_unlock(&tj_tls_mu);
    return tj_bool(reused);
}
V *tj_tls_open(V *fd, V *server, V *name, V *ca, V *cert, V *key) {
    pthread_once(&tj_tls_once, tj_tls_load);
    if (!tj_tls.ready || !fd || fd->tag != I || fd->x.i < 0 || fd->x.i > INT_MAX || !server ||
        server->tag != B)
        return tj_throw(tj_string("TLS provider or configuration unavailable"));
    int s = tj_truth(server);
    TJSSLCTX *ctx = tj_tls_new_context(s, 0, name, ca, cert, key);
    if (!ctx)
        return tj_throw(tj_string("TLS configuration failed"));
    pthread_mutex_lock(&tj_tls_mu);
    int64_t id = tj_tls_open_locked((int)fd->x.i, ctx, s, 0, name->x.s, NULL);
    pthread_mutex_unlock(&tj_tls_mu);
    tj_tls.SSL_CTX_free(ctx);
    if (id < 0)
        return tj_throw(tj_string("TLS socket or handle allocation failed"));
    return tj_int(id);
}
/* Status: >0 progress; -2 WANT_READ; -3 WANT_WRITE; -1 clean EOF;
 * -4 hard error (including a truncated TLS stream). */
static int tj_tls_result(TJSSL *ssl, int r) {
    if (r > 0)
        return r;
    int e = tj_tls.SSL_get_error(ssl, r);
    return e == 2 ? -2 : e == 3 ? -3 : e == 6 ? -1 : -4;
}
V *tj_tls_handshake(V *id) {
    pthread_mutex_lock(&tj_tls_mu);
    struct TJTLSHandle *h = tj_tls_lookup(id);
    int r = -4;
    if (h) {
        if (h->established)
            r = 1;
        else {
            tj_tls.ERR_clear_error();
            int n = h->server ? tj_tls.SSL_accept(h->ssl) : tj_tls.SSL_connect(h->ssl);
            r = tj_tls_result(h->ssl, n);
            if (r > 0) {
                if ((!h->server || h->require_peer) && tj_tls.SSL_get_verify_result(h->ssl) != 0)
                    r = -4;
                else
                    h->established = 1;
            }
        }
    }
    pthread_mutex_unlock(&tj_tls_mu);
    return tj_int(r);
}
V *tj_tls_write(V *id, V *data, V *offset) {
    if (!data || data->tag != Y || !offset || offset->tag != I || offset->x.i < 0 ||
        (uint64_t)offset->x.i >= data->x.bytes.n)
        return tj_int(-4);
    size_t n = data->x.bytes.n - (size_t)offset->x.i;
    if (n > 1048576)
        n = 1048576;
    pthread_mutex_lock(&tj_tls_mu);
    struct TJTLSHandle *h = tj_tls_lookup(id);
    int r = -4;
    if (h && h->established) {
        tj_tls.ERR_clear_error();
        r = tj_tls_result(h->ssl, tj_tls.SSL_write(h->ssl, data->x.bytes.p + offset->x.i, (int)n));
    }
    pthread_mutex_unlock(&tj_tls_mu);
    return tj_int(r);
}
V *tj_tls_read(V *id, V *buffer, V *maximum) {
    if (!buffer || buffer->tag != Z || !maximum || maximum->tag != I || maximum->x.i < 1 ||
        maximum->x.i > 1048576)
        return tj_int(-4);
    size_t old = buffer->x.bytes.n, n = (size_t)maximum->x.i;
    if (n > TJ_BYTEARRAY_LIMIT - old || !tj_buffer_reserve(buffer, old + n))
        return tj_int(-4);
    pthread_mutex_lock(&tj_tls_mu);
    struct TJTLSHandle *h = tj_tls_lookup(id);
    int r = -4;
    if (h && h->established) {
        tj_tls.ERR_clear_error();
        r = tj_tls_result(h->ssl, tj_tls.SSL_read(h->ssl, buffer->x.bytes.p + old, (int)n));
    }
    pthread_mutex_unlock(&tj_tls_mu);
    if (r > 0)
        buffer->x.bytes.n = old + (size_t)r;
    return tj_int(r);
}
V *tj_tls_close(V *id) {
    pthread_mutex_lock(&tj_tls_mu);
    struct TJTLSHandle *h = tj_tls_lookup(id);
    if (h) {
        if (h->established) {
            tj_tls.ERR_clear_error();
            tj_tls.SSL_shutdown(h->ssl);
            struct TJTLSContext *c = tj_tls_context_lookup(h->context_id);
            if (c && !h->server) {
                TJSSLSESSION *session = tj_tls.SSL_get1_session(h->ssl);
                if (session && tj_tls.SSL_SESSION_is_resumable(session)) {
                    if (c->session)
                        tj_tls.SSL_SESSION_free(c->session);
                    c->session = session;
                } else if (session)
                    tj_tls.SSL_SESSION_free(session);
            }
        }
        tj_tls.SSL_free(h->ssl);
        tj_tls.SSL_CTX_free(h->ctx);
        memset(h, 0, sizeof *h);
    }
    pthread_mutex_unlock(&tj_tls_mu);
    return tj_null();
}
/* Secure random bytes for application session identifiers. Never use rand(). */
/* Local application-owned private storage. The parent directory must be
 * trusted (not writable by request users). Reject symlinks, devices, foreign
 * ownership and group/other permissions. Atomic replacement uses a same-dir
 * 0600 temp file, fsync, then rename. No user-supplied path is accepted by
 * the web framework's session/upload APIs. */
static int tj_private_file_ok(const struct stat *st) {
    return S_ISREG(st->st_mode) && st->st_uid == geteuid() && !(st->st_mode & 077) &&
           st->st_nlink == 1;
}
V *tj_private_file_read(V *path) {
    if (!tj_tls_text(path) || !path->text_len || path->text_len > 4096)
        return tj_throw(tj_string("invalid private storage path"));
    int fd = open(path->x.s, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
    if (fd < 0)
        return tj_throw(tj_string("private storage open failed"));
    struct stat st;
    if (fstat(fd, &st) < 0 || !tj_private_file_ok(&st) || st.st_size < 0 || st.st_size > 1048576) {
        close(fd);
        return tj_throw(tj_string("unsafe or oversized private storage"));
    }
    size_t n = (size_t)st.st_size;
    unsigned char *buf = tj_libc_malloc(n ? n : 1);
    if (!buf) {
        close(fd);
        return tj_throw(tj_string("private storage allocation failed"));
    }
    size_t at = 0;
    int ok = 1;
    while (at < n) {
        ssize_t z = read(fd, buf + at, n - at);
        if (z < 0 && errno == EINTR)
            continue;
        if (z <= 0) {
            ok = 0;
            break;
        }
        at += (size_t)z;
    }
    unsigned char extra;
    ssize_t z;
    do {
        z = read(fd, &extra, 1);
    } while (z < 0 && errno == EINTR);
    if (z != 0)
        ok = 0;
    close(fd);
    V *v = ok ? tj_bytes_copy(buf, n) : NULL;
    tj_libc_free(buf);
    return ok ? v : tj_throw(tj_string("private storage read failed"));
}
V *tj_private_file_replace(V *path, V *data) {
    if (!tj_tls_text(path) || !path->text_len || path->text_len > 4096 || !data || data->tag != Y ||
        data->x.bytes.n > 1048576)
        return tj_throw(tj_string("invalid private storage replacement"));
    struct stat st;
    if (lstat(path->x.s, &st) == 0) {
        if (!tj_private_file_ok(&st))
            return tj_throw(tj_string("unsafe private storage target"));
    } else if (errno != ENOENT)
        return tj_throw(tj_string("private storage stat failed"));
    char tmp[4112];
    int n = snprintf(tmp, sizeof tmp, "%s.tmp.XXXXXX", path->x.s);
    if (n < 0 || (size_t)n >= sizeof tmp)
        return tj_throw(tj_string("private storage path too long"));
    int fd = mkstemp(tmp);
    if (fd < 0)
        return tj_throw(tj_string("private storage create failed"));
    int ok = fchmod(fd, 0600) == 0 && fcntl(fd, F_SETFD, FD_CLOEXEC) == 0;
    size_t at = 0;
    while (ok && at < data->x.bytes.n) {
        ssize_t z = write(fd, data->x.bytes.p + at, data->x.bytes.n - at);
        if (z < 0 && errno == EINTR)
            continue;
        if (z <= 0) {
            ok = 0;
            break;
        }
        at += (size_t)z;
    }
    if (ok && fsync(fd) < 0)
        ok = 0;
    if (close(fd) < 0)
        ok = 0;
    if (ok && rename(tmp, path->x.s) < 0)
        ok = 0;
    if (!ok) {
        unlink(tmp);
        return tj_throw(tj_string("private storage replacement failed"));
    }
    return tj_null();
}
/* Optional system zlib. A gzip member wraps the validated zlib DEFLATE
 * payload with a fixed header and CRC/size trailer. No dynamic dependency
 * for ordinary apps and no compression of inbound data. */
static struct {
    void *lib;
    unsigned long (*bound)(unsigned long);
    int (*compress)(unsigned char *, unsigned long *, const unsigned char *, unsigned long, int);
    unsigned long (*crc)(unsigned long, const unsigned char *, unsigned int);
} tj_zlib;
static pthread_once_t tj_zlib_once = PTHREAD_ONCE_INIT;
static void tj_zlib_load(void) {
#ifdef __APPLE__
    tj_zlib.lib = dlopen("/usr/lib/libz.1.dylib", RTLD_NOW | RTLD_LOCAL);
#else
    tj_zlib.lib = dlopen("libz.so.1", RTLD_NOW | RTLD_LOCAL);
#endif
    if (!tj_zlib.lib)
        return;
    *(void **)(&tj_zlib.bound) = dlsym(tj_zlib.lib, "compressBound");
    *(void **)(&tj_zlib.compress) = dlsym(tj_zlib.lib, "compress2");
    *(void **)(&tj_zlib.crc) = dlsym(tj_zlib.lib, "crc32");
    if (!tj_zlib.bound || !tj_zlib.compress || !tj_zlib.crc) {
        dlclose(tj_zlib.lib);
        tj_zlib.lib = NULL;
    }
}
V *tj_gzip_available(void) {
    pthread_once(&tj_zlib_once, tj_zlib_load);
    return tj_bool(tj_zlib.lib != NULL);
}
V *tj_gzip_encode(V *data) {
    pthread_once(&tj_zlib_once, tj_zlib_load);
    if (!tj_zlib.lib || !data || data->tag != Y || data->x.bytes.n > 1048576)
        return tj_throw(tj_string("gzip provider or input invalid"));
    unsigned long n = (unsigned long)data->x.bytes.n, cap = tj_zlib.bound(n);
    if (cap > 2097152)
        return tj_throw(tj_string("gzip allocation limit"));
    unsigned char *out = tj_libc_malloc((size_t)cap + 20);
    if (!out)
        return tj_throw(tj_string("gzip allocation failed"));
    /* Start zlib output at offset 8; strip its two-byte header and four-byte
     * Adler32 trailer in place. DEFLATE payload begins at offset 10. */
    unsigned long z = cap;
    int rc = tj_zlib.compress(out + 8, &z, data->x.bytes.p, n, 6);
    if (rc || z < 6) {
        tj_libc_free(out);
        return tj_throw(tj_string("gzip encoding failed"));
    }
    const unsigned char header[10] = {31, 139, 8, 0, 0, 0, 0, 0, 0, 255};
    memcpy(out, header, 10);
    size_t end = 10 + (size_t)z - 6;
    uint32_t crc = (uint32_t)tj_zlib.crc(0, data->x.bytes.p, (unsigned int)n);
    for (int k = 0; k < 4; k++) {
        out[end + k] = (unsigned char)(crc >> (8 * k));
        out[end + 4 + k] = (unsigned char)(n >> (8 * k));
    }
    V *v = tj_bytes_copy(out, end + 8);
    tj_libc_free(out);
    return v;
}
/* Length is public; all bytes of equal-length strings are compared. */
V *tj_secure_equals(V *a, V *b) {
    if (!a || !b || a->tag != S || b->tag != S)
        return tj_throw(tj_string("secureEquals expects strings"));
    if (a->text_len != b->text_len)
        return tj_bool(0);
    volatile unsigned char diff = 0;
    for (size_t i = 0; i < a->text_len; ++i)
        diff |= (unsigned char)a->x.s[i] ^ (unsigned char)b->x.s[i];
    return tj_bool(diff == 0);
}
static void tj_secret_wipe(void *p, size_t n) {
    /* Volatile stores cannot be optimized away, including on older Darwin SDKs. */
#ifdef __GLIBC__
    explicit_bzero(p, n);
#else
    volatile unsigned char *q = p;
    while (n--)
        *q++ = 0;
#endif
}
V *tj_secure_random(V *count) {
    if (!count || count->tag != I || count->x.i < 1 || count->x.i > 256)
        return tj_throw(tj_string("invalid secure random size"));
    unsigned char bytes[256];
    size_t n = (size_t)count->x.i;
#if defined(__APPLE__)
    arc4random_buf(bytes, n);
#elif defined(__linux__)
    size_t at = 0;
    while (at < n) {
        ssize_t got = getrandom(bytes + at, n - at, 0);
        if (got < 0 && errno == EINTR)
            continue;
        if (got <= 0) {
            tj_secret_wipe(bytes, sizeof bytes);
            return tj_throw(tj_string("secure random failed"));
        }
        at += (size_t)got;
    }
#else
    tj_secret_wipe(bytes, sizeof bytes);
    return tj_throw(tj_string("secure random unavailable"));
#endif
    V *result = tj_bytes_copy(bytes, n);
    tj_secret_wipe(bytes, sizeof bytes);
    return result;
}

/* Normalize duplicate poll entries. Darwin may report one ready descriptor
 * rather than one ready entry, or omit readiness on an alias. Combine
 * interest masks for the kernel and fan out only requested bits (errors
 * and hangup are unconditional). This also makes reactor confirmation
 * independent of platform-specific duplicate semantics. */
static int tj_poll_many_entries(struct pollfd *fds, nfds_t n, int timeout) {
    if (n < 2 || (n == 2 && (fds[0].fd < 0 || fds[0].fd != fds[1].fd)))
        return poll(fds, n, timeout);
    struct pollfd unique[1024];
    unsigned short mapping[1024], slots[2048];
    if (n > 1024) {
        errno = EINVAL;
        return -1;
    }
    size_t used = 0;
    int duplicate = 0;
    size_t mask = 7;
    while (mask + 1 < (size_t)n * 2)
        mask = mask * 2 + 1;
    memset(slots, 0, (mask + 1) * sizeof(*slots));
    for (nfds_t i = 0; i < n; i++) {
        fds[i].revents = 0;
        if (fds[i].fd < 0) {
            mapping[i] = USHRT_MAX;
            continue;
        }
        size_t slot = ((uint32_t)fds[i].fd * UINT32_C(2654435761)) & mask;
        while (slots[slot] && unique[slots[slot] - 1].fd != fds[i].fd)
            slot = (slot + 1) & mask;
        size_t j;
        if (!slots[slot]) {
            j = used;
            unique[used++] = fds[i];
            slots[slot] = (unsigned short)(j + 1);
        } else {
            j = slots[slot] - 1;
            unique[j].events |= fds[i].events;
            duplicate = 1;
        }
        mapping[i] = (unsigned short)j;
    }
    if (!duplicate)
        return poll(fds, n, timeout);
    int rc = poll(unique, (nfds_t)used, timeout);
    if (rc <= 0)
        return rc;
    int ready = 0;
    for (nfds_t i = 0; i < n; i++)
        if (mapping[i] != USHRT_MAX) {
            fds[i].revents =
                unique[mapping[i]].revents & (fds[i].events | POLLERR | POLLHUP | POLLNVAL);
            ready += fds[i].revents != 0;
        }
    return ready;
}
/* Read/write interest bits 1/2; output error or hangup bit 4. Negative
 * descriptors are ignored. Bounded arrays keep poll allocations predictable. */
V *tj_tcp_poll_many(V *f, V *w, V *t) {
    if (!f || f->tag != A || !w || w->tag != A || f->x.a.n != w->x.a.n || f->x.a.n > 1024 || !t ||
        t->tag != I || t->x.i < 0 || t->x.i > 120000)
        return tj_throw(tj_string("invalid tcpPollMany arguments"));
    int n = f->x.a.n;
    struct pollfd pf[1024];
    for (int i = 0; i < n; i++) {
        V *a = tj_array_box(&f->x.a, (int)(i)), *b = tj_array_box(&w->x.a, (int)(i));
        if (!a || a->tag != I || a->x.i > INT_MAX || a->x.i < -1 || !b || b->tag != I ||
            b->x.i < 0 || b->x.i > 3)
            return tj_throw(tj_string("invalid tcpPollMany descriptor or interest"));
        pf[i] = (struct pollfd){(int)a->x.i,
                                (short)((b->x.i & 1 ? POLLIN : 0) | (b->x.i & 2 ? POLLOUT : 0)), 0};
    }
    int timeout = (int)t->x.i, r, saved_error = 0;
    /* The caller holds the writer gate while we snapshot the input arrays.
     * Only plain pollfd records and scalar state are live during the wait. */
    if (tj_parallel_mode && timeout) {
        uint64_t started = tj_profile_start();
        tj_rt_unlock();
        if (tj_running_fiber)
            r = tj_fiber_poll_many(pf, (nfds_t)n, timeout);
        else {
            tj_world_park();
            if (!tj_current_task)
                r = tj_poll_many_entries(pf, (nfds_t)n, timeout);
            else {
                uint64_t until = tj_slice_clock() + (uint64_t)timeout * 1000000;
                do {
                    if (tj_task_is_cancelled()) {
                        r = -1;
                        errno = ECANCELED;
                        break;
                    }
                    uint64_t now = tj_slice_clock();
                    int remaining = now >= until ? 0 : (int)((until - now + 999999) / 1000000);
                    r = tj_poll_many_entries(pf, (nfds_t)n, remaining > 20 ? 20 : remaining);
                    if (r || !remaining)
                        break;
                } while (tj_slice_clock() < until);
            }
            saved_error = errno;
            tj_world_resume();
            errno = saved_error;
        }
        saved_error = errno;
        tj_rt_lock();
        tj_profile_end(TJ_PROF_IO, started);
        errno = saved_error;
        if (r <= 0 && tj_task_is_cancelled())
            return tj_throw(tj_string("task cancelled"));
    } else
        r = tj_poll_many_entries(pf, (nfds_t)n, timeout);
    int poll_error = errno;
    V *out = make(A);
    for (int i = 0; i < n; i++) {
        short e = pf[i].revents;
        int bits = r < 0 ? (poll_error == EINTR ? 0 : 4)
                         : ((e & POLLIN ? 1 : 0) | (e & POLLOUT ? 2 : 0) |
                            (e & (POLLERR | POLLHUP | POLLNVAL) ? 4 : 0));
        tj_push(out, tj_int(bits));
    }
    return out;
}

/* DNS and blocking connect use unmanaged arguments on the helper pool.
 * The numeric nonblocking connect-start ABI above remains unchanged. */
typedef struct {
    char *host;
    long long port, timeout;
    int fd;
} TJConnectJob;
static void tj_connect_raw(void *ptr) {
    TJConnectJob *j = ptr;
    char port[20];
    snprintf(port, sizeof port, "%lld", j->port);
    struct addrinfo hints = {0}, *r = NULL;
    hints.ai_socktype = SOCK_STREAM;
    hints.ai_family = AF_UNSPEC;
    j->fd = -1;
    if (getaddrinfo(j->host, port, &hints, &r))
        return;
    long long ms = j->timeout;
    for (struct addrinfo *q = r; q; q = q->ai_next) {
        int fd = tj_socket_cloexec(q->ai_family, q->ai_socktype, q->ai_protocol);
        if (fd < 0)
            continue;
        if (!tj_tcp_configure_no_sigpipe(fd)) {
            close(fd);
            continue;
        }
        if (ms < 0) {
            if (connect(fd, q->ai_addr, q->ai_addrlen) == 0) {
                j->fd = fd;
                break;
            }
            close(fd);
            continue;
        }
        int old = fcntl(fd, F_GETFL, 0);
        if (old < 0 || fcntl(fd, F_SETFL, old | O_NONBLOCK) < 0) {
            close(fd);
            continue;
        }
        int rc = connect(fd, q->ai_addr, q->ai_addrlen);
        if (rc < 0 && errno == EINPROGRESS) {
            struct pollfd pf = {fd, POLLOUT, 0};
            rc = poll(&pf, 1, (int)ms);
            if (rc > 0) {
                int err = 0;
                socklen_t el = sizeof(err);
                if (getsockopt(fd, SOL_SOCKET, SO_ERROR, &err, &el) < 0 || err) {
                    errno = err ? err : errno;
                    rc = -1;
                } else
                    rc = 0;
            } else {
                if (rc == 0)
                    errno = ETIMEDOUT;
                rc = -1;
            }
        }
        if (rc == 0) {
            fcntl(fd, F_SETFL, old);
            struct timeval tv = {(time_t)(ms / 1000), (suseconds_t)((ms % 1000) * 1000)};
            setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
            setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
            j->fd = fd;
            break;
        }
        close(fd);
    }
    freeaddrinfo(r);
}
static V *tj_connect_snapshot(V *h, V *p, long long timeout) {
    TJConnectJob j = {.host = tj_libc_strdup(h->x.s), .port = p->x.i, .timeout = timeout, .fd = -1};
    if (j.host) {
        tj_blocking_run(tj_connect_raw, &j);
        tj_libc_free(j.host);
    }
    if (j.fd >= 0)
        tj_io_fd_changed();
    return tj_int(j.fd);
}
V *tj_tcp_connect_timeout(V *h, V *p, V *tm) {
    if (tj_text_has_nul(h))
        return tj_throw(tj_string("embedded NUL in external text argument"));

    if (!h || h->tag != S || !p || p->tag != I || !tm || tm->tag != I)
        return tj_int(-1);
    long long ms = tm->x.i;
    if (ms < 1)
        ms = 1;
    if (ms > 600000)
        ms = 600000;
    return tj_connect_snapshot(h, p, ms);
}
V *tj_tcp_connect(V *h, V *p) {
    if (tj_text_has_nul(h))
        return tj_throw(tj_string("embedded NUL in external text argument"));
    if (!h || h->tag != S || !p || p->tag != I)
        return tj_int(-1);
    return tj_connect_snapshot(h, p, -1);
}
/* The blocking socket ABI keeps its existing return contract. A fiber uses
 * per-call nonblocking syscalls plus parked readiness rather than occupying
 * an application or helper worker. Non-fiber callers park around libc I/O. */
typedef struct {
    int fd, sending;
    unsigned char *data;
    size_t n;
    ssize_t result;
} TJSocketJob;
static void tj_socket_raw(void *ptr) {
    TJSocketJob *j = ptr;
    j->result = -1;
    if (j->sending) {
        size_t off = 0;
        while (off < j->n) {
            ssize_t z = send(j->fd, j->data + off, j->n - off, tj_tcp_send_flags());
            if (z < 0 && errno == EINTR)
                continue;
            if (z <= 0)
                return;
            off += (size_t)z;
        }
        j->result = (ssize_t)off;
    } else {
        ssize_t z;
        do {
            z = recv(j->fd, j->data, j->n, 0);
        } while (z < 0 && errno == EINTR);
        j->result = z;
    }
}
static void tj_socket_run(TJSocketJob *j) {
    if (!tj_running_fiber || !tj_parallel_mode) {
        tj_blocking_run(tj_socket_raw, j);
        return;
    }
#if defined(MSG_DONTWAIT)
    tj_rt_unlock();
    int flags = fcntl(j->fd, F_GETFL, 0);
    j->result = -1;
    struct timeval tv = {0};
    socklen_t tvlen = sizeof tv;
    uint64_t budget = 0;
    if (flags >= 0 &&
        getsockopt(j->fd, SOL_SOCKET, j->sending ? SO_SNDTIMEO : SO_RCVTIMEO, &tv, &tvlen) == 0 &&
        tv.tv_sec >= 0 && tv.tv_usec >= 0) {
        uint64_t sec = (uint64_t)tv.tv_sec;
        budget = sec > UINT64_MAX / 1000000000 ? UINT64_MAX : sec * 1000000000;
        uint64_t extra = (uint64_t)tv.tv_usec * 1000;
        budget = extra > UINT64_MAX - budget ? UINT64_MAX : budget + extra;
    }
    size_t off = 0;
    uint64_t since = tj_slice_clock();
    while (flags >= 0) {
        if (tj_task_is_cancelled()) {
            errno = ECANCELED;
            break;
        }
        if (j->sending && off == j->n) {
            j->result = (ssize_t)off;
            break;
        }
        ssize_t z = j->sending
                        ? send(j->fd, j->data + off, j->n - off, tj_tcp_send_flags() | MSG_DONTWAIT)
                        : recv(j->fd, j->data, j->n, MSG_DONTWAIT);
        if (z >= 0) {
            if (!j->sending) {
                j->result = z;
                break;
            }
            if (!z)
                break;
            off += (size_t)z;
            since = tj_slice_clock();
            continue;
        }
        if (errno == EINTR)
            continue;
        if (!TJ_ERRNO_WOULD_BLOCK(errno) || (flags & O_NONBLOCK))
            break;
        uint64_t elapsed = tj_slice_clock() - since;
        if (budget && elapsed >= budget)
            break;
        uint64_t left = budget ? budget - elapsed : UINT64_C(120000000000);
        int ms = left > UINT64_C(120000000000) ? 120000 : (int)((left + 999999) / 1000000);
        struct pollfd pf = {j->fd, (short)(j->sending ? POLLOUT : POLLIN), 0};
        int rc = tj_fiber_poll_many(&pf, 1, ms);
        if (rc < 0 || (pf.revents & POLLNVAL))
            break;
        if (!rc && budget && tj_slice_clock() - since >= budget) {
            errno = EAGAIN;
            break;
        }
    }
    int error = errno;
    tj_rt_lock();
    errno = error;
#else
    tj_blocking_run(tj_socket_raw, j);
#endif
}
static int tj_socket_send_snapshot(int fd, const unsigned char *data, size_t n,
                                   int release_managed) {
    unsigned char *copy = tj_libc_malloc(n ? n : 1);
    if (copy && n)
        memcpy(copy, data, n);
    if (release_managed)
        tj_heap_free((void *)data);
    if (!copy)
        return 0;
    TJSocketJob j = {.fd = fd, .sending = 1, .data = copy, .n = n};
    tj_socket_run(&j);
    tj_libc_free(copy);
    return j.result >= 0 && (size_t)j.result == n;
}
static V *tj_socket_receive_snapshot(int fd, size_t n, int hex) {
    unsigned char *copy = tj_libc_malloc(n ? n : 1);
    if (!copy)
        return hex ? tj_string("") : tj_throw(tj_string("bytes allocation failed"));
    TJSocketJob j = {.fd = fd, .data = copy, .n = n};
    tj_socket_run(&j);
    size_t got = j.result < 0 ? 0 : (size_t)j.result;
    V *v;
    if (hex) {
        char *h = tj_tohex(copy, got);
        v = h ? tj_string_owned(h, got * 2) : tj_string("");
    } else
        v = tj_bytes_copy(copy, got);
    tj_libc_free(copy);
    return v;
}
V *tj_tcp_send_bytes(V *f, V *x) {
    if (!f || f->tag != I || !tj_is_binary(x))
        return tj_bool(0);
    if (tj_parallel_mode)
        return tj_bool(tj_socket_send_snapshot((int)f->x.i, x->x.bytes.p, x->x.bytes.n, 0));
    size_t n = x->x.bytes.n, o = 0;
    while (o < n) {
        ssize_t z = send((int)f->x.i, x->x.bytes.p + o, n - o, tj_tcp_send_flags());
        if (z < 0 && errno == EINTR)
            continue;
        if (z <= 0)
            return tj_bool(0);
        o += (size_t)z;
    }
    return tj_bool(1);
}
V *tj_tcp_recv_bytes(V *f, V *m) {
    if (!f || f->tag != I || !m || m->tag != I || m->x.i < 0 || m->x.i > 1048576)
        return tj_bytes_copy(NULL, 0);
    size_t n = (size_t)m->x.i;
    if (tj_parallel_mode)
        return tj_socket_receive_snapshot((int)f->x.i, n, 0);
    unsigned char *b = tj_heap_atomic(n ? n : 1);
    if (!b)
        return tj_throw(tj_string("bytes allocation failed"));
    ssize_t z;
    do {
        z = recv((int)f->x.i, b, n, 0);
    } while (z < 0 && errno == EINTR);
    if (z < 0)
        z = 0;
    return tj_bytes_owned(b, (size_t)z);
}
V *tj_tcp_send_hex(V *f, V *x) {
    if (tj_text_has_nul(x))
        return tj_throw(tj_string("embedded NUL in external text argument"));
    if (!f || f->tag != I || !x || x->tag != S)
        return tj_bool(0);
    size_t n = 0;
    unsigned char *b = tj_unhex(x->x.s, &n);
    if (!b)
        return tj_bool(0);
    if (tj_parallel_mode)
        return tj_bool(tj_socket_send_snapshot((int)f->x.i, b, n, 1));
    size_t o = 0;
    while (o < n) {
        ssize_t z = send((int)f->x.i, b + o, n - o, tj_tcp_send_flags());
        if (z < 0 && errno == EINTR)
            continue;
        if (z <= 0) {
            tj_heap_free(b);
            return tj_bool(0);
        }
        o += (size_t)z;
    }
    tj_heap_free(b);
    return tj_bool(1);
}
V *tj_tcp_recv_hex(V *f, V *m) {
    if (!f || f->tag != I || !m || m->tag != I || m->x.i < 0 || m->x.i > 1048576)
        return tj_string("");
    size_t n = (size_t)m->x.i;
    if (tj_parallel_mode)
        return tj_socket_receive_snapshot((int)f->x.i, n, 1);
    unsigned char *b = tj_heap_atomic(n ? n : 1);
    if (!b)
        return tj_string("");
    ssize_t z;
    do {
        z = recv((int)f->x.i, b, n, 0);
    } while (z < 0 && errno == EINTR);
    if (z < 0)
        z = 0;
    char *h = tj_tohex(b, (size_t)z);
    tj_heap_free(b);
    return tj_string_owned(h, (size_t)z * 2);
}
static int tj_poll_readable_fd(int fd, int timeout) {
    struct pollfd pfd = {fd, POLLIN, 0};
    int r;
    do {
        r = poll(&pfd, 1, timeout);
    } while (r < 0 && errno == EINTR);
    if (r == 0)
        return 0;
    if (r < 0 || (pfd.revents & (POLLERR | POLLNVAL)))
        return -1;
    if (pfd.revents & POLLIN)
        return 1;
    if (pfd.revents & POLLHUP)
        return -1;
    return 0;
}
V *tj_tcp_poll_readable(V *f, V *t) {
    if (!f || f->tag != I || !t || t->tag != I || t->x.i < 0 || t->x.i > 120000)
        return tj_int(-1);
    return tj_int(tj_poll_readable_fd((int)f->x.i, (int)t->x.i));
}
/* Only unmanaged scalar copies survive this parked operation. The caller
 * uses the parallel ABI without taking the legacy runtime writer gate. */
V *tj_parallel_tcp_poll_readable(V *f, V *t) {
    if (!tj_parallel_mode)
        return tj_tcp_poll_readable(f, t);
    if (!f || f->tag != I || !t || t->tag != I || t->x.i < 0 || t->x.i > 120000)
        return tj_int(-1);
    int fd = (int)f->x.i, timeout = (int)t->x.i;
    uint64_t started = tj_profile_start();
    int result;
    if (tj_running_fiber)
        result = tj_fiber_poll(fd, timeout);
    else {
        tj_world_park();
        if (!tj_current_task)
            result = tj_poll_readable_fd(fd, timeout);
        else {
            uint64_t until = tj_slice_clock() + (uint64_t)timeout * 1000000;
            result = 0;
            do {
                if (tj_task_is_cancelled()) {
                    result = -1;
                    break;
                }
                uint64_t now = tj_slice_clock();
                int remaining = now >= until ? 0 : (int)((until - now + 999999) / 1000000);
                result = tj_poll_readable_fd(fd, remaining > 20 ? 20 : remaining);
                if (result || !remaining)
                    break;
            } while (tj_slice_clock() < until);
        }
        tj_world_resume();
    }
    tj_profile_end(TJ_PROF_IO, started);
    if (tj_task_is_cancelled() && result <= 0)
        return tj_throw(tj_string("task cancelled"));
    return tj_int(result);
}
V *tj_tcp_close(V *f) {
    if (!f || f->tag != I)
        return tj_bool(0);
    int ok = close((int)f->x.i) == 0;
    tj_io_fd_changed();
    tj_fiber_wake();
    return tj_bool(ok);
}
typedef struct {
    char *host;
    unsigned char *data, *out;
    size_t n;
    long long port, timeout;
    ssize_t got;
} TJUDPJob;
static void tj_udp_raw(void *ptr) {
    TJUDPJob *j = ptr;
    j->got = -1;
    char port[20];
    snprintf(port, sizeof port, "%lld", j->port);
    struct addrinfo hints = {0}, *res = NULL;
    hints.ai_socktype = SOCK_DGRAM;
    hints.ai_family = AF_UNSPEC;
    const char *host = j->host;
    if (!strncmp(host, "4:", 2)) {
        hints.ai_family = AF_INET;
        host += 2;
    } else if (!strncmp(host, "6:", 2)) {
        hints.ai_family = AF_INET6;
        host += 2;
    }
    if (getaddrinfo(host, port, &hints, &res))
        return;
    for (struct addrinfo *q = res; q; q = q->ai_next) {
        int fd = tj_socket_cloexec(q->ai_family, SOCK_DGRAM, q->ai_protocol);
        if (fd < 0)
            continue;
        struct timeval tv = {(time_t)(j->timeout / 1000),
                             (suseconds_t)((j->timeout % 1000) * 1000)};
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
        setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
        if (connect(fd, q->ai_addr, q->ai_addrlen) == 0 &&
            send(fd, j->data, j->n, 0) == (ssize_t)j->n)
            j->got = recv(fd, j->out, 65536, 0);
        close(fd);
        if (j->got >= 0)
            break;
    }
    freeaddrinfo(res);
}
V *tj_udp_exchange_hex(V *h, V *p, V *x, V *t) {
    if (tj_text_has_nul(h) || tj_text_has_nul(x))
        return tj_throw(tj_string("embedded NUL in external text argument"));

    if (!h || h->tag != S || !p || p->tag != I || !x || x->tag != S || !t || t->tag != I ||
        p->x.i < 1 || p->x.i > 65535 || t->x.i < 1 || t->x.i > 120000)
        return tj_string("");
    size_t n = 0;
    unsigned char *b = tj_unhex(x->x.s, &n);
    if (!b)
        return tj_string("");
    TJUDPJob j = {.host = tj_libc_strdup(h->x.s),
                  .data = tj_libc_malloc(n ? n : 1),
                  .out = tj_libc_malloc(65536),
                  .n = n,
                  .port = p->x.i,
                  .timeout = t->x.i,
                  .got = -1};
    if (j.data && n)
        memcpy(j.data, b, n);
    tj_heap_free(b);
    if (j.host && j.data && j.out)
        tj_blocking_run(tj_udp_raw, &j);
    tj_libc_free(j.host);
    tj_libc_free(j.data);
    char *hex = j.got >= 0 ? tj_tohex(j.out, (size_t)j.got) : NULL;
    tj_libc_free(j.out);
    return hex ? tj_string_owned(hex, (size_t)j.got * 2) : tj_string("");
}
/* Workers borrow immutable rooted managed inputs and write exclusively to
 * a rooted atomic reply buffer. The owner alone allocates/frees managed
 * objects; oversized replies use bounded libc storage. The lock publishes
 * completed buffers and retires roots only after the worker stops using them. */
#define TJ_NET_REPLY_CAP (2u * 65536u + 32u)
typedef struct {
    long long id;
    int kind, port, timeout, done, cancelled;
    char *host;
    unsigned char *payload;
    size_t payload_n;
    char *reply, *managed_reply;
    void *curl;
} TJNetJob;
static TJNetJob tj_net_jobs[TJ_NET_JOBS];
static long long tj_net_next = 1;
static void tj_net_clear(TJNetJob *j) {
    size_t slot = (size_t)(j - tj_net_jobs);
    tj_net_roots[slot][0] = NULL;
    tj_net_roots[slot][1] = NULL;
    tj_net_roots[slot][2] = NULL;
    if (j->reply != j->managed_reply)
        tj_libc_free(j->reply);
    memset(j, 0, sizeof *j);
}
static char *tj_net_reply(TJNetJob *j, const unsigned char *data, size_t n, long status, int http) {
    if (n > 4u * 1024u * 1024u)
        return NULL;
    size_t cap = n * 2 + 32;
    char *s = cap <= TJ_NET_REPLY_CAP ? j->managed_reply : tj_libc_malloc(cap);
    if (!s)
        return NULL;
    s[0] = 'D';
    size_t at = 1;
    if (http) {
        int z = snprintf(s + 1, 31, "%ld|", status);
        if (z < 0 || z >= 31) {
            if (s != j->managed_reply)
                tj_libc_free(s);
            return NULL;
        }
        at += (size_t)z;
    }
    static const char hex[] = "0123456789abcdef";
    for (size_t i = 0; i < n; i++) {
        s[at + i * 2] = hex[data[i] >> 4];
        s[at + i * 2 + 1] = hex[data[i] & 15];
    }
    s[at + n * 2] = 0;
    return s;
}
static long long tj_net_now(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (long long)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}
static ssize_t tj_net_exchange(int fd, const unsigned char *data, size_t n, unsigned char *out,
                               long long deadline, int tracker_action) {
    if (send(fd, data, n, 0) != (ssize_t)n)
        return -1;
    while (1) {
        struct pollfd p = {fd, POLLIN, 0};
        int rc;
        long long left;
        do {
            left = deadline - tj_net_now();
            rc = left > 0 ? poll(&p, 1, (int)left) : 0;
        } while (rc < 0 && errno == EINTR);
        if (rc <= 0 || !(p.revents & POLLIN))
            return -1;
        ssize_t got = recv(fd, out, 65536, 0);
        if (got < 0) {
            if (errno == EINTR || TJ_ERRNO_WOULD_BLOCK(errno))
                continue;
            return -1;
        }
        if (tracker_action < 0)
            return got;
        if (got < 8 || memcmp(out + 4, data + 12, 4))
            continue;
        if (!memcmp(out, "\0\0\0\3", 4))
            return got;
        if (out[0] || out[1] || out[2] || out[3] != tracker_action ||
            got < (tracker_action == 0 ? 16 : 20))
            continue;
        return got;
    }
}
static char *tj_net_udp(TJNetJob *j) {
    struct addrinfo hints = {0}, *res = NULL;
    hints.ai_socktype = SOCK_DGRAM;
    hints.ai_family = AF_UNSPEC;
    const char *host = j->host;
    char port[16];
    snprintf(port, sizeof port, "%d", j->port);
    if (!strncmp(host, "4:", 2)) {
        hints.ai_family = AF_INET;
        host += 2;
    } else if (!strncmp(host, "6:", 2)) {
        hints.ai_family = AF_INET6;
        host += 2;
    }
    long long deadline = tj_net_now() + j->timeout;
    if (getaddrinfo(host, port, &hints, &res))
        return NULL;
    char *reply = NULL;
    unsigned char out[65536];
    for (struct addrinfo *a = res; a && !reply; a = a->ai_next) {
        if (deadline <= tj_net_now())
            break;
        int fd = tj_socket_cloexec(a->ai_family, a->ai_socktype, a->ai_protocol);
        if (fd < 0)
            continue;
        int flags = fcntl(fd, F_GETFL, 0);
        if (flags < 0 || fcntl(fd, F_SETFL, flags | O_NONBLOCK) < 0) {
            close(fd);
            continue;
        }
        if (connect(fd, a->ai_addr, a->ai_addrlen) == 0) {
            ssize_t n = tj_net_exchange(fd, j->payload, j->kind == 2 ? 16 : j->payload_n, out,
                                        deadline, j->kind == 2 ? 0 : -1);
            if (j->kind == 2) {
                if (n >= 16 && !memcmp(out, "\0\0\0\0", 4) &&
                    !memcmp(out + 4, j->payload + 12, 4)) {
                    unsigned char announce[98];
                    memcpy(announce, j->payload + 16, 98);
                    memcpy(announce, out + 8, 8);
                    n = tj_net_exchange(fd, announce, 98, out, deadline, 1);
                } else
                    n = -1;
            }
            if (n >= 0)
                reply = tj_net_reply(j, out, (size_t)n, 0, 0);
        }
        close(fd);
    }
    freeaddrinfo(res);
    return reply;
}
static size_t tj_net_http_write(char *ptr, size_t size, size_t count, void *opaque) {
    tj_curl_buf *b = opaque;
    if (size && count > SIZE_MAX / size) {
        b->failed = 1;
        return 0;
    }
    size_t n = size * count;
    if (b->len > 4u * 1024u * 1024u || n > 4u * 1024u * 1024u - b->len) {
        b->failed = 1;
        return 0;
    }
    if (b->len + n > b->cap) {
        size_t cap = tj_grow_cap(b->cap ? b->cap : 4096, b->len + n, 1);
        if (!cap) {
            b->failed = 1;
            return 0;
        }
        void *p = tj_libc_realloc(b->data, cap);
        if (!p) {
            b->failed = 1;
            return 0;
        }
        b->data = p;
        b->cap = cap;
    }
    if (n)
        memcpy(b->data + b->len, ptr, n);
    b->len += n;
    return n;
}
static char *tj_net_http(TJNetJob *j) {
    void *lib = j->curl;
    tj_curl_easy_init_fn init = (tj_curl_easy_init_fn)dlsym(lib, "curl_easy_init");
    tj_curl_easy_setopt_fn set = (tj_curl_easy_setopt_fn)dlsym(lib, "curl_easy_setopt");
    tj_curl_easy_perform_fn perform = (tj_curl_easy_perform_fn)dlsym(lib, "curl_easy_perform");
    tj_curl_easy_cleanup_fn cleanup = (tj_curl_easy_cleanup_fn)dlsym(lib, "curl_easy_cleanup");
    tj_curl_easy_getinfo_fn info = (tj_curl_easy_getinfo_fn)dlsym(lib, "curl_easy_getinfo");
    if (!init || !set || !perform || !cleanup || !info)
        return NULL;
    void *h = init();
    if (!h)
        return NULL;
    tj_curl_buf b = {0};
    long status = 0;
    char err[256] = {0};
    int ok = 1;
    ok &= set(h, TJ_CURLOPT_URL, j->host) == 0;
    ok &= set(h, TJ_CURLOPT_WRITEFUNCTION, tj_net_http_write) == 0;
    ok &= set(h, TJ_CURLOPT_WRITEDATA, &b) == 0;
    ok &= set(h, TJ_CURLOPT_USERAGENT, tj_http_user_agent()) == 0;
    ok &= set(h, TJ_CURLOPT_ERRORBUFFER, err) == 0;
    ok &= set(h, TJ_CURLOPT_TIMEOUT_MS, (long)j->timeout) == 0;
    ok &= set(h, TJ_CURLOPT_CONNECTTIMEOUT_MS, (long)(j->timeout < 8000 ? j->timeout : 8000)) == 0;
    ok &= set(h, TJ_CURLOPT_NOSIGNAL, 1L) == 0;
    ok &= set(h, TJ_CURLOPT_SSL_VERIFYPEER, 1L) == 0;
    ok &= set(h, TJ_CURLOPT_SSL_VERIFYHOST, 2L) == 0;
    const char *ca = getenv("CURL_CA_BUNDLE");
    if (!ca || !*ca)
        ca = getenv("SSL_CERT_FILE");
    if (ca && *ca)
        ok &= set(h, TJ_CURLOPT_CAINFO, ca) == 0;
    if (j->kind == 3)
        ok &= set(h, TJ_CURLOPT_RANGE, (const char *)j->payload) == 0;
    if (ok && perform(h) == 0 && !b.failed)
        (void)info(h, TJ_CURLINFO_RESPONSE_CODE, &status);
    cleanup(h);
    char *reply = NULL;
    if (status >= 100 && status <= 599)
        reply = tj_net_reply(j, b.data, b.len, status, 1);
    else if (err[0])
        reply = tj_net_reply(j, (unsigned char *)err, strlen(err), 0, 1);
    tj_libc_free(b.data);
    return reply;
}
/* Bounded DNS-only worker. Results are numeric, unscoped IPv4/IPv6 literals;
 * no application worker is occupied by getaddrinfo. The caller can cancel
 * its wait; libc resolution itself may finish later. */
static char *tj_net_dns(TJNetJob *j) {
    struct addrinfo hints = {0}, *res = NULL;
    hints.ai_family = AF_UNSPEC;
    hints.ai_socktype = SOCK_STREAM;
    if (getaddrinfo(j->host, NULL, &hints, &res))
        return NULL;
    char out[4096];
    size_t n = 0;
    int count = 0;
    for (struct addrinfo *a = res; a && count < 32; a = a->ai_next) {
        char ip[INET6_ADDRSTRLEN];
        const void *addr = NULL;
        if (a->ai_family == AF_INET && a->ai_addrlen >= sizeof(struct sockaddr_in))
            addr = &((struct sockaddr_in *)a->ai_addr)->sin_addr;
        else if (a->ai_family == AF_INET6 && a->ai_addrlen >= sizeof(struct sockaddr_in6) &&
                 !((struct sockaddr_in6 *)a->ai_addr)->sin6_scope_id)
            addr = &((struct sockaddr_in6 *)a->ai_addr)->sin6_addr;
        if (!addr || !inet_ntop(a->ai_family, addr, ip, sizeof ip))
            continue;
        size_t z = strlen(ip);
        if (n + z + 1 > sizeof out)
            break;
        memcpy(out + n, ip, z);
        n += z;
        out[n++] = '\n';
        count++;
    }
    freeaddrinfo(res);
    return n ? tj_net_reply(j, (unsigned char *)out, n, 0, 0) : NULL;
}
static void *tj_net_worker(void *opaque) {
    TJNetJob *j = opaque;
    char *reply = (j->kind == 1 || j->kind == 3) ? tj_net_http(j)
                  : j->kind == 4                 ? tj_net_dns(j)
                                                 : tj_net_udp(j);
    pthread_mutex_lock(&tj_net_lock);
    j->reply = reply;
    j->done = 1;
    if (j->cancelled)
        tj_net_clear(j);
    pthread_mutex_unlock(&tj_net_lock);
    return NULL;
}
static long long tj_net_launch(int kind, const char *host, int port, const unsigned char *data,
                               size_t n, int timeout, void *curl) {
    pthread_mutex_lock(&tj_net_lock);
    TJNetJob *j = NULL;
    for (int i = 0; i < TJ_NET_JOBS; i++)
        if (!tj_net_jobs[i].id) {
            j = &tj_net_jobs[i];
            break;
        }
    if (!j || tj_net_next == LLONG_MAX) {
        pthread_mutex_unlock(&tj_net_lock);
        return -1;
    }
    j->managed_reply = tj_heap_atomic(TJ_NET_REPLY_CAP);
    if (!j->managed_reply) {
        pthread_mutex_unlock(&tj_net_lock);
        return -1;
    }
    j->host = (char *)host;
    j->payload = (unsigned char *)data;
    size_t slot = (size_t)(j - tj_net_jobs);
    tj_net_roots[slot][0] = j->host;
    tj_net_roots[slot][1] = j->payload;
    tj_net_roots[slot][2] = j->managed_reply;
    j->payload_n = n;
    j->id = tj_net_next++;
    j->kind = kind;
    j->port = port;
    j->timeout = timeout;
    j->curl = curl;
    long long id = j->id;
    pthread_t thread;
    pthread_attr_t attr;
    if (pthread_attr_init(&attr)) {
        tj_net_clear(j);
        pthread_mutex_unlock(&tj_net_lock);
        return -1;
    }
    int rc = pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED);
    if (!rc)
        rc = pthread_create(&thread, &attr, tj_net_worker, j);
    pthread_attr_destroy(&attr);
    if (rc) {
        tj_net_clear(j);
        id = -1;
    }
    pthread_mutex_unlock(&tj_net_lock);
    return id;
}
static char *tj_net_take(long long id, int *state, int *managed) {
    pthread_mutex_lock(&tj_net_lock);
    char *reply = NULL;
    *state = -1;
    for (int i = 0; i < TJ_NET_JOBS; i++) {
        TJNetJob *j = &tj_net_jobs[i];
        if (j->id != id || j->cancelled)
            continue;
        if (!j->done) {
            *state = 0;
            break;
        }
        *state = 1;
        reply = j->reply;
        *managed = reply && reply == j->managed_reply;
        j->reply = NULL;
        tj_net_clear(j);
        break;
    }
    pthread_mutex_unlock(&tj_net_lock);
    return reply;
}
static int tj_net_cancel(long long id) {
    pthread_mutex_lock(&tj_net_lock);
    int ok = 0;
    for (int i = 0; i < TJ_NET_JOBS; i++) {
        TJNetJob *j = &tj_net_jobs[i];
        if (j->id == id && !j->cancelled) {
            ok = 1;
            if (j->done)
                tj_net_clear(j);
            else
                j->cancelled = 1;
            break;
        }
    }
    pthread_mutex_unlock(&tj_net_lock);
    return ok;
}
static V *tj_net_result(char *reply, int state, int managed) {
    if (state != 1)
        return tj_string(state == 0 ? "P" : "E");
    if (!reply)
        return tj_string("D");
    /* The owner has taken the reply. No compiler safepoint occurs before the
     * returned string owns its buffer. Worker never touches it after publish. */
    if (managed)
        return tj_string_owned(reply, strlen(reply));
    V *v = tj_string(reply);
    tj_libc_free(reply);
    return v;
}
V *tj_net_job_start(V *k, V *h, V *p, V *x, V *t) {
    if (tj_text_has_nul(h) || tj_text_has_nul(x))
        return tj_throw(tj_string("embedded NUL in external text argument"));

    if (!k || k->tag != I || !h || h->tag != S || !p || p->tag != I || !x || x->tag != S || !t ||
        t->tag != I || k->x.i < 0 || k->x.i > 4 || t->x.i < 1 || t->x.i > 120000 ||
        h->text_len > 16384 || !h->text_len)
        return tj_int(-1);
    int kind = (int)k->x.i;
    void *lib = NULL;
    unsigned char *data = NULL;
    size_t n = 0;
    if (kind == 4) {
        if (h->text_len > 253 || p->x.i != 0 || x->text_len != 0)
            return tj_int(-1);
    } else if (kind == 1 || kind == 3) {
        if (kind == 3) {
            size_t z = x->text_len;
            int dash = 0;
            if (z < 3 || z > 41)
                return tj_int(-1);
            for (size_t q = 0; q < z; q++) {
                char c = x->x.s[q];
                if (c == '-' && q > 0 && q + 1 < z && !dash)
                    dash = 1;
                else if (c < '0' || c > '9')
                    return tj_int(-1);
            }
            if (!dash)
                return tj_int(-1);
            data = (unsigned char *)x->x.s;
            n = z;
        }
        if (strncmp(h->x.s, "http://", 7) && strncmp(h->x.s, "https://", 8))
            return tj_int(-1);
        lib = tj_curl_library();
        if (!lib || !tj_curl_ready(lib))
            return tj_int(-1);
    } else {
        if (p->x.i < 1 || p->x.i > 65535 || x->text_len > 131014)
            return tj_int(-1);
        data = tj_unhex(x->x.s, &n);
        if (!data)
            return tj_int(-1);
        if (kind == 2 && n != 114) {
            tj_heap_free(data);
            return tj_int(-1);
        }
    }
    long long id = tj_net_launch(kind, h->x.s, (int)p->x.i, data, n, (int)t->x.i, lib);
    if (id < 0 && kind != 3)
        tj_heap_free(data);
    return tj_int(id);
}
V *tj_net_job_poll(V *i) {
    if (!i || i->tag != I || i->x.i <= 0)
        return tj_string("E");
    int state, managed = 0;
    char *reply = tj_net_take(i->x.i, &state, &managed);
    return tj_net_result(reply, state, managed);
}
V *tj_net_job_cancel(V *i) {
    return tj_bool(i && i->tag == I && i->x.i > 0 && tj_net_cancel(i->x.i));
}

/* SHA-1 accepts raw bytes encoded as hex; returns the 40-character digest. */
static uint32_t tj_rol32(uint32_t x, unsigned n) {
    return (x << n) | (x >> (32 - n));
}
/* Hash complete input blocks in place; pad only the final one/two blocks.
   This avoids a full-size GC allocation and memcpy for every verified piece. */
static void tj_sha1_block(uint32_t hs[5], const unsigned char block[64]) {
    uint32_t w[80];
    for (int i = 0; i < 16; i++)
        w[i] = ((uint32_t)block[4 * i] << 24) | ((uint32_t)block[4 * i + 1] << 16) |
               ((uint32_t)block[4 * i + 2] << 8) | block[4 * i + 3];
    for (int i = 16; i < 80; i++)
        w[i] = tj_rol32(w[i - 3] ^ w[i - 8] ^ w[i - 14] ^ w[i - 16], 1);
    uint32_t a = hs[0], c = hs[2], d = hs[3], e = hs[4], bb = hs[1];
    for (int i = 0; i < 80; i++) {
        uint32_t f, k;
        if (i < 20) {
            f = (bb & c) | (~bb & d);
            k = 0x5a827999;
        } else if (i < 40) {
            f = bb ^ c ^ d;
            k = 0x6ed9eba1;
        } else if (i < 60) {
            f = (bb & c) | (bb & d) | (c & d);
            k = 0x8f1bbcdc;
        } else {
            f = bb ^ c ^ d;
            k = 0xca62c1d6;
        }
        uint32_t t = tj_rol32(a, 5) + f + e + k + w[i];
        e = d;
        d = c;
        c = tj_rol32(bb, 30);
        bb = a;
        a = t;
    }
    hs[0] += a;
    hs[1] += bb;
    hs[2] += c;
    hs[3] += d;
    hs[4] += e;
}
static int tj_sha1_digest(const unsigned char *m, size_t n, unsigned char out[20]) {
    if (n > UINT64_MAX / 8)
        return 0;
    uint32_t hs[5] = {0x67452301, 0xefcdab89, 0x98badcfe, 0x10325476, 0xc3d2e1f0};
    size_t full = n & ~(size_t)63;
    for (size_t off = 0; off < full; off += 64)
        tj_sha1_block(hs, m + off);
    unsigned char tail[128] = {0};
    size_t remaining = n - full;
    if (remaining)
        memcpy(tail, m + full, remaining);
    tail[remaining] = 128;
    size_t padded = remaining < 56 ? 64 : 128;
    uint64_t bits = (uint64_t)n * 8;
    for (int i = 0; i < 8; i++)
        tail[padded - 1 - i] = (unsigned char)(bits >> (8 * i));
    tj_sha1_block(hs, tail);
    if (padded == 128)
        tj_sha1_block(hs, tail + 64);
    for (int i = 0; i < 5; i++) {
        out[4 * i] = hs[i] >> 24;
        out[4 * i + 1] = hs[i] >> 16;
        out[4 * i + 2] = hs[i] >> 8;
        out[4 * i + 3] = hs[i];
    }
    return 1;
}
static V *tj_sha1_raw(const unsigned char *m, size_t n) {
    unsigned char out[20];
    if (!tj_sha1_digest(m, n, out))
        return tj_string("");
    char *z = tj_tohex(out, 20);
    return tj_string_owned(z, 40);
}
V *tj_sha1_bytes(V *x) {
    if (!tj_is_binary(x))
        return tj_string("");
    return tj_sha1_raw(x->x.bytes.p, x->x.bytes.n);
}
V *tj_sha1_hex(V *x) {
    if (tj_text_has_nul(x))
        return tj_throw(tj_string("embedded NUL in external text argument"));
    if (!x || x->tag != S)
        return tj_string("");
    size_t n = 0;
    unsigned char *m = tj_unhex(x->x.s, &n);
    if (!m)
        return tj_string("");
    V *v = tj_sha1_raw(m, n);
    tj_heap_free(m);
    return v;
}

/* Fetch and verify one bounded web-seed piece. Temporary large buffers never
   escape into the TJ object heap. Recheck disk contents before resuming. */
static int tj_seed_hash(const unsigned char *data, size_t n, const char *expected) {
    unsigned char digest[20];
    if (!tj_sha1_digest(data, n, digest))
        return 0;
    static const char hex[] = "0123456789abcdef";
    for (unsigned i = 0; i < 20; i++)
        if (expected[2 * i] != hex[digest[i] >> 4] || expected[2 * i + 1] != hex[digest[i] & 15])
            return 0;
    return expected[40] == 0;
}
typedef struct {
    char *path;
    long long off, n, total;
    char hash[41];
    unsigned char *data;
    int write, ok;
} TJSeedDiskJob;
static void tj_seed_disk_raw(void *ptr) {
    TJSeedDiskJob *j = ptr;
    FILE *f = NULL;
    unsigned char *buffer = NULL;
    if (j->write) {
        if (!tj_seed_hash(j->data, (size_t)j->n, j->hash))
            return;
        f = tj_regular_writer(j->path, 1);
        if (!f)
            return;
        j->ok = ftruncate(fileno(f), (off_t)j->total) == 0 &&
                fseeko(f, (off_t)j->off, SEEK_SET) == 0 &&
                fwrite(j->data, 1, (size_t)j->n, f) == (size_t)j->n && fflush(f) == 0;
        if (fclose(f) != 0)
            j->ok = 0;
        return;
    }
    f = tj_regular_reader(j->path);
    if (!f)
        return;
    buffer = tj_libc_malloc((size_t)j->n);
    j->ok = buffer && fseeko(f, 0, SEEK_END) == 0 && ftello(f) == j->total &&
            fseeko(f, (off_t)j->off, SEEK_SET) == 0 &&
            fread(buffer, 1, (size_t)j->n, f) == (size_t)j->n &&
            tj_seed_hash(buffer, (size_t)j->n, j->hash);
    tj_libc_free(buffer);
    fclose(f);
}
static int tj_seed_disk_snapshot(const char *path, long long off, long long n, long long total,
                                 const char *hash, const unsigned char *data, int release_managed) {
    TJSeedDiskJob job = {
        .path = tj_libc_strdup(path), .off = off, .n = n, .total = total, .write = data != NULL};
    if (job.path) {
        memcpy(job.hash, hash, 40);
        job.hash[40] = 0;
        if (data) {
            job.data = tj_libc_malloc((size_t)n);
            if (job.data)
                memcpy(job.data, data, (size_t)n);
        }
    }
    if (release_managed)
        tj_heap_free((void *)data);
    if (!job.path || (job.write && !job.data)) {
        tj_libc_free(job.path);
        tj_libc_free(job.data);
        return 0;
    }
    tj_blocking_run(tj_seed_disk_raw, &job);
    tj_libc_free(job.path);
    tj_libc_free(job.data);
    return job.ok;
}
V *tj_http_seed_piece(V *url, V *path, V *offv, V *lenv, V *totalv, V *hash) {
    if (tj_text_has_nul(url) || tj_text_has_nul(path) || tj_text_has_nul(hash))
        return tj_throw(tj_string("embedded NUL in external text argument"));

    if (!url || url->tag != S || !path || path->tag != S || !offv || offv->tag != I || !lenv ||
        lenv->tag != I || !totalv || totalv->tag != I || !hash || hash->tag != S ||
        hash->text_len != 40)
        return tj_bool(0);
    long long off = offv->x.i, n = lenv->x.i, total = totalv->x.i;
    if (off < 0 || n < 1 || n > 4 * 1024 * 1024 || total < off || n > total - off)
        return tj_bool(0);
    if (tj_seed_disk_snapshot(path->x.s, off, n, total, hash->x.s, NULL, 0))
        return tj_bool(1);
    char range[64];
    snprintf(range, sizeof range, "%lld-%lld", off, off + n - 1);
    tj_curl_buf raw = {0};
    long status = 0;
    V *error = tj_http_get_range(url, tj_http_user_agent(), range, &raw, &status);
    int ok = 0;
    /* Error objects are managed (and can be shared/cache-owned). */
    if (error)
        return tj_bool(0);
    if (raw.data && raw.len == (size_t)n &&
        (status == 206 || (off == 0 && n == total && status == 200)))
        ok = tj_seed_disk_snapshot(path->x.s, off, n, total, hash->x.s, raw.data, 1),
        raw.data = NULL;
    tj_heap_free(raw.data);
    return tj_bool(ok);
}

/* Bounded parallel web-seed ranges: all callbacks run on the single TJ
 * mutator thread. No GC can run inside a runtime call. A persistent multi
 * handle retains connections across batches, while each body has a hard cap.
 * Commit only the contiguous valid prefix; the caller retries remaining pieces
 * (possibly on another URL). Every committed piece is individually hashed. */
typedef struct {
    int msg;
    void *easy;
    union {
        void *whatever;
        int result;
    } data;
} TJMultiMessage;
typedef struct {
    tj_curl_handle h;
    tj_curl_buf b;
    long long off, n;
    char range[64], hash[41];
    int disk_ok, added, done;
    long status;
} TJSeedJob;
static int tj_seed_disk_ok(const char *path, long long off, long long n, long long total,
                           const char *hash) {
    return tj_seed_disk_snapshot(path, off, n, total, hash, NULL, 0);
}
static int tj_seed_commit(const char *path, const TJSeedJob *j, long long total) {
    if (j->disk_ok)
        return 1;
    if (!j->done || j->b.failed || j->b.len != (size_t)j->n ||
        !(j->status == 206 || (j->status == 200 && j->off == 0 && j->n == total)))
        return 0;
    return tj_seed_disk_snapshot(path, j->off, j->n, total, j->hash, j->b.data, 0);
}
typedef struct {
    void *multi;
    int (*perform)(void *, int *);
    int (*waitfn)(void *, void *, unsigned int, int, int *);
    int timeout, all, running, rc;
} TJMultiWait;
static void tj_multi_wait_raw(void *ptr) {
    TJMultiWait *j = ptr;
    do {
        j->rc = j->perform(j->multi, &j->running);
        if (j->rc == -1 && j->all)
            continue;
        if (j->rc || !j->running || !j->timeout)
            break;
        int ready = 0;
        j->rc = j->waitfn(j->multi, NULL, 0, j->timeout, &ready);
        if (j->rc)
            break;
        if (!j->all) {
            j->rc = j->perform(j->multi, &j->running);
            break;
        }
        if (!ready) {
            struct timespec pause = {0, 1000000};
            nanosleep(&pause, NULL);
        }
    } while (j->all);
}
static void *tj_seed_cached_multi;
V *tj_http_seed_batch(V *url, V *path, V *offv, V *lenv, V *totalv, V *hashes) {
    if (tj_text_has_nul(url) || tj_text_has_nul(path) || tj_text_has_nul(hashes))
        return tj_throw(tj_string("embedded NUL in external text argument"));

    if (!url || url->tag != S || !path || path->tag != S || !offv || offv->tag != I || !lenv ||
        lenv->tag != I || !totalv || totalv->tag != I || !hashes || hashes->tag != S ||
        !hashes->text_len || hashes->text_len % 40 || hashes->text_len > 320)
        return tj_int(0);
    int count = (int)(hashes->text_len / 40);
    long long off = offv->x.i, n = lenv->x.i, total = totalv->x.i;
    int tls = !strncmp(url->x.s, "https://", 8);
    if (!tls && strncmp(url->x.s, "http://", 7))
        return tj_int(0);
    if (off < 0 || off >= total || n < 1 || n > 4 * 1024 * 1024 || n * count > 16 * 1024 * 1024 ||
        count > (total - off - 1) / n + 1)
        return tj_int(0);
    TJSeedJob jobs[8] = {0};
    int needed = 0;
    for (int i = 0; i < count; i++) {
        TJSeedJob *j = &jobs[i];
        j->off = off + i * n;
        j->n = total - j->off < n ? total - j->off : n;
        j->b.limit = (size_t)j->n;
        memcpy(j->hash, hashes->x.s + i * 40, 40);
        j->hash[40] = 0;
        j->disk_ok = tj_seed_disk_ok(path->x.s, j->off, j->n, total, j->hash);
        if (!j->disk_ok)
            needed++;
    }
    if (!needed)
        return tj_int(count);
    void *lib = tj_curl_library();
    if (!lib || !tj_curl_ready(lib))
        return tj_int(0);
    tj_curl_easy_init_fn init = (tj_curl_easy_init_fn)dlsym(lib, "curl_easy_init");
    tj_curl_easy_setopt_fn set = (tj_curl_easy_setopt_fn)dlsym(lib, "curl_easy_setopt");
    tj_curl_easy_cleanup_fn clean = (tj_curl_easy_cleanup_fn)dlsym(lib, "curl_easy_cleanup");
    tj_curl_easy_getinfo_fn info = (tj_curl_easy_getinfo_fn)dlsym(lib, "curl_easy_getinfo");
    void *(*mi)(void) = dlsym(lib, "curl_multi_init");
    int (*add)(void *, void *) = dlsym(lib, "curl_multi_add_handle");
    int (*removeh)(void *, void *) = dlsym(lib, "curl_multi_remove_handle");
    int (*perform)(void *, int *) = dlsym(lib, "curl_multi_perform");
    int (*waitfn)(void *, void *, unsigned int, int, int *) = dlsym(lib, "curl_multi_poll");
    if (!waitfn)
        waitfn = dlsym(lib, "curl_multi_wait");
    TJMultiMessage *(*readmsg)(void *, int *) = dlsym(lib, "curl_multi_info_read");
    int (*multi_cleanup)(void *) = dlsym(lib, "curl_multi_cleanup");
    if (!init || !set || !clean || !info || !mi || !add || !removeh || !perform || !waitfn ||
        !readmsg || !multi_cleanup)
        return tj_int(0);
    void *multi = tj_parallel_mode ? mi() : tj_seed_cached_multi;
    if (!multi && !tj_parallel_mode)
        multi = tj_seed_cached_multi = mi();
    if (!multi)
        return tj_int(0);
    const char *ca = getenv("CURL_CA_BUNDLE");
    if (!ca || !ca[0])
        ca = getenv("SSL_CERT_FILE");
    int active = 0;
    for (int i = 0; i < count; i++) {
        TJSeedJob *j = &jobs[i];
        if (j->disk_ok)
            continue;
        j->h = init();
        if (!j->h)
            continue;
        snprintf(j->range, sizeof j->range, "%lld-%lld", j->off, j->off + j->n - 1);
        int ok = 1;
        ok &= set(j->h, TJ_CURLOPT_URL, url->x.s) == 0;
        ok &= set(j->h, TJ_CURLOPT_RANGE, j->range) == 0;
        ok &= set(j->h, TJ_CURLOPT_WRITEFUNCTION, tj_curl_unmanaged_write) == 0;
        ok &= set(j->h, TJ_CURLOPT_WRITEDATA, &j->b) == 0;
        ok &= set(j->h, TJ_CURLOPT_USERAGENT, tj_http_user_agent()) == 0;
        ok &= set(j->h, TJ_CURLOPT_FOLLOWLOCATION, 1L) == 0;
        ok &= set(j->h, TJ_CURLOPT_MAXREDIRS, 3L) == 0;
        ok &= set(j->h, TJ_CURLOPT_REDIR_PROTOCOLS, tls ? 2L : 3L) == 0;
        ok &= set(j->h, TJ_CURLOPT_TIMEOUT_MS, 20000L) == 0;
        ok &= set(j->h, TJ_CURLOPT_CONNECTTIMEOUT_MS, 8000L) == 0;
        ok &= set(j->h, TJ_CURLOPT_NOSIGNAL, 1L) == 0;
        ok &= set(j->h, TJ_CURLOPT_SSL_VERIFYPEER, 1L) == 0;
        ok &= set(j->h, TJ_CURLOPT_SSL_VERIFYHOST, 2L) == 0;
        if (ca && ca[0])
            ok &= set(j->h, TJ_CURLOPT_CAINFO, ca) == 0;
        if (ok && add(multi, j->h) == 0) {
            j->added = 1;
            active++;
        }
    }
    if (active) {
        TJMultiWait job = {
            .multi = multi, .perform = perform, .waitfn = waitfn, .timeout = 1000, .all = 1};
        tj_blocking_run(tj_multi_wait_raw, &job);
        int queued = 0;
        TJMultiMessage *m;
        while ((m = readmsg(multi, &queued)) != NULL) {
            if (m->msg != 1 || m->data.result)
                continue;
            for (int i = 0; i < count; i++)
                if (jobs[i].h == m->easy) {
                    jobs[i].done = info(jobs[i].h, TJ_CURLINFO_RESPONSE_CODE, &jobs[i].status) == 0;
                    break;
                }
        }
    }
    int committed = 0;
    for (int i = 0; i < count; i++) {
        TJSeedJob *j = &jobs[i];
        if (j->added)
            removeh(multi, j->h);
        if (j->h)
            clean(j->h);
        if (committed == i && tj_seed_commit(path->x.s, j, total))
            committed++;
        tj_libc_free(j->b.data);
    }
    if (tj_parallel_mode)
        multi_cleanup(multi);
    return tj_int(committed);
}

/* A single bounded, asynchronous web-seed batch. libcurl retains its multi
 * handle for connection reuse. Callback buffers belong to the C transport,
 * not the managed heap: they may outlive a generated-code GC safe point.
 * All curl and disk operations run on the mutator thread. */
typedef struct {
    void *multi;
    TJSeedJob jobs[8];
    char *path;
    long long total;
    int count, active, busy;
    tj_curl_easy_cleanup_fn clean;
    tj_curl_easy_getinfo_fn info;
    int (*removeh)(void *, void *);
    int (*perform)(void *, int *);
    int (*waitfn)(void *, void *, unsigned int, int, int *);
    TJMultiMessage *(*readmsg)(void *, int *);
} TJAsyncSeed;
static TJAsyncSeed tj_async_seed;
static size_t tj_async_seed_write(char *ptr, size_t size, size_t nmemb, void *opaque) {
    tj_curl_buf *b = opaque;
    if (!b || !b->data || (size && nmemb > SIZE_MAX / size))
        return 0;
    size_t n = size * nmemb;
    if (b->len > b->limit || n > b->limit - b->len) {
        b->failed = 1;
        return 0;
    }
    memcpy(b->data + b->len, ptr, n);
    b->len += n;
    return n;
}
static void tj_async_seed_clear(void) {
    TJAsyncSeed *s = &tj_async_seed;
    for (int i = 0; i < s->count; i++) {
        TJSeedJob *j = &s->jobs[i];
        if (j->added)
            s->removeh(s->multi, j->h);
        if (j->h)
            s->clean(j->h);
        tj_libc_free(j->b.data);
    }
    tj_libc_free(s->path);
    s->path = NULL;
    memset(s->jobs, 0, sizeof s->jobs);
    s->count = 0;
    s->active = 0;
}
V *tj_http_seed_batch_start(V *url, V *path, V *offv, V *lenv, V *totalv, V *hashes) {
    if (tj_text_has_nul(url) || tj_text_has_nul(path) || tj_text_has_nul(hashes))
        return tj_throw(tj_string("embedded NUL in external text argument"));

    TJAsyncSeed *s = &tj_async_seed;
    if (s->busy || s->count || !url || url->tag != S || !path || path->tag != S || !offv ||
        offv->tag != I || !lenv || lenv->tag != I || !totalv || totalv->tag != I || !hashes ||
        hashes->tag != S || !hashes->text_len || hashes->text_len % 40 || hashes->text_len > 320)
        return tj_int(0);
    int count = (int)(hashes->text_len / 40);
    long long off = offv->x.i, n = lenv->x.i, total = totalv->x.i;
    int tls = !strncmp(url->x.s, "https://", 8);
    if (!tls && strncmp(url->x.s, "http://", 7))
        return tj_int(0);
    if (off < 0 || off >= total || n < 1 || n > 4 * 1024 * 1024 || n * count > 16 * 1024 * 1024 ||
        count > (total - off - 1) / n + 1)
        return tj_int(0);
    void *lib = tj_curl_library();
    if (!lib || !tj_curl_ready(lib))
        return tj_int(0);
    /* curl_multi_perform must not perform synchronous DNS resolution. */
    typedef struct {
        int age;
        const char *version;
        unsigned version_num;
        const char *host;
        int features;
    } TJVersionInfo;
    const TJVersionInfo *(*version_info)(int) = dlsym(lib, "curl_version_info");
    const TJVersionInfo *version = version_info ? version_info(0) : NULL;
    if (!version || !(version->features & 128))
        return tj_int(0);
    tj_curl_easy_init_fn init = (tj_curl_easy_init_fn)dlsym(lib, "curl_easy_init");
    tj_curl_easy_setopt_fn set = (tj_curl_easy_setopt_fn)dlsym(lib, "curl_easy_setopt");
    s->clean = (tj_curl_easy_cleanup_fn)dlsym(lib, "curl_easy_cleanup");
    s->info = (tj_curl_easy_getinfo_fn)dlsym(lib, "curl_easy_getinfo");
    void *(*mi)(void) = dlsym(lib, "curl_multi_init");
    int (*add)(void *, void *) = dlsym(lib, "curl_multi_add_handle");
    s->removeh = dlsym(lib, "curl_multi_remove_handle");
    s->perform = dlsym(lib, "curl_multi_perform");
    s->waitfn = dlsym(lib, "curl_multi_poll");
    if (!s->waitfn)
        s->waitfn = dlsym(lib, "curl_multi_wait");
    s->readmsg = dlsym(lib, "curl_multi_info_read");
    if (!init || !set || !s->clean || !s->info || !mi || !add || !s->removeh || !s->perform ||
        !s->waitfn || !s->readmsg)
        return tj_int(0);
    if (!s->multi)
        s->multi = mi();
    if (!s->multi)
        return tj_int(0);
    s->path = tj_libc_malloc(path->text_len + 1);
    if (!s->path)
        return tj_int(0);
    memcpy(s->path, path->x.s, path->text_len + 1);
    s->total = total;
    s->count = count;
    s->busy = 1;
    const char *ca = getenv("CURL_CA_BUNDLE");
    if (!ca || !ca[0])
        ca = getenv("SSL_CERT_FILE");
    for (int i = 0; i < count; i++) {
        TJSeedJob *j = &s->jobs[i];
        j->off = off + i * n;
        j->n = total - j->off < n ? total - j->off : n;
        memcpy(j->hash, hashes->x.s + i * 40, 40);
        j->hash[40] = 0;
        j->disk_ok = tj_seed_disk_ok(s->path, j->off, j->n, total, j->hash);
        if (j->disk_ok)
            continue;
        j->b.limit = j->b.cap = (size_t)j->n;
        j->b.data = tj_libc_malloc(j->b.cap);
        if (!j->b.data)
            continue;
        j->h = init();
        if (!j->h)
            continue;
        snprintf(j->range, sizeof j->range, "%lld-%lld", j->off, j->off + j->n - 1);
        int ok = 1;
        ok &= set(j->h, TJ_CURLOPT_URL, url->x.s) == 0;
        ok &= set(j->h, TJ_CURLOPT_RANGE, j->range) == 0;
        ok &= set(j->h, TJ_CURLOPT_WRITEFUNCTION, tj_async_seed_write) == 0;
        ok &= set(j->h, TJ_CURLOPT_WRITEDATA, &j->b) == 0;
        ok &= set(j->h, TJ_CURLOPT_USERAGENT, tj_http_user_agent()) == 0;
        ok &= set(j->h, TJ_CURLOPT_FOLLOWLOCATION, 1L) == 0;
        ok &= set(j->h, TJ_CURLOPT_MAXREDIRS, 3L) == 0;
        ok &= set(j->h, TJ_CURLOPT_REDIR_PROTOCOLS, tls ? 2L : 3L) == 0;
        ok &= set(j->h, TJ_CURLOPT_TIMEOUT_MS, 20000L) == 0;
        ok &= set(j->h, TJ_CURLOPT_CONNECTTIMEOUT_MS, 8000L) == 0;
        ok &= set(j->h, TJ_CURLOPT_NOSIGNAL, 1L) == 0;
        ok &= set(j->h, TJ_CURLOPT_SSL_VERIFYPEER, 1L) == 0;
        ok &= set(j->h, TJ_CURLOPT_SSL_VERIFYHOST, 2L) == 0;
        if (ca && ca[0])
            ok &= set(j->h, TJ_CURLOPT_CAINFO, ca) == 0;
        if (ok && add(s->multi, j->h) == 0) {
            j->added = 1;
            s->active++;
        }
    }
    s->busy = 0;
    return tj_int(1);
}
/* -1: pending; 0..8: number of consecutive verified pieces committed.
 * A poll never waits more than the requested bounded readiness interval.
 * Disk hashing/commit is synchronous but bounded by the batch size. */
V *tj_http_seed_batch_poll(V *timeout) {
    TJAsyncSeed *s = &tj_async_seed;
    if (!timeout || timeout->tag != I || timeout->x.i < 0 || timeout->x.i > 50)
        return tj_throw(tj_string("httpSeedBatchPoll timeout must be 0..50 ms"));
    if (s->busy)
        return tj_int(-1);
    if (!s->count)
        return tj_int(0);
    s->busy = 1;
    int running = 0, rc = 0;
    if (s->active) {
        TJMultiWait job = {.multi = s->multi,
                           .perform = s->perform,
                           .waitfn = s->waitfn,
                           .timeout = (int)timeout->x.i};
        if (job.timeout)
            tj_blocking_run(tj_multi_wait_raw, &job);
        else
            tj_multi_wait_raw(&job);
        running = job.running;
        rc = job.rc;
        if (rc == -1) {
            s->busy = 0;
            return tj_int(-1);
        }
        int queued = 0;
        TJMultiMessage *m;
        while ((m = s->readmsg(s->multi, &queued)) != NULL) {
            if (m->msg != 1 || m->data.result)
                continue;
            for (int i = 0; i < s->count; i++)
                if (s->jobs[i].h == m->easy) {
                    s->jobs[i].done =
                        s->info(s->jobs[i].h, TJ_CURLINFO_RESPONSE_CODE, &s->jobs[i].status) == 0;
                    break;
                }
        }
        if (!rc && running) {
            s->busy = 0;
            return tj_int(-1);
        }
    }
    int committed = 0;
    for (int i = 0; i < s->count; i++) {
        TJSeedJob *j = &s->jobs[i];
        if (committed == i && tj_seed_commit(s->path, j, s->total))
            committed++;
    }
    tj_async_seed_clear();
    s->busy = 0;
    return tj_int(committed);
}
V *tj_http_seed_batch_cancel(void) {
    if (tj_async_seed.busy)
        return tj_int(0);
    int had = tj_async_seed.count != 0;
    tj_async_seed_clear();
    return tj_int(had);
}

V *tj_args(void) {
    V *a = make(A);
    for (int i = 1; i < tj_argc; ++i)
        tj_push(a, tj_string(tj_argv[i]));
    return a;
}
V *tj_arg(V *index) {
    if (!index || index->tag != I || index->x.i < 0 || index->x.i >= (long long)tj_argc - 1)
        return tj_string("");
    return tj_string(tj_argv[index->x.i + 1]);
}
_Bool tj_has_error(void);
void tj_report_error(void);
V *tj_exit(V *status) {
    if (tj_has_error()) {
        tj_report_error();
        exit(1);
    }
    int code = (status && status->tag == I) ? (int)status->x.i : 1;
    if (code < 0)
        code = 1;
    exit(code);
    return tj_null();
}
typedef struct {
    char **argv, **envp;
    int spawn_error, wait_failed, status;
} TJProcessJob;
static void tj_process_raw(void *ptr) {
    TJProcessJob *j = ptr;
    pid_t pid = 0;
    posix_spawnattr_t attr;
    posix_spawn_file_actions_t actions;
    int error = posix_spawnattr_init(&attr);
    if (error) {
        j->spawn_error = error;
        return;
    }
    error = posix_spawn_file_actions_init(&actions);
    if (error) {
        posix_spawnattr_destroy(&attr);
        j->spawn_error = error;
        return;
    }
    sigset_t empty, defaults;
    sigemptyset(&empty);
    sigemptyset(&defaults);
    sigaddset(&defaults, SIGPIPE);
    short flags = POSIX_SPAWN_SETSIGMASK | POSIX_SPAWN_SETSIGDEF;
#if defined(__APPLE__) && defined(POSIX_SPAWN_CLOEXEC_DEFAULT)
    flags |= POSIX_SPAWN_CLOEXEC_DEFAULT;
    for (int fd = 0; fd < 3 && !error; ++fd)
        if (fcntl(fd, F_GETFD) >= 0)
            error = posix_spawn_file_actions_addinherit_np(&actions, fd);
#elif defined(__GLIBC__)
#if __GLIBC_PREREQ(2, 34)
    error = posix_spawn_file_actions_addclosefrom_np(&actions, 3);
#else
    error = ENOTSUP;
#endif
#else
    error = ENOTSUP;
#endif
    if (!error)
        error = posix_spawnattr_setflags(&attr, flags);
    if (!error)
        error = posix_spawnattr_setsigmask(&attr, &empty);
    if (!error)
        error = posix_spawnattr_setsigdefault(&attr, &defaults);
    if (!error) {
        pthread_mutex_lock(&tj_spawn_fd_lock);
        error = posix_spawnp(&pid, j->argv[0], &actions, &attr, j->argv, j->envp);
        pthread_mutex_unlock(&tj_spawn_fd_lock);
    }
    posix_spawn_file_actions_destroy(&actions);
    posix_spawnattr_destroy(&attr);
    j->spawn_error = error;
    if (error)
        return;
    pid_t waited;
    do {
        waited = waitpid(pid, &j->status, 0);
    } while (waited < 0 && errno == EINTR);
    j->wait_failed = waited < 0;
}
static void tj_process_free_vector(char **v, size_t n) {
    if (v) {
        for (size_t i = 0; i < n; ++i)
            tj_libc_free(v[i]);
        tj_libc_free(v);
    }
}
/* Explicit NAME=value entries; no implicit inheritance. The two-argument
 * compatibility API supplies only PATH for ordinary tool discovery. */
static V *tj_run_process_impl(V *program, V *arguments, V *environment) {
    if (program && program->tag == S && tj_text_has_nul(program))
        return tj_throw(tj_string("embedded NUL in external text argument"));
    if (!program || program->tag != S || !program->text_len || !arguments || arguments->tag != A ||
        (environment && environment->tag != A))
        return tj_throw(tj_string("invalid runProcess arguments"));
    size_t n = (size_t)arguments->x.a.n, m = environment ? (size_t)environment->x.a.n : 1;
    if (n > 65536 || m > 4096)
        return tj_throw(tj_string("process argument limit"));
    TJProcessJob j = {0};
    j.argv = tj_libc_calloc(n + 2, sizeof(char *));
    j.envp = tj_libc_calloc(m + 1, sizeof(char *));
    int ok = j.argv && j.envp;
    int embedded_nul = 0;
    if (ok)
        ok = (j.argv[0] = tj_libc_strdup(program->x.s)) != NULL;
    for (size_t i = 0; ok && i < n; ++i) {
        V *v = tj_array_box(&arguments->x.a, (int)(i));
        if (v && v->tag == S && tj_text_has_nul(v)) {
            embedded_nul = 1;
            ok = 0;
            break;
        }
        ok = v && v->tag == S && (j.argv[i + 1] = tj_libc_strdup(v->x.s));
    }
    if (!environment && ok) {
        const char *path = tj_privileged_process() ? NULL : getenv("PATH");
        if (!path)
            path = "/usr/bin:/bin";
        size_t z = strlen(path);
        j.envp[0] = tj_libc_malloc(z + 6);
        if (j.envp[0]) {
            memcpy(j.envp[0], "PATH=", 5);
            memcpy(j.envp[0] + 5, path, z + 1);
        } else
            ok = 0;
    }
    for (size_t i = 0; environment && ok && i < m; ++i) {
        V *v = tj_array_box(&environment->x.a, (int)(i));
        if (!v || v->tag != S) {
            ok = 0;
            break;
        }
        if (tj_text_has_nul(v)) {
            embedded_nul = 1;
            ok = 0;
            break;
        }
        const char *eq = strchr(v->x.s, '=');
        if (!eq || eq == v->x.s) {
            ok = 0;
            break;
        }
        size_t len = (size_t)(eq - v->x.s);
        for (size_t k = 0; k < len; ++k) {
            unsigned char c = v->x.s[k];
            if (!((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c == '_' ||
                  (k && c >= '0' && c <= '9')))
                ok = 0;
        }
        for (size_t k = 0; ok && k < i; ++k)
            if (!strncmp(j.envp[k], v->x.s, len) && j.envp[k][len] == '=')
                ok = 0;
        if (ok)
            ok = (j.envp[i] = tj_libc_strdup(v->x.s)) != NULL;
    }
    if (ok) {
        fflush(NULL);
        tj_blocking_run(tj_process_raw, &j);
    }
    tj_process_free_vector(j.argv, n + 1);
    tj_process_free_vector(j.envp, m);
    if (!ok)
        return tj_throw(tj_string(embedded_nul ? "embedded NUL in external text argument"
                                               : "invalid process arguments or environment"));
    if (j.spawn_error)
        return tj_throw(tj_string(strerror(j.spawn_error)));
    if (j.wait_failed)
        return tj_throw(tj_string("runProcess wait failed"));
    return tj_int(WIFEXITED(j.status)     ? WEXITSTATUS(j.status)
                  : WIFSIGNALED(j.status) ? 128 + WTERMSIG(j.status)
                                          : 1);
}
V *tj_run_process(V *program, V *arguments) {
    return tj_run_process_impl(program, arguments, NULL);
}
V *tj_run_process_env(V *program, V *arguments, V *env) {
    return tj_run_process_impl(program, arguments, env);
}

/* Language-level exception state. A thrown value is propagated through native
   calls until the nearest generated try/catch checks tj_has_error(). */
static _Thread_local V *tj_pending_error = NULL;
V *tj_throw(V *value) {
    tj_pending_error = value ? value : tj_string("unknown error");
    tj_gc_error_root = tj_pending_error;
    return tj_null();
}
_Bool tj_has_error(void) {
    return tj_pending_error != NULL;
}
V *tj_take_error(void) {
    V *value = tj_pending_error ? tj_pending_error : tj_string("unknown error");
    tj_pending_error = NULL;
    tj_gc_error_root = NULL;
    return value;
}
void tj_report_error(void) {
    if (tj_pending_error) {
        V *value = tj_pending_error;
        if (value->tag == TJ_ERROR_VALUE)
            value = value->x.error.message;
        char *message = value->tag == S ? value->x.s : str(value);
        size_t length = value->tag == S ? value->text_len : strlen(message);
        fputs("TJ uncaught error: ", stderr);
        fwrite(message, 1, length, stderr);
        fputc('\n', stderr);
        tj_pending_error = NULL;
        tj_gc_error_root = NULL;
    }
}
