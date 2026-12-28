static pthread_mutex_t vfs_lock = PTHREAD_MUTEX_INITIALIZER;
static sqlite3_vfs *vfs_registry;
static sqlite3_vfs *vfs_default;

static sqlite3_vfs *registered_vfs(const char *name) {
    pthread_mutex_lock(&vfs_lock);
    sqlite3_vfs *match = vfs_default;
    if (name) {
        match = vfs_registry;
        while (match && strcmp(match->zName, name)) match = match->pNext;
    }
    pthread_mutex_unlock(&vfs_lock);
    return match;
}

sqlite3_vfs *sqlite3_vfs_find(const char *name) {
    return registered_vfs(name);
}

int sqlite3_vfs_register(sqlite3_vfs *vfs, int make_default) {
    if (!vfs || vfs->iVersion < 1 || !vfs->zName || !*vfs->zName ||
        vfs->szOsFile < (int)sizeof(sqlite3_file) || vfs->szOsFile > BYTE_LIMIT ||
        vfs->mxPathname < 1 || vfs->mxPathname > 4096 ||
        !vfs->xOpen || !vfs->xDelete || !vfs->xAccess || !vfs->xFullPathname) return SQLITE_MISUSE;
    pthread_mutex_lock(&vfs_lock);
    sqlite3_vfs *entry = vfs_registry;
    while (entry && strcmp(entry->zName, vfs->zName)) entry = entry->pNext;
    if (entry && entry != vfs) {
        pthread_mutex_unlock(&vfs_lock);
        return SQLITE_MISUSE;
    }
    if (!entry) {
        vfs->pNext = vfs_registry;
        vfs_registry = vfs;
    }
    if (make_default) vfs_default = vfs;
    pthread_mutex_unlock(&vfs_lock);
    return SQLITE_OK;
}

int sqlite3_vfs_unregister(sqlite3_vfs *vfs) {
    if (!vfs) return SQLITE_OK;
    pthread_mutex_lock(&vfs_lock);
    sqlite3_vfs **entry = &vfs_registry;
    while (*entry && *entry != vfs) entry = &(*entry)->pNext;
    if (*entry) {
        *entry = vfs->pNext;
        vfs->pNext = NULL;
        if (vfs_default == vfs) vfs_default = NULL;
    }
    pthread_mutex_unlock(&vfs_lock);
    return SQLITE_OK;
}

static char *vfs_full_path(sqlite3_vfs *vfs, const char *name) {
    int cap = vfs->mxPathname + 1;
    char *path = calloc((size_t)cap + 1, 1);
    if (!path) return NULL;
    int rc = vfs->xFullPathname(vfs, name, cap, path);
    if (rc || !path[0] || !memchr(path, 0, (size_t)cap)) {
        free(path);
        return NULL;
    }
    return path;
}

typedef struct HostVfsFile {
    struct HostVfsFile *next;
    sqlite3_file *file;
    sqlite3_vfs *vfs;
    char *path;
    uint64_t id;
    int writable;
} HostVfsFile;

/* The TJ database worker is the sole owner of the callback file handles. */
static HostVfsFile *vfs_files;
static uint64_t vfs_next_file = UINT64_C(1) << 62;

static HostVfsFile **find_vfs_file(V *handle) {
    if (!handle || handle->tag != I || handle->x.i < (INT64_C(1) << 62)) return NULL;
    HostVfsFile **entry = &vfs_files;
    while (*entry && (*entry)->id != (uint64_t)handle->x.i) entry = &(*entry)->next;
    return *entry ? entry : NULL;
}

static int path_suffix(const char *path, const char *suffix) {
    size_t length = strlen(path), width = strlen(suffix);
    return width <= length && !memcmp(path + length - width, suffix, width);
}

static int vfs_file_kind(const char *path) {
    if (active_db->filename && !strcmp(active_db->filename, path)) return SQLITE_OPEN_MAIN_DB;
    if (path_suffix(path, "-journal")) return SQLITE_OPEN_MAIN_JOURNAL;
    const char *super = strrchr(path, '-');
    if (super && !strncmp(super, "-mj", 3) && strlen(super) == 12) return SQLITE_OPEN_SUPER_JOURNAL;
    return SQLITE_OPEN_MAIN_DB;
}

static int vfs_close_file(HostVfsFile *entry) {
    int rc = SQLITE_OK;
    if (entry->file && entry->file->pMethods && entry->file->pMethods->xClose)
        rc = entry->file->pMethods->xClose(entry->file);
    free(entry->file);
    free(entry->path);
    free(entry);
    return rc;
}

