#include "sqlite3.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void check(int passed, sqlite3 *db, const char *action) {
    if (passed) return;
    fprintf(stderr, "%s failed%s%s\n", action, db ? ": " : "", db ? sqlite3_errmsg(db) : "");
    exit(1);
}

static sqlite3 *open_db(const char *path) {
    sqlite3 *db = NULL;
    check(sqlite3_open(path, &db) == SQLITE_OK, db, "open");
    return db;
}

static void exec_sql(sqlite3 *db, const char *sql) {
    check(sqlite3_exec(db, sql, NULL, NULL, NULL) == SQLITE_OK, db, sql);
}

static int read_row(void *cookie, int count, char **values, char **names) {
    (void)cookie;
    (void)names;
    for (int i = 0; i < count; ++i) {
        if (i) putchar('|');
        fputs(values[i] ? values[i] : "(null)", stdout);
    }
    putchar('\n');
    return 0;
}

static void constant(sqlite3_context *ctx, int nargs, sqlite3_value **args) {
    (void)nargs;
    (void)args;
    const unsigned char value[] = {0xfe, 0xff, 0x00, 0xe9, 0xd8, 0x3d, 0xde, 0x00};
    sqlite3_result_text64(ctx, (const char *)value, sizeof(value), SQLITE_TRANSIENT, SQLITE_UTF16BE);
}

static void extension_test(void) {
    sqlite3 *db = open_db(":memory:");
    sqlite3_stmt *stmt = NULL, *next = NULL;
    char *expanded;
    const unsigned char utf16[] = {0xff, 0xfe, 0x27, 0x00, 0x71, 0x67};
    const char data[] = {0x00, (char)0xff, (char)0x9a};
    const char sql[] = "SELECT :p, ?2, :p, 'literal :p', ?3, u16()";
    check(sqlite3_create_function(db, "u16", 0, SQLITE_UTF8, NULL, constant, NULL, NULL) == SQLITE_OK,
          db, "create function");
    check(sqlite3_prepare_v2(db, sql, -1, &stmt, NULL) == SQLITE_OK, db, "prepare");
    check(sqlite3_bind_text64(stmt, 1, (const char *)utf16, sizeof(utf16),
                             SQLITE_TRANSIENT, SQLITE_UTF16LE) == SQLITE_OK, db, "bind UTF-16");
    check(sqlite3_bind_blob64(stmt, 2, data, sizeof(data), SQLITE_STATIC) == SQLITE_OK, db, "bind blob64");
    expanded = sqlite3_expanded_sql(stmt);
    check(expanded && !strcmp(expanded, "SELECT '''東', x'00ff9a', '''東', 'literal :p', NULL, u16()"),
          db, "expanded SQL");
    sqlite3_free(expanded);
    check(sqlite3_step(stmt) == SQLITE_ROW, db, "step");
    check(sqlite3_column_type(stmt, 2) == SQLITE_TEXT &&
          !strcmp((const char *)sqlite3_column_text(stmt, 0), "'東") &&
          sqlite3_column_bytes(stmt, 1) == 3 &&
          !memcmp(sqlite3_column_blob(stmt, 1), data, 3) &&
          !strcmp((const char *)sqlite3_column_text(stmt, 5), "é😀"), db, "UTF-16 and blob values");

    check(sqlite3_prepare_v2(db, "SELECT 1", -1, &next, NULL) == SQLITE_OK, db, "second prepare");
    check(sqlite3_next_stmt(db, NULL) == next && sqlite3_next_stmt(db, next) == stmt &&
          sqlite3_next_stmt(db, stmt) == NULL, db, "active statement list");
    check(sqlite3_finalize(stmt) == SQLITE_OK && sqlite3_next_stmt(db, next) == NULL,
          db, "unlink statement");
    check(sqlite3_finalize(next) == SQLITE_OK, db, "close last statement");
    check(!strcmp(sqlite3_db_filename(db, "main"), "") && !strcmp(sqlite3_db_name(db, 0), "main") &&
          !strcmp(sqlite3_errstr(SQLITE_BUSY), "database is locked"), db, "C metadata");

    sqlite3_str *str = sqlite3_str_new(db);
    sqlite3_str_appendall(str, "tj");
    sqlite3_str_appendchar(str, 2, '!');
    check(sqlite3_str_length(str) == 4 && !strcmp(sqlite3_str_value(str), "tj!!"),
          db, "C string builder");
    sqlite3_str_reset(str);
    sqlite3_str_append(str, "sqlite", 3);
    char *finished = sqlite3_str_finish(str);
    check(finished && !strcmp(finished, "sql"), db, "finish C string");
    sqlite3_free(finished);
    check(sqlite3_close(db) == SQLITE_OK, NULL, "close");
}

