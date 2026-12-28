#include "sqlite3.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void check(int condition, const char *operation, sqlite3 *db) {
    if (condition) return;
    fprintf(stderr, "%s: %s\n", operation, db ? sqlite3_errmsg(db) : "failed");
    exit(1);
}

static sqlite3 *open_db(const char *path) {
    sqlite3 *db = NULL;
    int rc = sqlite3_open(path, &db);
    check(rc == SQLITE_OK, path, db);
    return db;
}

static int print_row(void *unused, int count, char **values, char **names) {
    (void)unused;
    (void)names;
    for (int i = 0; i < count; ++i) {
        if (i) putchar('|');
        fputs(values[i] ? values[i] : "(null)", stdout);
    }
    putchar('\n');
    return 0;
}

static void execute(sqlite3 *db, const char *sql, int print) {
    int rc = sqlite3_exec(db, sql, print ? print_row : NULL, NULL, NULL);
    check(rc == SQLITE_OK, sql, db);
}

static void add(sqlite3_context *context, int argc, sqlite3_value **values) {
    if (argc != 2) {
        sqlite3_result_error(context, "expected two arguments", -1);
        return;
    }
    sqlite3_result_int64(context, sqlite3_value_int64(values[0]) +
                                  sqlite3_value_int64(values[1]));
}

static int reverse(void *unused, int an, const void *a, int bn, const void *b) {
    (void)unused;
    int n = an < bn ? an : bn;
    int order = memcmp(a, b, (size_t)n);
    return order ? -order : bn - an;
}

static int events[2], reject_commit;
static int commit(void *unused) {
    (void)unused;
    ++events[0];
    return reject_commit;
}
static void rollback(void *unused) {
    (void)unused;
    ++events[1];
}

typedef struct { sqlite3_vtab_cursor cursor; int n; } NumbersCursor;

static int numbers_connect(sqlite3 *db, void *data, int argc, const char *const *argv,
                           sqlite3_vtab **table, char **message) {
    (void)data;
    (void)argc;
    (void)argv;
    (void)message;
    int rc = sqlite3_declare_vtab(db, "CREATE TABLE numbers(value INTEGER)");
    if (rc) return rc;
    *table = calloc(1, sizeof(**table));
    return *table ? SQLITE_OK : SQLITE_NOMEM;
}
static int numbers_disconnect(sqlite3_vtab *table) {
    free(table);
    return SQLITE_OK;
}
static int numbers_open(sqlite3_vtab *table, sqlite3_vtab_cursor **cursor) {
    (void)table;
    NumbersCursor *item = calloc(1, sizeof(*item));
    if (!item) return SQLITE_NOMEM;
    *cursor = &item->cursor;
    return SQLITE_OK;
}
static int numbers_close(sqlite3_vtab_cursor *cursor) {
    free(cursor);
    return SQLITE_OK;
}
static int numbers_filter(sqlite3_vtab_cursor *cursor, int idx, const char *str,
                          int argc, sqlite3_value **argv) {
    (void)idx;
    (void)str;
    (void)argc;
    (void)argv;
    ((NumbersCursor *)cursor)->n = 1;
    return SQLITE_OK;
}
static int numbers_next(sqlite3_vtab_cursor *cursor) {
    ++((NumbersCursor *)cursor)->n;
    return SQLITE_OK;
}
static int numbers_eof(sqlite3_vtab_cursor *cursor) { return ((NumbersCursor *)cursor)->n > 3; }
static int numbers_column(sqlite3_vtab_cursor *cursor, sqlite3_context *context, int col) {
    check(col == 0, "virtual column number", NULL);
    sqlite3_result_int(context, ((NumbersCursor *)cursor)->n * 10);
    return SQLITE_OK;
}
static int numbers_rowid(sqlite3_vtab_cursor *cursor, sqlite3_int64 *id) {
    *id = ((NumbersCursor *)cursor)->n;
    return SQLITE_OK;
}

static const sqlite3_module numbers_module = {
    .iVersion = 1, .xConnect = numbers_connect, .xDisconnect = numbers_disconnect,
    .xOpen = numbers_open, .xClose = numbers_close, .xFilter = numbers_filter,
    .xNext = numbers_next, .xEof = numbers_eof, .xColumn = numbers_column,
    .xRowid = numbers_rowid
};

