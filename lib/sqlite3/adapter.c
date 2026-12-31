/* Compile the runtime into this translation unit so the bridge uses its
 * managed value constructors and precise native GC shadow frames. */
#define TJ_SQLITE_C_HOST 1
#include "tj_runtime.c"
#include "sqlite3.h"

extern V *tj_fn_sqliteBridgeConnections(void);
extern V *tj_fn_sqliteBridgeCall(V *, V *);

enum { BYTE_LIMIT = 67108864, PARAM_LIMIT = 8192 };
typedef struct {
    const unsigned char *data;
    size_t bytes;
    uint64_t bits;
    int type;
} Cell;

typedef struct {
    unsigned char *data;
    size_t bytes;
} Packet;

typedef struct HostFunction HostFunction;
typedef struct HostModule HostModule;
typedef struct HostCollation HostCollation;

struct sqlite3 {
    HostFunction *functions;
    HostModule *modules;
    HostCollation *collations;
    int (*commit_callback)(void *);
    void *commit_data;
    void (*rollback_callback)(void *);
    void *rollback_data;
    void *deserialize_owner;
    sqlite3_stmt *first_statement;
    sqlite3_vfs *vfs;
    char *filename;
    int (*busy_callback)(void *, int);
    void *busy_data;
    sqlite3_int64 total_changes;
    uint32_t id;
    int opened, zombie, statements, execs, code, changes, autocommit, readonly;
    int busy_ms, extended, backup_refs, backup_destination;
    char error[384];
};

typedef struct {
    size_t start, end;
    int slot;
} ParameterUse;

typedef struct {
    char **names;
    ParameterUse *uses;
    int highest, used;
    int name_capacity, slot_capacity;
} Parameters;

struct sqlite3_stmt {
    sqlite3 *db;
    sqlite3_stmt *next, *previous;
    char *sql, *engine_sql;
    Parameters parameters;
    Cell *bindings;
    int stepped, row, columns, rows;
    int status, readonly;
    char **names;
    Cell *values;
};

typedef struct {
    sqlite3 *db;
    const unsigned char *input;
    size_t input_size;
    Packet output;
    int status;
    char error[384];
} Job;

static pthread_mutex_t call_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t worker_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t worker_signal = PTHREAD_COND_INITIALIZER;
static pthread_once_t worker_once = PTHREAD_ONCE_INIT;
static pthread_t worker;
static Job *pending;
static _Thread_local sqlite3 *active_db;
static int worker_status, worker_ready, stopping;
static _Atomic uint64_t next_id = 1;

static int error(sqlite3 *db, int rc, const char *message) {
    if (db) {
        db->code = rc;
        snprintf(db->error, sizeof(db->error), "%s", message);
    }
    return db && db->extended ? rc : rc & 0xff;
}

static int engine_error(const char *message) {
    if (strstr(message, "snapshot conflict")) return SQLITE_BUSY_SNAPSHOT;
    if (strstr(message, "busy") || strstr(message, "retry snapshot")) return SQLITE_BUSY;
    if (!strcmp(message, "SQLite backup source is locked in a transaction")) return SQLITE_LOCKED;
    if (strstr(message, "attempt to write a read-only") || strstr(message, "read-only WAL backup") || strstr(message, "read-only memory backup")) return SQLITE_READONLY;
    if (!strcmp(message, "out of memory")) return SQLITE_NOMEM;
    if (strstr(message, "database is full")) return SQLITE_FULL;
    if (strstr(message, "Invalid SQLite memory image")) return SQLITE_CORRUPT;
    if (strstr(message, "constraint")) return SQLITE_CONSTRAINT;
    if (strstr(message, "too large")) return SQLITE_TOOBIG;
    if (strstr(message, "SQLite VFS I/O")) return SQLITE_IOERR;
    return SQLITE_ERROR;
}

static void run_job(Job *job, void **roots) {
    roots[1] = tj_bytes_copy(job->input, job->input_size);
    active_db = job->db;
    if (!tj_has_error())
        roots[2] = tj_fn_sqliteBridgeCall(roots[0], roots[1]);
    active_db = NULL;
    if (tj_has_error()) {
        V *reason = tj_take_error();
        const char *message = reason->tag == TJ_ERROR_VALUE
                                  ? tj_error_message(reason)->x.s
                                  : "TJ SQLite error";
        snprintf(job->error, sizeof(job->error), "%s", message);
        job->status = engine_error(job->error);
    } else {
        V *v = roots[2];
        if (!v || v->tag != Y) {
            job->status = SQLITE_ERROR;
            snprintf(job->error, sizeof(job->error), "Invalid TJ SQLite result");
        } else {
            job->output.data = malloc(v->x.bytes.n ? v->x.bytes.n : 1);
            if (!job->output.data) {
                job->status = SQLITE_NOMEM;
                snprintf(job->error, sizeof(job->error), "out of memory");
            } else {
                job->output.bytes = v->x.bytes.n;
                memcpy(job->output.data, v->x.bytes.p, v->x.bytes.n);
            }
        }
    }
    roots[1] = roots[2] = NULL;
}

static void *engine_worker(void *unused) {
    (void)unused;
    void *roots[3] = {NULL, NULL, NULL};
    TJGCFrame frame;
    tj_gc_enter(&frame, roots, 3);
    roots[0] = tj_fn_sqliteBridgeConnections();
    pthread_mutex_lock(&worker_lock);
    worker_status = tj_has_error() ? SQLITE_NOMEM : SQLITE_OK;
    if (tj_has_error()) (void)tj_take_error();
    worker_ready = 1;
    pthread_cond_broadcast(&worker_signal);
    while (!stopping) {
        while (!stopping && !pending)
            pthread_cond_wait(&worker_signal, &worker_lock);
        if (!stopping) {
            run_job(pending, roots);
            pending = NULL;
            pthread_cond_broadcast(&worker_signal);
        }
    }
    pthread_mutex_unlock(&worker_lock);
    tj_gc_leave(&frame);
    tj_runtime_shutdown();
    return NULL;
}

static void stop_worker(void) {
    pthread_mutex_lock(&call_lock);
    pthread_mutex_lock(&worker_lock);
    stopping = 1;
    pthread_cond_broadcast(&worker_signal);
    pthread_mutex_unlock(&worker_lock);
    pthread_join(worker, NULL);
    pthread_mutex_unlock(&call_lock);
}