static V *vfs_failure(int rc) {
    if ((rc & 0xff) == SQLITE_BUSY || (rc & 0xff) == SQLITE_LOCKED)
        return tj_throw(tj_string("SQLite VFS file lock is busy"));
    if ((rc & 0xff) == SQLITE_FULL)
        return tj_throw(tj_string("SQLite database is full"));
    if ((rc & 0xff) == SQLITE_READONLY)
        return tj_throw(tj_string("SQLite attempt to write a read-only database"));
    if ((rc & 0xff) == SQLITE_NOMEM) return tj_throw(tj_string("out of memory"));
    return tj_throw(tj_string("SQLite VFS I/O operation failed"));
}

static int vfs_valid_methods(const sqlite3_io_methods *io, int read_only) {
    return io && io->iVersion > 0 && io->xClose && io->xRead && io->xFileSize && io->xLock &&
           (read_only || (io->xWrite && io->xTruncate && io->xSync));
}

static V *vfs_open_file(sqlite3_vfs *vfs, V *path, int read_only, int create, int exclusive, int lock) {
    if (!path || path->tag != S || tj_text_has_nul(path) || !path->text_len || path->text_len > 4096)
        return tj_throw(tj_string("Invalid SQLite VFS filename"));
    if (vfs_next_file > INT64_MAX) return tj_throw(tj_string("SQLite VFS file handle limit exceeded"));
    HostVfsFile *entry = calloc(1, sizeof(*entry));
    if (!entry) return vfs_failure(SQLITE_NOMEM);
    entry->file = calloc(1, (size_t)vfs->szOsFile);
    entry->path = calloc(path->text_len + 2, 1);
    if (!entry->file || !entry->path) {
        vfs_close_file(entry);
        return vfs_failure(SQLITE_NOMEM);
    }
    memcpy(entry->path, path->x.s, path->text_len);
    entry->vfs = vfs;
    entry->writable = !read_only;
    int flags = read_only ? SQLITE_OPEN_READONLY : SQLITE_OPEN_READWRITE;
    if (create) flags |= SQLITE_OPEN_CREATE;
    if (exclusive) flags |= SQLITE_OPEN_EXCLUSIVE;
    flags |= vfs_file_kind(entry->path);
    int actual = flags;
    int rc = vfs->xOpen(vfs, entry->path, entry->file, flags, &actual);
    const sqlite3_io_methods *io = entry->file->pMethods;
    if (!rc && !vfs_valid_methods(io, read_only)) rc = SQLITE_IOERR;
    if (!rc && !read_only && (actual & SQLITE_OPEN_READONLY)) rc = SQLITE_READONLY;
    if (!rc && lock) {
        rc = io->xLock(entry->file, SQLITE_LOCK_SHARED);
        if (!rc && !read_only) rc = io->xLock(entry->file, SQLITE_LOCK_RESERVED);
        if (!rc && !read_only) rc = io->xLock(entry->file, SQLITE_LOCK_EXCLUSIVE);
    }
    if (rc) {
        vfs_close_file(entry);
        if ((rc & 0xff) == SQLITE_BUSY || (rc & 0xff) == SQLITE_LOCKED)
            return tj_int(read_only ? -2 : -1);
        if ((rc & 0xff) == SQLITE_CANTOPEN) return tj_int(-1);
        return vfs_failure(rc);
    }
    entry->id = vfs_next_file++;
    entry->next = vfs_files;
    vfs_files = entry;
    return tj_int((int64_t)entry->id);
}

static V *vfs_read(sqlite3_file *file, V *offset, V *length) {
    if (!offset || offset->tag != I || offset->x.i < 0 || offset->x.i > (INT64_C(1) << 40) ||
        !length || length->tag != I || length->x.i < 0 || length->x.i > 65560)
        return tj_throw(tj_string("Invalid SQLite VFS read bounds"));
    const sqlite3_io_methods *io = file->pMethods;
    sqlite3_int64 size;
    int rc = io->xFileSize(file, &size);
    if (rc || size < 0) return vfs_failure(rc ? rc : SQLITE_IOERR);
    sqlite3_int64 available = offset->x.i < size ? size - offset->x.i : 0;
    int bytes = (int)(available < length->x.i ? available : length->x.i);
    unsigned char *data = malloc(bytes ? (size_t)bytes : 1);
    if (!data) return vfs_failure(SQLITE_NOMEM);
    if (bytes) rc = io->xRead(file, data, bytes, offset->x.i);
    V *result = rc ? vfs_failure(rc) : tj_bytes_copy(data, (size_t)bytes);
    free(data);
    return result;
}