static void callbacks(const char *source, const char *dest) {
    sqlite3 *db = open_db(source);
    check(sqlite3_create_function(db, "custom_add", 2, SQLITE_UTF8, NULL,
                                  add, NULL, NULL) == SQLITE_OK, "register function", db);
    check(sqlite3_create_collation(db, "reverse", SQLITE_UTF8, NULL, reverse) == SQLITE_OK,
          "register collation", db);
    check(sqlite3_create_module(db, "numbers", &numbers_module, NULL) == SQLITE_OK,
          "register virtual table", db);
    sqlite3_commit_hook(db, commit, NULL);
    sqlite3_rollback_hook(db, rollback, NULL);
    execute(db, "BEGIN; CREATE TABLE items(id INTEGER PRIMARY KEY, v TEXT);"
                "INSERT INTO items VALUES(1,'a'),(2,'c'),(3,'b'); COMMIT", 0);
    sqlite3_stmt *stmt = NULL;
    check(sqlite3_prepare_v2(db, "UPDATE items SET missing=1", -1, &stmt, NULL) == SQLITE_ERROR &&
          !stmt, "invalid UPDATE fails during prepare", db);
    check(sqlite3_prepare_v2(db, "CREATE TABLE invalid(id,)", -1, &stmt, NULL) == SQLITE_ERROR &&
          !stmt, "invalid CREATE fails during prepare", db);
    check(sqlite3_prepare_v2(db, "INSERT INTO items VALUES(?,?)", -1, &stmt, NULL) == SQLITE_OK,
          "prepare does not evaluate unbound data", db);
    check(sqlite3_finalize(stmt) == SQLITE_OK, "finalize unstepped statement", db);
    execute(db, "SELECT custom_add(id,10),v FROM items ORDER BY v COLLATE reverse", 1);
    execute(db, "SELECT value FROM numbers WHERE value>10 ORDER BY value", 1);
    reject_commit = 1;
    execute(db, "BEGIN; UPDATE items SET v='failed' WHERE id=1", 0);
    check(sqlite3_exec(db, "COMMIT", NULL, NULL, NULL) == SQLITE_CONSTRAINT,
          "commit callback veto", db);
    check(sqlite3_get_autocommit(db) && events[0] == 2 && events[1] == 1,
          "commit and rollback hooks", db);
    sqlite3 *copy = open_db(dest);
    sqlite3_backup *backup = sqlite3_backup_init(copy, "main", db, "main");
    check(backup != NULL, "backup_init", copy);
    check(sqlite3_backup_step(backup, 0) == SQLITE_OK && sqlite3_backup_pagecount(backup) >= 2 &&
          sqlite3_backup_remaining(backup) == sqlite3_backup_pagecount(backup), "backup progress", copy);
    check(sqlite3_close(db) == SQLITE_BUSY, "source remains in use", db);
    check(sqlite3_backup_step(backup, 1) == SQLITE_OK && sqlite3_backup_remaining(backup) ==
          sqlite3_backup_pagecount(backup) - 1, "incremental backup step", copy);
    check(sqlite3_backup_step(backup, -1) == SQLITE_DONE && !sqlite3_backup_remaining(backup),
          "backup completion", copy);
    check(sqlite3_backup_finish(backup) == SQLITE_OK, "backup_finish", copy);
    execute(copy, "SELECT id,v FROM items ORDER BY id", 1);
    check(sqlite3_close(copy) == SQLITE_OK, "close backup", copy);
    check(sqlite3_close(db) == SQLITE_OK, "close source", db);
}

int main(int argc, char **argv) {
    if (argc < 3) return 2;
    if (!strcmp(argv[1], "--callbacks")) {
        if (argc != 4) return 2;
        callbacks(argv[2], argv[3]);
        return 0;
    }
    sqlite3 *db = open_db(argv[1]);
    for (int i = 2; i < argc; ++i) {
        if (argv[i][0] == '!') {
            int rc = sqlite3_exec(db, argv[i] + 1, NULL, NULL, NULL);
            check(rc != SQLITE_OK, "unexpected SQL success", db);
        } else {
            execute(db, argv[i], 1);
        }
    }
    check(sqlite3_close(db) == SQLITE_OK, "close database", db);
    return 0;
}
