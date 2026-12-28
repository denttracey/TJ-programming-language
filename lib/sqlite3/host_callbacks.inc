typedef void (*ScalarCallback)(sqlite3_context *, int, sqlite3_value **);
typedef int (*CollationCallback)(void *, int, const void *, int, const void *);

struct HostFunction {
    HostFunction *next;
    char *name;
    int argc;
    ScalarCallback invoke, step, inverse;
    void (*final)(sqlite3_context *);
    void (*value)(sqlite3_context *);
    void *data;
    void (*destroy)(void *);
};

struct HostCollation {
    HostCollation *next;
    char *name;
    CollationCallback compare;
    void *data;
    void (*destroy)(void *);
};

struct sqlite3_value { Cell cell; };
struct sqlite3_context {
    sqlite3 *db;
    void *data;
    Cell result;
    void *aggregate;
    int is_aggregate;
    char message[384];
    int failed;
};

static void free_function(HostFunction *func) {
    if (func->destroy) func->destroy(func->data);
    free(func->name);
    free(func);
}

static void free_collation(HostCollation *collation) {
    if (collation->destroy) collation->destroy(collation->data);
    free(collation->name);
    free(collation);
}

static void free_host_modules(sqlite3 *db);

static void free_host_callbacks(sqlite3 *db) {
    free_host_modules(db);
    while (db->functions) {
        HostFunction *func = db->functions;
        db->functions = func->next;
        free_function(func);
    }
    while (db->collations) {
        HostCollation *collation = db->collations;
        db->collations = collation->next;
        free_collation(collation);
    }
}

static int register_function(sqlite3 *db, const char *name, int argc, int flags, void *data,
                             ScalarCallback scalar, ScalarCallback step,
                             void (*final)(sqlite3_context *), void (*value)(sqlite3_context *),
                             ScalarCallback inverse, void (*destroy)(void *)) {
    int rc = SQLITE_OK;
    if (!db || !db->opened || db->zombie || !name || !*name || strlen(name) > 255 ||
        argc < -1 || argc > 127 || (scalar && (step || final)) || (!!step != !!final) ||
        (!!inverse != !!value) || (value && !step) || (flags & 0xf) != SQLITE_UTF8 ||
        (flags & ~(0xf | SQLITE_DETERMINISTIC | SQLITE_INNOCUOUS)))
        rc = SQLITE_MISUSE;
    else if (active_db || db->statements)
        rc = SQLITE_BUSY;
    HostFunction *new = NULL;
    if (!rc && (scalar || step)) {
        new = calloc(1, sizeof(*new));
        if (!new || !(new->name = strdup(name))) {
            free(new);
            rc = SQLITE_NOMEM;
        } else {
            new->argc = argc;
            new->invoke = scalar;
            new->step = step;
            new->final = final;
            new->value = value;
            new->inverse = inverse;
            new->data = data;
            new->destroy = destroy;
        }
    }
    if (rc) {
        if (destroy) destroy(data);
        return error(db, rc, "Cannot register TJ SQLite function");
    }
    HostFunction **slot = &db->functions;
    while (*slot && ((*slot)->argc != argc || strcasecmp((*slot)->name, name)))
        slot = &(*slot)->next;
    HostFunction *previous = *slot;
    if (previous) *slot = previous->next;
    if (new) {
        new->next = *slot;
        *slot = new;
    }
    if (previous) free_function(previous);
    return SQLITE_OK;
}

int sqlite3_create_function_v2(sqlite3 *db, const char *name, int argc, int flags, void *data,
                               ScalarCallback scalar, ScalarCallback step,
                               void (*final)(sqlite3_context *), void (*destroy)(void *)) {
    return register_function(db, name, argc, flags, data, scalar, step, final, NULL, NULL, destroy);
}

int sqlite3_create_window_function(sqlite3 *db, const char *name, int argc, int flags, void *data,
                                  ScalarCallback step, void (*final)(sqlite3_context *),
                                  void (*value)(sqlite3_context *), ScalarCallback inverse,
                                  void (*destroy)(void *)) {
    return register_function(db, name, argc, flags, data, NULL, step, final, value, inverse, destroy);
}

