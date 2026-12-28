struct sqlite3_str {
    char *data;
    size_t length, capacity;
    int status;
};

sqlite3_str *sqlite3_str_new(sqlite3 *db) {
    (void)db;
    return calloc(1, sizeof(sqlite3_str));
}

static int str_reserve(sqlite3_str *str, size_t width) {
    if (!str || str->status) return 0;
    if (width > BYTE_LIMIT - str->length) {
        str->status = SQLITE_TOOBIG;
        return 0;
    }
    size_t needed = str->length + width + 1;
    if (needed <= str->capacity) return 1;
    size_t cap = str->capacity ? str->capacity * 2 : 64;
    if (cap < needed) cap = needed;
    if (cap > BYTE_LIMIT + 1u) cap = BYTE_LIMIT + 1u;
    char *data = realloc(str->data, cap);
    if (!data) {
        str->status = SQLITE_NOMEM;
        return 0;
    }
    str->data = data;
    str->capacity = cap;
    return 1;
}

void sqlite3_str_append(sqlite3_str *str, const char *text, int count) {
    if (count <= 0 || !str_reserve(str, (unsigned)count)) return;
    memcpy(str->data + str->length, text, (unsigned)count);
    str->length += (unsigned)count;
    str->data[str->length] = 0;
}

void sqlite3_str_appendall(sqlite3_str *str, const char *text) {
    if (!str || !text) return;
    size_t width = strnlen(text, BYTE_LIMIT + 1u);
    sqlite3_str_append(str, text, (int)width);
}

void sqlite3_str_appendchar(sqlite3_str *str, int count, char ch) {
    if (count <= 0 || !str_reserve(str, (unsigned)count)) return;
    memset(str->data + str->length, ch, (unsigned)count);
    str->length += (unsigned)count;
    str->data[str->length] = 0;
}

void sqlite3_str_reset(sqlite3_str *str) {
    if (!str) return;
    free(str->data);
    str->data = NULL;
    str->length = str->capacity = 0;
}

int sqlite3_str_errcode(sqlite3_str *str) { return str ? str->status : SQLITE_NOMEM; }
int sqlite3_str_length(sqlite3_str *str) { return str ? (int)str->length : 0; }
char *sqlite3_str_value(sqlite3_str *str) { return str ? str->data : NULL; }

char *sqlite3_str_finish(sqlite3_str *str) {
    if (!str) return NULL;
    char *result = str->status ? NULL : str->data;
    if (str->status) free(str->data);
    free(str);
    return result;
}

static void expanded_value(sqlite3_str *str, const Cell *cell) {
    if (cell->type == SQLITE_INTEGER) {
        char buffer[32];
        snprintf(buffer, sizeof(buffer), "%lld", (long long)(int64_t)cell->bits);
        sqlite3_str_appendall(str, buffer);
    } else if (cell->type == SQLITE_FLOAT) {
        double value;
        memcpy(&value, &cell->bits, sizeof(value));
        if (isnan(value)) {
            sqlite3_str_appendall(str, "NULL");
        } else if (isinf(value)) {
            sqlite3_str_appendall(str, value < 0 ? "-9.0e+999" : "9.0e+999");
        } else {
            char buffer[48];
            snprintf(buffer, sizeof(buffer), "%.17g", value);
            sqlite3_str_appendall(str, buffer);
            if (!strpbrk(buffer, ".eE")) sqlite3_str_appendall(str, ".0");
        }
    } else if (cell->type == SQLITE_BLOB) {
        static const char hex[] = "0123456789abcdef";
        if (cell->bytes > (BYTE_LIMIT - 3) / 2 || !str_reserve(str, 3 + 2 * cell->bytes)) {
            if (cell->bytes > (BYTE_LIMIT - 3) / 2) str->status = SQLITE_TOOBIG;
            return;
        }
        sqlite3_str_appendall(str, "x'");
        for (size_t i = 0; i < cell->bytes; ++i) {
            unsigned char value = cell->data[i];
            str->data[str->length++] = hex[value >> 4];
            str->data[str->length++] = hex[value & 15];
        }
        str->data[str->length++] = '\'';
        str->data[str->length] = 0;
    } else if (cell->type == SQLITE_TEXT) {
        sqlite3_str_appendchar(str, 1, '\'');
        size_t start = 0, length = strnlen((const char *)cell->data, cell->bytes);
        for (size_t i = 0; i < length; ++i) {
            if (cell->data[i] != '\'') continue;
            sqlite3_str_append(str, (const char *)cell->data + start, (int)(i + 1 - start));
            sqlite3_str_appendchar(str, 1, '\'');
            start = i + 1;
        }
        sqlite3_str_append(str, (const char *)cell->data + start, (int)(length - start));
        sqlite3_str_appendchar(str, 1, '\'');
    } else {
        sqlite3_str_appendall(str, "NULL");
    }
}