static void start_worker(void) {
    if (pthread_create(&worker, NULL, engine_worker, NULL)) {
        worker_status = SQLITE_NOMEM;
        return;
    }
    pthread_mutex_lock(&worker_lock);
    while (!worker_ready)
        pthread_cond_wait(&worker_signal, &worker_lock);
    pthread_mutex_unlock(&worker_lock);
    if (atexit(stop_worker)) {
        stop_worker();
        worker_status = SQLITE_NOMEM;
    }
}

static int exchange_once(sqlite3 *db, Packet input, Packet *output) {
    if (active_db)
        return error(db, SQLITE_MISUSE, "SQLite callback cannot reenter the TJ worker");
    pthread_once(&worker_once, start_worker);
    if (worker_status)
        return error(db, worker_status, "Cannot start TJ SQLite runtime");
    Job job = {.db = db, .input = input.data, .input_size = input.bytes};
    pthread_mutex_lock(&call_lock);
    pthread_mutex_lock(&worker_lock);
    pending = &job;
    pthread_cond_broadcast(&worker_signal);
    while (pending)
        pthread_cond_wait(&worker_signal, &worker_lock);
    pthread_mutex_unlock(&worker_lock);
    pthread_mutex_unlock(&call_lock);
    *output = job.output;
    if (job.status == SQLITE_CONSTRAINT && !strcmp(job.error, "SQLite commit hook rejected the transaction constraint"))
        db->autocommit = 1;
    return error(db, job.status, job.status ? job.error : "not an error");
}

static uint64_t wall_milliseconds(void) {
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now)) return 0;
    return (uint64_t)now.tv_sec * 1000 + (uint64_t)now.tv_nsec / 1000000;
}

static int exchange(sqlite3 *db, Packet input, Packet *output) {
    if (!db->busy_ms && !db->busy_callback) return exchange_once(db, input, output);
    uint64_t start = wall_milliseconds();
    int attempts = 0;
    for (;;) {
        int rc = exchange_once(db, input, output);
        if (db->code != SQLITE_BUSY) return rc;
        if (db->busy_callback) {
            if (!db->busy_callback(db->busy_data, attempts++)) return rc;
            continue;
        }
        uint64_t now = wall_milliseconds();
        if (!start || now - start >= (uint64_t)db->busy_ms)
            return rc;
        unsigned wait = (unsigned)((uint64_t)db->busy_ms - (now - start));
        if (wait > 5) wait = 5;
        struct timespec delay = {.tv_nsec = (long)wait * 1000000};
        nanosleep(&delay, NULL);
    }
}

static unsigned char *put(unsigned char *p, uint64_t value, int width) {
    for (int i = width - 1; i >= 0; --i) {
        p[i] = (unsigned char)value;
        value >>= 8;
    }
    return p + width;
}

static uint64_t get(const unsigned char *p, int width) {
    uint64_t value = 0;
    for (int i = 0; i < width; ++i)
        value = (value << 8) | p[i];
    return value;
}

static int connection_request(sqlite3 *db, int op, const char *path) {
    size_t bytes = path ? strlen(path) : 0;
    if (bytes > 4096) return error(db, SQLITE_CANTOPEN, "SQLite filename too long");
    unsigned char request[4101];
    put(request, db->id, 4);
    request[4] = (unsigned char)op;
    if (bytes) memcpy(request + 5, path, bytes);
    Packet result = {0};
    int rc = exchange(db, (Packet){request, 5 + bytes}, &result);
    free(result.data);
    return rc;
}

/* Canonicalize the parent so alternate spellings share the same lock identity.
 * The TJ pager opens the final component with O_NOFOLLOW. */
static char *database_path(const char *path) {
    char *copy = strdup(path);
    if (!copy) return NULL;
    char *name = strrchr(copy, '/');
    char *parent = NULL;
    if (!name) {
        parent = realpath(".", NULL);
        name = copy;
    } else if (name == copy) {
        parent = strdup("/");
        ++name;
    } else {
        *name++ = 0;
        parent = realpath(copy, NULL);
    }
    char *result = NULL;
    if (parent && *name && strcmp(name, ".") && strcmp(name, "..")) {
        size_t bytes = strlen(parent) + strlen(name) + 2;
        result = malloc(bytes);
        if (result) snprintf(result, bytes, "%s%s%s", parent, !strcmp(parent, "/") ? "" : "/", name);
    }
    free(parent);
    free(copy);
    return result;
}

static sqlite3_vfs *registered_vfs(const char *);
static char *vfs_full_path(sqlite3_vfs *, const char *);

int sqlite3_open_v2(const char *filename, sqlite3 **out, int flags, const char *vfs) {
    if (!out) return SQLITE_MISUSE;
    *out = NULL;
    sqlite3 *db = calloc(1, sizeof(*db));
    if (!db) return SQLITE_NOMEM;
    *out = db;
    db->autocommit = 1;
    uint64_t id = atomic_fetch_add(&next_id, 1);
    if (id > UINT32_MAX || !filename)
        return error(db, SQLITE_MISUSE, "Invalid TJ SQLite open options");
    if (flags & ~(SQLITE_OPEN_READONLY | SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE | SQLITE_OPEN_MEMORY))
        return error(db, SQLITE_MISUSE, "Unsupported TJ SQLite open flags");
    int access = flags & (SQLITE_OPEN_READONLY | SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE);
    if (access != SQLITE_OPEN_READONLY && access != SQLITE_OPEN_READWRITE &&
        access != (SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE))
        return error(db, SQLITE_MISUSE, "Invalid SQLite access flags");
    db->readonly = access == SQLITE_OPEN_READONLY;
    db->id = (uint32_t)id;
    db->vfs = registered_vfs(vfs);
    if (vfs && !db->vfs)
        return error(db, SQLITE_ERROR, "No such SQLite VFS");
    char *path = NULL;
    if (*filename && strcmp(filename, ":memory:") && !(flags & SQLITE_OPEN_MEMORY)) {
        path = db->vfs ? vfs_full_path(db->vfs, filename) : database_path(filename);
        if (!path) return error(db, SQLITE_CANTOPEN, "Cannot resolve SQLite database path");
    }
    db->filename = path;
    int rc = connection_request(db, db->readonly ? 5 : (flags & SQLITE_OPEN_CREATE) ? 2 : 1, path);
    if (rc == SQLITE_ERROR) {
        db->code = SQLITE_CANTOPEN;
        return db->code;
    }
    db->opened = rc == SQLITE_OK;
    return rc;
}