int sqlite3_create_function(sqlite3 *db, const char *name, int argc, int flags, void *data,
                            ScalarCallback scalar, ScalarCallback step, void (*final)(sqlite3_context *)) {
    return sqlite3_create_function_v2(db, name, argc, flags, data, scalar, step, final, NULL);
}

int sqlite3_create_collation_v2(sqlite3 *db, const char *name, int encoding, void *data,
                                CollationCallback compare, void (*destroy)(void *)) {
    if (!db || !db->opened || db->zombie || !name || !*name || strlen(name) > 255 || encoding != SQLITE_UTF8)
        return error(db, SQLITE_MISUSE, "Unsupported TJ SQLite collation options");
    if (active_db || db->statements)
        return error(db, SQLITE_BUSY, "SQLite statement is in use");
    HostCollation *new = NULL;
    if (compare) {
        new = calloc(1, sizeof(*new));
        if (!new || !(new->name = strdup(name))) {
            free(new);
            return error(db, SQLITE_NOMEM, "out of memory");
        }
        new->compare = compare;
        new->data = data;
        new->destroy = destroy;
    }
    HostCollation **slot = &db->collations;
    while (*slot && strcasecmp((*slot)->name, name)) slot = &(*slot)->next;
    HostCollation *previous = *slot;
    if (previous) *slot = previous->next;
    if (new) {
        new->next = *slot;
        *slot = new;
    }
    if (previous) free_collation(previous);
    return SQLITE_OK;
}

int sqlite3_create_collation(sqlite3 *db, const char *name, int encoding, void *data, CollationCallback compare) {
    return sqlite3_create_collation_v2(db, name, encoding, data, compare, NULL);
}

void *sqlite3_commit_hook(sqlite3 *db, int (*callback)(void *), void *data) {
    if (!db || active_db) return NULL;
    void *previous = db->commit_data;
    db->commit_callback = callback;
    db->commit_data = data;
    return previous;
}

void *sqlite3_rollback_hook(sqlite3 *db, void (*callback)(void *), void *data) {
    if (!db || active_db) return NULL;
    void *previous = db->rollback_data;
    db->rollback_callback = callback;
    db->rollback_data = data;
    return previous;
}

static HostFunction *host_function(const char *name, int argc) {
    HostFunction *variable = NULL;
    for (HostFunction *fn = active_db ? active_db->functions : NULL; fn; fn = fn->next) {
        if (strcasecmp(fn->name, name)) continue;
        if (fn->argc == argc) return fn;
        if (fn->argc == -1) variable = fn;
    }
    return variable;
}

static int host_has_aggregate(const char *name, int argc, int window) {
    if (argc >= 0) {
        HostFunction *fn = host_function(name, argc);
        return fn && fn->step && (!window || fn->value);
    }
    for (HostFunction *fn = active_db ? active_db->functions : NULL; fn; fn = fn->next)
        if (fn->step && (!window || fn->value) && !strcasecmp(fn->name, name)) return 1;
    return 0;
}

void *sqlite3_aggregate_context(sqlite3_context *ctx, int size) {
    if (!ctx || !ctx->is_aggregate) return NULL;
    if (!ctx->aggregate && size > 0) {
        if ((size_t)size <= BYTE_LIMIT) ctx->aggregate = calloc(1, (size_t)size);
        if (!ctx->aggregate) sqlite3_result_error(ctx, "out of memory", -1);
    }
    return ctx->aggregate;
}

static HostCollation *host_collation(const char *name) {
    for (HostCollation *col = active_db ? active_db->collations : NULL; col; col = col->next)
        if (!strcasecmp(col->name, name)) return col;
    return NULL;
}

void *sqlite3_user_data(sqlite3_context *ctx) { return ctx->data; }
sqlite3 *sqlite3_context_db_handle(sqlite3_context *ctx) { return ctx->db; }
int sqlite3_value_type(sqlite3_value *value) { return value->cell.type; }
double sqlite3_value_double(sqlite3_value *value) { return as_double(&value->cell); }

