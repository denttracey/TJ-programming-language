/* Native driver/runtime services. Process execution uses fork/execvp with an
   argv vector: no shell parsing, interpolation, or command-string execution. */
static int tj_argc = 0;
static char **tj_argv = NULL;
void tj_set_args(int argc, char **argv) {
    signal(SIGPIPE, SIG_IGN);
    tj_argc = argc;
    tj_argv = argv;
}
V *tj_get_env(V *name) {
    if (tj_text_has_nul(name))
        return tj_throw(tj_string("embedded NUL in external text argument"));

    if (!name || name->tag != S)
        return tj_string("");
    const char *value = getenv(name->x.s);
    return tj_string(value ? (char *)value : "");
}
V *tj_executable_path(void) {
    /* Never infer installation trust from argv[0], PATH, or cwd. */
    char path[PATH_MAX], resolved[PATH_MAX];
#if defined(__linux__)
    ssize_t n = readlink("/proc/self/exe", path, sizeof path - 1);
    if (n <= 0 || (size_t)n >= sizeof path - 1)
        return tj_string("");
    path[n] = '\0';
#elif defined(__APPLE__)
    uint32_t size = sizeof path;
    if (_NSGetExecutablePath(path, &size) != 0)
        return tj_string("");
#else
    return tj_string("");
#endif
    if (path[0] != '/' || !realpath(path, resolved))
        return tj_string("");
    return tj_string(resolved);
}
/* One private build workspace per compiler process. Cleanup touches only
 * the two known compiler-created files, not arbitrary directory contents. */
static char tj_build_temp_path[PATH_MAX];
static pthread_mutex_t tj_build_temp_mutex = PTHREAD_MUTEX_INITIALIZER;
static void tj_build_temp_unlink(const char *name) {
    char file[PATH_MAX];
    int n = snprintf(file, sizeof file, "%s/%s", tj_build_temp_path, name);
    if (n > 0 && (size_t)n < sizeof file)
        unlink(file);
}
static void tj_build_temp_cleanup(void) {
    if (!tj_build_temp_path[0])
        return;
    tj_build_temp_unlink("program.ll");
    tj_build_temp_unlink("program");
    rmdir(tj_build_temp_path);
}
V *tj_compiler_build_temp_dir(void) {
    pthread_mutex_lock(&tj_build_temp_mutex);
    if (!tj_build_temp_path[0]) {
        const char *base = getenv("TMPDIR");
        if (!base || !base[0])
            base = "/tmp";
        char root[PATH_MAX];
        if (base[0] == '/' && realpath(base, root) &&
            strlen(root) + sizeof "/tj-build.XXXXXX/program.ll" < sizeof tj_build_temp_path) {
            int n =
                snprintf(tj_build_temp_path, sizeof tj_build_temp_path, "%s/tj-build.XXXXXX", root);
            if (n < 0 || (size_t)n >= sizeof tj_build_temp_path || !mkdtemp(tj_build_temp_path))
                tj_build_temp_path[0] = 0;
            else if (atexit(tj_build_temp_cleanup)) {
                tj_build_temp_cleanup();
                tj_build_temp_path[0] = 0;
            }
        }
    }
    pthread_mutex_unlock(&tj_build_temp_mutex);
    return tj_string(tj_build_temp_path);
}
/* Compiler-only artifact transaction: same-filesystem staging followed by
 * atomic replacement. Existing symlinks/special files are rejected; rename
 * never follows a symlink even if another process changes the final entry.
 * The destination parent directory is caller-trusted. */
static int tj_artifact_destination(const char *path) {
    struct stat st;
    if (lstat(path, &st) == 0)
        return S_ISREG(st.st_mode);
    return errno == ENOENT;
}
V *tj_compiler_publish_artifact(V *source, V *dest, V *executable) {
    if (!tj_compiler_process || tj_current_mutator != &tj_main_mutator || !source ||
        source->tag != S || !dest || dest->tag != S || !executable || executable->tag != B ||
        tj_text_has_nul(source) || tj_text_has_nul(dest) || !dest->text_len ||
        dest->text_len >= PATH_MAX - 32 || !tj_artifact_destination(dest->x.s))
        return tj_bool(0);
    int in = open(source->x.s, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    struct stat st;
    if (in < 0)
        return tj_bool(0);
    if (fstat(in, &st) || !S_ISREG(st.st_mode)) {
        close(in);
        return tj_bool(0);
    }
    char tmp[PATH_MAX];
    const char *slash = strrchr(dest->x.s, '/');
    size_t parent = slash ? (size_t)(slash - dest->x.s + 1) : 0;
    memcpy(tmp, dest->x.s, parent);
    strcpy(tmp + parent, ".tj-artifact-XXXXXX");
    int out = mkstemp(tmp);
    if (out < 0) {
        close(in);
        return tj_bool(0);
    }
    int ok = 1;
    char buffer[65536];
    for (;;) {
        ssize_t n = read(in, buffer, sizeof buffer);
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0) {
            ok = n == 0;
            break;
        }
        ssize_t written = 0;
        while (written < n) {
            ssize_t z = write(out, buffer + written, (size_t)(n - written));
            if (z < 0 && errno == EINTR)
                continue;
            if (z <= 0) {
                ok = 0;
                break;
            }
            written += z;
        }
        if (!ok)
            break;
    }
    close(in);
    if (ok && fchmod(out, executable->x.b ? 0755 : 0644))
        ok = 0;
    if (close(out))
        ok = 0;
    if (ok && tj_artifact_destination(dest->x.s) && rename(tmp, dest->x.s) == 0)
        return tj_bool(1);
    unlink(tmp);
    return tj_bool(0);
}

V *tj_print_error_fixed(int n, V **items) {
    return tj_print_snapshot(n, items, stderr, 1, 1);
}
V *tj_print_token(V *kind, V *value, V *line, V *col) {
    char *k = str(kind), *v = str(value);
    char quoted[4096];
    size_t n = 0;
    quoted[n++] = '"';
    size_t value_len = value && value->tag == S ? value->text_len : strlen(v);
    for (const unsigned char *p = (const unsigned char *)v;
         (size_t)(p - (const unsigned char *)v) < value_len && n + 8 < sizeof quoted; ++p) {
        switch (*p) {
        case '\\':
            quoted[n++] = '\\';
            quoted[n++] = '\\';
            break;
        case '"':
            quoted[n++] = '\\';
            quoted[n++] = '"';
            break;
        case '\n':
            quoted[n++] = '\\';
            quoted[n++] = 'n';
            break;
        case '\r':
            quoted[n++] = '\\';
            quoted[n++] = 'r';
            break;
        case '\t':
            quoted[n++] = '\\';
            quoted[n++] = 't';
            break;
        default:
            if (*p < 32) {
                int z = snprintf(quoted + n, sizeof quoted - n, "\\x%02x", *p);
                if (z > 0)
                    n += (size_t)z;
            } else
                quoted[n++] = (char)*p;
        }
    }
    quoted[n++] = '"';
    quoted[n] = 0;
    fprintf(stdout, "%-9s %-16s %lld:%lld\n", k, quoted, (long long)line->x.i, (long long)col->x.i);
    return tj_null();
}
typedef struct {
    char *path;
    char resolved[PATH_MAX];
    int op, ok;
} TJPathJob;
static void tj_path_raw(void *ptr) {
    TJPathJob *j = ptr;
    struct stat st;
    if (j->op == 0) {
        j->ok = realpath(j->path, j->resolved) != NULL;
        return;
    }
    if (j->op == 1) {
        j->ok = stat(j->path, &st) == 0 && S_ISREG(st.st_mode);
        return;
    }
    if (j->op == 3) {
        j->ok = mkdir(j->path, 0700) == 0;
        return;
    }
    for (char *q = j->path + 1; *q; q++)
        if (*q == '/') {
            *q = 0;
            int rc = mkdir(j->path, 0777);
            *q = '/';
            if (rc && errno != EEXIST)
                return;
        }
    j->ok = (mkdir(j->path, 0777) == 0 || errno == EEXIST) && stat(j->path, &st) == 0 &&
            S_ISDIR(st.st_mode);
}
static TJPathJob tj_path_snapshot(const char *path, int op) {
    TJPathJob j = {.path = tj_libc_strdup(path), .op = op};
    if (j.path)
        tj_blocking_run(tj_path_raw, &j);
    return j;
}
#ifdef TJ_SQLITE_C_HOST
enum tj_sqlite_vfs_op {
    TJ_VFS_FULL_PATH,
    TJ_VFS_EXISTS,
    TJ_VFS_OPEN,
    TJ_VFS_OPEN_READ,
    TJ_VFS_READ,
    TJ_VFS_WRITE,
    TJ_VFS_SYNC,
    TJ_VFS_TRUNCATE,
    TJ_VFS_CLOSE,
    TJ_VFS_UNLINK,
    TJ_VFS_SYNC_PARENT,
    TJ_VFS_SIZE,
    TJ_VFS_LOCK_SHARED,
    TJ_VFS_WAL_ENTER
};
static V *tj_sqlite_vfs_dispatch(enum tj_sqlite_vfs_op, V *, V *, V *, V *);
#define TJ_DB_VFS(op, a, b, c, d)                                                                  \
    do {                                                                                           \
        V *value = tj_sqlite_vfs_dispatch(op, a, b, c, d);                                         \
        if (value)                                                                                 \
            return value;                                                                          \
    } while (0)
#else
#define TJ_DB_VFS(op, a, b, c, d) ((void)0)
#endif

V *tj_canonical_path(V *path) {
    TJ_DB_VFS(TJ_VFS_FULL_PATH, path, NULL, NULL, NULL);
    if (tj_text_has_nul(path))
        return tj_throw(tj_string("embedded NUL in external text argument"));

    if (!path || path->tag != S)
        return tj_string("");
    if (!tj_parallel_mode) {
        char resolved[PATH_MAX];
        return tj_string(realpath(path->x.s, resolved) ? resolved : path->x.s);
    }
    TJPathJob j = tj_path_snapshot(path->x.s, 0);
    V *v = tj_string(j.ok ? j.resolved : j.path ? j.path : "");
    tj_libc_free(j.path);
    return v;
}
V *tj_file_exists(V *path) {
    TJ_DB_VFS(TJ_VFS_EXISTS, path, NULL, NULL, NULL);
    if (tj_text_has_nul(path))
        return tj_throw(tj_string("embedded NUL in external text argument"));

    if (!path || path->tag != S)
        return tj_bool(0);
    if (!tj_parallel_mode) {
        struct stat st;
        return tj_bool(stat(path->x.s, &st) == 0 && S_ISREG(st.st_mode));
    }
    TJPathJob j = tj_path_snapshot(path->x.s, 1);
    tj_libc_free(j.path);
    return tj_bool(j.ok);
}
/* An installation's root and all asset components must be owned by the
 * effective user or root and must not be group/world writable. This is a
 * trusted-installation check, not a sandbox for arbitrary parent paths. */
static int tj_install_mode(const struct stat *st, int directory) {
    return (st->st_uid == geteuid() || st->st_uid == 0) && !(st->st_mode & 022) &&
           (directory ? S_ISDIR(st->st_mode) : S_ISREG(st->st_mode));
}
V *tj_compiler_trusted_asset(V *root, V *relative) {
    if (!root || !relative || root->tag != S || relative->tag != S || tj_text_has_nul(root) ||
        tj_text_has_nul(relative) || root->x.s[0] != '/' || !relative->x.s[0] ||
        relative->x.s[0] == '/')
        return tj_bool(0);
    int fd = open(root->x.s, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0)
        return tj_bool(0);
    struct stat st;
    int ok = fstat(fd, &st) == 0 && tj_install_mode(&st, 1);
    const char *p = relative->x.s;
    while (ok) {
        const char *slash = strchr(p, '/');
        size_t n = slash ? (size_t)(slash - p) : strlen(p);
        char name[PATH_MAX];
        if (!n || n >= sizeof(name) || (n == 1 && p[0] == '.') ||
            (n == 2 && p[0] == '.' && p[1] == '.')) {
            ok = 0;
            break;
        }
        memcpy(name, p, n);
        name[n] = 0;
        if (!slash) {
            ok = fstatat(fd, name, &st, AT_SYMLINK_NOFOLLOW) == 0 && tj_install_mode(&st, 0);
            break;
        }
        int next = openat(fd, name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
        if (next < 0) {
            ok = 0;
            break;
        }
        close(fd);
        fd = next;
        ok = fstat(fd, &st) == 0 && tj_install_mode(&st, 1);
        p = slash + 1;
    }
    close(fd);
    return tj_bool(ok);
}
#define TJ_WHOLE_FILE_LIMIT (128u * 1024u * 1024u)
/* Reject final-component symlinks and special files. Parent directories must
 * still be trusted. Avoid truncation until the opened descriptor is checked. */
static FILE *tj_regular_writer(const char *path, int fixed) {
    int fd = open(path, O_RDWR | O_CREAT | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK, 0600);
    if (fd < 0)
        return NULL;
    struct stat st;
    int failed = fstat(fd, &st);
    if (!failed && !S_ISREG(st.st_mode)) {
        errno = EINVAL;
        failed = -1;
    }
    if (failed || (!fixed && ftruncate(fd, 0))) {
        int saved = errno;
        close(fd);
        errno = saved;
        return NULL;
    }
    FILE *f = fdopen(fd, fixed ? "r+b" : "wb");
    if (!f) {
        int saved = errno;
        close(fd);
        errno = saved;
    }
    return f;
}
static FILE *tj_regular_reader(const char *path) {
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK);
    if (fd < 0)
        return NULL;
    struct stat st;
    if (fstat(fd, &st) || !S_ISREG(st.st_mode)) {
        close(fd);
        errno = EINVAL;
        return NULL;
    }
    FILE *f = fdopen(fd, "rb");
    if (!f) {
        int saved = errno;
        close(fd);
        errno = saved;
    }
    return f;
}
enum { TJ_FILE_OK, TJ_FILE_OPEN, TJ_FILE_SEEK, TJ_FILE_SIZE, TJ_FILE_ALLOC, TJ_FILE_TRANSFER };
typedef struct {
    char *path;
    unsigned char *data;
    size_t n;
    off_t offset, total;
    int fixed, writing, status, error;
} TJFileJob;
static void tj_file_raw(void *ptr) {
    TJFileJob *j = ptr;
    FILE *f = j->writing ? tj_regular_writer(j->path, j->fixed) : tj_regular_reader(j->path);
    if (!f) {
        j->status = TJ_FILE_OPEN;
        j->error = errno;
        return;
    }
    if (j->writing) {
        if (j->fixed && (ftruncate(fileno(f), j->total) || fseeko(f, j->offset, SEEK_SET)))
            j->status = TJ_FILE_SEEK;
        if (!j->status && fwrite(j->data, 1, j->n, f) != j->n)
            j->status = TJ_FILE_TRANSFER;
        if (j->fixed && fflush(f))
            j->status = TJ_FILE_TRANSFER;
        if (fclose(f))
            j->status = TJ_FILE_TRANSFER;
        return;
    }
    if (j->fixed) {
        if (fseeko(f, j->offset, SEEK_SET))
            j->status = TJ_FILE_SEEK;
    } else {
        struct stat st;
        if (fstat(fileno(f), &st) || st.st_size < 0 || (uintmax_t)st.st_size > TJ_WHOLE_FILE_LIMIT)
            j->status = TJ_FILE_SIZE;
        else
            j->n = (size_t)st.st_size;
    }
    if (!j->status) {
        j->data = tj_libc_malloc(j->n + 1);
        if (!j->data)
            j->status = TJ_FILE_ALLOC;
    }
    if (!j->status) {
        if (fread(j->data, 1, j->n, f) != j->n || ferror(f))
            j->status = TJ_FILE_TRANSFER;
        else
            j->data[j->n] = 0;
    }
    fclose(f);
    if (j->status) {
        tj_libc_free(j->data);
        j->data = NULL;
    }
}
static TJFileJob tj_file_read_snapshot(const char *path, off_t off, size_t n, int fixed) {
    TJFileJob j = {.path = tj_libc_strdup(path), .n = n, .offset = off, .fixed = fixed};
    if (!j.path) {
        j.status = TJ_FILE_ALLOC;
        return j;
    }
    tj_blocking_run(tj_file_raw, &j);
    tj_libc_free(j.path);
    j.path = NULL;
    return j;
}
static TJFileJob tj_file_write_snapshot(const char *path, const void *data, size_t n, off_t off,
                                        off_t total, int fixed, int release_managed) {
    TJFileJob j = {.path = tj_libc_strdup(path),
                   .n = n,
                   .offset = off,
                   .total = total,
                   .fixed = fixed,
                   .writing = 1};
    j.data = tj_libc_malloc(n ? n : 1);
    if (j.data && n)
        memcpy(j.data, data, n);
    /* Hex conversion may have created an unrooted managed temporary. Retire
     * it before the safepoint, never after a parked operation. */
    if (release_managed)
        tj_heap_free((void *)data);
    if (!j.path || !j.data)
        j.status = TJ_FILE_ALLOC;
    else
        tj_blocking_run(tj_file_raw, &j);
    tj_libc_free(j.path);
    tj_libc_free(j.data);
    j.path = NULL;
    j.data = NULL;
    return j;
}
V *tj_read_file(V *path) {
    if (tj_text_has_nul(path))
        return tj_throw(tj_string("embedded NUL in external text argument"));

    if (!path || path->tag != S)
        return tj_throw(tj_string("readFile expects a path string"));
    if (tj_parallel_mode) {
        TJFileJob j = tj_file_read_snapshot(path->x.s, 0, 0, 0);
        if (j.status) {
            const char *e = j.status == TJ_FILE_OPEN    ? strerror(j.error)
                            : j.status == TJ_FILE_SEEK  ? "readFile seek failed"
                            : j.status == TJ_FILE_SIZE  ? "readFile size failed"
                            : j.status == TJ_FILE_ALLOC ? "readFile out of memory"
                                                        : "readFile read failed";
            return tj_throw(tj_string((char *)e));
        }
        V *v = tj_string_copy((char *)j.data, j.n);
        tj_libc_free(j.data);
        return v;
    }
    FILE *f = tj_regular_reader(path->x.s);
    if (!f)
        return tj_throw(tj_string(strerror(errno)));
    struct stat st;
    if (fstat(fileno(f), &st) || st.st_size < 0 || (uintmax_t)st.st_size > TJ_WHOLE_FILE_LIMIT) {
        fclose(f);
        return tj_throw(tj_string("readFile size limit exceeded"));
    }
    size_t n = (size_t)st.st_size;
    V *v = tj_string_buffer(n);
    size_t got = fread(v->x.s, 1, n, f);
    int failed = ferror(f);
    fclose(f);
    if (failed || got != n)
        return tj_throw(tj_string("readFile read failed"));
    return v;
}
V *tj_write_file(V *path, V *contents) {
    if (tj_text_has_nul(path))
        return tj_throw(tj_string("embedded NUL in external text argument"));

    if (!path || path->tag != S || !contents || contents->tag != S)
        return tj_throw(tj_string("writeFile expects path and contents strings"));
    if (tj_parallel_mode) {
        TJFileJob j =
            tj_file_write_snapshot(path->x.s, contents->x.s, contents->text_len, 0, 0, 0, 0);
        return j.status ? tj_throw(tj_string(j.status == TJ_FILE_OPEN ? strerror(j.error)
                                                                      : "writeFile failed"))
                        : tj_bool(1);
    }
    FILE *f = tj_regular_writer(path->x.s, 0);
    if (!f)
        return tj_throw(tj_string(strerror(errno)));
    size_t n = contents->text_len, wrote = fwrite(contents->x.s, 1, n, f);
    int failed = (wrote != n);
    if (fclose(f) != 0)
        failed = 1;
    if (failed)
        return tj_throw(tj_string("writeFile failed"));
    return tj_bool(1);
}

/* Single coordinator, transactional output; never expose partial IR. */
static FILE *tj_ir_stream_file;
static char *tj_ir_stream_tmp;
static void tj_ir_stream_abort(void) {
    if (tj_ir_stream_file)
        fclose(tj_ir_stream_file);
    tj_ir_stream_file = NULL;
    if (tj_ir_stream_tmp) {
        unlink(tj_ir_stream_tmp);
        tj_libc_free(tj_ir_stream_tmp);
    }
    tj_ir_stream_tmp = NULL;
}
/* Variable-width compiler records use the same checked two-pass discipline
 * as fixed templates. All fields must be strings, including phi labels
 * already resolved by the compiler. No per-operand managed strings. */