static V *tj_sqlite_vfs_dispatch(enum tj_sqlite_vfs_op op, V *a, V *b, V *c, V *d) {
    sqlite3_vfs *vfs = active_db ? active_db->vfs : NULL;
    if (!vfs) return NULL;
    if (op == TJ_VFS_WAL_ENTER)
        return tj_throw(tj_string("SQLite custom VFS WAL is unsupported"));
    if (op == TJ_VFS_OPEN || op == TJ_VFS_OPEN_READ) {
        int read_only = op == TJ_VFS_OPEN_READ;
        if (!b || b->tag != B || (!read_only && (!c || c->tag != B || !d || d->tag != B)))
            return tj_throw(tj_string("Invalid SQLite VFS open options"));
        return vfs_open_file(vfs, a, read_only, !read_only && b->x.b, !read_only && c->x.b,
                             read_only ? b->x.b : d->x.b);
    }
    if (op == TJ_VFS_EXISTS || op == TJ_VFS_FULL_PATH || op == TJ_VFS_SYNC_PARENT) {
        if (!a || a->tag != S || tj_text_has_nul(a))
            return tj_throw(tj_string("Invalid SQLite VFS filename"));
        if (op == TJ_VFS_SYNC_PARENT) return tj_null();
        if (op == TJ_VFS_FULL_PATH) {
            char *path = vfs_full_path(vfs, a->x.s);
            if (!path) return vfs_failure(SQLITE_CANTOPEN);
            V *answer = tj_string(path);
            free(path);
            return answer;
        }
        int found = 0;
        int rc = vfs->xAccess(vfs, a->x.s, SQLITE_ACCESS_EXISTS, &found);
        return rc ? vfs_failure(rc) : tj_bool(found != 0);
    }
    HostVfsFile **slot = find_vfs_file(a);
    if (!slot || (*slot)->vfs != vfs) return tj_throw(tj_string("Invalid SQLite VFS handle"));
    HostVfsFile *entry = *slot;
    sqlite3_file *file = entry->file;
    const sqlite3_io_methods *io = file->pMethods;
    int rc;
    switch (op) {
        case TJ_VFS_READ:
            return vfs_read(file, b, c);
        case TJ_VFS_WRITE:
            if (!entry->writable) return vfs_failure(SQLITE_READONLY);
            if (!b || b->tag != I || b->x.i < 0 || b->x.i > (INT64_C(1) << 40) ||
                !c || c->tag != Y || c->x.bytes.n > 65560) return vfs_failure(SQLITE_IOERR);
            rc = io->xWrite(file, c->x.bytes.p, (int)c->x.bytes.n, b->x.i);
            break;
        case TJ_VFS_SYNC:
            if (!entry->writable) return vfs_failure(SQLITE_READONLY);
            rc = io->xSync(file, SQLITE_SYNC_FULL);
            break;
        case TJ_VFS_TRUNCATE:
            if (!entry->writable) return vfs_failure(SQLITE_READONLY);
            if (!b || b->tag != I || b->x.i < 0 || b->x.i > (INT64_C(1) << 40))
                return vfs_failure(SQLITE_IOERR);
            rc = io->xTruncate(file, b->x.i);
            break;
        case TJ_VFS_CLOSE:
            *slot = entry->next;
            rc = vfs_close_file(entry);
            break;
        case TJ_VFS_UNLINK:
            if (!b || b->tag != S || tj_text_has_nul(b) || strcmp(entry->path, b->x.s))
                return vfs_failure(SQLITE_IOERR);
            rc = vfs->xDelete(vfs, entry->path, 1);
            break;
        case TJ_VFS_SIZE: {
            sqlite3_int64 size;
            rc = io->xFileSize(file, &size);
            return rc || size < 0 ? vfs_failure(rc ? rc : SQLITE_IOERR) : tj_int(size);
        }
        case TJ_VFS_LOCK_SHARED:
            if (!b || b->tag != I || b->x.i != 0x40000002 ||
                !c || c->tag != I || c->x.i != 510) return vfs_failure(SQLITE_IOERR);
            return tj_bool(io->xLock(file, SQLITE_LOCK_SHARED) == SQLITE_OK);
        default:
            return vfs_failure(SQLITE_IOERR);
    }
    return rc ? vfs_failure(rc) : tj_null();
}