sqlite3_int64 sqlite3_value_int64(sqlite3_value *value) {
    Cell *cell = &value->cell;
    if (cell->type == SQLITE_INTEGER) return (int64_t)cell->bits;
    if (cell->type == SQLITE_FLOAT) {
        double n = as_double(cell);
        if (isnan(n)) return 0;
        if (n >= 0x1p63) return INT64_MAX;
        if (n <= -0x1p63) return INT64_MIN;
        return (sqlite3_int64)n;
    }
    return cell->data ? strtoll((const char *)cell->data, NULL, 10) : 0;
}

int sqlite3_value_int(sqlite3_value *value) { return (int)sqlite3_value_int64(value); }

const unsigned char *sqlite3_value_text(sqlite3_value *value) {
    Cell *cell = &value->cell;
    if (cell->type == SQLITE_NULL) return NULL;
    if (!cell->data) {
        char text[64];
        int length = cell->type == SQLITE_INTEGER
            ? snprintf(text, sizeof(text), "%lld", (long long)(int64_t)cell->bits)
            : snprintf(text, sizeof(text), "%.15g", as_double(cell));
        if (length < 0 || (size_t)length >= sizeof(text)) return NULL;
        unsigned char *copy = (unsigned char *)strdup(text);
        if (!copy) return NULL;
        cell->data = copy;
        cell->bytes = (size_t)length;
    }
    return cell->data;
}

int sqlite3_value_bytes(sqlite3_value *value) {
    return sqlite3_value_text(value) ? (int)value->cell.bytes : 0;
}

const void *sqlite3_value_blob(sqlite3_value *value) {
    return sqlite3_value_bytes(value) ? value->cell.data : NULL;
}

void sqlite3_result_null(sqlite3_context *ctx) {
    clear_cell(&ctx->result);
    ctx->result.type = SQLITE_NULL;
}

void sqlite3_result_int64(sqlite3_context *ctx, sqlite3_int64 num) {
    clear_cell(&ctx->result);
    ctx->result.type = SQLITE_INTEGER;
    ctx->result.bits = (uint64_t)num;
}

void sqlite3_result_int(sqlite3_context *ctx, int num) { sqlite3_result_int64(ctx, num); }

void sqlite3_result_double(sqlite3_context *ctx, double num) {
    sqlite3_result_null(ctx);
    if (!isnan(num)) {
        ctx->result.type = SQLITE_FLOAT;
        memcpy(&ctx->result.bits, &num, sizeof(num));
    }
}

void sqlite3_result_error(sqlite3_context *ctx, const char *text, int length) {
    ctx->failed = 1;
    size_t n = length < 0 ? strlen(text) : (size_t)length;
    if (n >= sizeof(ctx->message)) n = sizeof(ctx->message)-1;
    memcpy(ctx->message, text, n);
    ctx->message[n] = 0;
}

static void host_result_data(sqlite3_context *ctx, int type, const void *data, int length,
                             sqlite3_destructor_type destroy) {
    sqlite3_result_null(ctx);
    if (!data) return;
    size_t n = length < 0 && type == SQLITE_TEXT ? strlen(data) : (size_t)length;
    if (n > BYTE_LIMIT) sqlite3_result_error(ctx, "SQLite callback result too large", -1);
    else {
        unsigned char *copy = malloc(n+1);
        if (!copy) sqlite3_result_error(ctx, "out of memory", -1);
        else {
            memcpy(copy, data, n);
            copy[n] = 0;
            ctx->result.data = copy;
            ctx->result.bytes = n;
            ctx->result.type = type;
        }
    }
    if (destroy != SQLITE_STATIC && destroy != SQLITE_TRANSIENT) destroy((void *)data);
}

void sqlite3_result_text(sqlite3_context *ctx, const char *data, int length, sqlite3_destructor_type destroy) {
    host_result_data(ctx, SQLITE_TEXT, data, length, destroy);
}
void sqlite3_result_blob(sqlite3_context *ctx, const void *data, int length, sqlite3_destructor_type destroy) {
    host_result_data(ctx, SQLITE_BLOB, data, length, destroy);
}