typedef struct {
    char *dest;
    size_t size;
    int ok;
} TJIRLine;
static void tj_ir_line_add(TJIRLine *line, const char *bytes, size_t n) {
    if (!line->ok || n > SIZE_MAX - line->size - 1) {
        line->ok = 0;
        return;
    }
    if (line->dest)
        memcpy(line->dest + line->size, bytes, n);
    line->size += n;
}
static void tj_ir_line_text(TJIRLine *line, const char *text) {
    tj_ir_line_add(line, text, strlen(text));
}
static void tj_ir_line_value(TJIRLine *line, V *value) {
    tj_ir_line_add(line, value->x.s, value->text_len);
}
static void tj_ir_variable_line(TJIRLine *line, V **a, size_t count, int kind, V *replacement) {
    tj_ir_line_text(line, "  ");
    size_t first;
    if (kind == 'C') {
        if (a[0]->text_len) {
            tj_ir_line_value(line, a[0]);
            tj_ir_line_text(line, " = ");
        }
        tj_ir_line_text(line, "call ");
        tj_ir_line_value(line, a[1]);
        tj_ir_line_text(line, " @");
        tj_ir_line_value(line, replacement->text_len ? replacement : a[2]);
        tj_ir_line_text(line, "(");
        first = 3;
    } else if (kind == 'G') {
        tj_ir_line_value(line, a[0]);
        tj_ir_line_text(line, " = getelementptr ");
        tj_ir_line_value(line, a[1]);
        tj_ir_line_value(line, a[2]);
        tj_ir_line_text(line, ", ptr ");
        tj_ir_line_value(line, a[3]);
        first = 4;
    } else {
        tj_ir_line_value(line, a[0]);
        tj_ir_line_text(line, " = phi ");
        tj_ir_line_value(line, a[1]);
        tj_ir_line_text(line, " ");
        first = 2;
    }
    for (size_t i = first; i < count; i += 2) {
        if (i != first || kind == 'G')
            tj_ir_line_text(line, ", ");
        if (kind == 'P')
            tj_ir_line_text(line, "[ ");
        tj_ir_line_value(line, a[i]);
        tj_ir_line_text(line, kind == 'P' ? ", %" : " ");
        tj_ir_line_value(line, a[i + 1]);
        if (kind == 'P')
            tj_ir_line_text(line, " ]");
    }
    if (kind == 'C')
        tj_ir_line_text(line, ")");
}
static V *tj_ir_variable_format(V *fields, int64_t start, int64_t stop, int kind, V *replacement) {
    if (!fields || fields->tag != A || fields->x.a.kind || start < 0 || stop < start ||
        stop > fields->x.a.n || !replacement || replacement->tag != S)
        return tj_throw(tj_string("invalid compiler variable text span"));
    size_t n = (size_t)(stop - start);
    if ((kind == 'C' && (n < 3 || !(n & 1))) || (kind == 'G' && (n < 6 || (n & 1))) ||
        (kind == 'P' && (n < 4 || (n & 1))))
        return tj_throw(tj_string("invalid compiler variable text width"));
    V **a = fields->x.a.a + start;
    for (size_t i = 0; i < n; i++)
        if (!a[i] || a[i]->tag != S)
            return tj_throw(tj_string("invalid compiler variable text operand"));
    TJIRLine size = {.ok = 1};
    tj_ir_variable_line(&size, a, n, kind, replacement);
    if (!size.ok)
        return tj_throw(tj_string("compiler variable text too large"));
    char stack[2048];
    char *buffer = size.size < sizeof stack ? stack : tj_libc_malloc(size.size + 1);
    if (!buffer)
        abort();
    TJIRLine out = {.dest = buffer, .ok = 1};
    tj_ir_variable_line(&out, a, n, kind, replacement);
    int ok = out.ok && out.size == size.size &&
             fwrite(buffer, 1, out.size, tj_ir_stream_file) == out.size &&
             fputc('\n', tj_ir_stream_file) != EOF;
    if (buffer != stack)
        tj_libc_free(buffer);
    return tj_bool(ok);
}
V *tj_compiler_ir_format_raw(V *fields, int64_t start, int64_t stop, V *pattern, V *replacement) {
    if (!tj_compiler_process || tj_current_mutator != &tj_main_mutator || !tj_ir_stream_file)
        return tj_bool(0);
    V *ok;
    if (pattern && pattern->tag == S && pattern->text_len == 2 && pattern->x.s[0] == '$' &&
        (pattern->x.s[1] == 'C' || pattern->x.s[1] == 'G' || pattern->x.s[1] == 'P'))
        ok = tj_ir_variable_format(fields, start, stop, pattern->x.s[1], replacement);
    else
        ok = tj_compiler_format_span_impl(fields, start, stop, pattern, replacement,
                                          tj_ir_stream_file);
    if (!ok || ok->tag != B || !ok->x.b || tj_has_error()) {
        tj_ir_stream_abort();
        return tj_bool(0);
    }
    return ok;
}
V *tj_compiler_ir_format(V *fields, V *start, V *stop, V *pattern, V *replacement) {
    if (!start || start->tag != I || !stop || stop->tag != I) {
        if (tj_compiler_process && tj_current_mutator == &tj_main_mutator)
            tj_ir_stream_abort();
        return tj_bool(0);
    }
    return tj_compiler_ir_format_raw(fields, start->x.i, stop->x.i, pattern, replacement);
}
V *tj_compiler_ir_stream(V *path, V *lines, V *mode) {
    if (!tj_compiler_process || tj_current_mutator != &tj_main_mutator || !path || path->tag != S ||
        tj_text_has_nul(path) || !lines || lines->tag != A || !mode || mode->tag != I)
        return tj_bool(0);
    if (mode->x.i == 0) {
        tj_ir_stream_abort();
        if (!path->text_len || path->text_len > SIZE_MAX - 16 ||
            !tj_artifact_destination(path->x.s))
            return tj_bool(0);
        tj_ir_stream_tmp = tj_libc_malloc(path->text_len + 16);
        if (!tj_ir_stream_tmp)
            return tj_bool(0);
        snprintf(tj_ir_stream_tmp, path->text_len + 16, "%s.tmp.XXXXXX", path->x.s);
        int fd = mkstemp(tj_ir_stream_tmp);
        if (fd < 0) {
            tj_libc_free(tj_ir_stream_tmp);
            tj_ir_stream_tmp = NULL;
            return tj_bool(0);
        }
        tj_ir_stream_file = fdopen(fd, "wb");
        if (!tj_ir_stream_file) {
            close(fd);
            tj_ir_stream_abort();
            return tj_bool(0);
        }
        static int registered;
        if (!registered) {
            if (atexit(tj_ir_stream_abort)) {
                tj_ir_stream_abort();
                return tj_bool(0);
            }
            registered = 1;
        }
        return tj_bool(1);
    }
    if (!tj_ir_stream_file)
        return tj_bool(0);
    if (mode->x.i == 1) {
        for (int i = 0; i < lines->x.a.n; ++i) {
            V *line = tj_array_box(&lines->x.a, (int)(i));
            if (!line || line->tag != S ||
                fwrite(line->x.s, 1, line->text_len, tj_ir_stream_file) != line->text_len ||
                fputc('\n', tj_ir_stream_file) == EOF) {
                tj_ir_stream_abort();
                return tj_bool(0);
            }
        }
        return tj_bool(1);
    }
    if (mode->x.i == 2) {
        int failed = fclose(tj_ir_stream_file) != 0;
        tj_ir_stream_file = NULL;
        if (!failed)
            failed =
                !tj_artifact_destination(path->x.s) || rename(tj_ir_stream_tmp, path->x.s) != 0;
        if (failed) {
            tj_ir_stream_abort();
            return tj_bool(0);
        }
        tj_libc_free(tj_ir_stream_tmp);
        tj_ir_stream_tmp = NULL;
        return tj_bool(1);
    }
    tj_ir_stream_abort();
    return tj_bool(0);
}

/* Binary-safe file I/O. Bytes cross the TJ string boundary as hexadecimal. */
static unsigned char *tj_unhex(const char *s, size_t *n);
static char *tj_tohex(const unsigned char *b, size_t n);
static V *tj_bytes_owned(unsigned char *p, size_t n) {
    if (!p)
        return tj_throw(tj_string("bytes allocation failed"));
    V *v = make(Y);
    v->x.bytes = (Bytes){p, n, n};
    return v;
}
/* Immutable ordinary-mode copies own their payload in one atomic object.
 * The interior pointer never needs independent tracing or freeing. */
static V *tj_bytes_inline(size_t n) {
    if (n > SIZE_MAX - sizeof(V) - 1)
        return NULL;
    V *v = tj_heap_atomic(sizeof(V) + (n ? n : 1));
    if (!v)
        return NULL;
    v->tag = Y;
    v->x.bytes = (Bytes){(unsigned char *)(v + 1), n, n};
    ((TJHeap *)v - 1)->h.layout = tj_value_layouts[Y];
    return v;
}
static V *tj_bytes_copy(const unsigned char *p, size_t n) {
    if (tj_compact_values && !tj_compiler_process) {
        V *v = tj_bytes_inline(n);
        if (!v)
            return tj_throw(tj_string("bytes allocation failed"));
        if (n)
            memcpy(v->x.bytes.p, p, n);
        return v;
    }
    unsigned char *q = tj_heap_atomic(n ? n : 1);
    if (!q)
        return tj_throw(tj_string("bytes allocation failed"));
    if (n)
        memcpy(q, p, n);
    return tj_bytes_owned(q, n);
}
/* Native mutable binary object; the owning V is GC traced, payload atomic.
 * No view escapes the object; freeze/readAt return immutable copies. */
#define TJ_BYTEARRAY_LIMIT (64u * 1024u * 1024u)
static int tj_is_binary(V *x) {
    return x && (x->tag == Y || x->tag == Z);
}
static V *tj_buffer_error(void) {
    return tj_throw(tj_string("invalid bytearray operation"));
}
static int tj_buffer_size(V *x) {
    return x && x->tag == I && x->x.i >= 0 && (uint64_t)x->x.i <= TJ_BYTEARRAY_LIMIT;
}
static int tj_buffer_reserve(V *x, size_t n) {
    if (n > TJ_BYTEARRAY_LIMIT)
        return 0;
    if (n <= x->x.bytes.cap)
        return 1;
    size_t cap = x->x.bytes.cap ? x->x.bytes.cap : 16;
    while (cap < n) {
        if (cap > TJ_BYTEARRAY_LIMIT / 2) {
            cap = TJ_BYTEARRAY_LIMIT;
            break;
        }
        cap *= 2;
    }
    int inlined = tj_vector_is_inline(x, x->x.bytes.p);
    unsigned char *p =
        (inlined || !x->x.bytes.p) ? tj_heap_atomic(cap) : tj_heap_realloc(x->x.bytes.p, cap);
    if (!p)
        return 0;
    if (inlined) {
        memcpy(p, x->x.bytes.p, x->x.bytes.n);
        memset(x->x.bytes.p, 0, x->x.bytes.cap);
    }
    tj_gc_remember_store(x);
    x->x.bytes.p = p;
    x->x.bytes.cap = cap;
    return 1;
}
V *tj_bytearray_i64(long long n) {
    if (n < 0 || (uint64_t)n > TJ_BYTEARRAY_LIMIT)
        return tj_buffer_error();
    size_t z = (size_t)n;
    if ((tj_compiler_r6_vectors || !tj_compiler_process) && tj_compact_values && z <= 64) {
        size_t cap = z < 16 ? 16 : z;
        V *v = tj_vector_inline(Z, cap);
        v->x.bytes = (Bytes){(unsigned char *)(v + 1), z, cap};
        return v;
    }
    unsigned char *p = tj_heap_atomic(z ? z : 1);
    if (!p)
        return tj_buffer_error();
    V *v = make(Z);
    v->x.bytes = (Bytes){p, z, z ? z : 1};
    return v;
}
V *tj_bytearray(V *n) {
    if (!tj_buffer_size(n))
        return tj_buffer_error();
    return tj_bytearray_i64(n->x.i);
}

/* Checked scalar/binary dynamic type operations. Never coerce or reinterpret. */
V *tj_is_int(V *v) {
    return tj_bool(v && v->tag == I);
}
V *tj_as_int(V *v) {
    if (!v || v->tag != I)
        return tj_builtin_error("TypeMismatch", "expected int in any");
    return v;
}
V *tj_is_float(V *v) {
    return tj_bool(v && v->tag == F);
}
V *tj_as_float(V *v) {
    if (!v || v->tag != F)
        return tj_throw(tj_string("expected float64 in any"));
    return v;
}
V *tj_is_bool(V *v) {
    return tj_bool(v && v->tag == B);
}
V *tj_as_bool(V *v) {
    if (!v || v->tag != B)
        return tj_throw(tj_string("expected bool in any"));
    return v;
}
V *tj_is_string(V *v) {
    return tj_bool(v && v->tag == S);
}
V *tj_as_string(V *v) {
    if (!v || v->tag != S)
        return tj_throw(tj_string("expected string in any"));
    return v;
}
V *tj_is_bytes(V *v) {
    return tj_bool(v && v->tag == Y);
}
V *tj_is_bytearray(V *v) {
    return tj_bool(v && v->tag == Z);
}
/* The compiler validates the concrete type literal; aggregate element types
 * and interface casts must not be inferred from an erased runtime tag. */
static int tj_matches_type(V *v, V *type) {
    if (!v || !type || type->tag != S || tj_text_has_nul(type))
        return 0;
    const char *t = type->x.s;
    if (!strcmp(t, "int") || !strcmp(t, "int64"))
        return v->tag == I;
    if (!strcmp(t, "float") || !strcmp(t, "float64"))
        return v->tag == F;
    if (!strcmp(t, "bool"))
        return v->tag == B;
    if (!strcmp(t, "string"))
        return v->tag == S;
    if (!strcmp(t, "bytes"))
        return v->tag == Y;
    if (!strcmp(t, "bytearray"))
        return v->tag == Z;
    if (!strcmp(t, "Task"))
        return v->tag == TJ_TASK_HANDLE;
    if (!strcmp(t, "Error"))
        return v->tag == TJ_ERROR_VALUE;
    return tj_object_is(v, t);
}
V *tj_is_type(V *v, V *type) {
    return tj_bool(tj_matches_type(v, type));
}
V *tj_as_type(V *v, V *type) {
    if (!tj_matches_type(v, type))
        return tj_throw(tj_string("dynamic type mismatch"));
    return v;
}
/* Maps and strings iterate over rooted snapshots. String snapshots avoid
 * repeated scans from byte zero; malformed UTF-8 follows tj_index semantics.
 * Mutable arrays and bytearrays retain their original live iteration. */
V *tj_iteration_sequence(V *v) {
    if (v && v->tag == M)
        return tj_map_keys(v);
    if (v && v->tag == S) {
        size_t n = tj_text_count(v);
        if (n > INT_MAX || n > SIZE_MAX / sizeof(V *))
            return tj_throw(tj_string("string iteration too large"));
        void *roots[2] = {v, NULL};
        TJGCFrame frame;
        tj_gc_enter(&frame, roots, 2);
        V *out = make(A);
        roots[1] = out;
        out->x.a.a = n ? tj_heap_calloc(n, sizeof(V *)) : NULL;
        if (n && !out->x.a.a) {
            tj_gc_leave(&frame);
            return tj_throw(tj_string("string iteration allocation failed"));
        }
        out->x.a.n = (int)n;
        out->x.a.cap = (int)n;
        tj_gc_track_edges(out->x.a.a);
        size_t at = 0;
        for (size_t i = 0; i < n; i++) {
            size_t w = tj_utf8_width((const unsigned char *)v->x.s + at, v->text_len - at);
            V *ch = w == 1 && (unsigned char)v->x.s[at] >= 128 ? tj_string("\xef\xbf\xbd")
                                                               : tj_string_copy(v->x.s + at, w);
            tj_gc_remember_store(out->x.a.a);
            out->x.a.a[i] = ch;
            at += w;
            if ((i & 255) == 255)
                tj_gc_poll();
        }
        tj_gc_leave(&frame);
        return out;
    }
    if (v && (v->tag == A || v->tag == Y || v->tag == Z))
        return v;
    return tj_throw(tj_string("iteration requires a map or sequence"));
}
static int tj_is_sequence(V *v) {
    return v && (v->tag == A || v->tag == S || v->tag == Y || v->tag == Z);
}
V *tj_sequence_len(V *v) {
    if (!tj_is_sequence(v))
        return tj_throw(tj_string("sequence required"));
    return tj_parallel_len(v);
}
long long tj_sequence_len_raw(V *v) {
    if (!tj_is_sequence(v)) {
        tj_throw(tj_string("sequence required"));
        return 0;
    }
    return tj_len_raw(v);
}
V *tj_as_bytes(V *x) {
    if (!x || x->tag != Y)
        return tj_throw(tj_string("expected bytes in any"));
    return x;
}
V *tj_as_bytearray(V *x) {
    if (!x || x->tag != Z)
        return tj_throw(tj_string("expected bytearray in any"));
    return x;
}
V *tj_buffer_freeze(V *x) {
    if (!tj_is_binary(x))
        return tj_buffer_error();
    if (x->tag == Y)
        return x;
    return tj_bytes_copy(x->x.bytes.p, x->x.bytes.n);
}
V *tj_buffer_length(V *x) {
    if (!x || x->tag != Z)
        return tj_buffer_error();
    return tj_int(x->x.bytes.n);
}
V *tj_buffer_reserve_op(V *x, V *n) {
    if (!x || x->tag != Z || !tj_buffer_size(n) || !tj_buffer_reserve(x, n->x.i))
        return tj_buffer_error();
    return tj_bool(1);
}
V *tj_buffer_append(V *x, V *n) {
    if (!x || x->tag != Z || !n || n->tag != I || n->x.i < 0 || n->x.i > 255 ||
        !tj_buffer_reserve(x, x->x.bytes.n + 1))
        return tj_buffer_error();
    x->x.bytes.p[x->x.bytes.n++] = (unsigned char)n->x.i;
    return tj_bool(1);
}
V *tj_buffer_extend(V *x, V *y) {
    if (!x || x->tag != Z || !tj_is_binary(y) || y->x.bytes.n > TJ_BYTEARRAY_LIMIT - x->x.bytes.n)
        return tj_buffer_error();
    size_t n = x->x.bytes.n, m = y->x.bytes.n;
    if (!tj_buffer_reserve(x, n + m))
        return tj_buffer_error();
    memmove(x->x.bytes.p + n, y->x.bytes.p, m);
    x->x.bytes.n = n + m;
    return tj_bool(1);
}

/* Append a checked source span directly, with no intermediate bytes object.
 * Ordered pair locking also handles self-append and shared mutable sources. */
V *tj_buffer_extend_range_raw(V *x, V *y, long long offset, long long count) {
    if (!x || x->tag != Z || !tj_is_binary(y) || offset < 0 || count < 0)
        return tj_buffer_error();
    int guard = tj_parallel_mode;
    int pair = y->tag == Z;
    if (guard) {
        if (pair)
            tj_object_pair_enter(x, y);
        else
            tj_object_enter(x);
    }
    size_t old = x->x.bytes.n;
    int ok = (uint64_t)offset <= y->x.bytes.n && (uint64_t)count <= y->x.bytes.n - (size_t)offset &&
             (uint64_t)count <= TJ_BYTEARRAY_LIMIT - old;
    if (ok && count) {
        ok = tj_buffer_reserve(x, old + (size_t)count);
        if (ok) {
            memmove(x->x.bytes.p + old, y->x.bytes.p + offset, (size_t)count);
            x->x.bytes.n = old + (size_t)count;
        }
    }
    if (guard) {
        if (pair)
            tj_object_pair_leave(x, y);
        else
            tj_object_leave(x);
    }
    return ok ? tj_bool(1) : tj_buffer_error();
}
/* Internal fusion of extend(bytesSlice(...)): preserve the slice diagnostic
 * before checking the destination. The source is immutable bytes. */
V *tj_buffer_extend_slice_raw(V *x, V *y, long long offset, long long count) {
    if (!y || y->tag != Y || offset < 0 || count < 0 || (uint64_t)offset > y->x.bytes.n ||
        (uint64_t)count > y->x.bytes.n - (size_t)offset)
        return tj_throw(tj_string("bytes slice out of range"));
    return tj_buffer_extend_range_raw(x, y, offset, count);
}
V *tj_buffer_extend_range(V *x, V *y, V *offset, V *count) {
    if (!offset || offset->tag != I || offset->x.i < 0 || !tj_buffer_size(count))
        return tj_buffer_error();
    return tj_buffer_extend_range_raw(x, y, offset->x.i, count->x.i);
}

static const char *tj_html_entity(unsigned char ch, size_t *length) {
    switch (ch) {
    case '&':
        *length = 5;
        return "&amp;";
    case '<':
        *length = 4;
        return "&lt;";
    case '>':
        *length = 4;
        return "&gt;";
    case '"':
        *length = 6;
        return "&quot;";
    case '\'':
        *length = 5;
        return "&#39;";
    default:
        *length = 1;
        return NULL;
    }
}

/* Reserve once and append directly. A limit failure leaves the destination intact. */
V *tj_html_escape_append(V *out, V *text, V *limit) {
    if (!out || out->tag != Z || !text || text->tag != S || !tj_buffer_size(limit))
        return tj_buffer_error();
    if (text->text_len > 131072)
        return tj_throw(tj_string("HTML input limit"));
    size_t size = out->x.bytes.n;
    size_t max = (size_t)limit->x.i;
    if (size > max || text->text_len > max - size)
        return tj_bool(0);
    if (text->text_len == 0)
        return tj_bool(1);
    for (size_t i = 0; i < text->text_len; i++) {
        size_t width;
        tj_html_entity((unsigned char)text->x.s[i], &width);
        if (width > max - size)
            return tj_bool(0);
        size += width;
    }
    if (!tj_buffer_reserve(out, size))
        return tj_buffer_error();
    unsigned char *dest = out->x.bytes.p + out->x.bytes.n;
    if (size - out->x.bytes.n == text->text_len) {
        memcpy(dest, text->x.s, text->text_len);
    } else {
        for (size_t i = 0; i < text->text_len; i++) {
            size_t width;
            unsigned char ch = (unsigned char)text->x.s[i];
            const char *entity = tj_html_entity(ch, &width);
            if (entity)
                memcpy(dest, entity, width);
            else
                *dest = ch;
            dest += width;
        }
    }
    out->x.bytes.n = size;
    return tj_bool(1);
}
V *tj_buffer_writeAt(V *x, V *off, V *y) {
    if (!x || x->tag != Z || !tj_buffer_size(off) || !tj_is_binary(y) ||
        (size_t)off->x.i > x->x.bytes.n || y->x.bytes.n > x->x.bytes.n - (size_t)off->x.i)
        return tj_buffer_error();
    memmove(x->x.bytes.p + off->x.i, y->x.bytes.p, y->x.bytes.n);
    return tj_bool(1);
}
V *tj_buffer_readAt(V *x, V *off, V *n) {
    if (!x || x->tag != Z || !tj_buffer_size(off) || !tj_buffer_size(n) ||
        (size_t)off->x.i > x->x.bytes.n || (size_t)n->x.i > x->x.bytes.n - (size_t)off->x.i)
        return tj_buffer_error();
    return tj_bytes_copy(x->x.bytes.p + off->x.i, n->x.i);
}
V *tj_buffer_consume(V *x, V *n) {
    if (!x || x->tag != Z || !tj_buffer_size(n) || (size_t)n->x.i > x->x.bytes.n)
        return tj_buffer_error();
    x->x.bytes.n -= n->x.i;
    memmove(x->x.bytes.p, x->x.bytes.p + n->x.i, x->x.bytes.n);
    return tj_bool(1);
}
/* Compiler-private packed uint32 columns. A mutable bytearray is only
 * read under its object guard; sealed bytes use the immutable fast path.
 * Bounds, alignment, and value ranges are checked in both native and VM. */