int sqlite3_open(const char *filename, sqlite3 **out) {
    return sqlite3_open_v2(filename, out, SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE, NULL);
}

static void free_host_callbacks(sqlite3 *db);

static int close_now(sqlite3 *db) {
    int rc = db->opened ? connection_request(db, 3, NULL) : SQLITE_OK;
    if (!rc) {
        free_host_callbacks(db);
        free(db->deserialize_owner);
        free(db->filename);
        free(db);
    }
    return rc;
}

int sqlite3_close(sqlite3 *db) {
    if (!db) return SQLITE_OK;
    if (db->statements || db->execs || db->backup_refs)
        return error(db, SQLITE_BUSY, "Unfinalized SQLite statements");
    return close_now(db);
}

int sqlite3_close_v2(sqlite3 *db) {
    if (!db) return SQLITE_OK;
    if (db->statements || db->execs || db->backup_refs) {
        db->zombie = 1;
        return SQLITE_OK;
    }
    return close_now(db);
}

static void free_parameters(Parameters *params) {
    for (int i = 0; i < params->highest; ++i)
        free(params->names[i]);
    free(params->names);
    free(params->uses);
}

static int is_parameter_name(unsigned char c) {
    return isalnum(c) || c >= 128 || c == '_' || c == '$';
}

static int record_parameter(Parameters *params, const char *token, size_t start, size_t width) {
    int slot = 0;
    if (token[0] == '?' && width > 1) {
        for (size_t i = 1; i < width; ++i) {
            slot = slot * 10 + token[i] - '0';
            if (slot > PARAM_LIMIT) return SQLITE_RANGE;
        }
        if (!slot) return SQLITE_RANGE;
    } else if (token[0] != '?') {
        for (int i = 0; i < params->highest; ++i) {
            const char *name = params->names[i];
            if (name && strlen(name) == width && !memcmp(name, token, width)) {
                slot = i + 1;
                break;
            }
        }
    }
    if (!slot) slot = params->highest + 1;
    if (slot > PARAM_LIMIT || params->used == PARAM_LIMIT) return SQLITE_RANGE;
    if (slot > params->name_capacity) {
        int capacity = params->name_capacity ? params->name_capacity * 2 : 8;
        if (capacity < slot) capacity = slot;
        char **names = realloc(params->names, (size_t)capacity * sizeof(*names));
        if (!names) return SQLITE_NOMEM;
        memset(names + params->name_capacity, 0,
               (size_t)(capacity - params->name_capacity) * sizeof(*names));
        params->names = names;
        params->name_capacity = capacity;
    }
    if (slot > params->highest) params->highest = slot;
    if (width > 1 && !params->names[slot-1]) {
        params->names[slot-1] = strndup(token, width);
        if (!params->names[slot-1]) return SQLITE_NOMEM;
    }
    if (params->used == params->slot_capacity) {
        int capacity = params->slot_capacity ? params->slot_capacity * 2 : 8;
        ParameterUse *uses = realloc(params->uses, (size_t)capacity * sizeof(*uses));
        if (!uses) return SQLITE_NOMEM;
        params->uses = uses;
        params->slot_capacity = capacity;
    }
    params->uses[params->used++] = (ParameterUse){start, start + width, slot - 1};
    return SQLITE_OK;
}

static int scan_parameter(char *sql, size_t n, size_t start, size_t *pos, Parameters *params) {
    size_t i = *pos;
    char prefix = sql[start];
    if (prefix == '?') {
        while (i < n && sql[i] >= '0' && sql[i] <= '9') ++i;
    } else {
        while (i < n && is_parameter_name((unsigned char)sql[i])) ++i;
        if (prefix == '$') {
            while (i + 1 < n && sql[i] == ':' && sql[i+1] == ':') {
                i += 2;
                while (i < n && is_parameter_name((unsigned char)sql[i])) ++i;
            }
            if (i < n && sql[i] == '(') {
                while (++i < n && sql[i] != ')' && !isspace((unsigned char)sql[i])) {}
                if (i == n || sql[i] != ')') return SQLITE_ERROR;
                ++i;
            }
        }
        if (i == start + 1) return SQLITE_ERROR;
    }
    int rc = record_parameter(params, sql + start, start, i - start);
    if (rc) return rc;
    sql[start] = '?';
    memset(sql + start + 1, ' ', i - start - 1);
    *pos = i;
    return SQLITE_OK;
}

/* Delimit one statement while ignoring quotes and comments. A trigger body
 * begins after CREATE TRIGGER and closes with a standalone END after a ';'. */
