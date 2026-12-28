struct HostModule {
    HostModule *next;
    const sqlite3_module *methods;
    char *name;
    void *data;
    void (*destroy)(void *);
};

static _Thread_local char **module_declaration;

void *sqlite3_malloc(int n) { return n > 0 ? malloc((size_t)n) : NULL; }
void *sqlite3_malloc64(sqlite3_uint64 n) {
    return n && n <= SIZE_MAX ? malloc((size_t)n) : NULL;
}

static void free_module(HostModule *item) {
    if (item->destroy) item->destroy(item->data);
    free(item->name);
    free(item);
}

static void free_host_modules(sqlite3 *db) {
    while (db->modules) {
        HostModule *item = db->modules;
        db->modules = item->next;
        free_module(item);
    }
}

int sqlite3_create_module_v2(sqlite3 *db, const char *name, const sqlite3_module *m,
                             void *data, void (*destroy)(void *)) {
    int rc = SQLITE_OK;
    if (!db || !db->opened || db->zombie || !name || !*name || strlen(name) > 255)
        rc = SQLITE_MISUSE;
    else if (active_db || db->statements)
        rc = SQLITE_BUSY;
    else if (m && (!m->xConnect || (m->xCreate && m->xCreate != m->xConnect) ||
                    !m->xDisconnect || !m->xOpen || !m->xClose || !m->xFilter ||
                    !m->xNext || !m->xEof || !m->xColumn || !m->xRowid || m->xUpdate))
        rc = SQLITE_MISUSE;
    HostModule *item = NULL;
    if (!rc && m) {
        item = calloc(1, sizeof(*item));
        if (!item || !(item->name = strdup(name))) {
            free(item);
            rc = SQLITE_NOMEM;
        } else {
            item->methods = m;
            item->data = data;
            item->destroy = destroy;
        }
    }
    if (rc) {
        if (destroy) destroy(data);
        return error(db, rc, "Only read-only eponymous SQLite modules are supported");
    }
    HostModule **slot = &db->modules;
    while (*slot && strcasecmp((*slot)->name, name)) slot = &(*slot)->next;
    if (*slot) {
        HostModule *previous = *slot;
        *slot = previous->next;
        free_module(previous);
    }
    if (item) {
        item->next = *slot;
        *slot = item;
    } else if (destroy) destroy(data);
    return SQLITE_OK;
}

int sqlite3_create_module(sqlite3 *db, const char *name, const sqlite3_module *m, void *data) {
    return sqlite3_create_module_v2(db, name, m, data, NULL);
}

int sqlite3_declare_vtab(sqlite3 *db, const char *sql) {
    if (!db || db != active_db || !module_declaration || *module_declaration ||
        !sql || strlen(sql) > 65536)
        return SQLITE_MISUSE;
    *module_declaration = strdup(sql);
    return *module_declaration ? SQLITE_OK : SQLITE_NOMEM;
}

static int module_column(const sqlite3_module *m, sqlite3_vtab_cursor *cursor, int col,
                         unsigned char **buf, size_t *length, size_t *capacity) {
    sqlite3_context ctx = {.db = active_db, .result = {.type = SQLITE_NULL}};
    int rc = m->xColumn(cursor, &ctx, col);
    if (!rc && ctx.failed) rc = SQLITE_ERROR;
    Cell *cell = &ctx.result;
    unsigned char header[9] = {(unsigned char)cell->type};
    size_t size = 1;
    if (cell->type == SQLITE_INTEGER || cell->type == SQLITE_FLOAT) {
        put(header + 1, cell->bits, 8);
        size = 9;
    } else if (cell->type == SQLITE_TEXT || cell->type == SQLITE_BLOB) {
        put(header + 1, cell->bytes, 4);
        size = 5;
    }
    if (!rc) rc = append_host_bytes(buf, length, capacity, header, size);
    if (!rc && cell->data) rc = append_host_bytes(buf, length, capacity, cell->data, cell->bytes);
    clear_cell(cell);
    return rc;
}

static V *host_module_relation(const char *name, int width) {
    HostModule *item = active_db ? active_db->modules : NULL;
    while (item && strcasecmp(item->name, name)) item = item->next;
    if (!item) {
        if (!width) return tj_string("");
        return tj_throw(tj_string("Unregistered SQLite virtual module"));
    }
    const sqlite3_module *m = item->methods;
    sqlite3_vtab *table = NULL;
    char *declaration = NULL, *message = NULL;
    const char *arguments[] = {item->name, "main", item->name};
    module_declaration = &declaration;
    int rc = m->xConnect(active_db, item->data, 3, arguments, &table, &message);
    module_declaration = NULL;
    free(message);
    if (rc || !table || !declaration) {
        free(declaration);
        if (table) m->xDisconnect(table);
        return tj_throw(tj_string("SQLite virtual module did not declare a table"));
    }
    table->pModule = m;
    if (!width) {
        V *result = tj_string(declaration);
        free(declaration);
        m->xDisconnect(table);
        return result;
    }
    free(declaration);
    sqlite3_index_info plan = {.estimatedCost = 1000000, .estimatedRows = 1000000,
                               .colUsed = UINT64_MAX};
    if (m->xBestIndex) rc = m->xBestIndex(table, &plan);
    sqlite3_vtab_cursor *cursor = NULL;
    if (!rc) rc = m->xOpen(table, &cursor);
    if (!rc && !cursor) rc = SQLITE_ERROR;
    if (!rc) {
        cursor->pVtab = table;
        rc = m->xFilter(cursor, plan.idxNum, plan.idxStr, 0, NULL);
    }
    unsigned char *buf = NULL;
    size_t length = 0, capacity = 0;
    while (!rc && !m->xEof(cursor)) {
        sqlite3_int64 id = 0;
        rc = m->xRowid(cursor, &id);
        unsigned char key[8];
        put(key, (uint64_t)id, 8);
        if (!rc) rc = append_host_bytes(&buf, &length, &capacity, key, sizeof(key));
        for (int col = 0; col < width && !rc; ++col)
            rc = module_column(m, cursor, col, &buf, &length, &capacity);
        if (!rc) rc = m->xNext(cursor);
    }
    if (cursor) m->xClose(cursor);
    if (plan.needToFreeIdxStr) free(plan.idxStr);
    free(table->zErrMsg);
    table->zErrMsg = NULL;
    m->xDisconnect(table);
    V *result = rc ? tj_throw(tj_string("SQLite virtual module scan failed")) :
                     tj_bytes_copy(buf, length);
    free(buf);
    return result;
}