char *sqlite3_expanded_sql(sqlite3_stmt *stmt) {
    if (!stmt) return NULL;
    sqlite3_str *str = sqlite3_str_new(stmt->db);
    if (!str) return NULL;
    size_t end = 0;
    for (int i = 0; i < stmt->parameters.used; ++i) {
        ParameterUse use = stmt->parameters.uses[i];
        sqlite3_str_append(str, stmt->sql + end, (int)(use.start - end));
        expanded_value(str, &stmt->bindings[use.slot]);
        end = use.end;
    }
    sqlite3_str_appendall(str, stmt->sql + end);
    return sqlite3_str_finish(str);
}

const char *sqlite3_errstr(int rc) {
    switch (rc & 0xff) {
        case SQLITE_OK: return "not an error";
        case SQLITE_ERROR: return "SQL logic error";
        case SQLITE_ABORT: return "query aborted";
        case SQLITE_BUSY: return "database is locked";
        case SQLITE_LOCKED: return "database table is locked";
        case SQLITE_NOMEM: return "out of memory";
        case SQLITE_READONLY: return "attempt to write a readonly database";
        case SQLITE_IOERR: return "disk I/O error";
        case SQLITE_CORRUPT: return "database disk image is malformed";
        case SQLITE_FULL: return "database or disk is full";
        case SQLITE_CANTOPEN: return "unable to open database file";
        case SQLITE_TOOBIG: return "string or blob too big";
        case SQLITE_CONSTRAINT: return "constraint failed";
        case SQLITE_MISUSE: return "bad parameter or other API misuse";
        case SQLITE_RANGE: return "column index out of range";
        case SQLITE_ROW: return "another row available";
        case SQLITE_DONE: return "no more rows available";
        default: return "unknown error";
    }
}

static unsigned utf16_word(const unsigned char *data, int little) {
    return little ? data[0] | ((unsigned)data[1] << 8) : ((unsigned)data[0] << 8) | data[1];
}

static int native_utf16_encoding(void) {
    const uint16_t one = 1;
    return *(const unsigned char *)&one ? SQLITE_UTF16LE : SQLITE_UTF16BE;
}

static int utf16_to_utf8(const void *input, int bytes, int encoding, sqlite3_str *out) {
    const unsigned char *data = input;
    if (encoding == SQLITE_UTF16) encoding = native_utf16_encoding();
    int little = encoding == SQLITE_UTF16LE;
    if (bytes < 0) {
        bytes = 0;
        while (bytes < BYTE_LIMIT && (data[bytes] || data[bytes + 1])) bytes += 2;
        if (bytes == BYTE_LIMIT) return SQLITE_TOOBIG;
    }
    if (bytes >= 2) {
        unsigned bom = utf16_word(data, little);
        if (bom == 0xfeff || bom == 0xfffe) {
            if (bom == 0xfffe) little = !little;
            data += 2;
            bytes -= 2;
        }
    }
    for (int i = 0; i + 1 < bytes && !out->status; i += 2) {
        unsigned code = utf16_word(data + i, little);
        if (code >= 0xd800 && code <= 0xdfff) {
            unsigned trail = i + 3 < bytes ? utf16_word(data + i + 2, little) : 0;
            if (code <= 0xdbff && trail >= 0xdc00 && trail <= 0xdfff) {
                code = 0x10000 + ((code - 0xd800) << 10) + trail - 0xdc00;
                i += 2;
            } else {
                code = 0xfffd;
            }
        }
        char encoded[4];
        int width;
        if (code < 0x80) {
            encoded[0] = (char)code;
            width = 1;
        } else {
            int leading = code < 0x800 ? 0xc0 : code < 0x10000 ? 0xe0 : 0xf0;
            width = code < 0x800 ? 2 : code < 0x10000 ? 3 : 4;
            for (int j = width - 1; j > 0; --j) {
                encoded[j] = (char)(0x80 | (code & 63));
                code >>= 6;
            }
            encoded[0] = (char)(leading | code);
        }
        sqlite3_str_append(out, encoded, width);
    }
    return out->status;
}

static void discard_input(const void *data, sqlite3_destructor_type destroy) {
    if (data && destroy != SQLITE_STATIC && destroy != SQLITE_TRANSIENT) destroy((void *)data);
}