static void online_backup(const char *from, const char *to) {
    sqlite3 *source = open_db(from);
    sqlite3 *dest = open_db(to);
    sqlite3_backup *copy = sqlite3_backup_init(dest, "main", source, "main");
    check(copy && sqlite3_backup_step(copy, 3) == SQLITE_OK, dest, "start backup");
    int remaining = sqlite3_backup_remaining(copy);
    check(remaining > 3, dest, "backup has more pages");
    puts("ready");
    fflush(stdout);
    check(getchar() == '\n', NULL, "wait for external commit");
    check(sqlite3_backup_step(copy, 1) == SQLITE_OK, dest, "step after source commit");
    int total = sqlite3_backup_pagecount(copy);
    check(sqlite3_backup_remaining(copy) == total - 1, dest, "restart from first page");
    check(sqlite3_backup_step(copy, -1) == SQLITE_DONE, dest, "finish backup step");
    check(sqlite3_backup_finish(copy) == SQLITE_OK, dest, "finish backup");
    check(sqlite3_close(dest) == SQLITE_OK && sqlite3_close(source) == SQLITE_OK, NULL, "close backup handles");
}

static void memory_backup(void) {
    sqlite3 *source = open_db(":memory:");
    sqlite3 *destination = open_db(":memory:");
    exec_sql(source, "CREATE TABLE docs (id INTEGER PRIMARY KEY, body BLOB);"
                     "INSERT INTO docs VALUES(1,zeroblob(16384)),(2,zeroblob(16384));");
    sqlite3_backup *copy = sqlite3_backup_init(destination, "main", source, "main");
    check(copy && sqlite3_backup_step(copy, 4) == SQLITE_OK, destination, "start memory backup");
    int before = sqlite3_backup_remaining(copy);
    check(before > 2, destination, "memory backup has more pages");
    exec_sql(source, "BEGIN; UPDATE docs SET body=zeroblob(16384) WHERE id=1;");
    /* Force the held write transaction to produce different physical data. */
    exec_sql(source, "UPDATE docs SET body=zeroblob(16385) WHERE id=1;");
    check(sqlite3_backup_step(copy, 1) == SQLITE_LOCKED, destination, "active memory source writer");
    exec_sql(source, "COMMIT");
    check(sqlite3_backup_step(copy, 1) == SQLITE_OK &&
          sqlite3_backup_remaining(copy) < sqlite3_backup_pagecount(copy) - 1,
          destination, "source handle edit keeps backup progress");
    check(sqlite3_backup_step(copy, -1) == SQLITE_DONE && sqlite3_backup_finish(copy) == SQLITE_OK,
          destination, "finish memory backup");
    sqlite3_stmt *verify = NULL;
    check(sqlite3_prepare_v2(destination, "SELECT length(body) FROM docs WHERE id=1", -1,
                             &verify, NULL) == SQLITE_OK &&
          sqlite3_step(verify) == SQLITE_ROW && sqlite3_column_int(verify, 0) == 16385,
          destination, "memory backup copied the source handle update");
    check(sqlite3_finalize(verify) == SQLITE_OK, destination, "finish memory verification");
    check(sqlite3_close(destination) == SQLITE_OK && sqlite3_close(source) == SQLITE_OK,
          NULL, "close memory backup handles");
}

static int busy_callback(void *cookie, int retries) {
    int *calls = cookie;
    check(retries == *calls, NULL, "busy retry count");
    ++*calls;
    return retries < 2;
}

static void busy_test(const char *path) {
    sqlite3 *db = open_db(path);
    sqlite3_stmt *pending = NULL;
    int calls = 0;
    check(sqlite3_prepare_v2(db, "UPDATE docs SET body='new' WHERE id=1", -1, &pending, NULL) == SQLITE_OK,
          db, "prepare contended update");
    check(sqlite3_busy_handler(db, busy_callback, &calls) == SQLITE_OK, db, "set busy handler");
    puts("ready");
    fflush(stdout);
    check(getchar() == '\n', NULL, "wait for peer lock");
    check(sqlite3_step(pending) == SQLITE_BUSY && calls == 3, db, "busy handler retry");
    check(sqlite3_busy_timeout(db, 0) == SQLITE_OK, db, "clear busy handler");
    check(sqlite3_step(pending) == SQLITE_BUSY && calls == 3, db, "no more callbacks");
    check(sqlite3_finalize(pending) == SQLITE_BUSY && sqlite3_close(db) == SQLITE_OK, NULL, "close busy handle");
}