sqlite3_value *sqlite3_value_dup(const sqlite3_value *value) {
    if (!value) return NULL;
    sqlite3_value *copy = malloc(sizeof(*copy));
    if (!copy) return NULL;
    copy->cell = value->cell;
    if (value->cell.data) {
        unsigned char *data = malloc(value->cell.bytes + 1);
        if (!data) {
            free(copy);
            return NULL;
        }
        memcpy(data, value->cell.data, value->cell.bytes);
        data[value->cell.bytes] = 0;
        copy->cell.data = data;
    }
    return copy;
}

void sqlite3_value_free(sqlite3_value *value) {
    if (!value) return;
    clear_cell(&value->cell);
    free(value);
}

void sqlite3_result_value(sqlite3_context *ctx, sqlite3_value *value) {
    if (!value) {
        sqlite3_result_null(ctx);
        return;
    }
    sqlite3_value *copy = sqlite3_value_dup(value);
    if (!copy) {
        sqlite3_result_error_nomem(ctx);
        return;
    }
    clear_cell(&ctx->result);
    ctx->result = copy->cell;
    free(copy);
}

void sqlite3_result_error_nomem(sqlite3_context *ctx) {
    sqlite3_result_error(ctx, "out of memory", -1);
}

void sqlite3_result_error_toobig(sqlite3_context *ctx) {
    sqlite3_result_error(ctx, "SQLite callback result too large", -1);
}

int sqlite3_result_zeroblob64(sqlite3_context *ctx, sqlite3_uint64 size) {
    if (size > BYTE_LIMIT) return SQLITE_TOOBIG;
    unsigned char *bytes = calloc((size_t)size + 1, 1);
    if (!bytes) return SQLITE_NOMEM;
    clear_cell(&ctx->result);
    ctx->result = (Cell){.data=bytes,.bytes=(size_t)size,.type=SQLITE_BLOB};
    return SQLITE_OK;
}
void sqlite3_result_zeroblob(sqlite3_context *ctx, int size) {
    int rc = sqlite3_result_zeroblob64(ctx, size < 0 ? 0 : (unsigned)size);
    if (rc == SQLITE_TOOBIG) sqlite3_result_error_toobig(ctx);
    if (rc == SQLITE_NOMEM) sqlite3_result_error_nomem(ctx);
}

static int read_host_value(const unsigned char **at, const unsigned char *end, Cell *cell) {
    if (*at >= end) return SQLITE_CORRUPT;
    cell->type = *(*at)++;
    switch (cell->type) {
    case SQLITE_INTEGER:
    case SQLITE_FLOAT:
        if (end - *at < 8) return SQLITE_CORRUPT;
        cell->bits = get(*at, 8);
        *at += 8;
        return SQLITE_OK;
    case SQLITE_TEXT:
    case SQLITE_BLOB:
        return read_field(at, end, cell);
    case SQLITE_NULL:
        return SQLITE_OK;
    default:
        return SQLITE_CORRUPT;
    }
}

static V *write_host_value(Cell *cell) {
    size_t n = 1;
    if (cell->type == SQLITE_INTEGER || cell->type == SQLITE_FLOAT) n += 8;
    else if (cell->type == SQLITE_TEXT || cell->type == SQLITE_BLOB) n += 4 + cell->bytes;
    unsigned char *data = malloc(n);
    if (!data) return tj_throw(tj_string("out of memory"));
    data[0] = (unsigned char)cell->type;
    if (n == 9 && (cell->type == SQLITE_INTEGER || cell->type == SQLITE_FLOAT)) {
        put(data+1, cell->bits, 8);
    } else if (cell->type == SQLITE_TEXT || cell->type == SQLITE_BLOB) {
        put(data+1, cell->bytes, 4);
        memcpy(data+5, cell->data, cell->bytes);
    }
    V *result = tj_bytes_copy(data, n);
    free(data);
    return result;
}