static int bind_utf16(sqlite3_stmt *stmt, int index, const void *data, int bytes, int encoding,
                      sqlite3_destructor_type destroy) {
    if (!data) return sqlite3_bind_null(stmt, index);
    sqlite3_str converted = {0};
    int rc = utf16_to_utf8(data, bytes, encoding, &converted);
    if (bytes >= 0) discard_input(data, destroy);
    if (!rc) rc = bind_data(stmt, index, SQLITE_TEXT, converted.data ? converted.data : "",
                            (int)converted.length, SQLITE_TRANSIENT);
    else if (stmt) error(stmt->db, rc, sqlite3_errstr(rc));
    free(converted.data);
    return rc;
}

int sqlite3_bind_text16(sqlite3_stmt *stmt, int index, const void *data, int bytes,
                        sqlite3_destructor_type destroy) {
    return bind_utf16(stmt, index, data, bytes, SQLITE_UTF16, destroy);
}

int sqlite3_bind_text64(sqlite3_stmt *stmt, int index, const char *data, sqlite3_uint64 bytes,
                        sqlite3_destructor_type destroy, unsigned char encoding) {
    if (!data) return sqlite3_bind_null(stmt, index);
    if (bytes <= BYTE_LIMIT) {
        if (encoding == SQLITE_UTF8) return bind_data(stmt, index, SQLITE_TEXT, data, (int)bytes, destroy);
        if (encoding >= SQLITE_UTF16LE && encoding <= SQLITE_UTF16)
            return bind_utf16(stmt, index, data, (int)bytes, encoding, destroy);
    }
    int rc = bytes > BYTE_LIMIT ? SQLITE_TOOBIG : SQLITE_MISUSE;
    discard_input(data, destroy);
    return error(stmt ? stmt->db : NULL, rc, sqlite3_errstr(rc));
}

int sqlite3_bind_blob64(sqlite3_stmt *stmt, int index, const void *data, sqlite3_uint64 bytes,
                        sqlite3_destructor_type destroy) {
    if (!data) return sqlite3_bind_null(stmt, index);
    if (bytes <= BYTE_LIMIT) return bind_data(stmt, index, SQLITE_BLOB, data, (int)bytes, destroy);
    discard_input(data, destroy);
    return error(stmt ? stmt->db : NULL, SQLITE_TOOBIG, sqlite3_errstr(SQLITE_TOOBIG));
}

static void result_utf16(sqlite3_context *ctx, const void *data, int bytes, int encoding,
                         sqlite3_destructor_type destroy) {
    if (!data) {
        sqlite3_result_null(ctx);
        return;
    }
    sqlite3_str converted = {0};
    int rc = utf16_to_utf8(data, bytes, encoding, &converted);
    discard_input(data, destroy);
    if (rc == SQLITE_TOOBIG) sqlite3_result_error_toobig(ctx);
    else if (rc) sqlite3_result_error_nomem(ctx);
    else sqlite3_result_text(ctx, converted.data ? converted.data : "", (int)converted.length, SQLITE_TRANSIENT);
    free(converted.data);
}

void sqlite3_result_text16(sqlite3_context *ctx, const void *data, int n, sqlite3_destructor_type destroy) {
    result_utf16(ctx, data, n, SQLITE_UTF16, destroy);
}
void sqlite3_result_text16le(sqlite3_context *ctx, const void *data, int n, sqlite3_destructor_type destroy) {
    result_utf16(ctx, data, n, SQLITE_UTF16LE, destroy);
}
void sqlite3_result_text16be(sqlite3_context *ctx, const void *data, int n, sqlite3_destructor_type destroy) {
    result_utf16(ctx, data, n, SQLITE_UTF16BE, destroy);
}

void sqlite3_result_text64(sqlite3_context *ctx, const char *data, sqlite3_uint64 bytes,
                           sqlite3_destructor_type destroy, unsigned char encoding) {
    if (!data) sqlite3_result_null(ctx);
    else if (bytes > BYTE_LIMIT) {
        discard_input(data, destroy);
        sqlite3_result_error_toobig(ctx);
    } else if (encoding == SQLITE_UTF8) sqlite3_result_text(ctx, data, (int)bytes, destroy);
    else if (encoding >= SQLITE_UTF16LE && encoding <= SQLITE_UTF16)
        result_utf16(ctx, data, (int)bytes, encoding, destroy);
    else {
        discard_input(data, destroy);
        sqlite3_result_error(ctx, "invalid SQLite text encoding", -1);
    }
}

void sqlite3_result_blob64(sqlite3_context *ctx, const void *data, sqlite3_uint64 bytes,
                           sqlite3_destructor_type destroy) {
    if (!data) sqlite3_result_null(ctx);
    else if (bytes > BYTE_LIMIT) {
        discard_input(data, destroy);
        sqlite3_result_error_toobig(ctx);
    } else sqlite3_result_blob(ctx, data, (int)bytes, destroy);
}