typedef struct Record {
    struct Record *next;
    char path[200];
    unsigned char *data;
    int size, references, deleted;
    void *writer;
    int readers;
} Record;

typedef struct {
    sqlite3_file base;
    Record *record;
    int level;
} TestFile;

static Record *records;
static int writes, journal_writes, deletes, syncs;
static const sqlite3_io_methods test_io;

static Record *find_file(const char *path) {
    Record *record = records;
    while (record && (record->deleted || strcmp(record->path, path))) record = record->next;
    return record;
}

static int unlock_file(sqlite3_file *file, int level) {
    TestFile *f = (TestFile *)file;
    if (level < SQLITE_LOCK_RESERVED && f->record->writer == f) f->record->writer = NULL;
    if (level == SQLITE_LOCK_NONE && f->level >= SQLITE_LOCK_SHARED) --f->record->readers;
    f->level = level;
    return SQLITE_OK;
}

static int close_file(sqlite3_file *file) {
    TestFile *f = (TestFile *)file;
    unlock_file(file, SQLITE_LOCK_NONE);
    --f->record->references;
    return SQLITE_OK;
}

static int read_file(sqlite3_file *file, void *output, int n, sqlite3_int64 at) {
    Record *record = ((TestFile *)file)->record;
    int bytes = at > record->size ? 0 : record->size - (int)at;
    if (bytes > n) bytes = n;
    if (bytes) memcpy(output, record->data + at, (size_t)bytes);
    memset((char *)output + bytes, 0, (size_t)(n - bytes));
    return bytes < n ? SQLITE_IOERR_SHORT_READ : SQLITE_OK;
}

static int resize_file(sqlite3_file *file, sqlite3_int64 size) {
    Record *record = ((TestFile *)file)->record;
    if (size < 0 || size > 1048576) return SQLITE_FULL;
    unsigned char *data = realloc(record->data, size ? (size_t)size : 1);
    if (!data) return SQLITE_NOMEM;
    if (size > record->size) memset(data + record->size, 0, (size_t)(size - record->size));
    record->data = data;
    record->size = (int)size;
    return SQLITE_OK;
}

static int write_file(sqlite3_file *file, const void *data, int n, sqlite3_int64 at) {
    Record *record = ((TestFile *)file)->record;
    if (at + n > record->size) {
        int rc = resize_file(file, at + n);
        if (rc) return rc;
    }
    memcpy(record->data + at, data, (size_t)n);
    ++writes;
    if (strstr(record->path, "-journal")) ++journal_writes;
    return SQLITE_OK;
}

static int sync_file(sqlite3_file *file, int flags) {
    (void)file;
    (void)flags;
    ++syncs;
    return SQLITE_OK;
}

static int size_file(sqlite3_file *file, sqlite3_int64 *size) {
    *size = ((TestFile *)file)->record->size;
    return SQLITE_OK;
}

static int lock_file(sqlite3_file *file, int level) {
    TestFile *f = (TestFile *)file;
    Record *record = f->record;
    if (f->level >= level) return SQLITE_OK;
    if (record->writer && record->writer != f) return SQLITE_BUSY;
    if (level == SQLITE_LOCK_EXCLUSIVE && record->readers > 1) return SQLITE_BUSY;
    if (level >= SQLITE_LOCK_RESERVED) record->writer = f;
    if (f->level < SQLITE_LOCK_SHARED) ++record->readers;
    f->level = level;
    return SQLITE_OK;
}

static const sqlite3_io_methods test_io = {
    .iVersion = 1, .xClose = close_file, .xRead = read_file, .xWrite = write_file,
    .xTruncate = resize_file, .xSync = sync_file, .xFileSize = size_file,
    .xLock = lock_file, .xUnlock = unlock_file
};

static int open_vfs(sqlite3_vfs *vfs, sqlite3_filename path, sqlite3_file *file,
                    int flags, int *actual) {
    (void)vfs;
    Record *record = find_file(path);
    if (record && (flags & SQLITE_OPEN_EXCLUSIVE)) return SQLITE_CANTOPEN;
    if (!record) {
        if (!(flags & SQLITE_OPEN_CREATE) || strlen(path) >= sizeof(record->path)) return SQLITE_CANTOPEN;
        record = calloc(1, sizeof(*record));
        if (!record) return SQLITE_NOMEM;
        strcpy(record->path, path);
        record->next = records;
        records = record;
    }
    TestFile *f = (TestFile *)file;
    f->record = record;
    f->base.pMethods = &test_io;
    ++record->references;
    *actual = flags;
    return SQLITE_OK;
}