static int tj_compiler_packed_valid(V *x) {
    return tj_is_binary(x) && x->x.bytes.n % 4 == 0;
}
static int tj_compiler_packed_value(V *x) {
    return x && x->tag == I && x->x.i >= 0 && (uint64_t)x->x.i <= UINT32_MAX;
}
static void tj_compiler_packed_store(unsigned char *p, uint32_t v) {
    for (unsigned i = 0; i < 4; i++)
        p[i] = (unsigned char)(v >> (8 * i));
}
static uint32_t tj_compiler_packed_load(const unsigned char *p) {
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static V *tj_compiler_packed_error(void) {
    return tj_throw(tj_string("invalid compiler packed column operation"));
}
/* Compiler typed lowering can pass an already-unboxed index. The legacy
 * boxed ABI remains for dynamic arguments and older bootstrap compilers. */
TJ_LTO_INLINE long long tj_compiler_packed_get_raw_i64(V *x, long long i) {
    int lock = tj_parallel_mode && x && x->tag == Z &&
               (tj_parallel_trace_enabled || !tj_object_private(x));
    TJ_PACK_PROFILE(TJ_PACK_GET, lock && !tj_compiler_final_read_region && !tj_object_private(x));
    if (lock)
        tj_object_read_enter(x);
    int ok = tj_compiler_packed_valid(x) && i >= 0 && (uint64_t)i < x->x.bytes.n / 4;
    uint32_t out = ok ? tj_compiler_packed_load(x->x.bytes.p + 4 * (size_t)i) : 0;
    if (lock)
        tj_object_read_leave(x);
    if (!ok)
        tj_compiler_packed_error();
    return out;
}
long long tj_compiler_packed_get_i64(V *x, V *i) {
    if (!tj_compiler_packed_value(i)) {
        tj_compiler_packed_error();
        return 0;
    }
    return tj_compiler_packed_get_raw_i64(x, i->x.i);
}
TJ_LTO_INLINE long long tj_compiler_packed_len_i64(V *x) {
    int lock = tj_parallel_mode && x && x->tag == Z &&
               (tj_parallel_trace_enabled || !tj_object_private(x));
    TJ_PACK_PROFILE(TJ_PACK_LEN, lock && !tj_compiler_final_read_region && !tj_object_private(x));
    if (lock)
        tj_object_read_enter(x);
    int ok = tj_compiler_packed_valid(x);
    size_t n = ok ? x->x.bytes.n / 4 : 0;
    if (lock)
        tj_object_read_leave(x);
    if (!ok)
        tj_compiler_packed_error();
    return (long long)n;
}
V *tj_compiler_packed_get(V *x, V *i) {
    return tj_int(tj_compiler_packed_get_i64(x, i));
}
V *tj_compiler_packed_len(V *x) {
    return tj_int(tj_compiler_packed_len_i64(x));
}
TJ_LTO_INLINE V *tj_compiler_packed_push_raw(V *x, long long v) {
    int lock = tj_parallel_mode && x && x->tag == Z &&
               (tj_parallel_trace_enabled || !tj_object_private(x));
    TJ_PACK_PROFILE(TJ_PACK_PUSH, lock && !tj_object_private(x));
    if (lock)
        tj_object_enter(x);
    int ok = x && x->tag == Z && tj_compiler_packed_valid(x) && v >= 0 &&
             (uint64_t)v <= UINT32_MAX && x->x.bytes.n <= TJ_BYTEARRAY_LIMIT - 4 &&
             tj_buffer_reserve(x, x->x.bytes.n + 4);
    if (ok) {
        tj_compiler_packed_store(x->x.bytes.p + x->x.bytes.n, (uint32_t)v);
        x->x.bytes.n += 4;
    }
    if (lock)
        tj_object_leave(x);
    return ok ? tj_bool(1) : tj_compiler_packed_error();
}
V *tj_compiler_packed_push(V *x, V *v) {
    if (!tj_compiler_packed_value(v))
        return tj_compiler_packed_error();
    return tj_compiler_packed_push_raw(x, v->x.i);
}
TJ_LTO_INLINE V *tj_compiler_packed_set_raw(V *x, long long i, long long v) {
    int lock = tj_parallel_mode && x && x->tag == Z &&
               (tj_parallel_trace_enabled || !tj_object_private(x));
    TJ_PACK_PROFILE(TJ_PACK_SET, lock && !tj_object_private(x));
    if (lock)
        tj_object_enter(x);
    int ok = x && x->tag == Z && tj_compiler_packed_valid(x) && i >= 0 &&
             (uint64_t)i <= UINT32_MAX && v >= 0 && (uint64_t)v <= UINT32_MAX &&
             (uint64_t)i < x->x.bytes.n / 4;
    if (ok)
        tj_compiler_packed_store(x->x.bytes.p + 4 * (size_t)i, (uint32_t)v);
    if (lock)
        tj_object_leave(x);
    return ok ? tj_bool(1) : tj_compiler_packed_error();
}
V *tj_compiler_packed_set(V *x, V *i, V *v) {
    if (!tj_compiler_packed_value(i) || !tj_compiler_packed_value(v))
        return tj_compiler_packed_error();
    return tj_compiler_packed_set_raw(x, i->x.i, v->x.i);
}
/* A guard tracks only mutable participants. Immutable byte columns need no
 * object lock; private columns have the same ownership proof as all other
 * runtime operations. Pair readers take shared locks, not writer locks. */
typedef struct {
    V *a, *b;
    int read, trace;
} TJPackedGuard;
static TJPackedGuard tj_packed_guard(V *a, V *b, int read) {
    TJPackedGuard g = {0};
    if (!tj_parallel_mode || (read && tj_compiler_final_read_region))
        return g;
    g.read = read;
    if (a && (a->tag == Z || a->tag == A) && !(read && tj_compiler_sealed(a)) &&
        !tj_object_private(a))
        g.a = a;
    if (b && b != a && (b->tag == Z || b->tag == A) && !(read && tj_compiler_sealed(b)) &&
        !tj_object_private(b)) {
        if (!g.a)
            g.a = b;
        else
            g.b = b;
    }
    if (g.b && (uintptr_t)g.a > (uintptr_t)g.b) {
        V *t = g.a;
        g.a = g.b;
        g.b = t;
    }
    if (g.a) {
        uint64_t started = tj_profile_start();
        tj_reader_enter();
        tj_profile_end(TJ_PROF_READER, started);
        if (read) {
            tj_object_read_acquire(g.a);
            if (g.b)
                tj_object_read_acquire(g.b);
        } else {
            tj_object_acquire(g.a);
            if (g.b)
                tj_object_acquire(g.b);
        }
    }
    if (tj_parallel_trace_enabled) {
        tj_object_trace_enter(!g.a);
        g.trace = 1;
    }
    return g;
}
static void tj_packed_unguard(TJPackedGuard g) {
    if (g.trace)
        tj_object_trace_leave();
    if (g.a) {
        if (g.read) {
            if (g.b)
                tj_object_read_release(g.b);
            tj_object_read_release(g.a);
        } else {
            if (g.b)
                tj_object_release(g.b);
            tj_object_release(g.a);
        }
        tj_reader_leave();
    }
}
/* Reserve and initialize a complete numeric span in one checked operation.
 * Do not publish length until every word is initialized. */
TJ_LTO_INLINE long long tj_compiler_packed_fill_raw(V *x, long long count, long long value) {
    if (!x || x->tag != Z || count < 0 || value < 0 || (uint64_t)value > UINT32_MAX) {
        tj_compiler_packed_error();
        return 0;
    }
    TJPackedGuard guard = tj_packed_guard(x, NULL, 0);
    TJ_PACK_PROFILE(TJ_PACK_FILL, (guard.a != NULL) + (guard.b != NULL));
    size_t n = x->x.bytes.n;
    int ok = tj_compiler_packed_valid(x) && n <= TJ_BYTEARRAY_LIMIT &&
             (uint64_t)count <= (TJ_BYTEARRAY_LIMIT - n) / 4 &&
             (!count || tj_buffer_reserve(x, n + (size_t)count * 4));
    if (ok && count) {
        unsigned char *p = x->x.bytes.p + n;
        size_t bytes = (size_t)count * 4;
        if (value == 0 || value == UINT32_MAX)
            memset(p, value == 0 ? 0 : 255, bytes);
        else
            for (size_t i = 0; i < bytes; i += 4)
                tj_compiler_packed_store(p + i, (uint32_t)value);
        x->x.bytes.n = n + bytes;
    }
    tj_packed_unguard(guard);
    if (!ok) {
        tj_compiler_packed_error();
        return 0;
    }
    return (long long)(n / 4);
}
V *tj_compiler_packed_fill(V *x, V *count, V *value) {
    if (!count || count->tag != I || !tj_compiler_packed_value(value))
        return tj_compiler_packed_error();
    return tj_int(tj_compiler_packed_fill_raw(x, count->x.i, value->x.i));
}
/* Validate and publish one complete seven-word instruction row. */
TJ_LTO_INLINE long long tj_compiler_packed_append_row_raw(V *x, long long id, long long op,
                                                          long long code, long long start,
                                                          long long count, long long pred,
                                                          long long npred) {
    long long values[7] = {id, op, code, start, count, pred, npred};
    int ok = id >= INT32_MIN && id <= INT32_MAX && code >= INT32_MIN && code <= INT32_MAX;
    for (int i = 0; i < 7; i++)
        if (i != 0 && i != 2 && (values[i] < 0 || (uint64_t)values[i] > UINT32_MAX))
            ok = 0;
    if (!ok || !x || x->tag != Z) {
        tj_compiler_packed_error();
        return 0;
    }
    TJPackedGuard guard = tj_packed_guard(x, NULL, 0);
    TJ_PACK_PROFILE(TJ_PACK_ROW, (guard.a != NULL) + (guard.b != NULL));
    size_t n = x->x.bytes.n;
    ok = tj_compiler_packed_valid(x) && n % 28 == 0 && n <= TJ_BYTEARRAY_LIMIT - 28 &&
         tj_buffer_reserve(x, n + 28);
    if (ok) {
        for (int i = 0; i < 7; i++)
            tj_compiler_packed_store(x->x.bytes.p + n + 4 * i, (uint32_t)values[i]);
        x->x.bytes.n = n + 28;
    }
    tj_packed_unguard(guard);
    if (!ok) {
        tj_compiler_packed_error();
        return 0;
    }
    return (long long)(n / 28);
}
V *tj_compiler_packed_append_row(V *x, V *id, V *op, V *code, V *start, V *count, V *pred,
                                 V *npred) {
    V *a[] = {id, op, code, start, count, pred, npred};
    for (int i = 0; i < 7; i++)
        if (!a[i] || a[i]->tag != I)
            return tj_compiler_packed_error();
    return tj_int(tj_compiler_packed_append_row_raw(x, id->x.i, op->x.i, code->x.i, start->x.i,
                                                    count->x.i, pred->x.i, npred->x.i));
}
/* Pair locking collapses aliases. Re-read source pointer after reservation
 * so copying from the same growing slab remains safe. */
TJ_LTO_INLINE long long tj_compiler_packed_copy_raw(V *dst, V *src, long long start,
                                                    long long count) {
    if (!dst || dst->tag != Z) {
        tj_compiler_packed_error();
        return 0;
    }
    if (src && src->tag == A) {
        TJPackedGuard guard = tj_packed_guard(dst, src, 0);
        TJ_PACK_PROFILE(TJ_PACK_COPY, (guard.a != NULL) + (guard.b != NULL));
        int ok = tj_compiler_packed_valid(dst) && start >= 0 && count >= 0 && start <= src->x.a.n &&
                 count <= src->x.a.n - start;
        for (long long i = 0; ok && i < count; ++i) {
            V scratch = {0};
            ok = tj_compiler_packed_value(tj_array_view(&src->x.a, (int)(start + i), &scratch));
        }
        long long result = UINT32_MAX;
        int failed = 0;
        if (ok && !count)
            result = 0;
        else if (ok) {
            size_t n = dst->x.bytes.n;
            if (n > TJ_BYTEARRAY_LIMIT || (uint64_t)count > (TJ_BYTEARRAY_LIMIT - n) / 4 ||
                !tj_buffer_reserve(dst, n + (size_t)count * 4))
                failed = 1;
            else {
                for (long long i = 0; i < count; ++i) {
                    V scratch = {0};
                    V *item = tj_array_view(&src->x.a, (int)(start + i), &scratch);
                    tj_compiler_packed_store(dst->x.bytes.p + n + 4 * (size_t)i,
                                             (uint32_t)item->x.i);
                }
                dst->x.bytes.n = n + 4 * (size_t)count;
                result = (long long)(n / 4);
            }
        }
        tj_packed_unguard(guard);
        if (failed) {
            tj_compiler_packed_error();
            return 0;
        }
        return result;
    }
    if (!tj_is_binary(src))
        return UINT32_MAX;
    TJPackedGuard guard = tj_packed_guard(dst, src, 0);
    TJ_PACK_PROFILE(TJ_PACK_COPY, (guard.a != NULL) + (guard.b != NULL));
    int ok = tj_compiler_packed_valid(dst) && tj_compiler_packed_valid(src) && start >= 0 &&
             count >= 0 && (uint64_t)start <= src->x.bytes.n / 4 &&
             (uint64_t)count <= src->x.bytes.n / 4 - (uint64_t)start;
    long long result = UINT32_MAX;
    int failed = 0;
    if (ok && count == 0)
        result = 0;
    else if (ok) {
        size_t n = dst->x.bytes.n, bytes = (size_t)count * 4;
        if (n > TJ_BYTEARRAY_LIMIT || bytes > TJ_BYTEARRAY_LIMIT - n ||
            !tj_buffer_reserve(dst, n + bytes))
            failed = 1;
        else {
            memmove(dst->x.bytes.p + n, src->x.bytes.p + (size_t)start * 4, bytes);
            dst->x.bytes.n = n + bytes;
            result = (long long)(n / 4);
        }
    }
    tj_packed_unguard(guard);
    if (failed) {
        tj_compiler_packed_error();
        return 0;
    }
    return result;
}
V *tj_compiler_packed_copy(V *dst, V *src, V *start, V *count) {
    if (!start || !count || start->tag != I || count->tag != I)
        return tj_compiler_packed_error();
    return tj_int(tj_compiler_packed_copy_raw(dst, src, start->x.i, count->x.i));
}
TJ_LTO_INLINE long long tj_compiler_packed_row_field_raw(V *x, long long row, long long field) {
    if (tj_is_binary(x) && !tj_parallel_trace_enabled &&
        (x->tag == Y || !tj_parallel_mode || tj_object_private(x))) {
        TJ_PACK_PROFILE(TJ_PACK_FIELD, 0);
        if (x->x.bytes.n % 28 || row < 0 || (uint64_t)row >= x->x.bytes.n / 28 || field < 0 ||
            field >= 7) {
            tj_compiler_packed_error();
            return 0;
        }
        uint32_t w = tj_compiler_packed_load(x->x.bytes.p + (size_t)row * 28 + (size_t)field * 4);
        return (field == 0 || field == 2) && w > INT32_MAX ? (long long)w - 4294967296LL
                                                           : (long long)w;
    }
    TJPackedGuard guard = tj_packed_guard(x, NULL, 1);
    TJ_PACK_PROFILE(TJ_PACK_FIELD, (guard.a != NULL) + (guard.b != NULL));
    int ok = tj_compiler_packed_valid(x) && x->x.bytes.n % 28 == 0 && row >= 0 &&
             (uint64_t)row < x->x.bytes.n / 28 && field >= 0 && field < 7;
    uint32_t w =
        ok ? tj_compiler_packed_load(x->x.bytes.p + (size_t)row * 28 + (size_t)field * 4) : 0;
    tj_packed_unguard(guard);
    if (!ok) {
        tj_compiler_packed_error();
        return 0;
    }
    return (field == 0 || field == 2) && w > INT32_MAX ? (long long)w - 4294967296LL : (long long)w;
}
V *tj_compiler_packed_row_field(V *x, V *row, V *field) {
    if (!row || !field || row->tag != I || field->tag != I)
        return tj_compiler_packed_error();
    return tj_int(tj_compiler_packed_row_field_raw(x, row->x.i, field->x.i));
}
TJ_LTO_INLINE long long tj_compiler_packed_operand_raw(V *rows, V *words, long long row,
                                                       long long index, long long field) {
    if (!tj_is_binary(rows) || !tj_is_binary(words)) {
        tj_compiler_packed_error();
        return 0;
    }
    TJPackedGuard guard = {0};
    if (tj_parallel_trace_enabled ||
        (tj_parallel_mode && ((rows->tag != Y && !tj_object_private(rows)) ||
                              (words->tag != Y && !tj_object_private(words)))))
        guard = tj_packed_guard(rows, words, 1);
    TJ_PACK_PROFILE(TJ_PACK_OPERAND, (guard.a != NULL) + (guard.b != NULL));
    int ok = tj_compiler_packed_valid(rows) && tj_compiler_packed_valid(words) &&
             rows->x.bytes.n % 28 == 0 && row >= 0 && (uint64_t)row < rows->x.bytes.n / 28 &&
             (field == 3 || field == 5);
    uint32_t result = UINT32_MAX;
    if (ok) {
        const unsigned char *p = rows->x.bytes.p + (size_t)row * 28 + (size_t)field * 4;
        uint32_t start = tj_compiler_packed_load(p), count = tj_compiler_packed_load(p + 4);
        if (index >= 0 && (uint64_t)index < count) {
            uint64_t at = (uint64_t)start + (uint64_t)index;
            ok = at < words->x.bytes.n / 4;
            if (ok)
                result = tj_compiler_packed_load(words->x.bytes.p + (size_t)at * 4);
        }
    }
    tj_packed_unguard(guard);
    if (!ok) {
        tj_compiler_packed_error();
        return 0;
    }
    return result;
}
V *tj_compiler_packed_operand(V *rows, V *words, V *row, V *index, V *field) {
    if (!row || !index || !field || row->tag != I || index->tag != I || field->tag != I)
        return tj_compiler_packed_error();
    return tj_int(tj_compiler_packed_operand_raw(rows, words, row->x.i, index->x.i, field->x.i));
}
/* Read a logical subspan in one native operation. Return the reserved
 * invalid-ID sentinel for a missing element or malformed span. */
TJ_LTO_INLINE long long tj_compiler_packed_span_get_raw(V *words, long long start, long long count,
                                                        long long index) {
    if (!tj_is_binary(words) || start < 0 || count < 0 || index < 0 || index >= count) {
        TJ_PACK_PROFILE(TJ_PACK_SPAN, 0);
        return UINT32_MAX;
    }
    TJPackedGuard guard = {0};
    if (tj_parallel_trace_enabled ||
        (tj_parallel_mode && words->tag != Y && !tj_object_private(words)))
        guard = tj_packed_guard(words, NULL, 1);
    TJ_PACK_PROFILE(TJ_PACK_SPAN, (guard.a != NULL) + (guard.b != NULL));
    size_t n = words->x.bytes.n / 4;
    uint32_t result = UINT32_MAX;
    if (tj_compiler_packed_valid(words) && (uint64_t)start <= n &&
        (uint64_t)count <= n - (uint64_t)start)
        result = tj_compiler_packed_load(words->x.bytes.p + ((size_t)start + (size_t)index) * 4);
    tj_packed_unguard(guard);
    return result;
}
V *tj_compiler_packed_span_get(V *words, V *start, V *count, V *index) {
    if (!start || !count || !index || start->tag != I || count->tag != I || index->tag != I)
        return tj_compiler_packed_error();
    return tj_int(tj_compiler_packed_span_get_raw(words, start->x.i, count->x.i, index->x.i));
}
/* Transactional numeric operand remapping. Map entries are ID+1, with
 * zero reserved for missing. Private destination and map are mandatory
 * during parallel execution; the source may be shared and read-guarded. */
TJ_LTO_INLINE long long tj_compiler_packed_remap_raw(V *dst, V *src, V *map, long long start,
                                                     long long count) {
    if (!dst || dst->tag != Z || !tj_is_binary(src) || !tj_is_binary(map) || map == dst ||
        start < 0 || count < 0 ||
        (tj_parallel_mode &&
         (!tj_object_private(dst) || (map->tag != Y && !tj_object_private(map))))) {
        TJ_PACK_PROFILE(TJ_PACK_REMAP, 0);
        return UINT32_MAX;
    }
    TJPackedGuard guard = tj_packed_guard(src, NULL, 1);
    TJ_PACK_PROFILE(TJ_PACK_REMAP, (guard.a != NULL) + (guard.b != NULL));
    size_t n = dst->x.bytes.n, sn = src->x.bytes.n / 4, mn = map->x.bytes.n / 4;
    int ok = tj_compiler_packed_valid(dst) && tj_compiler_packed_valid(src) &&
             tj_compiler_packed_valid(map) && (uint64_t)start <= sn &&
             (uint64_t)count <= sn - (uint64_t)start && n <= TJ_BYTEARRAY_LIMIT &&
             (uint64_t)count <= (TJ_BYTEARRAY_LIMIT - n) / 4;
    for (size_t i = 0; ok && i < (size_t)count; i++) {
        uint32_t id = tj_compiler_packed_load(src->x.bytes.p + ((size_t)start + i) * 4);
        ok = id < mn && tj_compiler_packed_load(map->x.bytes.p + (size_t)id * 4) != 0;
    }
    long long result = UINT32_MAX;
    if (ok && (!count || tj_buffer_reserve(dst, n + (size_t)count * 4))) {
        for (size_t i = 0; i < (size_t)count; i++) {
            uint32_t id = tj_compiler_packed_load(src->x.bytes.p + ((size_t)start + i) * 4);
            uint32_t v = tj_compiler_packed_load(map->x.bytes.p + (size_t)id * 4);
            tj_compiler_packed_store(dst->x.bytes.p + n + i * 4, v - 1);
        }
        dst->x.bytes.n = n + (size_t)count * 4;
        result = (long long)(n / 4);
    }
    tj_packed_unguard(guard);
    return result;
}
V *tj_compiler_packed_remap(V *dst, V *src, V *map, V *start, V *count) {
    if (!start || !count || start->tag != I || count->tag != I)
        return tj_compiler_packed_error();
    return tj_int(tj_compiler_packed_remap_raw(dst, src, map, start->x.i, count->x.i));
}
/* Build definition locations for one whole block in a dense private table.
 * Each ID has two words: block+2, position+1 (zero is undefined).
 * 0 = success; 1 = malformed or duplicate definition (discard index);
 * 2 = destination not privately owned (no writes, use checked fallback). */
TJ_LTO_INLINE long long tj_compiler_packed_index_block_raw(V *rows, V *handles, V *locations,
                                                           long long block) {
    if (!locations || locations->tag != Z || locations == rows || locations == handles ||
        (tj_parallel_mode && !tj_object_private(locations))) {
        TJ_PACK_PROFILE(TJ_PACK_INDEX_BLOCK, 0);
        return 2;
    }
    TJPackedGuard guard = tj_packed_guard(rows, handles, 1);
    TJ_PACK_PROFILE(TJ_PACK_INDEX_BLOCK, (guard.a != NULL) + (guard.b != NULL));
    int status = 0;
    if (block < 0 || (uint64_t)block > UINT32_MAX - 2 || !tj_compiler_packed_valid(rows) ||
        !tj_compiler_packed_valid(handles) || !tj_compiler_packed_valid(locations) ||
        rows->x.bytes.n % 28 || locations->x.bytes.n % 8)
        status = 1;
    else {
        size_t n = rows->x.bytes.n / 28, defs = locations->x.bytes.n / 8;
        for (size_t i = 0; i < handles->x.bytes.n / 4; i++) {
            uint32_t row = tj_compiler_packed_load(handles->x.bytes.p + i * 4);
            if (row >= n) {
                status = 1;
                break;
            }
            uint32_t id = tj_compiler_packed_load(rows->x.bytes.p + (size_t)row * 28);
            if (id > INT32_MAX || id >= defs) {
                status = 1;
                break;
            }
            unsigned char *p = locations->x.bytes.p + (size_t)id * 8;
            if (tj_compiler_packed_load(p)) {
                status = 1;
                break;
            }
            tj_compiler_packed_store(p, (uint32_t)block + 2);
            tj_compiler_packed_store(p + 4, (uint32_t)i + 1);
        }
    }
    tj_packed_unguard(guard);
    return status;
}
V *tj_compiler_packed_index_block(V *rows, V *handles, V *locations, V *block) {
    if (!block || block->tag != I)
        return tj_compiler_packed_error();
    return tj_int(tj_compiler_packed_index_block_raw(rows, handles, locations, block->x.i));
}
/* Resolve a definition and its dominance using private verifier tables.
 * 0 = absent/non-dominating, UINT32_MAX = parameter, positive = row+1.
 * -1 = shared mutable table; caller must use guarded reference lookup.
 * No pointer escapes; no allocation or safepoint inside this leaf. */
TJ_LTO_INLINE long long tj_compiler_packed_def_at_raw(V *locations, V *types, V *intervals,
                                                      long long id, long long block,
                                                      long long index) {
    TJ_PACK_PROFILE(TJ_PACK_DEF_AT, 0);
    if (!tj_is_binary(locations) || !tj_is_binary(types) || !tj_is_binary(intervals))
        return 0;
    if (tj_parallel_mode && ((locations->tag != Y && !tj_object_private(locations)) ||
                             (types->tag != Y && !tj_object_private(types)) ||
                             (intervals->tag != Y && !tj_object_private(intervals))))
        return -1;
    if (!tj_compiler_packed_valid(locations) || !tj_compiler_packed_valid(types) ||
        !tj_compiler_packed_valid(intervals) || locations->x.bytes.n % 8 ||
        intervals->x.bytes.n % 8 || id < 0 || (uint64_t)id >= types->x.bytes.n / 4 ||
        (uint64_t)id >= locations->x.bytes.n / 8 || block < 0 ||
        (uint64_t)block >= intervals->x.bytes.n / 8 || index < 0)
        return 0;
    const unsigned char *loc = locations->x.bytes.p + (size_t)id * 8;
    uint32_t def = tj_compiler_packed_load(loc);
    uint32_t type = tj_compiler_packed_load(types->x.bytes.p + (size_t)id * 4);
    if (!def || !type || type == UINT32_MAX)
        return 0;
    if (def == 1)
        return UINT32_MAX;
    uint32_t db = def - 2, pos = tj_compiler_packed_load(loc + 4);
    if (db >= intervals->x.bytes.n / 8 || !pos)
        return 0;
    if (db == (uint64_t)block)
        return (uint64_t)(pos - 1) < (uint64_t)index ? type : 0;
    const unsigned char *a = intervals->x.bytes.p + (size_t)db * 8;
    const unsigned char *b = intervals->x.bytes.p + (size_t)block * 8;
    return tj_compiler_packed_load(a) <= tj_compiler_packed_load(b) &&
                   tj_compiler_packed_load(b + 4) <= tj_compiler_packed_load(a + 4)
               ? type
               : 0;
}
V *tj_compiler_packed_def_at(V *locations, V *types, V *intervals, V *id, V *block, V *index) {
    if (!id || !block || !index || id->tag != I || block->tag != I || index->tag != I)
        return tj_compiler_packed_error();
    return tj_int(tj_compiler_packed_def_at_raw(locations, types, intervals, id->x.i, block->x.i,
                                                index->x.i));
}
/* Build predecessor CSR and dominator-tree intervals in private preallocated
 * numeric storage. No GC allocation or pointer escape. Status 3 is an
 * ownership/alias fallback, 2 unreachable, 1 malformed, 0 success. */
TJ_LTO_INLINE long long tj_compiler_packed_cfg_raw(V *succ, V *offsets, V *edges, V *intervals,
                                                   V *work) {
    TJ_PACK_PROFILE(TJ_PACK_CFG, 0);
    V *all[5] = {succ, offsets, edges, intervals, work};
    for (size_t i = 0; i < 5; ++i) {
        if (!tj_is_binary(all[i]) || (i && all[i]->tag != Z))
            return 1;
        if (tj_parallel_mode && all[i]->tag != Y && !tj_object_private(all[i]))
            return 3;
        for (size_t j = 0; j < i; ++j)
            if (all[i] == all[j])
                return 3;
    }
    for (size_t i = 0; i < 5; ++i)
        if (!tj_compiler_packed_valid(all[i]))
            return 1;
    size_t n = succ->x.bytes.n / 8;
    if (succ->x.bytes.n % 8 || !n || n > TJ_BYTEARRAY_LIMIT / 28 ||
        offsets->x.bytes.n != (n + 1) * 4 || intervals->x.bytes.n != n * 8 ||
        work->x.bytes.n != n * 28 || edges->x.bytes.n / 4 > 2 * n)
        return 1;
    unsigned char *w = work->x.bytes.p, *s = succ->x.bytes.p;
    unsigned char *o = offsets->x.bytes.p, *e = edges->x.bytes.p, *d = intervals->x.bytes.p;
    size_t stack = n, post = 2 * n, next = 3 * n, rank = 4 * n, idom = 5 * n, siblings = 6 * n;
#define R23_GET(p, i) tj_compiler_packed_load((p) + (size_t)(i) * 4)
#define R23_SET(p, i, v) tj_compiler_packed_store((p) + (size_t)(i) * 4, (uint32_t)(v))
    memset(w, 0, work->x.bytes.n);
    size_t total = 0;
    for (size_t b = 0; b < n; ++b) {
        uint32_t a = R23_GET(s, 2 * b), c = R23_GET(s, 2 * b + 1);
        if (a >= n || c >= n || (c && (!a || a == c)))
            return 1;
        if (a) {
            R23_SET(w, a, R23_GET(w, a) + 1);
            ++total;
        }
        if (c) {
            R23_SET(w, c, R23_GET(w, c) + 1);
            ++total;
        }
    }
    if (total != edges->x.bytes.n / 4)
        return 1;
    size_t count = 0;
    for (size_t b = 0; b < n; ++b) {
        R23_SET(o, b, count);
        count += R23_GET(w, b);
        R23_SET(w, b, 0);
    }
    R23_SET(o, n, total);
    for (size_t b = 0; b < n; ++b)
        for (size_t j = 0; j < 2; ++j) {
            uint32_t t = R23_GET(s, 2 * b + j);
            if (t) {
                uint32_t at = R23_GET(w, t);
                R23_SET(e, R23_GET(o, t) + at, b);
                R23_SET(w, t, at + 1);
            }
        }
    memset(w, 0, n * 4);
    R23_SET(w, 0, 1);
    size_t depth = 1, pc = 0;
    while (depth) {
        uint32_t at = R23_GET(w, stack + depth - 1), j = R23_GET(w, next + at);
        uint32_t t = j < 2 ? R23_GET(s, 2 * at + j) : 0;
        if (t) {
            R23_SET(w, next + at, j + 1);
            if (!R23_GET(w, t)) {
                R23_SET(w, t, 1);
                R23_SET(w, stack + depth, t);
                ++depth;
            }
        } else {
            R23_SET(w, post + pc, at);
            ++pc;
            --depth;
        }
    }
    if (pc != n)
        return 2;
    for (size_t i = 0; i < n; ++i)
        R23_SET(w, rank + R23_GET(w, post + n - i - 1), i);
    R23_SET(w, idom, 1);
    /* Bound long native leaf work; complex graphs use the reference path. */
    size_t budget = 8000000;
    int changed = 1;
    while (changed) {
        changed = 0;
        for (size_t i = 1; i < n; ++i) {
            uint32_t node = R23_GET(w, post + n - i - 1), parent = UINT32_MAX;
            for (uint32_t pi = R23_GET(o, node); pi < R23_GET(o, node + 1); ++pi) {
                if (!budget--)
                    return 3;
                uint32_t p = R23_GET(e, pi);
                if (!R23_GET(w, idom + p))
                    continue;
                if (parent == UINT32_MAX)
                    parent = p;
                else {
                    uint32_t x = parent, y = p;
                    while (x != y) {
                        while (R23_GET(w, rank + x) > R23_GET(w, rank + y)) {
                            if (!budget--)
                                return 3;
                            x = R23_GET(w, idom + x) - 1;
                        }
                        while (R23_GET(w, rank + y) > R23_GET(w, rank + x)) {
                            if (!budget--)
                                return 3;
                            y = R23_GET(w, idom + y) - 1;
                        }
                    }
                    parent = x;
                }
            }
            uint32_t value = parent == UINT32_MAX ? 0 : parent + 1;
            if (value != R23_GET(w, idom + node)) {
                R23_SET(w, idom + node, value);
                changed = 1;
            }
        }
    }
    memset(w, 0, n * 4);
    for (size_t b = n - 1; b > 0; --b) {
        uint32_t parent = R23_GET(w, idom + b);
        if (!parent || parent > n)
            return 1;
        --parent;
        R23_SET(w, siblings + b, R23_GET(w, parent));
        R23_SET(w, parent, b + 1);
    }
    for (size_t b = 0; b < n; ++b)
        R23_SET(w, next + b, R23_GET(w, b));
    R23_SET(w, stack, 0);
    depth = 1;
    uint32_t clock = 1;
    R23_SET(d, 0, clock);
    while (depth) {
        uint32_t at = R23_GET(w, stack + depth - 1), cursor = R23_GET(w, next + at);
        if (cursor) {
            uint32_t child = cursor - 1;
            R23_SET(w, next + at, R23_GET(w, siblings + child));
            R23_SET(d, 2 * child, ++clock);
            R23_SET(w, stack + depth, child);
            ++depth;
        } else {
            R23_SET(d, 2 * at + 1, clock);
            --depth;
        }
    }
#undef R23_GET
#undef R23_SET
    return 0;
}
V *tj_compiler_packed_cfg(V *succ, V *offsets, V *edges, V *intervals, V *work) {
    return tj_int(tj_compiler_packed_cfg_raw(succ, offsets, edges, intervals, work));
}
/* Synchronous graph passes use two non-overlapping lanes per thread.
 * Outer scan/events use lane 0, nested liveness/interference use lane 1.
 * No pointers into the managed heap survive the call. */
typedef struct {
    void *data[2];
    size_t cap[2];
} TJGraphScratch;
static pthread_key_t tj_graph_key;
static pthread_once_t tj_graph_once = PTHREAD_ONCE_INIT;
static int tj_graph_ready;
static void tj_graph_destroy(void *ptr) {
    TJGraphScratch *s = ptr;
    tj_libc_free(s->data[0]);
    tj_libc_free(s->data[1]);
    tj_libc_free(s);
}
static void tj_graph_init(void) {
    tj_graph_ready = pthread_key_create(&tj_graph_key, tj_graph_destroy) == 0;
}
static void *tj_graph_buffer(unsigned lane, size_t words) {
    if (lane > 1 || words > SIZE_MAX / 4)
        return NULL;
    size_t bytes = words * 4;
    if (bytes > 1048576)
        return tj_libc_calloc(words, 4);
    pthread_once(&tj_graph_once, tj_graph_init);
    if (!tj_graph_ready)
        return NULL;
    TJGraphScratch *s = pthread_getspecific(tj_graph_key);
    if (!s) {
        s = tj_libc_calloc(1, sizeof(*s));
        if (!s || pthread_setspecific(tj_graph_key, s)) {
            tj_libc_free(s);
            return NULL;
        }
    }
    if (bytes > s->cap[lane]) {
        size_t cap = 256;
        while (cap < bytes)
            cap *= 2;
        void *p = tj_libc_realloc(s->data[lane], cap);
        if (!p)
            return NULL;
        s->data[lane] = p;
        s->cap[lane] = cap;
    }
    return memset(s->data[lane], 0, bytes);
}
static void tj_graph_release(void *ptr, size_t words) {
    if (words > 1048576 / 4)
        tj_libc_free(ptr);
}
/* Whole-function interference traversal over root/clear events. One private
 * native scratch region, no managed references, no safepoint, transactional
 * publication. Return 3 for any unsupported shape, budget or ownership. */
static long long tj_root_graph(V *events, V *offsets, V *succ, V *out) {
    V *all[] = {events, offsets, succ, out};
    for (size_t i = 0; i < 4; ++i) {
        if (!tj_is_binary(all[i]) || (i == 3 && all[i]->tag != Z) ||
            (tj_parallel_mode && all[i]->tag != Y && !tj_object_private(all[i])) ||
            !tj_compiler_packed_valid(all[i]))
            return 3;
        for (size_t j = 0; j < i; ++j)
            if (all[i] == all[j])
                return 3;
    }
    size_t b = succ->x.bytes.n / 8, e = events->x.bytes.n / 4;
    if (!b || succ->x.bytes.n % 8 || events->x.bytes.n % 4 || offsets->x.bytes.n != (b + 1) * 4 ||
        b > 65536)
        return 3;
    size_t n = 1;
    while (n <= 4096 && n * n * 4 < out->x.bytes.n)
        ++n;
    if (n < 2 || n > 4096 || n * n * 4 != out->x.bytes.n)
        return 3;
#define R24_GET(buf, i) tj_compiler_packed_load((buf)->x.bytes.p + 4 * (i))
    if (R24_GET(offsets, 0) != 0 || R24_GET(offsets, b) != e)
        return 3;
    for (size_t i = 0; i < b; ++i) {
        if (R24_GET(offsets, i) > R24_GET(offsets, i + 1) || R24_GET(offsets, i + 1) > e ||
            R24_GET(succ, 2 * i) > b || R24_GET(succ, 2 * i + 1) > b)
            return 3;
    }
    size_t words = (n * n + 31) / 32;
    uint32_t *scratch = tj_graph_buffer(1, words + 2 * n + 2 * b + 1);
    if (!scratch)
        return 3;
    uint32_t *matrix = scratch, *rootBlock = matrix + words, *rootPos = rootBlock + n,
             *seen = rootPos + n, *queue = seen + b;
    long long result = 3;
    size_t budget = 32000000;
    for (size_t i = 0; i < b; ++i)
        for (size_t j = R24_GET(offsets, i); j < R24_GET(offsets, i + 1); ++j) {
            uint32_t event = R24_GET(events, j), id = event & UINT32_C(0x7fffffff);
            if (!id || id > n)
                goto done;
            if (!(event & UINT32_C(0x80000000))) {
                if (rootBlock[id - 1])
                    goto done;
                rootBlock[id - 1] = (uint32_t)i + 1;
                rootPos[id - 1] = (uint32_t)j;
            }
        }
    for (size_t k = 0; k < n; ++k) {
        if (!rootBlock[k])
            goto done;
        size_t head = 0, tail = 1;
        queue[0] = rootBlock[k] - 1;
        while (head < tail) {
            if (!budget--)
                goto done;
            size_t block = queue[head], pos = head ? R24_GET(offsets, block) : rootPos[k] + 1;
            ++head;
            int stopped = 0;
            for (; pos < R24_GET(offsets, block + 1); ++pos) {
                if (!budget--)
                    goto done;
                uint32_t event = R24_GET(events, pos);
                size_t j = (event & UINT32_C(0x7fffffff)) - 1;
                if (j == k && (event & UINT32_C(0x80000000))) {
                    stopped = 1;
                    break;
                }
                if (j != k) {
                    size_t a = k * n + j, c = j * n + k;
                    matrix[a / 32] |= UINT32_C(1) << (a % 32);
                    matrix[c / 32] |= UINT32_C(1) << (c % 32);
                }
            }
            if (!stopped)
                for (size_t i = 0; i < 2; ++i) {
                    uint32_t target = R24_GET(succ, block * 2 + i);
                    if (target && seen[target - 1] != k + 1) {
                        seen[target - 1] = (uint32_t)k + 1;
                        queue[tail++] = target - 1;
                    }
                }
        }
    }
    for (size_t i = 0; i < n * n; ++i)
        tj_compiler_packed_store(out->x.bytes.p + 4 * i, (matrix[i / 32] >> (i % 32)) & 1);
    result = 0;
done:
    tj_graph_release(scratch, words + 2 * n + 2 * b + 1);
#undef R24_GET
    return result;
}
V *tj_compiler_packed_root_graph(V *events, V *offsets, V *succ, V *out) {
    TJ_PACK_PROFILE(TJ_PACK_ROOT_GRAPH, 0);
    return tj_int(tj_root_graph(events, offsets, succ, out));
}
/* Borrow the existing row and operand slabs for one native pass. The block
 * directory uses CSR row handles and one-based successor IDs (0 absent).
 * Mutable inputs must be worker-private. No borrowed pointer escapes. */
typedef struct {
    const unsigned char *rows, *words, *handles, *offsets, *succ;
    size_t nr, nw, nh, nb;
} TJNativeGraph;
#define GGET(p, i) tj_compiler_packed_load((p) + (size_t)(i) * 4)
static int tj_graph_view(TJNativeGraph *g, V **a, size_t count, size_t inputs) {
    for (size_t i = 0; i < count; ++i) {
        if (!tj_is_binary(a[i]) || (i >= inputs && a[i]->tag != Z) ||
            (tj_parallel_mode && a[i]->tag != Y && !tj_object_private(a[i])) ||
            !tj_compiler_packed_valid(a[i]))
            return 0;
        for (size_t j = 0; j < i; ++j)
            if (a[i] == a[j])
                return 0;
    }
    if (a[0]->x.bytes.n % 28 || a[4]->x.bytes.n % 8)
        return 0;
    *g = (TJNativeGraph){a[0]->x.bytes.p,     a[1]->x.bytes.p,     a[2]->x.bytes.p,
                         a[3]->x.bytes.p,     a[4]->x.bytes.p,     a[0]->x.bytes.n / 28,
                         a[1]->x.bytes.n / 4, a[2]->x.bytes.n / 4, a[4]->x.bytes.n / 8};
    if (!g->nb || g->nb > 65536 || g->nh > 1000000 || a[3]->x.bytes.n != (g->nb + 1) * 4 ||
        GGET(g->offsets, 0) || GGET(g->offsets, g->nb) != g->nh)
        return 0;
    for (size_t b = 0; b < g->nb; ++b) {
        uint32_t start = GGET(g->offsets, b), end = GGET(g->offsets, b + 1);
        uint32_t s = GGET(g->succ, 2 * b), t = GGET(g->succ, 2 * b + 1);
        if (start > end || end > g->nh || s > g->nb || t > g->nb || (t && (!s || s == t)))
            return 0;
        for (size_t i = start; i < end; ++i) {
            uint32_t h = GGET(g->handles, i);
            if (h >= g->nr)
                return 0;
            const unsigned char *r = g->rows + (size_t)h * 28;
            for (size_t j = 3; j <= 5; j += 2) {
                uint32_t x = GGET(r, j), n = GGET(r, j + 1);
                if (x > g->nw || n > g->nw - x)
                    return 0;
            }
        }
    }
    return 1;
}
/* Conservative root-clear liveness using a real reverse use-site CSR index.
 * A proof is issued only when no non-clear use is reachable after a clear
 * and the clearing block cannot be reentered. More complicated loop lifetime
 * proofs remain in the checked TJ verifier. The index includes terminators. */
static void tj_graph_liveness(const TJNativeGraph *g, const V *ends, size_t n, uint32_t *proof) {
    size_t total = g->nb;
    for (size_t i = 0; i < g->nh; ++i) {
        const unsigned char *r = g->rows + (size_t)GGET(g->handles, i) * 28;
        uint32_t c = GGET(r, 4);
        if (c > 2000000 - total)
            return;
        total += c;
    }
    uint32_t *region = tj_graph_buffer(1, 2 * n + 1 + 2 * g->nb + 2 * total);
    if (!region)
        return;
    uint32_t *off = region, *cursor = off + n + 1, *seen = cursor + n, *queue = seen + g->nb,
             *sites = queue + g->nb;
    for (size_t b = 0; b < g->nb; ++b) {
        for (size_t i = GGET(g->offsets, b); i < GGET(g->offsets, b + 1); ++i) {
            const unsigned char *r = g->rows + (size_t)GGET(g->handles, i) * 28;
            if (GGET(r, 1) == 21)
                continue;
            for (size_t j = 0; j < GGET(r, 4); ++j)
                ++off[GGET(g->words, GGET(r, 3) + j) + 1];
        }
        uint32_t end = GGET(ends->x.bytes.p, b);
        if (end != UINT32_MAX) {
            if (end >= n)
                goto done;
            ++off[end + 1];
        }
    }
    for (size_t i = 0; i < n; ++i) {
        off[i + 1] += off[i];
        cursor[i] = off[i];
    }
    for (size_t b = 0; b < g->nb; ++b) {
        size_t start = GGET(g->offsets, b), finish = GGET(g->offsets, b + 1);
        for (size_t i = start; i < finish; ++i) {
            const unsigned char *r = g->rows + (size_t)GGET(g->handles, i) * 28;
            if (GGET(r, 1) == 21)
                continue;
            for (size_t j = 0; j < GGET(r, 4); ++j) {
                uint32_t id = GGET(g->words, GGET(r, 3) + j), at = cursor[id]++;
                sites[2 * at] = (uint32_t)b;
                sites[2 * at + 1] = (uint32_t)(i - start);
            }
        }
        uint32_t end = GGET(ends->x.bytes.p, b);
        if (end != UINT32_MAX) {
            uint32_t at = cursor[end]++;
            sites[2 * at] = (uint32_t)b;
            sites[2 * at + 1] = (uint32_t)(finish - start);
        }
    }
    size_t budget = 8000000;
    for (size_t b = 0; b < g->nb; ++b) {
        size_t start = GGET(g->offsets, b), finish = GGET(g->offsets, b + 1);
        for (size_t i = start; i < finish; ++i) {
            const unsigned char *r = g->rows + (size_t)GGET(g->handles, i) * 28;
            if (GGET(r, 1) != 21 || GGET(r, 4) != 1)
                continue;
            uint32_t id = GGET(r, 0), value = GGET(g->words, GGET(r, 3)), epoch = id + 1;
            int safe = 1;
            size_t head = 0, tail = 1;
            queue[0] = (uint32_t)b;
            seen[b] = epoch;
            while (head < tail && safe) {
                uint32_t at = queue[head++];
                for (size_t j = 0; j < 2; ++j) {
                    if (!budget--)
                        goto done;
                    uint32_t t = GGET(g->succ, 2 * at + j);
                    if (!t)
                        continue;
                    --t;
                    if (t == b) {
                        safe = 0;
                        break;
                    }
                    if (seen[t] != epoch) {
                        seen[t] = epoch;
                        queue[tail++] = t;
                    }
                }
            }
            for (size_t j = off[value]; safe && j < off[value + 1]; ++j) {
                if (!budget--)
                    goto done;
                uint32_t at = sites[2 * j], pos = sites[2 * j + 1];
                if ((at == b && pos > i - start) || (at != b && seen[at] == epoch))
                    safe = 0;
            }
            if (safe)
                proof[id] = 1;
        }
    }
done:
    tj_graph_release(region, 2 * n + 1 + 2 * g->nb + 2 * total);
}
/* Whole-function definition/use index and residual cycle check. One raw
 * scratch region, no GC allocations in the pass, commit only on success.
 * Counts exclude terminator operands. Failure requests the reference path. */
static long long tj_graph_scan(V *rows, V *words, V *handles, V *offsets, V *succ, V *locations,
                               V *uses, long long params, V *ends, V *clear) {
    V *all[] = {rows, words, handles, offsets, succ, locations, uses, ends, clear};
    TJNativeGraph g;
    if (!tj_graph_view(&g, all, 9, 5) || locations->x.bytes.n % 8 ||
        uses->x.bytes.n != locations->x.bytes.n / 2 || clear->x.bytes.n != uses->x.bytes.n ||
        ends->x.bytes.n != g.nb * 4)
        return 3;
    size_t n = uses->x.bytes.n / 4;
    if (params < 0 || (uint64_t)params > n || n > 1000000 || g.nh != n - (size_t)params)
        return 3;
    uint32_t *region = tj_graph_buffer(0, 4 * n + 3 * g.nb + 1);
    if (!region)
        return 3;
    uint32_t *defs = region, *counts = defs + 2 * n, *poll = counts + n, *degree = poll + g.nb,
             *queue = degree + g.nb, *proof = queue + g.nb;
    long long result = 3;
    size_t budget = 32000000;
    for (size_t i = 0; i < (size_t)params; ++i)
        defs[2 * i] = 1;
    for (size_t b = 0; b < g.nb; ++b) {
        size_t begin = GGET(g.offsets, b), end = GGET(g.offsets, b + 1);
        for (size_t i = begin; i < end; ++i) {
            const unsigned char *r = g.rows + (size_t)GGET(g.handles, i) * 28;
            uint32_t id = GGET(r, 0), op = GGET(r, 1), start = GGET(r, 3), count = GGET(r, 4);
            if (id >= n || defs[2 * id] || count > budget)
                goto done;
            defs[2 * id] = (uint32_t)b + 2;
            defs[2 * id + 1] = (uint32_t)(i - begin + 1);
            budget -= count;
            if (op == 16)
                poll[b] = 1;
            for (size_t k = 0; k < count; ++k) {
                uint32_t arg = GGET(g.words, start + k);
                if (arg >= n || counts[arg] == UINT32_MAX)
                    goto done;
                ++counts[arg];
            }
        }
    }
    for (size_t i = 0; i < n; ++i)
        if (!defs[2 * i])
            goto done;
    size_t remaining = 0, head = 0, tail = 0;
    for (size_t b = 0; b < g.nb; ++b)
        if (!poll[b]) {
            ++remaining;
            for (size_t j = 0; j < 2; ++j) {
                uint32_t t = GGET(g.succ, 2 * b + j);
                if (t && !poll[t - 1])
                    ++degree[t - 1];
            }
        }
    for (size_t b = 0; b < g.nb; ++b)
        if (!poll[b] && !degree[b])
            queue[tail++] = (uint32_t)b;
    while (head < tail) {
        uint32_t b = queue[head++];
        --remaining;
        for (size_t j = 0; j < 2; ++j) {
            uint32_t t = GGET(g.succ, 2 * b + j);
            if (t && !poll[t - 1] && !--degree[t - 1])
                queue[tail++] = t - 1;
        }
    }
    if (remaining)
        goto done;
    tj_graph_liveness(&g, ends, n, proof);
    for (size_t i = 0; i < n; ++i)
        tj_compiler_packed_store(clear->x.bytes.p + 4 * i, proof[i]);
    for (size_t i = 0; i < 2 * n; ++i)
        tj_compiler_packed_store(locations->x.bytes.p + 4 * i, defs[i]);
    for (size_t i = 0; i < n; ++i)
        tj_compiler_packed_store(uses->x.bytes.p + 4 * i, counts[i]);
    result = 0;
done:
    tj_graph_release(region, 4 * n + 3 * g.nb + 1);
    return result;
}
/* Materialize the exact rows and operands once, in a single allocation.
 * An empty result also represents failure; callers check the expected size. */
V *tj_compiler_packed_graph_snapshot(V *rows, V *words, V *handles) {
    V *all[] = {rows, words, handles};
    for (size_t i = 0; i < 3; ++i)
        if (!tj_compiler_packed_valid(all[i]) ||
            (tj_parallel_mode && all[i]->tag != Y && !tj_object_private(all[i])))
            return tj_bytearray(tj_int(0));
    if (rows->x.bytes.n % 28)
        return tj_bytearray(tj_int(0));
    size_t nr = rows->x.bytes.n / 28, nw = words->x.bytes.n / 4;
    size_t nh = handles->x.bytes.n / 4, total = 0;
    for (size_t i = 0; i < nh; ++i) {
        uint32_t h = GGET(handles->x.bytes.p, i);
        if (h >= nr)
            return tj_bytearray(tj_int(0));
        const unsigned char *r = rows->x.bytes.p + (size_t)h * 28;
        uint32_t start = GGET(r, 3), count = GGET(r, 4);
        if (start > nw || count > nw - start || total > TJ_BYTEARRAY_LIMIT / 4 - 7 ||
            count > TJ_BYTEARRAY_LIMIT / 4 - total - 7)
            return tj_bytearray(tj_int(0));
        total += 7 + count;
    }
    V *out = tj_bytearray(tj_int((long long)total * 4));
    size_t pos = 0;
    for (size_t i = 0; i < nh; ++i) {
        const unsigned char *r = rows->x.bytes.p + (size_t)GGET(handles->x.bytes.p, i) * 28;
        uint32_t start = GGET(r, 3), count = GGET(r, 4);
        memcpy(out->x.bytes.p + pos, r, 28);
        pos += 28;
        if (count)
            memcpy(out->x.bytes.p + pos, words->x.bytes.p + (size_t)start * 4, (size_t)count * 4);
        pos += (size_t)count * 4;
    }
    return out;
}
/* Compare one block against the exact snapshot used by the cached index.
 * All inputs are borrowed for this call. A mismatch or malformed input
 * returns -1; the caller must rebuild the index. */
V *tj_compiler_packed_graph_matches(V *rows, V *words, V *block, V *handles, V *offset, V *snapshot,
                                    V *position) {
    V *all[] = {rows, words, block, handles, snapshot};
    for (size_t i = 0; i < 5; ++i)
        if (!tj_compiler_packed_valid(all[i]) ||
            (tj_parallel_mode && all[i]->tag != Y && !tj_object_private(all[i])))
            return tj_int(-1);
    if (!offset || offset->tag != I || offset->x.i < 0 || !position || position->tag != I ||
        position->x.i < 0 || rows->x.bytes.n % 28)
        return tj_int(-1);
    size_t first = (size_t)offset->x.i, pos = (size_t)position->x.i;
    size_t nh = handles->x.bytes.n / 4, nb = block->x.bytes.n / 4;
    size_t ns = snapshot->x.bytes.n / 4, nw = words->x.bytes.n / 4;
    if (first > nh || nb > nh - first || pos > ns)
        return tj_int(-1);
    for (size_t i = 0; i < nb; ++i) {
        uint32_t row = GGET(block->x.bytes.p, i);
        if (row != GGET(handles->x.bytes.p, first + i) || row >= rows->x.bytes.n / 28 ||
            ns - pos < 7)
            return tj_int(-1);
        const unsigned char *r = rows->x.bytes.p + (size_t)row * 28;
        if (memcmp(r, snapshot->x.bytes.p + pos * 4, 28))
            return tj_int(-1);
        pos += 7;
        uint32_t start = GGET(r, 3), count = GGET(r, 4);
        if (start > nw || count > nw - start || count > ns - pos)
            return tj_int(-1);
        if (count && memcmp(words->x.bytes.p + (size_t)start * 4, snapshot->x.bytes.p + pos * 4,
                            (size_t)count * 4))
            return tj_int(-1);
        pos += count;
    }
    return tj_int((long long)pos);
}
V *tj_compiler_packed_graph_scan(V *rows, V *words, V *handles, V *offsets, V *succ, V *locations,
                                 V *uses, V *params, V *ends, V *clear) {
    TJ_PACK_PROFILE(TJ_PACK_GRAPH_SCAN, 0);
    if (!params || params->tag != I)
        return tj_int(3);
    return tj_int(tj_graph_scan(rows, words, handles, offsets, succ, locations, uses, params->x.i,
                                ends, clear));
}
/* Extract root events directly from the same row slabs into a private raw
 * region. The existing verified root-analysis algorithm consumes the view
 * synchronously; no managed event builder or pointer escape. */
static long long tj_graph_roots(V *rows, V *words, V *handles, V *offsets, V *succ, V *index,
                                V *out) {
    V *all[] = {rows, words, handles, offsets, succ, index, out};
    TJNativeGraph g;
    if (!tj_graph_view(&g, all, 7, 6))
        return 3;
    size_t ids = index->x.bytes.n / 4, count = 0;
    unsigned char *region = tj_graph_buffer(0, g.nh + g.nb + 1);
    if (!region)
        return 3;
    unsigned char *events = region, *bounds = region + 4 * g.nh;
    long long result = 3;
    for (size_t b = 0; b < g.nb; ++b) {
        tj_compiler_packed_store(bounds + 4 * b, (uint32_t)count);
        for (size_t i = GGET(g.offsets, b); i < GGET(g.offsets, b + 1); ++i) {
            const unsigned char *r = g.rows + (size_t)GGET(g.handles, i) * 28;
            uint32_t op = GGET(r, 1);
            if (op != 20 && op != 21)
                continue;
            if (GGET(r, 4) != 1)
                goto done;
            uint32_t value = GGET(g.words, GGET(r, 3));
            if (value >= ids)
                goto done;
            uint32_t id = GGET(index->x.bytes.p, value);
            if (id > 4096)
                goto done;
            if (id)
                tj_compiler_packed_store(events + 4 * count++,
                                         id | (op == 21 ? UINT32_C(0x80000000) : 0));
        }
    }
    tj_compiler_packed_store(bounds + 4 * g.nb, (uint32_t)count);
    V ev = {0}, off = {0};
    ev.tag = off.tag = Y;
    ev.x.bytes = (Bytes){events, count * 4, count * 4};
    off.x.bytes = (Bytes){bounds, (g.nb + 1) * 4, (g.nb + 1) * 4};
    result = tj_root_graph(&ev, &off, succ, out);
done:
    tj_graph_release(region, g.nh + g.nb + 1);
    return result;
}
V *tj_compiler_packed_graph_roots(V *rows, V *words, V *handles, V *offsets, V *succ, V *index,
                                  V *out) {
    TJ_PACK_PROFILE(TJ_PACK_GRAPH_ROOTS, 0);
    return tj_int(tj_graph_roots(rows, words, handles, offsets, succ, index, out));
}
#undef GGET
/* Explicit retirement of a private compiler numeric buffer. All aliases to
 * the bytearray observe an empty buffer; frozen copies own separate data.
 * Keep small backing blocks for reuse, release oversized blocks through the
 * collector's existing unregister path. Inline storage belongs to the value. */
V *tj_compiler_packed_retire(V *x, V *keep) {
    if (!x || x->tag != Z || !tj_buffer_size(keep))
        return tj_compiler_packed_error();
    TJPackedGuard guard = tj_packed_guard(x, NULL, 0);
    TJ_PACK_PROFILE(TJ_PACK_RETIRE, (guard.a != NULL) + (guard.b != NULL));
    int ok = tj_compiler_packed_valid(x);
    if (ok) {
        x->x.bytes.n = 0;
        if (x->x.bytes.cap > (size_t)keep->x.i && x->x.bytes.p &&
            !tj_vector_is_inline(x, x->x.bytes.p)) {
            unsigned char *old = x->x.bytes.p;
            x->x.bytes.p = NULL;
            x->x.bytes.cap = 0;
            tj_heap_free(old);
        }
    }
    tj_packed_unguard(guard);
    return ok ? tj_bool(1) : tj_compiler_packed_error();
}
/* Immutable packed compiler IDs contain no managed edges: place the data
 * behind the value in one atomic allocation, like compact strings. The
 * interior pointer stays valid for the lifetime of this nonmoving object. */
static V *tj_compiler_packed_inline(size_t n) {
    if (n > SIZE_MAX - sizeof(V))
        return NULL;
    V *v = tj_heap_atomic(sizeof(V) + n);
    if (!v)
        return NULL;
    v->tag = Y;
    atomic_init(&v->text_chars, UINT32_MAX);
    v->text_len = 0;
    v->x.bytes = (Bytes){(unsigned char *)(v + 1), n, n};
    ((TJHeap *)v - 1)->h.layout = tj_value_layouts[Y];
    return v;
}
V *tj_compiler_packed_seal(V *x) {
    int lock = tj_parallel_mode && x && (x->tag == Z || x->tag == A) && !tj_compiler_sealed(x);
    TJ_PACK_PROFILE(TJ_PACK_SEAL, lock && !tj_compiler_final_read_region && !tj_object_private(x));
    if (lock)
        tj_object_read_enter(x);
    V *out;
    /* Compiler-owned list builders can be converted directly to immutable
     * packed IDs without an intermediate managed bytearray or boxed loop. */
    if (x && x->tag == A) {
        int count = x->x.a.n;
        int ok = count >= 0 && (size_t)count <= TJ_BYTEARRAY_LIMIT / 4;
        for (int i = 0; ok && i < count; i++) {
            V scalar = {0};
            ok = tj_compiler_packed_value(tj_array_view(&x->x.a, i, &scalar));
        }
        if (!ok)
            out = tj_compiler_packed_error();
        else {
            size_t n = (size_t)count * 4;
            if (tj_compact_values) {
                out = tj_compiler_packed_inline(n);
                if (!out)
                    out = tj_compiler_packed_error();
                else
                    for (int i = 0; i < count; i++)
                        tj_compiler_packed_store(
                            out->x.bytes.p + (size_t)i * 4,
                            (uint32_t)(x->x.a.kind == I ? x->x.a.ints[i] : x->x.a.a[i]->x.i));
            } else {
                unsigned char *p = tj_heap_atomic(n ? n : 1);
                if (!p)
                    out = tj_compiler_packed_error();
                else {
                    for (int i = 0; i < count; i++)
                        tj_compiler_packed_store(
                            p + (size_t)i * 4,
                            (uint32_t)(x->x.a.kind == I ? x->x.a.ints[i] : x->x.a.a[i]->x.i));
                    out = tj_bytes_owned(p, n);
                }
            }
        }
    } else if (!tj_compiler_packed_valid(x))
        out = tj_compiler_packed_error();
    else if (x->tag == Y || !tj_compact_values)
        out = tj_buffer_freeze(x);
    else {
        size_t n = x->x.bytes.n;
        out = tj_compiler_packed_inline(n);
        if (!out)
            out = tj_compiler_packed_error();
        else if (n)
            memcpy(out->x.bytes.p, x->x.bytes.p, n);
    }
    if (lock)
        tj_object_read_leave(x);
    return out;
}
/* Destructive freeze: transfer external atomic storage to a traced bytes
 * value. Source aliases see an empty builder; inline storage must be copied.
 * A published mutable source may not be detached. */
V *tj_compiler_packed_take(V *x) {
    TJ_PACK_PROFILE(TJ_PACK_TAKE, 0);
    if (!tj_is_binary(x))
        return tj_compiler_packed_error();
    if (x->tag == Y)
        return tj_compiler_packed_valid(x) ? x : tj_compiler_packed_error();
    if ((tj_parallel_mode && !tj_object_private(x)) || !tj_compiler_packed_valid(x))
        return tj_compiler_packed_error();
    void *roots[2] = {x, NULL};
    TJGCFrame frame;
    tj_gc_enter(&frame, roots, 2);
    V *out;
    if (!x->x.bytes.n || tj_vector_is_inline(x, x->x.bytes.p)) {
        out = tj_compiler_packed_seal(x);
        if (out && out->tag == Y)
            x->x.bytes.n = 0;
    } else {
        out = make(Y);
        roots[1] = out;
        tj_gc_remember_store(out);
        out->x.bytes = x->x.bytes;
        x->x.bytes = (Bytes){NULL, 0, 0};
    }
    tj_gc_leave(&frame);
    return out;
}
/* One guarded traversal of a complete block. Caller keeps the operand
 * length stable. Semantic dominance/type/root checks remain separate.
 * 0=valid, 1=invalid row, 2=invalid span. */
TJ_LTO_INLINE long long tj_compiler_packed_validate_rows_raw(V *rows, V *handles,
                                                             long long word_count) {
    if (word_count < 0 || (uint64_t)word_count > TJ_BYTEARRAY_LIMIT / 4) {
        TJ_PACK_PROFILE(TJ_PACK_VALIDATE, 0);
        tj_compiler_packed_error();
        return 2;
    }
    TJPackedGuard guard = tj_packed_guard(rows, handles, 1);
    TJ_PACK_PROFILE(TJ_PACK_VALIDATE, (guard.a != NULL) + (guard.b != NULL));
    int status = 0;
    if (!tj_compiler_packed_valid(rows) || !tj_compiler_packed_valid(handles) ||
        rows->x.bytes.n % 28)
        status = 1;
    else {
        size_t n = rows->x.bytes.n / 28, words = (size_t)word_count;
        for (size_t i = 0; i < handles->x.bytes.n; i += 4) {
            uint32_t row = tj_compiler_packed_load(handles->x.bytes.p + i);
            if (row >= n) {
                status = 1;
                break;
            }
            const unsigned char *p = rows->x.bytes.p + (size_t)row * 28;
            size_t a = tj_compiler_packed_load(p + 12), ac = tj_compiler_packed_load(p + 16);
            size_t b = tj_compiler_packed_load(p + 20), bc = tj_compiler_packed_load(p + 24);
            if (a > words || ac > words - a || b > words || bc > words - b) {
                status = 2;
                break;
            }
        }
    }
    tj_packed_unguard(guard);
    return status;
}
V *tj_compiler_packed_validate_rows(V *rows, V *handles, V *word_count) {
    if (!word_count || word_count->tag != I)
        return tj_compiler_packed_error();
    return tj_int(tj_compiler_packed_validate_rows_raw(rows, handles, word_count->x.i));
}
V *tj_buffer_clear(V *x) {
    if (!x || x->tag != Z)
        return tj_buffer_error();
    x->x.bytes.n = 0;
    return tj_bool(1);
}
V *tj_bytes_fromhex(V *x) {
    if (tj_text_has_nul(x))
        return tj_throw(tj_string("embedded NUL in external text argument"));
    if (x->tag != S)
        return tj_throw(tj_string("bytes.fromhex expects string"));
    size_t n = 0;
    unsigned char *p = tj_unhex(x->x.s, &n);
    if (!p)
        return tj_throw(tj_string("invalid hexadecimal"));
    return tj_bytes_owned(p, n);
}
V *tj_bytes_hex(V *x) {
    if (!tj_is_binary(x))
        return tj_throw(tj_string("expected bytes"));
    char *h = tj_tohex(x->x.bytes.p, x->x.bytes.n);
    if (!h)
        return tj_throw(tj_string("bytes allocation failed"));
    return tj_string_owned(h, x->x.bytes.n * 2);
}
/* Bytearray operations and ordered pair copies use exact object locks. */
V *tj_parallel_buffer_freeze(V *a) {
    if (!tj_parallel_mode || tj_immutable_value(a))
        return tj_buffer_freeze(a);
    tj_object_read_enter(a);
    V *value = tj_buffer_freeze(a);
    tj_object_read_leave(a);
    return value;
}
V *tj_parallel_buffer_length(V *a) {
    if (!a || a->tag != Z)
        return tj_buffer_error();
    return tj_int(tj_len_raw(a));
}
V *tj_parallel_buffer_reserve_op(V *a, V *b) {
    if (!tj_parallel_mode)
        return tj_buffer_reserve_op(a, b);
    tj_object_enter(a);
    V *value = tj_buffer_reserve_op(a, b);
    tj_object_leave(a);
    return value;
}
V *tj_parallel_buffer_append(V *a, V *b) {
    if (!tj_parallel_mode)
        return tj_buffer_append(a, b);
    tj_object_enter(a);
    V *value = tj_buffer_append(a, b);
    tj_object_leave(a);
    return value;
}
V *tj_parallel_buffer_extend(V *a, V *b) {
    if (!tj_parallel_mode)
        return tj_buffer_extend(a, b);
    /* Immutable bytes cannot be mutated by another task. Only the
     * destination needs protection; private destinations take no lock. */
    if (b && b->tag == Y) {
        tj_object_enter(a);
        V *value = tj_buffer_extend(a, b);
        tj_object_leave(a);
        return value;
    }
    tj_object_pair_enter(a, b);
    V *value = tj_buffer_extend(a, b);
    tj_object_pair_leave(a, b);
    return value;
}
V *tj_parallel_buffer_writeAt(V *a, V *b, V *c) {
    if (!tj_parallel_mode)
        return tj_buffer_writeAt(a, b, c);
    if (c && c->tag == Y) {
        tj_object_enter(a);
        V *value = tj_buffer_writeAt(a, b, c);
        tj_object_leave(a);
        return value;
    }
    tj_object_pair_enter(a, c);
    V *value = tj_buffer_writeAt(a, b, c);
    tj_object_pair_leave(a, c);
    return value;
}
V *tj_parallel_buffer_readAt(V *a, V *b, V *c) {
    if (!tj_parallel_mode || tj_immutable_value(a))
        return tj_buffer_readAt(a, b, c);
    tj_object_read_enter(a);
    V *value = tj_buffer_readAt(a, b, c);
    tj_object_read_leave(a);
    return value;
}
V *tj_parallel_buffer_consume(V *a, V *b) {
    if (!tj_parallel_mode)
        return tj_buffer_consume(a, b);
    tj_object_enter(a);
    V *value = tj_buffer_consume(a, b);
    tj_object_leave(a);
    return value;
}
V *tj_parallel_buffer_clear(V *a) {
    if (!tj_parallel_mode)
        return tj_buffer_clear(a);
    tj_object_enter(a);
    V *value = tj_buffer_clear(a);
    tj_object_leave(a);
    return value;
}
/* The boxed API remains the dynamic boundary. These scalar operands are
 * borrowed by the validated buffer helpers and are never retained or rooted. */
long long tj_buffer_length_raw(V *a) {
    if (!a || a->tag != Z) {
        tj_buffer_error();
        return 0;
    }
    return tj_len_raw(a);
}
V *tj_buffer_reserve_raw(V *a, long long n) {
    V v = {.tag = I, .x.i = n};
    return tj_parallel_buffer_reserve_op(a, &v);
}
V *tj_buffer_append_raw(V *a, long long n) {
    V v = {.tag = I, .x.i = n};
    return tj_parallel_buffer_append(a, &v);
}
V *tj_buffer_consume_raw(V *a, long long n) {
    V v = {.tag = I, .x.i = n};
    return tj_parallel_buffer_consume(a, &v);
}
V *tj_buffer_read_at_raw(V *a, long long off, long long n) {
    V o = {.tag = I, .x.i = off}, v = {.tag = I, .x.i = n};
    return tj_parallel_buffer_readAt(a, &o, &v);
}
V *tj_buffer_write_at_raw(V *a, long long off, V *value) {
    V o = {.tag = I, .x.i = off};
    return tj_parallel_buffer_writeAt(a, &o, value);
}
V *tj_parallel_bytes_hex(V *a) {
    if (!tj_parallel_mode || tj_immutable_value(a))
        return tj_bytes_hex(a);
    tj_object_read_enter(a);
    V *value = tj_bytes_hex(a);
    tj_object_read_leave(a);
    return value;
}
V *tj_parallel_join_strings(V *a, V *b) {
    if (!tj_parallel_mode || tj_immutable_value(a))
        return tj_join_strings(a, b);
    tj_object_read_enter(a);
    V *value = tj_join_strings(a, b);
    tj_object_read_leave(a);
    return value;
}
/* Immutable UTF-8 storage: no copied buffer or boxed integer on the raw path. */
TJ_LTO_INLINE long long tj_compiler_string_byte_len_raw(V *x) {
    if (!x || x->tag != S) {
        tj_throw(tj_string("expected string"));
        return 0;
    }
    return (long long)x->text_len;
}
TJ_LTO_INLINE long long tj_compiler_string_byte_at_raw(V *x, long long i) {
    if (!x || x->tag != S || i < 0 || (uint64_t)i >= x->text_len) {
        tj_throw(tj_string("string byte index out of range"));
        return 0;
    }
    return (unsigned char)x->x.s[i];
}
V *tj_compiler_string_byte_len(V *x) {
    return tj_int(tj_compiler_string_byte_len_raw(x));
}
V *tj_compiler_string_byte_at(V *x, V *i) {
    if (!i || i->tag != I)
        return tj_throw(tj_string("string byte index out of range"));
    return tj_int(tj_compiler_string_byte_at_raw(x, i->x.i));
}
V *tj_bytes_encode(V *x) {
    if (x->tag != S)
        return tj_throw(tj_string("expected string"));
    return tj_bytes_copy((unsigned char *)x->x.s, x->text_len);
}
V *tj_bytes_slice(V *x, V *start, V *count) {
    if (x->tag != Y || start->tag != I || count->tag != I || start->x.i < 0 || count->x.i < 0 ||
        (uint64_t)start->x.i > x->x.bytes.n ||
        (uint64_t)count->x.i > x->x.bytes.n - (size_t)start->x.i)
        return tj_throw(tj_string("bytes slice out of range"));
    return tj_bytes_copy(x->x.bytes.p + start->x.i, count->x.i);
}
static int tj_binary_pair(V *x, V *y) {
    return x && y && x->tag == Y && y->tag == Y;
}
V *tj_bytes_find(V *x, V *y) {
    if (!tj_binary_pair(x, y))
        return tj_throw(tj_string("expected bytes"));
    size_t n = x->x.bytes.n, m = y->x.bytes.n;
    if (m <= n)
        for (size_t i = 0; i <= n - m; i++)
            if (!memcmp(x->x.bytes.p + i, y->x.bytes.p, m))
                return tj_int(i);
    return tj_int(-1);
}
V *tj_bytes_startswith(V *x, V *y) {
    if (!tj_binary_pair(x, y))
        return tj_throw(tj_string("expected bytes"));
    return tj_bool(y->x.bytes.n <= x->x.bytes.n &&
                   !memcmp(x->x.bytes.p, y->x.bytes.p, y->x.bytes.n));
}
V *tj_bytes_endswith(V *x, V *y) {
    if (!tj_binary_pair(x, y))
        return tj_throw(tj_string("expected bytes"));
    return tj_bool(y->x.bytes.n <= x->x.bytes.n &&
                   !memcmp(x->x.bytes.p + x->x.bytes.n - y->x.bytes.n, y->x.bytes.p, y->x.bytes.n));
}
V *tj_bytes_count(V *x, V *y) {
    if (!tj_binary_pair(x, y))
        return tj_throw(tj_string("expected bytes"));
    size_t n = x->x.bytes.n, m = y->x.bytes.n, c = 0;
    if (!m)
        return tj_int(n + 1);
    if (m <= n)
        for (size_t i = 0; i <= n - m;) {
            if (!memcmp(x->x.bytes.p + i, y->x.bytes.p, m)) {
                c++;
                i += m;
            } else
                i++;
        }
    return tj_int(c);
}
V *tj_bytes_concat(V *x, V *y) {
    if (!tj_binary_pair(x, y))
        return tj_throw(tj_string("expected bytes"));
    size_t n = x->x.bytes.n, m = y->x.bytes.n;
    if (m > SIZE_MAX - n)
        return tj_throw(tj_string("bytes too large"));
    if (tj_compact_values && !tj_compiler_process) {
        V *v = tj_bytes_inline(n + m);
        if (!v)
            return tj_throw(tj_string("bytes allocation failed"));
        if (n)
            memcpy(v->x.bytes.p, x->x.bytes.p, n);
        if (m)
            memcpy(v->x.bytes.p + n, y->x.bytes.p, m);
        return v;
    }
    unsigned char *p = tj_heap_atomic(n + m ? n + m : 1);
    if (!p)
        return tj_throw(tj_string("bytes allocation failed"));
    memcpy(p, x->x.bytes.p, n);
    memcpy(p + n, y->x.bytes.p, m);
    return tj_bytes_owned(p, n + m);
}
V *tj_string_concat3(V *a, V *b, V *c) {
    if (!a || !b || !c || a->tag != S || b->tag != S || c->tag != S)
        return tj_throw(tj_string("expected string"));
    size_t n = a->text_len, m = b->text_len, k = c->text_len;
    if (n > SIZE_MAX - m - 1 || k > SIZE_MAX - n - m - 1)
        return tj_throw(tj_string("string too large"));
    size_t total = n + m + k;
    if (tj_compiler_r4_cache && total <= 64) {
        char text[64];
        memcpy(text, a->x.s, n);
        memcpy(text + n, b->x.s, m);
        memcpy(text + n + m, c->x.s, k);
        return tj_string_copy(text, total);
    }
    V *v = tj_compact_values ? tj_string_buffer(total) : NULL;
    char *p = tj_compact_values ? v->x.s : tj_heap_atomic(total + 1);
    if (!p)
        return tj_throw(tj_string("string allocation failed"));
    memcpy(p, a->x.s, n);
    memcpy(p + n, b->x.s, m);
    memcpy(p + n + m, c->x.s, k + 1);
    return tj_compact_values ? v : tj_string_owned(p, total);
}
V *tj_bytes_concat3(V *a, V *b, V *c) {
    if (!tj_binary_pair(a, b) || !tj_binary_pair(b, c))
        return tj_throw(tj_string("expected bytes"));
    size_t n = a->x.bytes.n, m = b->x.bytes.n, k = c->x.bytes.n;
    if (m > SIZE_MAX - n || k > SIZE_MAX - n - m)
        return tj_throw(tj_string("bytes too large"));
    size_t total = n + m + k;
    int compact = tj_compact_values && !tj_compiler_process;
    V *v = compact ? tj_bytes_inline(total) : NULL;
    unsigned char *p = compact ? (v ? v->x.bytes.p : NULL) : tj_heap_atomic(total ? total : 1);
    if (!p)
        return tj_throw(tj_string("bytes allocation failed"));
    if (n)
        memcpy(p, a->x.bytes.p, n);
    if (m)
        memcpy(p + n, b->x.bytes.p, m);
    if (k)
        memcpy(p + n + m, c->x.bytes.p, k);
    return compact ? v : tj_bytes_owned(p, total);
}
V *tj_bytes_slice_decode_raw(V *x, long long offset, long long count) {
    if (!x || x->tag != Y || offset < 0 || count < 0 || (uint64_t)offset > x->x.bytes.n ||
        (uint64_t)count > x->x.bytes.n - (size_t)offset)
        return tj_throw(tj_string("bytes slice out of range"));
    return tj_string_copy((const char *)x->x.bytes.p + offset, (size_t)count);
}
V *tj_bytes_decode(V *x) {
    if (x->tag != Y)
        return tj_throw(tj_string("expected bytes"));
    return tj_string_copy((const char *)x->x.bytes.p, x->x.bytes.n);
}
V *tj_read_bytes(V *x) {
    if (tj_text_has_nul(x))
        return tj_throw(tj_string("embedded NUL in external text argument"));
    if (x->tag != S)
        return tj_throw(tj_string("expected path"));
    if (tj_parallel_mode) {
        TJFileJob j = tj_file_read_snapshot(x->x.s, 0, 0, 0);
        if (j.status)
            return tj_throw(tj_string(j.status == TJ_FILE_OPEN ? "cannot open binary file"
                                      : j.status == TJ_FILE_SEEK || j.status == TJ_FILE_SIZE
                                          ? "cannot seek binary file"
                                      : j.status == TJ_FILE_ALLOC ? "bytes allocation failed"
                                                                  : "cannot read binary file"));
        V *v = tj_bytes_copy(j.data, j.n);
        tj_libc_free(j.data);
        return v;
    }
    FILE *f = tj_regular_reader(x->x.s);
    if (!f)
        return tj_throw(tj_string("cannot open binary file"));
    if (fseek(f, 0, SEEK_END)) {
        fclose(f);
        return tj_throw(tj_string("cannot seek binary file"));
    }
    long n = ftell(f);
    if (n < 0 || (uintmax_t)n > TJ_WHOLE_FILE_LIMIT || fseek(f, 0, SEEK_SET)) {
        fclose(f);
        return tj_throw(tj_string("cannot seek binary file"));
    }
    unsigned char *p = tj_heap_atomic(n ? n : 1);
    if (!p) {
        fclose(f);
        return tj_throw(tj_string("bytes allocation failed"));
    }
    size_t r = fread(p, 1, n, f);
    int bad = ferror(f) || r != (size_t)n;
    fclose(f);
    if (bad) {
        tj_heap_free(p);
        return tj_throw(tj_string("cannot read binary file"));
    }
    return tj_bytes_owned(p, r);
}
V *tj_write_bytes(V *path, V *data) {
    if (tj_text_has_nul(path))
        return tj_builtin_error("InvalidArgument", "embedded NUL in external text argument");
    if (!path || !data || path->tag != S || data->tag != Y)
        return tj_builtin_error("TypeMismatch", "writeBytes expects a path and bytes");
    if (tj_parallel_mode) {
        TJFileJob job =
            tj_file_write_snapshot(path->x.s, data->x.bytes.p, data->x.bytes.n, 0, 0, 0, 0);
        return job.status ? tj_builtin_error("IOError", "cannot write binary file") : tj_null();
    }
    FILE *file = tj_regular_writer(path->x.s, 0);
    if (!file)
        return tj_builtin_error("IOError", "cannot write binary file");
    size_t written = fwrite(data->x.bytes.p, 1, data->x.bytes.n, file);
    int failed = fclose(file) || written != data->x.bytes.n;
    return failed ? tj_builtin_error("IOError", "cannot write binary file") : tj_null();
}

V *tj_hex_to_text(V *x) {
    if (tj_text_has_nul(x))
        return tj_throw(tj_string("embedded NUL in external text argument"));
    if (!x || x->tag != S)
        return tj_string("");
    size_t n = 0;
    unsigned char *b = tj_unhex(x->x.s, &n);
    if (!b)
        return tj_throw(tj_string("hexToText expects hexadecimal"));
    V *v = tj_string_copy((const char *)b, n);
    tj_heap_free(b);
    return v;
}
V *tj_read_file_hex(V *path) {
    if (tj_text_has_nul(path))
        return tj_throw(tj_string("embedded NUL in external text argument"));
    if (!path || path->tag != S)
        return tj_throw(tj_string("readFileHex expects a path"));
    if (tj_parallel_mode) {
        TJFileJob j = tj_file_read_snapshot(path->x.s, 0, 0, 0);
        if (j.status)
            return tj_string("");
        char *h = tj_tohex(j.data, j.n);
        tj_libc_free(j.data);
        return h ? tj_string_owned(h, j.n * 2) : tj_string("");
    }
    FILE *f = tj_regular_reader(path->x.s);
    if (!f)
        return tj_string("");
    if (fseek(f, 0, SEEK_END)) {
        fclose(f);
        return tj_string("");
    }
    long n = ftell(f);
    if (n < 0 || (uintmax_t)n > TJ_WHOLE_FILE_LIMIT || fseek(f, 0, SEEK_SET)) {
        fclose(f);
        return tj_string("");
    }
    unsigned char *b = tj_heap_atomic((size_t)n ? (size_t)n : 1);
    if (!b) {
        fclose(f);
        return tj_string("");
    }
    size_t z = fread(b, 1, (size_t)n, f);
    int bad = ferror(f) || z != (size_t)n;
    fclose(f);
    if (bad) {
        tj_heap_free(b);
        return tj_string("");
    }
    char *h = tj_tohex(b, z);
    tj_heap_free(b);
    V *v = tj_string(h ? h : "");
    tj_heap_free(h);
    return v;
}
/* Bounded random access for disk-backed piece verification and upload. */
V *tj_read_file_bytes_at(V *path, V *offset, V *length) {
    if (tj_text_has_nul(path))
        return tj_throw(tj_string("embedded NUL in external text argument"));

    if (!path || path->tag != S || !offset || offset->tag != I || !length || length->tag != I ||
        offset->x.i < 0 || length->x.i < 1 || length->x.i > 64 * 1024 * 1024)
        return tj_bytes_copy(NULL, 0);
    if (tj_parallel_mode) {
        TJFileJob j = tj_file_read_snapshot(path->x.s, (off_t)offset->x.i, (size_t)length->x.i, 1);
        if (j.status)
            return j.status == TJ_FILE_ALLOC ? tj_throw(tj_string("bytes allocation failed"))
                                             : tj_bytes_copy(NULL, 0);
        V *v = tj_bytes_copy(j.data, j.n);
        tj_libc_free(j.data);
        return v;
    }
    FILE *f = tj_regular_reader(path->x.s);
    if (!f)
        return tj_bytes_copy(NULL, 0);
    size_t n = (size_t)length->x.i;
    unsigned char *b = tj_heap_atomic(n);
    if (!b) {
        fclose(f);
        return tj_throw(tj_string("bytes allocation failed"));
    }
    int ok = fseeko(f, (off_t)offset->x.i, SEEK_SET) == 0 && fread(b, 1, n, f) == n;
    fclose(f);
    if (!ok) {
        tj_heap_free(b);
        return tj_bytes_copy(NULL, 0);
    }
    return tj_bytes_owned(b, n);
}
V *tj_write_file_bytes_at(V *path, V *offsetv, V *data, V *totalv) {
    if (tj_text_has_nul(path))
        return tj_throw(tj_string("embedded NUL in external text argument"));

    if (!path || path->tag != S || !offsetv || offsetv->tag != I || !data || !tj_is_binary(data) ||
        !totalv || totalv->tag != I)
        return tj_bool(0);
    long long off = offsetv->x.i, total = totalv->x.i;
    size_t n = data->x.bytes.n;
    if (off < 0 || total < 0 || off > total ||
        (unsigned long long)n > (unsigned long long)(total - off))
        return tj_bool(0);
    if (tj_parallel_mode)
        return tj_bool(
            !tj_file_write_snapshot(path->x.s, data->x.bytes.p, n, (off_t)off, (off_t)total, 1, 0)
                 .status);
    FILE *f = tj_regular_writer(path->x.s, 1);
    if (!f)
        return tj_bool(0);
    int bad = ftruncate(fileno(f), (off_t)total) != 0;
    if (!bad && fseeko(f, (off_t)off, SEEK_SET) != 0)
        bad = 1;
    if (!bad && fwrite(data->x.bytes.p, 1, n, f) != n)
        bad = 1;
    if (fflush(f) != 0)
        bad = 1;
    if (fclose(f) != 0)
        bad = 1;
    return tj_bool(!bad);
}
V *tj_read_file_hex_at(V *path, V *offset, V *length) {
    if (tj_text_has_nul(path))
        return tj_throw(tj_string("embedded NUL in external text argument"));

    if (!path || path->tag != S || !offset || offset->tag != I || !length || length->tag != I ||
        offset->x.i < 0 || length->x.i < 1 || length->x.i > 64 * 1024 * 1024)
        return tj_string("");
    if (tj_parallel_mode) {
        TJFileJob j = tj_file_read_snapshot(path->x.s, (off_t)offset->x.i, (size_t)length->x.i, 1);
        if (j.status)
            return tj_string("");
        char *h = tj_tohex(j.data, j.n);
        tj_libc_free(j.data);
        return h ? tj_string_owned(h, j.n * 2) : tj_string("");
    }
    FILE *f = tj_regular_reader(path->x.s);
    if (!f)
        return tj_string("");
    size_t n = (size_t)length->x.i;
    unsigned char *b = tj_heap_atomic(n);
    if (!b) {
        fclose(f);
        return tj_string("");
    }
    int ok = fseeko(f, (off_t)offset->x.i, SEEK_SET) == 0 && fread(b, 1, n, f) == n;
    fclose(f);
    char *h = ok ? tj_tohex(b, n) : NULL;
    tj_heap_free(b);
    V *v = tj_string(h ? h : "");
    tj_heap_free(h);
    return v;
}
V *tj_make_dirs(V *path) {
    if (tj_text_has_nul(path))
        return tj_throw(tj_string("embedded NUL in external text argument"));
    if (!path || path->tag != S || !path->x.s[0])
        return tj_bool(0);
    TJPathJob j = tj_path_snapshot(path->x.s, 2);
    tj_libc_free(j.path);
    return tj_bool(j.ok);
}
/* Create a fresh directory, with no traversal through an existing final component. */
V *tj_make_private_directory(V *path) {
    if (tj_text_has_nul(path))
        return tj_throw(tj_string("embedded NUL in external text argument"));
    if (!path || path->tag != S || !path->x.s[0])
        return tj_bool(0);
    TJPathJob j = tj_path_snapshot(path->x.s, 3);
    tj_libc_free(j.path);
    return tj_bool(j.ok);
}
V *tj_write_file_hex(V *path, V *hexv) {
    if (tj_text_has_nul(path) || tj_text_has_nul(hexv))
        return tj_throw(tj_string("embedded NUL in external text argument"));
    if (!path || path->tag != S || !hexv || hexv->tag != S)
        return tj_bool(0);
    size_t n = 0;
    unsigned char *b = tj_unhex(hexv->x.s, &n);
    if (!b)
        return tj_bool(0);
    if (tj_parallel_mode)
        return tj_bool(!tj_file_write_snapshot(path->x.s, b, n, 0, 0, 0, 1).status);
    FILE *f = tj_regular_writer(path->x.s, 0);
    if (!f) {
        tj_heap_free(b);
        return tj_bool(0);
    }
    size_t z = fwrite(b, 1, n, f);
    int bad = (z != n);
    if (fclose(f) != 0)
        bad = 1;
    tj_heap_free(b);
    return tj_bool(!bad);
}
/* Random-access binary write. ftruncate reserves the logical file length; the
   filesystem may implement this as sparse allocation rather than physical reservation. */
V *tj_write_file_hex_at(V *path, V *offsetv, V *hexv, V *totalv) {
    if (tj_text_has_nul(path) || tj_text_has_nul(hexv))
        return tj_throw(tj_string("embedded NUL in external text argument"));

    if (!path || path->tag != S || !offsetv || offsetv->tag != I || !hexv || hexv->tag != S ||
        !totalv || totalv->tag != I)
        return tj_bool(0);
    long long off = offsetv->x.i, total = totalv->x.i;
    size_t n = 0;
    if (off < 0 || total < 0 || off > total)
        return tj_bool(0);
    unsigned char *b = tj_unhex(hexv->x.s, &n);
    if (!b)
        return tj_bool(0);
    if ((unsigned long long)n > (unsigned long long)(total - off)) {
        tj_heap_free(b);
        return tj_bool(0);
    }
    if (tj_parallel_mode)
        return tj_bool(
            !tj_file_write_snapshot(path->x.s, b, n, (off_t)off, (off_t)total, 1, 1).status);
    FILE *f = tj_regular_writer(path->x.s, 1);
    if (!f) {
        tj_heap_free(b);
        return tj_bool(0);
    }
    int bad = 0;
    if (ftruncate(fileno(f), (off_t)total) != 0)
        bad = 1;
    if (!bad && fseeko(f, (off_t)off, SEEK_SET) != 0)
        bad = 1;
    size_t z = 0;
    if (!bad)
        z = fwrite(b, 1, n, f);
    if (z != n)
        bad = 1;
    if (fflush(f) != 0)
        bad = 1;
    if (fclose(f) != 0)
        bad = 1;
    tj_heap_free(b);
    return tj_bool(!bad);
}

/* Low-level file operations for the TJ SQLite pager. No database logic lives
   here. Locks use SQLite's main-file pending/reserved/shared byte range.

   Database handles are opaque tokens, never raw descriptors. A token packs a
   registry slot and a generation. Generation checks distinguish stale handles
   from live slots, including when the OS reuses a descriptor number.
   Operations pin the slot while they run: a concurrent close invalidates the
   token at once but defers close(2) until the last running operation
   finishes. */
#define TJ_DB_SLOT_BITS 20
#define TJ_DB_SLOT_LIMIT (1u << TJ_DB_SLOT_BITS)
#define TJ_DB_GEN_LIMIT (1u << 30)
#ifndef TJ_DB_FULLFSYNC
/* Apple only: build with -DTJ_DB_FULLFSYNC=1 to request F_FULLFSYNC. */
#define TJ_DB_FULLFSYNC 0
#endif

typedef struct {
    int fd;        /* -1 when the slot is free */
    uint32_t gen;  /* never zero; changes whenever the token is invalidated */
    uint32_t refs; /* operations currently using fd */
    int closing;   /* token invalidated; descriptor closes with the last user */
} tj_db_slot;

static pthread_mutex_t tj_db_slot_mu = PTHREAD_MUTEX_INITIALIZER;
static tj_db_slot *tj_db_slots;
static size_t tj_db_slot_count, tj_db_slot_cap;

static uint32_t tj_db_next_gen(uint32_t gen) {
    gen++;
    return gen >= TJ_DB_GEN_LIMIT ? 1u : gen;
}

/* Returns a token, or -1 when the table is full. Takes ownership of fd only on success. */
static long long tj_db_register(int fd) {
    long long token = -1;
    pthread_mutex_lock(&tj_db_slot_mu);
    size_t i = 0;
    while (i < tj_db_slot_count && tj_db_slots[i].fd >= 0)
        i++;
    if (i == tj_db_slot_count && tj_db_slot_count < TJ_DB_SLOT_LIMIT) {
        if (tj_db_slot_count == tj_db_slot_cap) {
            size_t cap = tj_grow_cap(tj_db_slot_cap, tj_db_slot_count + 1, sizeof(*tj_db_slots));
            tj_db_slot *grown = NULL;
            if (cap && cap <= TJ_DB_SLOT_LIMIT)
                grown = realloc(tj_db_slots, cap * sizeof(*grown));
            if (grown) {
                tj_db_slots = grown;
                tj_db_slot_cap = cap;
            }
        }
        if (tj_db_slot_count < tj_db_slot_cap) {
            tj_db_slots[i] = (tj_db_slot){-1, 1u, 0u, 0};
            tj_db_slot_count++;
        }
    }
    if (i < tj_db_slot_count && tj_db_slots[i].fd < 0) {
        tj_db_slot *slot = &tj_db_slots[i];
        slot->fd = fd;
        slot->refs = 0;
        slot->closing = 0;
        token = ((long long)slot->gen << TJ_DB_SLOT_BITS) | (long long)i;
    }
    pthread_mutex_unlock(&tj_db_slot_mu);
    return token;
}

static int tj_db_token_parts(const V *handle, size_t *slot, uint32_t *gen) {
    if (!handle || handle->tag != I || handle->x.i < 0)
        return 0;
    unsigned long long raw = (unsigned long long)handle->x.i;
    unsigned long long g = raw >> TJ_DB_SLOT_BITS;
    if (!g || g >= TJ_DB_GEN_LIMIT)
        return 0;
    *slot = (size_t)(raw & (TJ_DB_SLOT_LIMIT - 1u));
    *gen = (uint32_t)g;
    return 1;
}

/* Pins the descriptor behind a token. Returns -1 for any invalid token. */
static int tj_db_acquire(const V *handle, size_t *slot_out) {
    size_t i;
    uint32_t gen;
    int fd = -1;
    if (!tj_db_token_parts(handle, &i, &gen))
        return -1;
    pthread_mutex_lock(&tj_db_slot_mu);
    if (i < tj_db_slot_count && tj_db_slots[i].fd >= 0 && !tj_db_slots[i].closing &&
        tj_db_slots[i].gen == gen) {
        tj_db_slots[i].refs++;
        fd = tj_db_slots[i].fd;
        *slot_out = i;
    }
    pthread_mutex_unlock(&tj_db_slot_mu);
    return fd;
}

static void tj_db_release(size_t i) {
    int fd = -1;
    pthread_mutex_lock(&tj_db_slot_mu);
    tj_db_slot *slot = &tj_db_slots[i];
    if (slot->refs)
        slot->refs--;
    if (slot->closing && !slot->refs) {
        fd = slot->fd;
        slot->fd = -1;
        slot->closing = 0;
    }
    pthread_mutex_unlock(&tj_db_slot_mu);
    if (fd >= 0)
        close(fd);
}

/* 0 on success, -1 for an invalid token, -2 when close(2) failed. */
static int tj_db_close_token(const V *handle) {
    size_t i;
    uint32_t gen;
    int fd = -1, result = 0;
    if (!tj_db_token_parts(handle, &i, &gen))
        return -1;
    pthread_mutex_lock(&tj_db_slot_mu);
    if (i < tj_db_slot_count && tj_db_slots[i].fd >= 0 && !tj_db_slots[i].closing &&
        tj_db_slots[i].gen == gen) {
        tj_db_slot *slot = &tj_db_slots[i];
        slot->gen = tj_db_next_gen(slot->gen);
        if (slot->refs) {
            slot->closing = 1;
        } else {
            fd = slot->fd;
            slot->fd = -1;
        }
    } else {
        result = -1;
    }
    pthread_mutex_unlock(&tj_db_slot_mu);
    if (fd >= 0 && close(fd) < 0)
        result = -2;
    return result;
}

/* Durable flush. Retries EINTR. On Apple platforms plain fsync does not flush the
   drive cache. F_FULLFSYNC is available as an opt-in build setting. */
static int tj_db_fsync_fd(int fd) {
    int rc;
#if TJ_DB_FULLFSYNC && defined(__APPLE__) && defined(F_FULLFSYNC)
    do
        rc = fcntl(fd, F_FULLFSYNC);
    while (rc < 0 && errno == EINTR);
    if (rc == 0)
        return 0;
    if (errno != ENOTSUP && errno != ENOTTY && errno != EINVAL && errno != ENODEV)
        return -1;
#endif
    do
        rc = fsync(fd);
    while (rc < 0 && errno == EINTR);
    return rc;
}

static int tj_db_lock_range(int fd, short type, off_t start, off_t len) {
    struct flock fl = {0};
    fl.l_type = type;
    fl.l_whence = SEEK_SET;
    fl.l_start = start;
    fl.l_len = len;
    int rc;
    do {
#ifdef F_OFD_SETLK
        rc = fcntl(fd, F_OFD_SETLK, &fl);
#else
        rc = fcntl(fd, F_SETLK, &fl);
#endif
    } while (rc < 0 && errno == EINTR);
    return rc;
}

V *tj_db_file_open(V *path, V *create, V *exclusive, V *lock) {
    TJ_DB_VFS(TJ_VFS_OPEN, path, create, exclusive, lock);
    if (!(path && path->tag == S && !tj_text_has_nul(path)) || !path->text_len ||
        path->text_len > 4096 || !create || create->tag != B || !exclusive || exclusive->tag != B ||
        !lock || lock->tag != B)
        return tj_throw(tj_string("invalid database file open"));
    int flags = O_RDWR | O_CLOEXEC;
#ifdef O_NOFOLLOW
    flags |= O_NOFOLLOW;
#else
    return tj_throw(tj_string("database file no-follow unavailable"));
#endif
    if (create->x.b)
        flags |= O_CREAT;
    if (exclusive->x.b)
        flags |= O_EXCL;
    int fd;
    do
        fd = open(path->x.s, flags, 0600);
    while (fd < 0 && errno == EINTR);
    struct stat st;
    if (fd < 0)
        return tj_int(-1);
    if (fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_nlink != 1) {
        close(fd);
        return tj_int(-1);
    }
    if (lock->x.b && tj_db_lock_range(fd, F_WRLCK, 0x40000000, 512) < 0) {
        close(fd);
        return tj_int(-1);
    }
    long long token = tj_db_register(fd);
    if (token < 0) {
        close(fd);
        return tj_int(-1);
    }
    return tj_int(token);
}

/* SQLite takes a shared pending-byte lock before acquiring the shared
 * range. Drop the pending-byte lock once the reader is established. */
V *tj_db_file_open_read(V *path, V *lock) {
    TJ_DB_VFS(TJ_VFS_OPEN_READ, path, lock, NULL, NULL);
    if (!path || path->tag != S || tj_text_has_nul(path) || !path->text_len ||
        path->text_len > 4096 || !lock || lock->tag != B)
        return tj_throw(tj_string("invalid read-only database path"));
#ifndef O_NOFOLLOW
    return tj_throw(tj_string("database file no-follow unavailable"));
#else
    int fd;
    do
        fd = open(path->x.s, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    while (fd < 0 && errno == EINTR);
    struct stat st;
    if (fd < 0)
        return tj_int(-1);
    if (fstat(fd, &st) || !S_ISREG(st.st_mode) || st.st_nlink != 1) {
        close(fd);
        return tj_int(-1);
    }
    if (lock->x.b) {
        if (tj_db_lock_range(fd, F_RDLCK, 0x40000000, 1) < 0 ||
            tj_db_lock_range(fd, F_RDLCK, 0x40000002, 510) < 0) {
            close(fd);
            return tj_int(-2);
        }
        if (tj_db_lock_range(fd, F_UNLCK, 0x40000000, 1) < 0) {
            close(fd);
            return tj_int(-1);
        }
    }
    long long token = tj_db_register(fd);
    if (token < 0)
        close(fd);
    return tj_int(token);
#endif
}

V *tj_db_file_read(V *handle, V *offset, V *length) {
    TJ_DB_VFS(TJ_VFS_READ, handle, offset, length, NULL);
    size_t slot;
    int fd = tj_db_acquire(handle, &slot);
    if (fd < 0 || !offset || offset->tag != I || offset->x.i < 0 || offset->x.i > (1LL << 40) ||
        !length || length->tag != I || length->x.i < 0 || length->x.i > 65560) {
        if (fd >= 0)
            tj_db_release(slot);
        return tj_throw(tj_string("invalid database read"));
    }
    size_t n = (size_t)length->x.i, done = 0;
    unsigned char *buf = tj_heap_atomic(n ? n : 1);
    if (!buf) {
        tj_db_release(slot);
        return tj_throw(tj_string("database read allocation failed"));
    }
    while (done < n) {
        ssize_t z = pread(fd, buf + done, n - done, (off_t)offset->x.i + (off_t)done);
        if (z < 0 && errno == EINTR)
            continue;
        if (z < 0) {
            tj_db_release(slot);
            tj_heap_free(buf);
            return tj_throw(tj_string("database read failed"));
        }
        if (!z)
            break;
        done += (size_t)z;
    }
    tj_db_release(slot);
    return tj_bytes_owned(buf, done);
}

V *tj_db_file_write(V *handle, V *offset, V *data) {
    TJ_DB_VFS(TJ_VFS_WRITE, handle, offset, data, NULL);
    size_t slot;
    int fd = tj_db_acquire(handle, &slot);
    if (fd < 0 || !offset || offset->tag != I || offset->x.i < 0 || offset->x.i > (1LL << 40) ||
        !data || data->tag != Y || data->x.bytes.n > 65560) {
        if (fd >= 0)
            tj_db_release(slot);
        return tj_throw(tj_string("invalid database write"));
    }
    size_t done = 0, n = data->x.bytes.n;
    while (done < n) {
        ssize_t z = pwrite(fd, data->x.bytes.p + done, n - done, (off_t)offset->x.i + (off_t)done);
        if (z < 0 && errno == EINTR)
            continue;
        if (z <= 0) {
            tj_db_release(slot);
            return tj_throw(tj_string("database write failed"));
        }
        done += (size_t)z;
    }
    tj_db_release(slot);
    return tj_null();
}

V *tj_db_file_sync(V *handle) {
    TJ_DB_VFS(TJ_VFS_SYNC, handle, NULL, NULL, NULL);
    size_t slot;
    int fd = tj_db_acquire(handle, &slot);
    if (fd < 0)
        return tj_throw(tj_string("database sync failed"));
    int rc = tj_db_fsync_fd(fd);
    tj_db_release(slot);
    if (rc < 0)
        return tj_throw(tj_string("database sync failed"));
    return tj_null();
}

V *tj_db_file_truncate(V *handle, V *size) {
    TJ_DB_VFS(TJ_VFS_TRUNCATE, handle, size, NULL, NULL);
    size_t slot;
    int fd = tj_db_acquire(handle, &slot);
    if (fd < 0)
        return tj_throw(tj_string("database truncate failed"));
    int rc = -1;
    if (size && size->tag == I && size->x.i >= 0 && size->x.i <= (1LL << 40)) {
        do
            rc = ftruncate(fd, (off_t)size->x.i);
        while (rc < 0 && errno == EINTR);
    }
    tj_db_release(slot);
    if (rc < 0)
        return tj_throw(tj_string("database truncate failed"));
    return tj_null();
}

V *tj_db_file_close(V *handle) {
    TJ_DB_VFS(TJ_VFS_CLOSE, handle, NULL, NULL, NULL);
    int rc = tj_db_close_token(handle);
    if (rc == -1)
        return tj_throw(tj_string("invalid database handle"));
    if (rc < 0)
        return tj_throw(tj_string("database close failed"));
    return tj_null();
}

/* Unlink only the regular sidecar that the pager has open. */
V *tj_db_file_unlink(V *handle, V *path) {
    TJ_DB_VFS(TJ_VFS_UNLINK, handle, path, NULL, NULL);
    if (!path || path->tag != S || tj_text_has_nul(path) || !path->text_len)
        return tj_throw(tj_string("invalid database sidecar path"));
    size_t slot;
    int fd = tj_db_acquire(handle, &slot);
    if (fd < 0)
        return tj_throw(tj_string("invalid database sidecar handle"));
    struct stat opened, named;
    int ok = !fstat(fd, &opened) && !lstat(path->x.s, &named) && S_ISREG(named.st_mode) &&
             opened.st_dev == named.st_dev && opened.st_ino == named.st_ino && !unlink(path->x.s);
    tj_db_release(slot);
    if (!ok)
        return tj_throw(tj_string("database sidecar unlink failed"));
    return tj_null();
}

V *tj_db_sync_parent(V *path) {
    TJ_DB_VFS(TJ_VFS_SYNC_PARENT, path, NULL, NULL, NULL);
    if (!(path && path->tag == S && !tj_text_has_nul(path)) || !path->text_len ||
        path->text_len > 4096)
        return tj_throw(tj_string("invalid database path"));
    char dir[4097];
    memcpy(dir, path->x.s, path->text_len);
    dir[path->text_len] = 0;
    char *slash = strrchr(dir, '/');
    if (!slash) {
        dir[0] = '.';
        dir[1] = 0;
    } else if (slash == dir) {
        slash[1] = 0;
    } else {
        *slash = 0;
    }
    int fd;
    do
        fd = open(dir, O_RDONLY | O_CLOEXEC);
    while (fd < 0 && errno == EINTR);
    if (fd < 0)
        return tj_throw(tj_string("database directory open failed"));
    int rc = tj_db_fsync_fd(fd);
    close(fd);
    if (rc < 0)
        return tj_throw(tj_string("database directory sync failed"));
    return tj_null();
}

V *tj_db_file_size(V *handle) {
    TJ_DB_VFS(TJ_VFS_SIZE, handle, NULL, NULL, NULL);
    size_t slot;
    struct stat st;
    int fd = tj_db_acquire(handle, &slot);
    if (fd < 0)
        return tj_throw(tj_string("database file stat failed"));
    int rc = fstat(fd, &st);
    tj_db_release(slot);
    if (rc < 0 || st.st_size < 0)
        return tj_throw(tj_string("database file stat failed"));
    return tj_int((long long)st.st_size);
}

/* Shared locks used by the read-only SQLite WAL snapshot reader. */
V *tj_db_file_lock_shared(V *handle, V *offset, V *length) {
    TJ_DB_VFS(TJ_VFS_LOCK_SHARED, handle, offset, length, NULL);
    size_t slot;
    int fd = tj_db_acquire(handle, &slot);
    if (fd < 0 || !offset || offset->tag != I || !length || length->tag != I ||
        !((offset->x.i == 0x40000002LL && length->x.i == 510) ||
          (offset->x.i >= 123 && offset->x.i <= 128 && length->x.i == 1))) {
        if (fd >= 0)
            tj_db_release(slot);
        return tj_throw(tj_string("invalid database shared lock"));
    }
    int rc = tj_db_lock_range(fd, F_RDLCK, (off_t)offset->x.i, (off_t)length->x.i);
    tj_db_release(slot);
    return tj_bool(rc == 0);
}

/* Nonblocking POSIX WAL locks. The caller owns the descriptor for the entire
 * transaction. OFD locks interoperate with SQLite's POSIX locks on Linux. */
V *tj_db_wal_lock(V *handle, V *offset) {
    size_t slot;
    int fd = tj_db_acquire(handle, &slot);
    if (fd < 0 || !offset || offset->tag != I || offset->x.i < 120 || offset->x.i > 128) {
        if (fd >= 0)
            tj_db_release(slot);
        return tj_throw(tj_string("invalid WAL lock"));
    }
    int rc = tj_db_lock_range(fd, F_WRLCK, (off_t)offset->x.i, 1);
    tj_db_release(slot);
    return tj_bool(rc == 0);
}

static uint32_t tj_wal_be(const unsigned char *p) {
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | p[3];
}
static uint32_t tj_wal_native(const unsigned char *p) {
    uint32_t v;
    memcpy(&v, p, 4);
    return v;
}
static void tj_wal_set(unsigned char *p, uint32_t v) {
    memcpy(p, &v, 4);
}
static void tj_wal_sum(const unsigned char *p, size_t n, uint32_t *a, uint32_t *b, int big) {
    while (n >= 8) {
        uint32_t x, y;
        if (big) {
            x = tj_wal_be(p);
            y = tj_wal_be(p + 4);
        } else {
            x = ((uint32_t)p[3] << 24) | ((uint32_t)p[2] << 16) | ((uint32_t)p[1] << 8) | p[0];
            y = ((uint32_t)p[7] << 24) | ((uint32_t)p[6] << 16) | ((uint32_t)p[5] << 8) | p[4];
        }
        *a += x + *b;
        *b += y + *a;
        p += 8;
        n -= 8;
    }
}

/* WAL index segment 0 holds 4062 frames; subsequent segments hold 4096.
 * All mutations below require the caller to hold the WAL writer lock. */
static unsigned tj_wal_segment(unsigned frame) {
    return frame <= 4062 ? 0 : 1 + (frame - 4063) / 4096;
}
static unsigned tj_wal_base(unsigned segment) {
    return segment == 0 ? 0 : 4062 + (segment - 1) * 4096;
}
V *tj_db_wal_native_little(void) {
    const uint32_t one = 1;
    return tj_bool(*(const unsigned char *)&one == 1);
}

static V *tj_db_wal_publish_fd(int shm_fd, int log_fd, V *previous, V *last, V *pages) {
    if (!previous || previous->tag != I || !last || last->tag != I || !pages || pages->tag != I ||
        previous->x.i < 0 || last->x.i <= previous->x.i || last->x.i > 1000000 || pages->x.i < 1 ||
        pages->x.i > 65536)
        return tj_throw(tj_string("unsupported WAL publication bounds"));
    unsigned prev = (unsigned)previous->x.i, end = (unsigned)last->x.i;
    size_t size = ((size_t)tj_wal_segment(end) + 1) * 32768;
    struct stat st;
    if (fstat(shm_fd, &st) || st.st_size < 32768)
        return tj_throw(tj_string("invalid WAL index size"));
    /* Validate frames before extending or modifying the index. */
    unsigned char h[48], h2[48], wh[32] = {0}, frame[65560];
    if (pread(shm_fd, h, 48, 0) != 48 || pread(shm_fd, h2, 48, 48) != 48)
        return tj_throw(tj_string("cannot read WAL index"));
    uint32_t a = 0, b = 0;
    int hostBig = (*(const unsigned char *)&(const uint32_t){1}) == 0;
    tj_wal_sum(h, 40, &a, &b, hostBig);
    int ok = !memcmp(h, h2, 48) && h[12] == 1 && tj_wal_native(h) == 3007000 &&
             tj_wal_native(h + 16) == prev && a == tj_wal_native(h + 40) &&
             b == tj_wal_native(h + 44) && pread(log_fd, wh, 32, 0) == 32 &&
             (tj_wal_be(wh) == 0x377f0682 || tj_wal_be(wh) == 0x377f0683) &&
             tj_wal_be(wh + 4) == 3007000 && !memcmp(wh + 16, h + 32, 8);
    uint32_t page_size = tj_wal_be(wh + 8);
    if (!ok || page_size < 512 || page_size > 65536 || (page_size & (page_size - 1)) ||
        pages->x.i > 268435456 / page_size)
        return tj_throw(tj_string("invalid WAL page geometry"));
    const size_t frame_size = page_size + 24;
    uint16_t encoded_size = page_size == 65536 ? 1 : (uint16_t)page_size;
    uint16_t indexed_size;
    memcpy(&indexed_size, h + 14, 2);
    if (prev && indexed_size != encoded_size)
        return tj_throw(tj_string("WAL index page size mismatch"));
    uint32_t ca = 0, cb = 0;
    int big = (tj_wal_be(wh) & 1) != 0;
    if (prev) {
        ca = tj_wal_native(h + 24);
        cb = tj_wal_native(h + 28);
    } else {
        tj_wal_sum(wh, 24, &ca, &cb, big);
        if (ca != tj_wal_be(wh + 24) || cb != tj_wal_be(wh + 28))
            ok = 0;
    }
    uint32_t *numbers = calloc((size_t)(end - prev), sizeof(uint32_t));
    if (!numbers)
        return tj_throw(tj_string("WAL index allocation failed"));
    for (unsigned i = prev + 1; ok && i <= end; ++i) {
        if (pread(log_fd, frame, frame_size, 32 + (off_t)(i - 1) * (off_t)frame_size) !=
            (ssize_t)frame_size) {
            ok = 0;
            break;
        }
        uint32_t pg = tj_wal_be(frame), count = tj_wal_be(frame + 4);
        if (!pg || pg > 65536 || memcmp(frame + 8, wh + 16, 8) ||
            (i == end ? count != (uint32_t)pages->x.i : count != 0)) {
            ok = 0;
            break;
        }
        tj_wal_sum(frame, 8, &ca, &cb, big);
        tj_wal_sum(frame + 24, page_size, &ca, &cb, big);
        if (ca != tj_wal_be(frame + 16) || cb != tj_wal_be(frame + 20)) {
            ok = 0;
            break;
        }
        numbers[i - prev - 1] = pg;
    }
    if (ok && (size_t)st.st_size < size && ftruncate(shm_fd, (off_t)size))
        ok = 0;
    unsigned char *m = MAP_FAILED;
    if (ok) {
        m = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, shm_fd, 0);
        if (m == MAP_FAILED)
            ok = 0;
    }
    if (ok && prev) {
        unsigned seg = tj_wal_segment(prev), limit = prev - tj_wal_base(seg);
        uint16_t *hash = (uint16_t *)(m + (size_t)seg * 32768 + 16384);
        unsigned char seen[4096] = {0};
        unsigned count = 0;
        for (int i = 0; i < 8192; i++) {
            unsigned v = __atomic_load_n(&hash[i], __ATOMIC_ACQUIRE);
            if (v && v <= limit) {
                if (seen[v - 1]) {
                    ok = 0;
                    break;
                }
                seen[v - 1] = 1;
                count++;
            }
        }
        if (count != limit)
            ok = 0;
    }
    if (ok) {
        unsigned active = UINT_MAX;
        for (unsigned i = prev + 1; i <= end; i++) {
            unsigned seg = tj_wal_segment(i), base = tj_wal_base(seg), idx = i - base;
            unsigned char *block = m + (size_t)seg * 32768;
            uint32_t *pg = (uint32_t *)(block + (seg == 0 ? 136 : 0));
            uint16_t *hash = (uint16_t *)(block + 16384);
            if (seg != active) {
                unsigned limit = prev > base ? prev - base : 0;
                if (!limit) {
                    /* Skip the header and lock bytes of segment zero. */
                    memset(pg, 0, (seg == 0 ? 4062 : 4096) * sizeof(uint32_t));
                    memset(hash, 0, 8192 * sizeof(uint16_t));
                } else {
                    for (int j = 0; j < 8192; j++)
                        if (hash[j] > limit)
                            hash[j] = 0;
                    memset(pg + limit, 0, ((seg == 0 ? 4062 : 4096) - limit) * sizeof(uint32_t));
                }
                active = seg;
            }
            unsigned k = (numbers[i - prev - 1] * 383u) & 8191u;
            while (__atomic_load_n(&hash[k], __ATOMIC_ACQUIRE))
                k = (k + 1) & 8191u;
            pg[idx - 1] = numbers[i - prev - 1];
            __atomic_store_n(&hash[k], (uint16_t)idx, __ATOMIC_RELEASE);
        }
        tj_wal_set(h + 8, tj_wal_native(h + 8) + 1);
        h[13] = (unsigned char)big;
        if (!prev)
            memcpy(h + 14, &encoded_size, 2);
        tj_wal_set(h + 16, end);
        tj_wal_set(h + 20, (uint32_t)pages->x.i);
        tj_wal_set(h + 24, ca);
        tj_wal_set(h + 28, cb);
        a = 0;
        b = 0;
        tj_wal_sum(h, 40, &a, &b, hostBig);
        tj_wal_set(h + 40, a);
        tj_wal_set(h + 44, b);
        memcpy(m + 48, h, 48);
        atomic_thread_fence(memory_order_seq_cst);
        memcpy(m, h, 48);
        atomic_thread_fence(memory_order_seq_cst);
    }
    if (m != MAP_FAILED)
        munmap(m, size);
    free(numbers);
    if (!ok)
        return tj_throw(tj_string("WAL index or frame validation failed"));
    return tj_null();
}

V *tj_db_wal_publish(V *shm, V *log, V *previous, V *last, V *pages) {
    size_t shm_slot = 0;
    int shm_fd = tj_db_acquire(shm, &shm_slot);
    size_t log_slot = 0;
    int log_fd = tj_db_acquire(log, &log_slot);
    V *result;
    if (shm_fd < 0 || log_fd < 0)
        result = tj_throw(tj_string("unsupported WAL publication bounds"));
    else
        result = tj_db_wal_publish_fd(shm_fd, log_fd, previous, last, pages);
    if (log_fd >= 0)
        tj_db_release(log_slot);
    if (shm_fd >= 0)
        tj_db_release(shm_slot);
    return result;
}

/* Reset only after the caller has synced the database and acquired the
 * writer, checkpoint and all reader locks. Publish the new salt before
 * truncating the WAL, so old frames cannot be mistaken for the next cycle. */
static V *tj_db_wal_reset_fd(int shm_fd, V *frame, V *salt) {
    if (!frame || frame->tag != I || frame->x.i < 1 || frame->x.i > 1000000 || !salt ||
        salt->tag != Y || salt->x.bytes.n != 8)
        return tj_throw(tj_string("invalid WAL reset"));
    struct stat st;
    if (fstat(shm_fd, &st) || st.st_size < 32768)
        return tj_throw(tj_string("invalid WAL index size"));
    unsigned char *m = mmap(NULL, 32768, PROT_READ | PROT_WRITE, MAP_SHARED, shm_fd, 0);
    if (m == MAP_FAILED)
        return tj_throw(tj_string("cannot map WAL index"));
    unsigned char h[48];
    memcpy(h, m, 48);
    int ok = !memcmp(h, m + 48, 48) && tj_wal_native(h + 16) == (uint32_t)frame->x.i &&
             tj_wal_native(m + 96) == (uint32_t)frame->x.i;
    if (ok) {
        tj_wal_set(h + 16, 0);
        memcpy(h + 32, salt->x.bytes.p, 8);
        uint32_t a = 0, b = 0;
        tj_wal_sum(h, 40, &a, &b, (*(const unsigned char *)&(const uint32_t){1}) == 0);
        tj_wal_set(h + 40, a);
        tj_wal_set(h + 44, b);
        memcpy(m + 48, h, 48);
        atomic_thread_fence(memory_order_seq_cst);
        memcpy(m, h, 48);
        atomic_thread_fence(memory_order_seq_cst);
        tj_wal_set(m + 96, 0);
        tj_wal_set(m + 128, 0);
        tj_wal_set(m + 104, 0);
        for (int i = 2; i <= 4; i++)
            tj_wal_set(m + 100 + 4 * i, UINT32_MAX);
        atomic_thread_fence(memory_order_seq_cst);
    }
    munmap(m, 32768);
    if (!ok)
        return tj_throw(tj_string("WAL reset changed"));
    return tj_null();
}

V *tj_db_wal_reset(V *shm, V *frame, V *salt) {
    size_t shm_slot = 0;
    int shm_fd = tj_db_acquire(shm, &shm_slot);
    V *result;
    if (shm_fd < 0)
        result = tj_throw(tj_string("invalid WAL reset"));
    else
        result = tj_db_wal_reset_fd(shm_fd, frame, salt);
    if (shm_fd >= 0)
        tj_db_release(shm_slot);
    return result;
}

/* Caller holds writer, checkpoint and all read locks. Mark backfill only
 * after the database has been synced; attempted is set before page writes. */
static V *tj_db_wal_backfill_fd(int shm_fd, V *frame, V *done) {
    if (!frame || frame->tag != I || frame->x.i < 1 || frame->x.i > 1000000 || !done ||
        done->tag != B)
        return tj_throw(tj_string("invalid WAL checkpoint"));
    struct stat st;
    if (fstat(shm_fd, &st) || st.st_size < 32768)
        return tj_throw(tj_string("invalid WAL index size"));
    unsigned char *m = mmap(NULL, 32768, PROT_READ | PROT_WRITE, MAP_SHARED, shm_fd, 0);
    if (m == MAP_FAILED)
        return tj_throw(tj_string("cannot map WAL index"));
    int ok = !memcmp(m, m + 48, 48) && tj_wal_native(m + 16) == (uint32_t)frame->x.i;
    if (ok) {
        tj_wal_set(m + 128, (uint32_t)frame->x.i);
        atomic_thread_fence(memory_order_seq_cst);
        if (done->x.b)
            tj_wal_set(m + 96, (uint32_t)frame->x.i);
        atomic_thread_fence(memory_order_seq_cst);
    }
    munmap(m, 32768);
    if (!ok)
        return tj_throw(tj_string("WAL checkpoint changed"));
    return tj_null();
}

V *tj_db_wal_backfill(V *shm, V *frame, V *done) {
    size_t shm_slot = 0;
    int shm_fd = tj_db_acquire(shm, &shm_slot);
    V *result;
    if (shm_fd < 0)
        result = tj_throw(tj_string("invalid WAL checkpoint"));
    else
        result = tj_db_wal_backfill_fd(shm_fd, frame, done);
    if (shm_fd >= 0)
        tj_db_release(shm_slot);
    return result;
}

/* POSIX record locks on macOS are process scoped and closing any descriptor
 * for the inode can release them. Serialize TJ shared-WAL operations within
 * the process before opening database descriptors. */
static atomic_flag tj_wal_operation = ATOMIC_FLAG_INIT;
V *tj_db_wal_enter(void) {
    TJ_DB_VFS(TJ_VFS_WAL_ENTER, NULL, NULL, NULL, NULL);
    return tj_bool(!atomic_flag_test_and_set_explicit(&tj_wal_operation, memory_order_acquire));
}
V *tj_db_wal_leave(void) {
    atomic_flag_clear_explicit(&tj_wal_operation, memory_order_release);
    return tj_null();
}

/* Set a read mark while holding its exclusive WAL read lock. */
static V *tj_db_wal_read_mark_fd(int shm_fd, V *slot, V *frame) {
    if (!slot || slot->tag != I || slot->x.i < 1 || slot->x.i > 4 || !frame || frame->tag != I ||
        frame->x.i < 1 || frame->x.i > 1000000)
        return tj_throw(tj_string("invalid WAL read mark"));
    struct stat st;
    if (fstat(shm_fd, &st) || st.st_size < 32768)
        return tj_throw(tj_string("invalid WAL index size"));
    unsigned char *m = mmap(NULL, 32768, PROT_READ | PROT_WRITE, MAP_SHARED, shm_fd, 0);
    if (m == MAP_FAILED)
        return tj_throw(tj_string("cannot map WAL index"));
    int ok = !memcmp(m, m + 48, 48) && tj_wal_native(m + 16) == (uint32_t)frame->x.i;
    if (ok)
        __atomic_store_n((uint32_t *)(m + 100 + 4 * slot->x.i), (uint32_t)frame->x.i,
                         __ATOMIC_RELEASE);
    munmap(m, 32768);
    if (!ok)
        return tj_throw(tj_string("WAL read mark changed"));
    return tj_null();
}

V *tj_db_wal_read_mark(V *shm, V *slot, V *frame) {
    size_t shm_slot = 0;
    int shm_fd = tj_db_acquire(shm, &shm_slot);
    V *result;
    if (shm_fd < 0)
        result = tj_throw(tj_string("invalid WAL read mark"));
    else
        result = tj_db_wal_read_mark_fd(shm_fd, slot, frame);
    if (shm_fd >= 0)
        tj_db_release(shm_slot);
    return result;
}

/* Checksum primitive used by the TJ WAL format implementation. */
V *tj_db_wal_checksum(V *data, V *a, V *b, V *little) {
    if (!data || data->tag != Y || data->x.bytes.n % 8 || !a || a->tag != I || !b || b->tag != I ||
        !little || little->tag != B)
        return tj_throw(tj_string("invalid WAL checksum input"));
    uint32_t x = (uint32_t)a->x.i, y = (uint32_t)b->x.i;
    tj_wal_sum(data->x.bytes.p, data->x.bytes.n, &x, &y, !little->x.b);
    return tj_array(2, tj_int((long long)x), tj_int((long long)y));
}

/* Find the newest frame for a page at or before a pinned WAL end mark.
 * The caller holds a WAL read lock for the lifetime of the lookup. */
static V *tj_db_wal_find_frame_fd(int shm_fd, V *page, V *limit) {
    if (!page || page->tag != I || page->x.i < 1 || page->x.i > 65536 || !limit ||
        limit->tag != I || limit->x.i < 0 || limit->x.i > 1000000)
        return tj_throw(tj_string("invalid WAL lookup"));
    if (!limit->x.i)
        return tj_int(0);
    unsigned mx = (unsigned)limit->x.i, seg = tj_wal_segment(mx);
    size_t size = ((size_t)seg + 1) * 32768;
    struct stat st;
    if (fstat(shm_fd, &st) || (size_t)st.st_size < size)
        return tj_throw(tj_string("truncated WAL index"));
    unsigned char *m = mmap(NULL, size, PROT_READ, MAP_SHARED, shm_fd, 0);
    if (m == MAP_FAILED)
        return tj_throw(tj_string("cannot map WAL index"));
    unsigned result = 0;
    for (;;) {
        unsigned base = tj_wal_base(seg), cap = seg ? 4096 : 4062;
        unsigned bound = mx - base;
        if (bound > cap)
            bound = cap;
        unsigned char *block = m + (size_t)seg * 32768;
        uint32_t *pg = (uint32_t *)(block + (seg ? 0 : 136));
        uint16_t *hash = (uint16_t *)(block + 16384);
        unsigned k = ((unsigned)page->x.i * 383u) & 8191u;
        int valid = 0;
        for (unsigned probes = 0; probes < 8192; probes++, k = (k + 1) & 8191u) {
            unsigned idx = __atomic_load_n(&hash[k], __ATOMIC_ACQUIRE);
            if (!idx) {
                valid = 1;
                break;
            }
            if (idx > cap)
                break;
            if (idx <= bound &&
                __atomic_load_n(&pg[idx - 1], __ATOMIC_ACQUIRE) == (uint32_t)page->x.i &&
                base + idx > result)
                result = base + idx;
        }
        if (!valid) {
            munmap(m, size);
            return tj_throw(tj_string("invalid WAL hash table"));
        }
        if (result || !seg)
            break;
        seg--;
    }
    munmap(m, size);
    return tj_int(result);
}

V *tj_db_wal_find_frame(V *shm, V *page, V *limit) {
    size_t shm_slot = 0;
    int shm_fd = tj_db_acquire(shm, &shm_slot);
    V *result;
    if (shm_fd < 0)
        result = tj_throw(tj_string("invalid WAL lookup"));
    else
        result = tj_db_wal_find_frame_fd(shm_fd, page, limit);
    if (shm_fd >= 0)
        tj_db_release(shm_slot);
    return result;
}

#ifdef TJ_SQLITE_C_HOST
static V *tj_sqlite_host_dispatch(int op, V *first, V *second, V *third);
#endif
V *tj_sqlite_host_function(V *name, V *arity) {
#ifdef TJ_SQLITE_C_HOST
    return tj_sqlite_host_dispatch(1, name, arity, NULL);
#else
    (void)name;
    (void)arity;
    return tj_bool(0);
#endif
}
V *tj_sqlite_host_call(V *name, V *arguments) {
#ifdef TJ_SQLITE_C_HOST
    return tj_sqlite_host_dispatch(2, name, arguments, NULL);
#else
    (void)name;
    (void)arguments;
    return tj_throw(tj_string("Unregistered SQLite scalar function"));
#endif
}
V *tj_sqlite_host_collation(V *name) {
#ifdef TJ_SQLITE_C_HOST
    return tj_sqlite_host_dispatch(3, name, NULL, NULL);
#else
    (void)name;
    return tj_bool(0);
#endif
}
V *tj_sqlite_host_compare(V *name, V *left, V *right) {
#ifdef TJ_SQLITE_C_HOST
    return tj_sqlite_host_dispatch(4, name, left, right);
#else
    (void)name;
    (void)left;
    (void)right;
    return tj_throw(tj_string("Unregistered SQLite collation"));
#endif
}
V *tj_sqlite_host_event(V *event) {
#ifdef TJ_SQLITE_C_HOST
    return tj_sqlite_host_dispatch(5, event, NULL, NULL);
#else
    (void)event;
    return tj_bool(1);
#endif
}

V *tj_sqlite_host_module_schema(V *name) {
#ifdef TJ_SQLITE_C_HOST
    return tj_sqlite_host_dispatch(6, name, NULL, NULL);
#else
    (void)name;
    return tj_string("");
#endif
}
V *tj_sqlite_host_module_rows(V *name, V *width) {
#ifdef TJ_SQLITE_C_HOST
    return tj_sqlite_host_dispatch(7, name, width, NULL);
#else
    (void)name;
    (void)width;
    return tj_throw(tj_string("Unregistered SQLite virtual module"));
#endif
}

/* -1 separates tokens. -2 marks a removed diacritic inside a token. */
V *tj_sqlite_fts_fold(V *scalar, V *options) {
    int64_t code = scalar->x.i, mode = options->x.i;
    if (code < 128) {
        if (code >= 'A' && code <= 'Z')
            return tj_int(code + 'a' - 'A');
        if ((code >= 'a' && code <= 'z') || (code >= '0' && code <= '9'))
            return scalar;
        return tj_int(-1);
    }
    if (mode == 3)
        return scalar;
    if (mode < 0 || mode > 2 || code > 0x10ffff)
        return tj_int(-1);
    size_t lo = 0, hi = sizeof(tj_fts_unicode_runs) / sizeof(tj_fts_unicode_runs[0]);
    while (lo < hi) {
        size_t center = lo + (hi - lo) / 2;
        if (code < tj_fts_unicode_runs[center].first)
            hi = center;
        else if (code > tj_fts_unicode_runs[center].last)
            lo = center + 1;
        else {
            int32_t delta = tj_fts_unicode_runs[center].fold[mode];
            if (delta == INT32_MIN)
                return tj_int(-1);
            if (delta == INT32_MIN + 1)
                return tj_int(-2);
            return delta ? tj_int(code + delta) : scalar;
        }
    }
    return tj_int(-1);
}

V *tj_sqlite_host_aggregate(V *name, V *arity) {
#ifdef TJ_SQLITE_C_HOST
    return tj_sqlite_host_dispatch(8, name, arity, NULL);
#else
    (void)name;
    (void)arity;
    return tj_bool(0);
#endif
}

V *tj_sqlite_host_window(V *name, V *arity) {
#ifdef TJ_SQLITE_C_HOST
    return tj_sqlite_host_dispatch(9, name, arity, NULL);
#else
    (void)name;
    (void)arity;
    return tj_bool(0);
#endif
}

/* Return the R-Tree coordinate bits after outward float32 conversion. */
V *tj_sqlite_rtree_float(V *value, V *upper) {
    if (!value || value->tag != F || !upper || upper->tag != B)
        return tj_throw(tj_string("Invalid SQLite R-Tree coordinate"));
    double number = value->x.f;
    if (!isfinite(number) || fabs(number) > FLT_MAX)
        return tj_throw(tj_string("SQLite R-Tree coordinate out of range"));
    float rounded = (float)number;
    if (upper->x.b && (double)rounded < number)
        rounded = (float)(number + fabs(number) / 8388608.0);
    if (!upper->x.b && (double)rounded > number)
        rounded = (float)(number - fabs(number) / 8388608.0);
    if (!isfinite(rounded))
        return tj_throw(tj_string("SQLite R-Tree coordinate out of range"));
    uint32_t bits;
    memcpy(&bits, &rounded, sizeof(bits));
    return tj_int(bits);
}

/* SQLite stores IEEE-754 values as eight big-endian bytes. SQL validates
 * decimal syntax before calling the C-locale conversion. */
V *tj_sqlite_real_parse(V *value) {
    if (!value || value->tag != S || !value->text_len || tj_text_has_nul(value))
        return tj_throw(tj_string("Invalid SQLite real literal"));
    locale_t c_locale = newlocale(LC_NUMERIC_MASK, "C", (locale_t)0);
    if (!c_locale)
        return tj_throw(tj_string("Cannot initialize SQLite numeric locale"));
    char *end;
    double number = strtod_l(value->x.s, &end, c_locale);
    freelocale(c_locale);
    if (end != value->x.s + value->text_len || isnan(number))
        return tj_throw(tj_string("Invalid SQLite real literal"));
    uint64_t bits;
    memcpy(&bits, &number, sizeof(bits));
    unsigned char data[8];
    for (size_t i = 0; i < 8; i++)
        data[i] = (unsigned char)(bits >> (56 - i * 8));
    return tj_bytes_copy(data, sizeof(data));
}

static double tj_sqlite_real_decode(const unsigned char *data) {
    uint64_t bits = 0;
    for (size_t i = 0; i < 8; i++)
        bits = (bits << 8) | data[i];
    double number;
    memcpy(&number, &bits, sizeof(number));
    return number;
}

V *tj_sqlite_real_integer(V *real) {
    if (!real || real->tag != Y || real->x.bytes.n != 8)
        return tj_throw(tj_string("Invalid SQLite real encoding"));
    double number = tj_sqlite_real_decode(real->x.bytes.p);
    /* The affinity conversion excludes the two int64 boundary values. */
    if (!(number > -0x1p63 && number < 0x1p63) || trunc(number) != number)
        return tj_array(0);
    return tj_array(1, tj_int((int64_t)number));
}

static int tj_sqlite_cmp_int_real(int64_t integer, double real) {
    if (real < -0x1p63)
        return 1;
    if (real >= 0x1p63)
        return -1;
    int64_t truncated = (int64_t)real;
    if (integer < truncated)
        return -1;
    if (integer > truncated)
        return 1;
    return ((double)truncated > real) - ((double)truncated < real);
}

V *tj_sqlite_numeric_compare(V *left, V *left_int, V *right, V *right_int) {
    if (!left || left->tag != Y || (left->x.bytes.n && left->x.bytes.n != 8) || !right ||
        right->tag != Y || (right->x.bytes.n && right->x.bytes.n != 8) || !left_int ||
        left_int->tag != I || !right_int || right_int->tag != I)
        return tj_throw(tj_string("Invalid SQLite numeric comparison"));
    int left_real = left->x.bytes.n != 0, right_real = right->x.bytes.n != 0;
    double a = left_real ? tj_sqlite_real_decode(left->x.bytes.p) : 0;
    double b = right_real ? tj_sqlite_real_decode(right->x.bytes.p) : 0;
    if (isnan(a) || isnan(b))
        return tj_throw(tj_string("Invalid SQLite NaN encoding"));
    if (left_real && right_real)
        return tj_int((a > b) - (a < b));
    if (left_real)
        return tj_int(-tj_sqlite_cmp_int_real(right_int->x.i, a));
    if (right_real)
        return tj_int(tj_sqlite_cmp_int_real(left_int->x.i, b));
    return tj_int((left_int->x.i > right_int->x.i) - (left_int->x.i < right_int->x.i));
}

V *tj_sqlite_real_float(V *real, V *integer) {
    if (!real || real->tag != Y || (real->x.bytes.n != 0 && real->x.bytes.n != 8) || !integer ||
        integer->tag != I)
        return tj_throw(tj_string("Invalid SQLite numeric encoding"));
    if (!real->x.bytes.n)
        return tj_float((double)integer->x.i);
    return tj_float(tj_sqlite_real_decode(real->x.bytes.p));
}

V *tj_sqlite_float_real(V *value) {
    if (!value || value->tag != F)
        return tj_throw(tj_string("Invalid SQLite floating-point value"));
    if (isnan(value->x.f))
        return tj_bytes_copy(NULL, 0);
    uint64_t bits;
    memcpy(&bits, &value->x.f, sizeof(bits));
    unsigned char data[8];
    for (size_t i = 0; i < 8; i++)
        data[i] = (unsigned char)(bits >> (56 - i * 8));
    return tj_bytes_copy(data, sizeof(data));
}

V *tj_sqlite_float_int(V *value) {
    if (!value || value->tag != F || isnan(value->x.f))
        return tj_throw(tj_string("Invalid SQLite integer conversion"));
    if (value->x.f <= -0x1p63)
        return tj_int(INT64_MIN);
    if (value->x.f >= 0x1p63)
        return tj_int(INT64_MAX);
    return tj_int((int64_t)value->x.f);
}

/* Empty result requests binary64 promotion. Divisors are checked in TJ. */
V *tj_sqlite_checked_integer(V *op, V *left, V *right) {
    if (!op || op->tag != I || !left || left->tag != I || !right || right->tag != I)
        return tj_throw(tj_string("Invalid SQLite integer operation"));
    int64_t a = left->x.i, b = right->x.i, result;
    if (op->x.i == 0) {
        if (__builtin_add_overflow(a, b, &result))
            return tj_array(0);
    } else if (op->x.i == 1) {
        if (__builtin_sub_overflow(a, b, &result))
            return tj_array(0);
    } else if (op->x.i == 2) {
        if (__builtin_mul_overflow(a, b, &result))
            return tj_array(0);
    } else if (op->x.i == 3) {
        if (b == 0)
            return tj_throw(tj_string("SQLite integer divisor is zero"));
        if (a == INT64_MIN && b == -1)
            return tj_array(0);
        result = a / b;
    } else {
        return tj_throw(tj_string("Invalid SQLite integer operator"));
    }
    return tj_array(1, tj_int(result));
}