static int append_host_bytes(unsigned char **buf, size_t *length, size_t *capacity,
                         const void *data, size_t n) {
    if (n > BYTE_LIMIT - *length) return SQLITE_TOOBIG;
    size_t need = *length + n;
    if (need > *capacity) {
        size_t next = *capacity ? *capacity * 2 : 512;
        if (next < need) next = need;
        if (next > BYTE_LIMIT) next = BYTE_LIMIT;
        unsigned char *grown = realloc(*buf, next);
        if (!grown) return SQLITE_NOMEM;
        *buf = grown;
        *capacity = next;
    }
    if (n) memcpy(*buf + *length, data, n);
    *length = need;
    return SQLITE_OK;
}

static int step_host_row(sqlite3_context *ctx, ScalarCallback callback, int argc,
                         const unsigned char **at, const unsigned char *end) {
    sqlite3_value values[127] = {0};
    sqlite3_value *args[127];
    int rc = SQLITE_OK;
    for (int j=0; j<argc && !rc; ++j) {
        args[j] = &values[j];
        rc = read_host_value(at, end, &values[j].cell);
    }
    if (!rc) callback(ctx, argc, args);
    for (int j=0; j<argc; ++j) clear_cell(&values[j].cell);
    return rc;
}

static int append_window_value(unsigned char **output, size_t *length, size_t *capacity,
                               const Cell *value) {
    unsigned char header[9] = {(unsigned char)value->type};
    size_t size = 1, data = 0;
    if (value->type == SQLITE_INTEGER || value->type == SQLITE_FLOAT) {
        put(header+1, value->bits, 8);
        size = 9;
    } else if (value->type == SQLITE_TEXT || value->type == SQLITE_BLOB) {
        data = value->bytes;
        put(header+1, data, 4);
        size = 5;
    }
    unsigned char prefix[4];
    put(prefix, size+data, 4);
    int rc = append_host_bytes(output, length, capacity, prefix, sizeof(prefix));
    if (!rc) rc = append_host_bytes(output, length, capacity, header, size);
    if (!rc && data) rc = append_host_bytes(output, length, capacity, value->data, data);
    return rc;
}

static V *invoke_host_window(const char *name, const unsigned char *at,
                             const unsigned char *end) {
    if (at >= end || *at > 127) return tj_throw(tj_string("Invalid SQLite window packet"));
    int argc = *at++;
    HostFunction *fn = host_function(name, argc);
    if (!fn || !fn->value || !fn->inverse)
        return tj_throw(tj_string("Unregistered SQLite window function"));
    sqlite3_context ctx = {.db=active_db, .data=fn->data, .result={.type=SQLITE_NULL}, .is_aggregate=1};
    unsigned char *output = NULL;
    size_t length = 0, capacity = 0;
    int rc = SQLITE_OK;
    while (at < end && !rc && !ctx.failed) {
        unsigned char op = *at++;
        if (op == 1 || op == 2) {
            rc = step_host_row(&ctx, op == 1 ? fn->step : fn->inverse, argc, &at, end);
        } else if (op == 3) {
            sqlite3_result_null(&ctx);
            fn->value(&ctx);
            if (!ctx.failed) rc = append_window_value(&output, &length, &capacity, &ctx.result);
        } else rc = SQLITE_CORRUPT;
    }
    char failure[sizeof(ctx.message)];
    int failed = ctx.failed;
    if (failed) memcpy(failure, ctx.message, sizeof(failure));
    sqlite3_result_null(&ctx);
    fn->final(&ctx);
    V *res;
    if (failed) res = tj_throw(tj_string(failure));
    else if (rc) res = tj_throw(tj_string("Invalid or oversized SQLite window packet"));
    else if (ctx.failed) res = tj_throw(tj_string(ctx.message));
    else res = tj_bytes_copy(output, length);
    free(output);
    clear_cell(&ctx.result);
    free(ctx.aggregate);
    return res;
}