static int delete_vfs(sqlite3_vfs *vfs, const char *path, int durable) {
    (void)vfs;
    Record *record = find_file(path);
    if (!record || !durable) return SQLITE_IOERR;
    record->deleted = 1;
    ++deletes;
    return SQLITE_OK;
}

static int access_vfs(sqlite3_vfs *vfs, const char *path, int flags, int *out) {
    (void)vfs;
    (void)flags;
    *out = find_file(path) != NULL;
    return SQLITE_OK;
}

static int full_path_vfs(sqlite3_vfs *vfs, const char *path, int n, char *output) {
    (void)vfs;
    int written = snprintf(output, (size_t)n, "%s%s", path[0] == '/' ? "" : "/test-vfs/", path);
    return written >= 0 && written < n ? SQLITE_OK : SQLITE_CANTOPEN;
}

static void vfs_test(const char *export_path) {
    sqlite3_vfs vfs = {
        .iVersion = 1, .szOsFile = sizeof(TestFile), .mxPathname = 180,
        .zName = "tj-test-vfs", .xOpen = open_vfs, .xDelete = delete_vfs,
        .xAccess = access_vfs, .xFullPathname = full_path_vfs
    };
    check(sqlite3_vfs_register(&vfs, 0) == SQLITE_OK && sqlite3_vfs_find(vfs.zName) == &vfs,
          NULL, "register VFS");
    sqlite3 *db = NULL;
    check(sqlite3_open_v2("payload.db", &db, SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE,
                          vfs.zName) == SQLITE_OK, db, "open through custom VFS");
    exec_sql(db, "CREATE TABLE items(id INTEGER PRIMARY KEY, body TEXT);"
                 "INSERT INTO items VALUES(1,'started');"
                 "BEGIN; UPDATE items SET body='rolled back'; ROLLBACK;"
                 "BEGIN; UPDATE items SET body='committed'; COMMIT;");
    check(journal_writes > 0 && writes > journal_writes && deletes > 0 && syncs > 0,
          db, "VFS handled pager and rollback journal operations");
    check(sqlite3_exec(db, "PRAGMA journal_mode=WAL", NULL, NULL, NULL) == SQLITE_ERROR,
          db, "refuse unsupported custom WAL");
    check(sqlite3_close(db) == SQLITE_OK, NULL, "close VFS writer");
    db = NULL;
    check(sqlite3_open_v2("payload.db", &db, SQLITE_OPEN_READONLY, vfs.zName) == SQLITE_OK,
          db, "read-only custom VFS open");
    sqlite3_stmt *stmt = NULL;
    check(sqlite3_prepare_v2(db, "SELECT body FROM items WHERE id=1", -1, &stmt, NULL) == SQLITE_OK &&
          sqlite3_step(stmt) == SQLITE_ROW &&
          !strcmp((const char *)sqlite3_column_text(stmt, 0), "committed"),
          db, "read VFS database");
    check(sqlite3_finalize(stmt) == SQLITE_OK && sqlite3_close(db) == SQLITE_OK, NULL, "close VFS reader");
    Record *saved = find_file("/test-vfs/payload.db");
    check(saved && !saved->references, NULL, "VFS handle lifetime");
    FILE *output = fopen(export_path, "wb");
    check(output && fwrite(saved->data, 1, (size_t)saved->size, output) == (size_t)saved->size &&
          !fclose(output), NULL, "export VFS pager bytes");
    check(sqlite3_vfs_unregister(&vfs) == SQLITE_OK && !sqlite3_vfs_find(vfs.zName),
          NULL, "unregister VFS");
    while (records) {
        Record *record = records;
        records = record->next;
        check(!record->references, NULL, "release all VFS file handles");
        free(record->data);
        free(record);
    }
}

int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1], "--extensions")) {
        extension_test();
    } else if (argc == 2 && !strcmp(argv[1], "--memory-backup")) {
        memory_backup();
    } else if (argc == 4 && !strcmp(argv[1], "--backup")) {
        online_backup(argv[2], argv[3]);
    } else if (argc == 3 && !strcmp(argv[1], "--busy")) {
        busy_test(argv[2]);
    } else if (argc == 3 && !strcmp(argv[1], "--vfs")) {
        vfs_test(argv[2]);
    } else if (argc >= 3) {
        sqlite3 *db = open_db(argv[1]);
        for (int i = 2; i < argc; ++i) {
            check(sqlite3_exec(db, argv[i], read_row, NULL, NULL) == SQLITE_OK, db, argv[i]);
        }
        check(sqlite3_close(db) == SQLITE_OK, NULL, "close");
    } else {
        return 2;
    }
    return 0;
}