static int statement_span(char *sql, size_t n, size_t *span, Parameters *parameters, int *nonempty) {
    size_t i = 0;
    int words = 0, create = 0, trigger = 0, after_semicolon = 0, trigger_end = 0;
    while (i < n) {
        unsigned char c = (unsigned char)sql[i++];
        if (c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\f') continue;
        if (c == '-' && i < n && sql[i] == '-') {
            while (i < n && sql[i] != '\n') ++i;
            continue;
        }
        if (c == '/' && i < n && sql[i] == '*') {
            ++i;
            while (i + 1 < n && !(sql[i] == '*' && sql[i+1] == '/')) ++i;
            if (i + 1 >= n) return SQLITE_ERROR;
            i += 2;
            continue;
        }
        if (c == ';') {
            if (!trigger || trigger_end) break;
            after_semicolon = 1;
            continue;
        }
        *nonempty = 1;
        if (c == '\'' || c == '"' || c == '`' || c == '[') {
            char quote = c == '[' ? ']' : (char)c;
            int ended = 0;
            while (i < n) {
                if (sql[i++] != quote) continue;
                if (quote != ']' && i < n && sql[i] == quote) {
                    ++i;
                    continue;
                }
                ended = 1;
                break;
            }
            if (!ended) return SQLITE_ERROR;
        } else if (isalpha(c) || c >= 128 || c == '_') {
            size_t start = i - 1;
            while (i < n && is_parameter_name((unsigned char)sql[i])) ++i;
            size_t width = i - start;
            if (!words)
                create = width == 6 && !strncasecmp(sql + start, "create", width);
            if (words == 1 && create)
                trigger = width == 7 && !strncasecmp(sql + start, "trigger", width);
            if (trigger && after_semicolon && width == 3 && !strncasecmp(sql + start, "end", width))
                trigger_end = 1;
            ++words;
        } else if (c == '?' || c == ':' || c == '@' || c == '$') {
            int rc = scan_parameter(sql, n, i - 1, &i, parameters);
            if (rc) return rc;
        }
        after_semicolon = 0;
    }
    *span = i;
    return SQLITE_OK;
}

static int execute_statement(sqlite3_stmt *, int);

int sqlite3_prepare_v2(sqlite3 *db, const char *sql, int bytes, sqlite3_stmt **out, const char **tail) {
    if (!out) return SQLITE_MISUSE;
    *out = NULL;
    if (tail) *tail = sql;
    if (!db || !db->opened || db->zombie || !sql) return SQLITE_MISUSE;
    if (db->backup_destination) return error(db, SQLITE_BUSY, "SQLite destination is in backup");
    size_t n = bytes < 0 ? strlen(sql) : strnlen(sql, (size_t)bytes);
    if (n > BYTE_LIMIT) return error(db, SQLITE_TOOBIG, "SQLite SQL text too large");
    char *engine = strndup(sql, n);
    if (!engine) return error(db, SQLITE_NOMEM, "out of memory");
    size_t span = 0;
    int nonempty = 0;
    Parameters parameters = {0};
    int rc = statement_span(engine, n, &span, &parameters, &nonempty);
    if (rc || !nonempty) {
        free_parameters(&parameters);
        free(engine);
        if (rc == SQLITE_OK) {
            if (tail) *tail = sql + span;
            return error(db, SQLITE_OK, "not an error");
        }
        const char *message = "Invalid or unterminated SQLite SQL token";
        if (rc == SQLITE_RANGE) message = "SQLite parameter index or count exceeds supported range";
        if (rc == SQLITE_NOMEM) message = "out of memory";
        return error(db, rc, message);
    }
    if (tail) *tail = sql + span;
    engine[span] = 0;
    sqlite3_stmt *stmt = calloc(1, sizeof(*stmt));
    char *copy = strndup(sql, span);
    Cell *bindings = parameters.highest ? calloc((size_t)parameters.highest, sizeof(*bindings)) : NULL;
    if (!stmt || !copy || (parameters.highest && !bindings)) {
        free(stmt);
        free(copy);
        free(bindings);
        free(engine);
        free_parameters(&parameters);
        return error(db, SQLITE_NOMEM, "out of memory");
    }
    stmt->db = db;
    stmt->sql = copy;
    stmt->engine_sql = engine;
    stmt->bindings = bindings;
    stmt->parameters = parameters;
    stmt->row = -1;
    stmt->next = db->first_statement;
    if (stmt->next) stmt->next->previous = stmt;
    db->first_statement = stmt;
    ++db->statements;
    rc = execute_statement(stmt, 6);
    if (rc) {
        sqlite3_finalize(stmt);
        return rc;
    }
    *out = stmt;
    return error(db, SQLITE_OK, "not an error");
}

int sqlite3_prepare_v3(sqlite3 *db, const char *sql, int bytes, unsigned flags,
                       sqlite3_stmt **out, const char **tail) {
    if (flags & ~(SQLITE_PREPARE_PERSISTENT | SQLITE_PREPARE_NORMALIZE)) {
        if (out) *out = NULL;
        if (tail) *tail = sql;
        return error(db, SQLITE_MISUSE, "Unsupported SQLite prepare flags");
    }
    return sqlite3_prepare_v2(db, sql, bytes, out, tail);
}

static void clear_cell(Cell *cell) {
    free((void *)cell->data);
    *cell = (Cell){0};
}

static int bind_slot(sqlite3_stmt *stmt, int index, Cell **out) {
    if (!stmt) return SQLITE_MISUSE;
    if (stmt->stepped) return error(stmt->db, SQLITE_MISUSE, "Reset SQLite statement before binding");
    if (index < 1 || index > stmt->parameters.highest)
        return error(stmt->db, SQLITE_RANGE, "SQLite binding index out of range");
    *out = &stmt->bindings[index-1];
    return SQLITE_OK;
}

static int bind_number(sqlite3_stmt *stmt, int index, int type, uint64_t bits) {
    Cell *cell;
    int rc = bind_slot(stmt, index, &cell);
    if (rc) return rc;
    clear_cell(cell);
    cell->type = type;
    cell->bits = bits;
    return error(stmt->db, SQLITE_OK, "not an error");
}

int sqlite3_bind_null(sqlite3_stmt *s, int i) { return bind_number(s, i, SQLITE_NULL, 0); }
int sqlite3_bind_int(sqlite3_stmt *s, int i, int v) { return sqlite3_bind_int64(s, i, v); }
int sqlite3_bind_int64(sqlite3_stmt *s, int i, sqlite3_int64 v) { return bind_number(s, i, SQLITE_INTEGER, (uint64_t)v); }
int sqlite3_bind_double(sqlite3_stmt *stmt, int index, double value) {
    if (isnan(value)) return sqlite3_bind_null(stmt, index);
    uint64_t bits;
    memcpy(&bits, &value, sizeof(bits));
    return bind_number(stmt, index, SQLITE_FLOAT, bits);
}

static int bind_data(sqlite3_stmt *stmt, int index, int type, const void *data, int bytes, sqlite3_destructor_type destroy) {
    if (!data) return sqlite3_bind_null(stmt, index);
    Cell *cell;
    int rc = bind_slot(stmt, index, &cell);
    if (!rc) {
        size_t n = bytes < 0 && type == SQLITE_TEXT ? strlen(data) : (size_t)bytes;
        if (n > BYTE_LIMIT) {
            rc = error(stmt->db, SQLITE_TOOBIG, "SQLite binding too large");
        } else {
            unsigned char *copy = malloc(n + 1);
            if (!copy) {
                rc = error(stmt->db, SQLITE_NOMEM, "out of memory");
            } else {
                memcpy(copy, data, n);
                copy[n] = 0;
                clear_cell(cell);
                *cell = (Cell){.data = copy, .bytes = n, .type = type};
                rc = error(stmt->db, SQLITE_OK, "not an error");
            }
        }
    }
    if (bytes >= 0 && destroy != SQLITE_STATIC && destroy != SQLITE_TRANSIENT)
        destroy((void *)data);
    return rc;
}

int sqlite3_bind_text(sqlite3_stmt *s, int i, const char *v, int n, sqlite3_destructor_type d) { return bind_data(s,i,SQLITE_TEXT,v,n,d); }
int sqlite3_bind_blob(sqlite3_stmt *s, int i, const void *v, int n, sqlite3_destructor_type d) { return bind_data(s,i,SQLITE_BLOB,v,n,d); }
int sqlite3_bind_zeroblob64(sqlite3_stmt *stmt, int index, sqlite3_uint64 bytes) {
    Cell *cell;
    int rc = bind_slot(stmt, index, &cell);
    if (rc) return rc;
    if (bytes > BYTE_LIMIT) return error(stmt->db, SQLITE_TOOBIG, "SQLite binding too large");
    unsigned char *data = calloc((size_t)bytes + 1, 1);
    if (!data) return error(stmt->db, SQLITE_NOMEM, "out of memory");
    clear_cell(cell);
    *cell = (Cell){.data = data, .bytes = (size_t)bytes, .type = SQLITE_BLOB};
    return error(stmt->db, SQLITE_OK, "not an error");
}

int sqlite3_bind_zeroblob(sqlite3_stmt *stmt, int index, int bytes) {
    return sqlite3_bind_zeroblob64(stmt, index, bytes < 0 ? 0 : (unsigned)bytes);
}

int sqlite3_bind_parameter_count(sqlite3_stmt *stmt) { return stmt ? stmt->parameters.highest : 0; }

const char *sqlite3_bind_parameter_name(sqlite3_stmt *stmt, int index) {
    if (!stmt || index < 1 || index > stmt->parameters.highest) return NULL;
    return stmt->parameters.names[index-1];
}

int sqlite3_bind_parameter_index(sqlite3_stmt *stmt, const char *name) {
    if (stmt && name)
        for (int i = 0; i < stmt->parameters.highest; ++i) {
            const char *candidate = stmt->parameters.names[i];
            if (candidate && !strcmp(candidate, name)) return i + 1;
        }
    return 0;
}

const char *sqlite3_sql(sqlite3_stmt *stmt) { return stmt ? stmt->sql : NULL; }

int sqlite3_clear_bindings(sqlite3_stmt *stmt) {
    if (!stmt) return SQLITE_MISUSE;
    for (int i = 0; i < stmt->parameters.highest; ++i) clear_cell(&stmt->bindings[i]);
    return error(stmt->db, SQLITE_OK, "not an error");
}

/* Decode a length-prefixed field into a C-owned NUL-terminated buffer.
 * The terminator is excluded from lengths returned through column_bytes. */
static int read_field(const unsigned char **cursor, const unsigned char *end, Cell *cell) {
    if (end - *cursor < 4) return SQLITE_CORRUPT;
    size_t n = get(*cursor, 4);
    *cursor += 4;
    if ((size_t)(end - *cursor) < n) return SQLITE_CORRUPT;
    unsigned char *copy = malloc(n + 1);
    if (!copy) return SQLITE_NOMEM;
    memcpy(copy, *cursor, n);
    copy[n] = 0;
    *cursor += n;
    cell->data = copy;
    cell->bytes = n;
    return SQLITE_OK;
}

static void clear_result(sqlite3_stmt *stmt, int clear_names) {
    if (stmt->values) {
        size_t cells = (size_t)stmt->rows * (size_t)stmt->columns;
        for (size_t i = 0; i < cells; ++i) clear_cell(&stmt->values[i]);
        free(stmt->values);
    }
    stmt->values = NULL;
    stmt->rows = 0;
    stmt->row = -1;
    if (clear_names) {
        if (stmt->names) {
            for (int i = 0; i < stmt->columns; ++i) free(stmt->names[i]);
            free(stmt->names);
        }
        stmt->names = NULL;
        stmt->columns = 0;
    }
}

static int decode_result(sqlite3_stmt *stmt, Packet result, int op) {
    if (op == 6) {
        if (result.bytes < 14 || result.data[result.bytes-1] > 1) return SQLITE_CORRUPT;
        stmt->readonly = result.data[--result.bytes];
    }
    if (result.bytes < 13) return SQLITE_CORRUPT;
    const unsigned char *p = result.data, *end = p + result.bytes;
    size_t columns = get(p + 5, 4), rows = get(p + 9, 4);
    if (columns > PARAM_LIMIT || rows > 1000000 ||
        (rows && (!columns || columns > (result.bytes - 13) / rows)))
        return SQLITE_CORRUPT;
    clear_result(stmt, 1);
    if (columns) {
        stmt->names = calloc(columns, sizeof(*stmt->names));
        if (!stmt->names) return SQLITE_NOMEM;
    }
    stmt->columns = (int)columns;
    p += 13;
    for (size_t i = 0; i < columns; ++i) {
        Cell field = {0};
        int rc = read_field(&p, end, &field);
        if (rc) return rc;
        stmt->names[i] = (char *)field.data;
    }
    size_t cells = columns * rows;
    if (cells) {
        stmt->values = calloc(cells, sizeof(*stmt->values));
        if (!stmt->values) return SQLITE_NOMEM;
    }
    stmt->rows = (int)rows;
    for (size_t i = 0; i < cells; ++i) {
        if (p == end) return SQLITE_CORRUPT;
        Cell *cell = &stmt->values[i];
        cell->type = *p++;
        if (cell->type == SQLITE_INTEGER || cell->type == SQLITE_FLOAT) {
            if (end - p < 8) return SQLITE_CORRUPT;
            cell->bits = get(p, 8);
            p += 8;
        } else if (cell->type == SQLITE_TEXT || cell->type == SQLITE_BLOB) {
            int rc = read_field(&p, end, cell);
            if (rc) return rc;
        } else if (cell->type != SQLITE_NULL) {
            return SQLITE_CORRUPT;
        }
    }
    if (p != end) return SQLITE_CORRUPT;
    stmt->db->autocommit = result.data[0];
    uint64_t changes = get(result.data + 1, 4);
    if (op == 4 && !columns && changes != UINT32_MAX) {
        stmt->db->changes = (int)changes;
        if (changes <= (uint64_t)(INT64_MAX - stmt->db->total_changes))
            stmt->db->total_changes += (sqlite3_int64)changes;
    }
    return SQLITE_OK;
}

static int execute_statement(sqlite3_stmt *stmt, int op) {
    size_t text = strlen(stmt->engine_sql), size = 9 + text;
    for (int i = 0; i < stmt->parameters.used; ++i) {
        Cell *cell = &stmt->bindings[stmt->parameters.uses[i].slot];
        if (cell->type == SQLITE_TEXT || cell->type == SQLITE_BLOB)
            size += 5 + cell->bytes;
        else
            size += cell->type == SQLITE_INTEGER || cell->type == SQLITE_FLOAT ? 9 : 1;
        if (size > BYTE_LIMIT) return error(stmt->db, SQLITE_TOOBIG, "SQLite request too large");
    }
    unsigned char *request = malloc(size);
    if (!request) return error(stmt->db, SQLITE_NOMEM, "out of memory");
    unsigned char *p = put(request, stmt->db->id, 4);
    *p++ = (unsigned char)op;
    p = put(p, text, 4);
    memcpy(p, stmt->engine_sql, text);
    p += text;
    for (int i = 0; i < stmt->parameters.used; ++i) {
        Cell *cell = &stmt->bindings[stmt->parameters.uses[i].slot];
        *p++ = (unsigned char)(cell->type ? cell->type : SQLITE_NULL);
        if (cell->type == SQLITE_INTEGER || cell->type == SQLITE_FLOAT) {
            p = put(p, cell->bits, 8);
        } else if (cell->type == SQLITE_TEXT || cell->type == SQLITE_BLOB) {
            p = put(p, cell->bytes, 4);
            memcpy(p, cell->data, cell->bytes);
            p += cell->bytes;
        }
    }
    Packet result = {0};
    int rc = exchange(stmt->db, (Packet){request, size}, &result);
    free(request);
    if (!rc) {
        rc = decode_result(stmt, result, op);
        if (rc) {
            clear_result(stmt, 1);
            error(stmt->db, rc, rc == SQLITE_NOMEM ? "out of memory" : "Invalid TJ SQLite result");
        }
    }
    free(result.data);
    return rc;
}

int sqlite3_step(sqlite3_stmt *stmt) {
    if (!stmt) return SQLITE_MISUSE;
    if (stmt->db->backup_destination)
        return error(stmt->db, SQLITE_BUSY, "SQLite destination is in backup");
    if (!stmt->stepped) {
        stmt->status = execute_statement(stmt, 4);
        if ((stmt->status & 0xff) == SQLITE_BUSY) return stmt->status;
        stmt->stepped = 1;
    }
    if (stmt->status) return stmt->status;
    if (stmt->row < stmt->rows) ++stmt->row;
    return stmt->row < stmt->rows ? SQLITE_ROW : SQLITE_DONE;
}

int sqlite3_reset(sqlite3_stmt *stmt) {
    if (!stmt) return SQLITE_MISUSE;
    int rc = stmt->status;
    clear_result(stmt, 0);
    stmt->stepped = 0;
    stmt->status = SQLITE_OK;
    return rc;
}

int sqlite3_finalize(sqlite3_stmt *stmt) {
    if (!stmt) return SQLITE_OK;
    int rc = stmt->status;
    sqlite3 *db = stmt->db;
    if (stmt->previous) stmt->previous->next = stmt->next;
    else db->first_statement = stmt->next;
    if (stmt->next) stmt->next->previous = stmt->previous;
    clear_result(stmt, 1);
    for (int i = 0; i < stmt->parameters.highest; ++i) clear_cell(&stmt->bindings[i]);
    free(stmt->bindings);
    free(stmt->sql);
    free(stmt->engine_sql);
    free_parameters(&stmt->parameters);
    free(stmt);
    if (!--db->statements && !db->execs && !db->backup_refs && db->zombie) {
        int closed = close_now(db);
        if (!rc) rc = closed;
    }
    return rc;
}

static Cell *column(sqlite3_stmt *stmt, int index) {
    if (!stmt || index < 0 || index >= stmt->columns || stmt->row < 0 || stmt->row >= stmt->rows)
        return NULL;
    return &stmt->values[(size_t)stmt->row * (size_t)stmt->columns + (size_t)index];
}

int sqlite3_stmt_readonly(sqlite3_stmt *stmt) { return !stmt || stmt->readonly; }
int sqlite3_stmt_busy(sqlite3_stmt *stmt) {
    return stmt && stmt->stepped && !stmt->status && stmt->row >= 0 && stmt->row < stmt->rows;
}
sqlite3 *sqlite3_db_handle(sqlite3_stmt *stmt) { return stmt ? stmt->db : NULL; }

int sqlite3_column_count(sqlite3_stmt *stmt) { return stmt ? stmt->columns : 0; }
const char *sqlite3_column_name(sqlite3_stmt *stmt, int i) {
    return stmt && i >= 0 && i < stmt->columns ? stmt->names[i] : NULL;
}
int sqlite3_column_type(sqlite3_stmt *stmt, int i) {
    const Cell *cell = column(stmt, i);
    return cell ? cell->type : SQLITE_NULL;
}

static double as_double(const Cell *cell) {
    if (cell->type == SQLITE_FLOAT) {
        double value;
        memcpy(&value, &cell->bits, sizeof(value));
        return value;
    }
    if (cell->type == SQLITE_INTEGER) return (double)(int64_t)cell->bits;
    return cell->data ? strtod((const char *)cell->data, NULL) : 0;
}

double sqlite3_column_double(sqlite3_stmt *stmt, int i) {
    const Cell *cell = column(stmt, i);
    return cell ? as_double(cell) : 0;
}

sqlite3_int64 sqlite3_column_int64(sqlite3_stmt *stmt, int i) {
    const Cell *cell = column(stmt, i);
    if (!cell || cell->type == SQLITE_NULL) return 0;
    if (cell->type == SQLITE_INTEGER) return (sqlite3_int64)cell->bits;
    if (cell->type != SQLITE_FLOAT) return strtoll((const char *)cell->data, NULL, 10);
    double value = as_double(cell);
    if (value >= 0x1p63) return LLONG_MAX;
    if (value <= -0x1p63) return LLONG_MIN;
    return isnan(value) ? 0 : (sqlite3_int64)value;
}

int sqlite3_column_int(sqlite3_stmt *stmt, int i) { return (int)sqlite3_column_int64(stmt, i); }

const unsigned char *sqlite3_column_text(sqlite3_stmt *stmt, int i) {
    Cell *cell = column(stmt, i);
    if (!cell || cell->type == SQLITE_NULL) return NULL;
    if (!cell->data) {
        char formatted[64];
        if (cell->type == SQLITE_INTEGER)
            snprintf(formatted, sizeof(formatted), "%lld", (long long)(int64_t)cell->bits);
        else {
            snprintf(formatted, sizeof(formatted), "%.15g", as_double(cell));
            if (!strchr(formatted, '.') && !strchr(formatted, 'e') &&
                isfinite(as_double(cell)))
                strcat(formatted, ".0");
        }
        cell->bytes = strlen(formatted);
        cell->data = (unsigned char *)strdup(formatted);
        if (!cell->data) error(stmt->db, SQLITE_NOMEM, "out of memory");
    }
    return cell->data;
}

int sqlite3_column_bytes(sqlite3_stmt *stmt, int i) {
    if (!sqlite3_column_text(stmt, i)) return 0;
    return (int)column(stmt, i)->bytes;
}

const void *sqlite3_column_blob(sqlite3_stmt *stmt, int i) {
    const void *data = sqlite3_column_text(stmt, i);
    return data && column(stmt, i)->bytes ? data : NULL;
}

int sqlite3_errcode(sqlite3 *db) {
    return db ? (db->extended ? db->code : db->code & 0xff) : SQLITE_NOMEM;
}
int sqlite3_extended_errcode(sqlite3 *db) { return db ? db->code : SQLITE_NOMEM; }

int sqlite3_extended_result_codes(sqlite3 *db, int enable) {
    if (!db) return SQLITE_MISUSE;
    db->extended = enable != 0;
    return SQLITE_OK;
}

int sqlite3_busy_timeout(sqlite3 *db, int milliseconds) {
    if (!db) return SQLITE_MISUSE;
    db->busy_callback = NULL;
    db->busy_data = NULL;
    db->busy_ms = milliseconds > 0 ? milliseconds : 0;
    return SQLITE_OK;
}

int sqlite3_busy_handler(sqlite3 *db, int (*callback)(void *, int), void *data) {
    if (!db) return SQLITE_MISUSE;
    db->busy_ms = 0;
    db->busy_callback = callback;
    db->busy_data = data;
    return SQLITE_OK;
}
const char *sqlite3_errmsg(sqlite3 *db) { return db ? db->error : "out of memory"; }
int sqlite3_changes(sqlite3 *db) { return db ? db->changes : 0; }
sqlite3_int64 sqlite3_changes64(sqlite3 *db) { return sqlite3_changes(db); }
sqlite3_int64 sqlite3_total_changes64(sqlite3 *db) { return db ? db->total_changes : 0; }
int sqlite3_total_changes(sqlite3 *db) { return (int)sqlite3_total_changes64(db); }
int sqlite3_db_readonly(sqlite3 *db, const char *schema) {
    return db && db->opened && (!schema || !strcmp(schema, "main")) ? db->readonly : -1;
}

const char *sqlite3_db_filename(sqlite3 *db, const char *schema) {
    if (!db || !db->opened || (schema && strcasecmp(schema, "main"))) return NULL;
    return db->filename ? db->filename : "";
}

const char *sqlite3_db_name(sqlite3 *db, int index) {
    return db && db->opened && index == 0 ? "main" : NULL;
}

sqlite3_stmt *sqlite3_next_stmt(sqlite3 *db, sqlite3_stmt *stmt) {
    if (!db) return NULL;
    if (!stmt) return db->first_statement;
    return db == stmt->db ? stmt->next : NULL;
}

int sqlite3_get_autocommit(sqlite3 *db) { return db ? db->autocommit : 0; }
void sqlite3_free(void *p) { free(p); }

int sqlite3_exec(sqlite3 *db, const char *sql, sqlite3_callback callback, void *context, char **message) {
    if (message) *message = NULL;
    if (!db || !db->opened || db->zombie) return SQLITE_MISUSE;
    int rc = SQLITE_OK;
    const char *next = sql;
    ++db->execs;
    while (!db->zombie && next && *next) {
        sqlite3_stmt *stmt = NULL;
        rc = sqlite3_prepare_v2(db, next, -1, &stmt, &next);
        if (rc) break;
        if (!stmt) continue;
        while ((rc = sqlite3_step(stmt)) == SQLITE_ROW) {
            if (!callback) continue;
            int width = sqlite3_column_count(stmt);
            char **values = calloc((size_t)width, sizeof(*values));
            if (!values) {
                rc = error(db, SQLITE_NOMEM, "out of memory");
                break;
            }
            for (int i = 0; i < width; ++i) values[i] = (char *)sqlite3_column_text(stmt, i);
            if (db->code == SQLITE_NOMEM) {
                free(values);
                rc = SQLITE_NOMEM;
                break;
            }
            int stop = callback(context, width, values, stmt->names);
            free(values);
            if (stop) {
                rc = error(db, SQLITE_ABORT, "query aborted");
                break;
            }
        }
        int finalized = sqlite3_finalize(stmt);
        if (rc == SQLITE_DONE) rc = finalized;
        if (rc) break;
    }
    if (rc && message) *message = strdup(sqlite3_errmsg(db));
    if (!--db->execs && !db->statements && !db->backup_refs && db->zombie) {
        int closed = close_now(db);
        if (!rc) rc = closed;
    }
    return rc;
}

unsigned char *sqlite3_serialize(sqlite3 *db, const char *schema, sqlite3_int64 *size, unsigned flags) {
    if (size) *size = -1;
    if (!db || !db->opened || db->zombie || (schema && strcasecmp(schema, "main")) ||
        (flags & ~SQLITE_SERIALIZE_NOCOPY)) {
        error(db, SQLITE_MISUSE, "Unsupported SQLite serialize arguments");
        return NULL;
    }
    if (db->backup_destination) {
        error(db, SQLITE_BUSY, "SQLite destination is in backup");
        return NULL;
    }
    unsigned char request[5];
    *put(request, db->id, 4) = 9;
    Packet result = {0};
    int rc = exchange(db, (Packet){request, sizeof(request)}, &result);
    if (!rc && size) *size = (sqlite3_int64)result.bytes;
    if (rc || (flags & SQLITE_SERIALIZE_NOCOPY)) {
        free(result.data);
        return NULL;
    }
    return result.data;
}

int sqlite3_deserialize(sqlite3 *db, const char *schema, unsigned char *data,
                        sqlite3_int64 length, sqlite3_int64 capacity, unsigned flags) {
    const unsigned allowed = SQLITE_DESERIALIZE_FREEONCLOSE | SQLITE_DESERIALIZE_RESIZEABLE |
                             SQLITE_DESERIALIZE_READONLY;
    int rc = SQLITE_OK;
    if (!db || !db->opened || db->zombie || (schema && strcasecmp(schema, "main")) ||
        !data || length < 512 || capacity < length || (flags & ~allowed) ||
        ((flags & SQLITE_DESERIALIZE_RESIZEABLE) && !(flags & SQLITE_DESERIALIZE_FREEONCLOSE)))
        rc = error(db, SQLITE_MISUSE, "Unsupported SQLite deserialize arguments");
    else if (db->backup_refs || db->statements || !db->autocommit)
        rc = error(db, SQLITE_BUSY, "SQLite database is busy");
    else if ((uint64_t)length > BYTE_LIMIT - 14)
        rc = error(db, SQLITE_TOOBIG, "SQLite deserialization request is too large");
    else {
        size_t size = 14 + (size_t)length;
        unsigned char *request = malloc(size);
        if (!request) rc = error(db, SQLITE_NOMEM, "out of memory");
        else {
            put(request, db->id, 4);
            request[4] = 10;
            request[5] = !!(flags & SQLITE_DESERIALIZE_READONLY);
            put(request + 6, flags & SQLITE_DESERIALIZE_RESIZEABLE ? 0 : (uint64_t)capacity, 8);
            memcpy(request + 14, data, (size_t)length);
            Packet result = {0};
            rc = exchange(db, (Packet){request, size}, &result);
            free(result.data);
            free(request);
        }
    }
    if (!rc) {
        if (db->deserialize_owner != data) free(db->deserialize_owner);
        db->deserialize_owner = flags & SQLITE_DESERIALIZE_FREEONCLOSE ? data : NULL;
        db->readonly = !!(flags & SQLITE_DESERIALIZE_READONLY);
    } else if ((flags & SQLITE_DESERIALIZE_FREEONCLOSE) && (!db || db->deserialize_owner != data)) {
        free(data);
    }
    return rc;
}

struct sqlite3_backup {
    sqlite3 *destination, *source;
    int total, remaining, error_code, done;
};

sqlite3_backup *sqlite3_backup_init(sqlite3 *dest, const char *dest_name,
                                    sqlite3 *source, const char *source_name) {
    if (!dest || !source || dest == source || !dest_name || !source_name ||
        strcasecmp(dest_name, "main") || strcasecmp(source_name, "main") ||
        !dest->opened || !source->opened || dest->zombie || source->zombie) {
        error(dest, SQLITE_ERROR, "TJ SQLite backup requires separate main databases");
        return NULL;
    }
    if (dest->backup_destination || !dest->autocommit) {
        error(dest, SQLITE_BUSY, "SQLite destination has an active transaction or backup");
        return NULL;
    }
    if (dest->readonly) {
        error(dest, SQLITE_READONLY, "SQLite attempt to back up to a read-only database");
        return NULL;
    }
    if (dest->vfs != source->vfs && source->filename) {
        error(dest, SQLITE_ERROR, "SQLite backup requires matching file VFS providers");
        return NULL;
    }
    sqlite3_backup *backup=calloc(1, sizeof(*backup));
    if (!backup) {
        error(dest, SQLITE_NOMEM, "out of memory");
        return NULL;
    }
    backup->destination = dest;
    backup->source = source;
    dest->backup_destination = 1;
    ++dest->backup_refs;
    ++source->backup_refs;
    return backup;
}

int sqlite3_backup_step(sqlite3_backup *backup, int pages) {
    if (!backup) return SQLITE_MISUSE;
    if (backup->done) return SQLITE_DONE;
    if (backup->error_code) return backup->error_code;
    sqlite3 *db = backup->destination;
    unsigned char request[13];
    put(request, db->id, 4);
    request[4] = 7;
    put(request+5, backup->source->id, 4);
    put(request+9, (uint32_t)pages, 4);
    Packet result = {0};
    int rc = exchange(db, (Packet){request, sizeof(request)}, &result);
    if (!rc) {
        if (result.bytes != 8) rc = error(db, SQLITE_CORRUPT, "Invalid TJ SQLite backup result");
        else {
            backup->total = (int)get(result.data, 4);
            backup->remaining = (int)get(result.data+4, 4);
            if (!backup->remaining) {
                backup->done = 1;
                rc = SQLITE_DONE;
            }
        }
    }
    free(result.data);
    if (rc != SQLITE_OK && rc != SQLITE_DONE && (rc & 0xff) != SQLITE_BUSY &&
        (rc & 0xff) != SQLITE_LOCKED)
        backup->error_code = rc;
    return rc;
}

int sqlite3_backup_remaining(sqlite3_backup *backup) { return backup ? backup->remaining : 0; }
int sqlite3_backup_pagecount(sqlite3_backup *backup) { return backup ? backup->total : 0; }

static void release_backup_reference(sqlite3 *db) {
    if (!--db->backup_refs && !db->statements && !db->execs && db->zombie)
        close_now(db);
}

int sqlite3_backup_finish(sqlite3_backup *backup) {
    if (!backup) return SQLITE_OK;
    sqlite3 *dest = backup->destination, *source = backup->source;
    int rc = backup->error_code;
    int cleanup = connection_request(dest, 8, NULL);
    dest->backup_destination = 0;
    release_backup_reference(source);
    release_backup_reference(dest);
    free(backup);
    return rc ? rc : cleanup;
}

#include "host_callbacks.inc"
#include "host_compat.inc"
#include "host_vfs.inc"