static V *invoke_host_aggregate(const char *name, const unsigned char *at,
                                const unsigned char *end) {
    if (end - at < 5 || *at > 127) return tj_throw(tj_string("Invalid SQLite aggregate packet"));
    int argc = *at++;
    size_t rows = (size_t)get(at, 4);
    at += 4;
    if (rows > 1000000) return tj_throw(tj_string("Too many SQLite aggregate input rows"));
    HostFunction *fn = host_function(name, argc);
    if (!fn || !fn->step) return tj_throw(tj_string("Unregistered SQLite aggregate function"));
    sqlite3_context ctx = {.db=active_db, .data=fn->data, .result={.type=SQLITE_NULL}, .is_aggregate=1};
    int rc = SQLITE_OK;
    for (size_t i=0; i<rows && !rc && !ctx.failed; ++i) {
        rc = step_host_row(&ctx, fn->step, argc, &at, end);
    }
    /* The finalizer owns any resources it placed in its state. Always run it
     * after stepping, including on an error. Preserve the initial diagnostic. */
    char failure[sizeof(ctx.message)];
    int failed = ctx.failed;
    if (failed) memcpy(failure, ctx.message, sizeof(failure));
    fn->final(&ctx);
    V *res;
    if (failed) res = tj_throw(tj_string(failure));
    else if (rc || at != end) res = tj_throw(tj_string("Invalid SQLite aggregate arguments"));
    else if (ctx.failed) res = tj_throw(tj_string(ctx.message));
    else res = write_host_value(&ctx.result);
    clear_cell(&ctx.result);
    free(ctx.aggregate);
    return res;
}

static V *invoke_host_function(const char *name, V *packet) {
    const unsigned char *at = packet->x.bytes.p, *end = at + packet->x.bytes.n;
    if (at < end && *at == 255) return invoke_host_aggregate(name, at + 1, end);
    if (at < end && *at == 254) return invoke_host_window(name, at + 1, end);
    if (at == end || *at > 127) return tj_throw(tj_string("Invalid SQLite callback packet"));
    int argc = *at++;
    HostFunction *fn = host_function(name, argc);
    if (!fn || !fn->invoke) return tj_throw(tj_string("Unregistered SQLite scalar function"));
    sqlite3_value values[127] = {0};
    sqlite3_value *args[127];
    int rc = SQLITE_OK;
    for (int i=0; i<argc && !rc; ++i) {
        args[i] = &values[i];
        rc = read_host_value(&at, end, &values[i].cell);
    }
    sqlite3_context ctx = {.db=active_db, .data=fn->data, .result={.type=SQLITE_NULL}};
    V *res;
    if (rc || at != end) res = tj_throw(tj_string("Invalid SQLite callback arguments"));
    else {
        fn->invoke(&ctx, argc, args);
        if (ctx.failed) res = tj_throw(tj_string(ctx.message));
        else res = write_host_value(&ctx.result);
    }
    for (int i=0; i<argc; ++i) clear_cell(&values[i].cell);
    clear_cell(&ctx.result);
    return res;
}

#include "host_modules.inc"

static V *tj_sqlite_host_dispatch(int op, V *first, V *second, V *third) {
    if (op == 6) return host_module_relation(first->x.s, 0);
    if (op == 7) return host_module_relation(first->x.s, (int)second->x.i);
    if (op == 5) {
        if (first->x.i == 3) return tj_bool(!active_db || !active_db->vfs);
        int accepted = 1;
        if (active_db && first->x.i == 1 && active_db->commit_callback)
            accepted = !active_db->commit_callback(active_db->commit_data);
        if (active_db && first->x.i == 2 && active_db->rollback_callback)
            active_db->rollback_callback(active_db->rollback_data);
        return tj_bool(accepted);
    }
    if (op == 8 || op == 9) return tj_bool(host_has_aggregate(first->x.s, (int)second->x.i, op == 9));
    if (op == 1) {
        HostFunction *fn = host_function(first->x.s, (int)second->x.i);
        return tj_bool(fn && fn->invoke);
    }
    if (op == 2) return invoke_host_function(first->x.s, second);
    HostCollation *col = host_collation(first->x.s);
    if (op == 3) return tj_bool(col != NULL);
    if (!col) return tj_throw(tj_string("Unregistered SQLite collation"));
    int order = col->compare(col->data, (int)second->x.bytes.n, second->x.bytes.p,
                             (int)third->x.bytes.n, third->x.bytes.p);
    return tj_int((order > 0) - (order < 0));
}
