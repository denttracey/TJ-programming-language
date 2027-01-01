/* This same client is linked against libtjsqlite3 and upstream SQLite. */
#include <assert.h>
#include <limits.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include "sqlite3.h"

static void expect(sqlite3 *db, int wanted, int actual) {
    if (actual != wanted) {
        fprintf(stderr, "wanted %d, got %d (%s)\n", wanted, actual, sqlite3_errmsg(db));
        assert(actual == wanted);
    }
}

static sqlite3 *open_database(const char *path) {
    sqlite3 *db = NULL;
    int result = sqlite3_open(path, &db);
    expect(db, SQLITE_OK, result);
    return db;
}

static void exec_ok(sqlite3 *db, const char *sql) {
    expect(db, SQLITE_OK, sqlite3_exec(db, sql, NULL, NULL, NULL));
}

static int row_cb(void *context, int count, char **values, char **names) {
    assert(count == 2);
    assert(!strcmp(names[0], "tag") && !strcmp(names[1], "empty"));
    assert(!strcmp(values[0], "a;b") && values[1] == NULL);
    ++*(int *)context;
    return 0;
}

static int stop_cb(void *context, int count, char **values, char **names) {
    (void)context; (void)count; (void)values; (void)names;
    return 1;
}

static void *independent_connection(void *unused) {
    (void)unused;
    sqlite3 *db = open_database(":memory:");
    exec_ok(db, "CREATE TABLE messages(body TEXT); INSERT INTO messages VALUES ('isolated')");
    assert(sqlite3_close(db) == SQLITE_OK);
    return NULL;
}

/* Identical SQL reuses lexical metadata, never bound values, rows or schema. */
static void prepared_reuse(void) {
    sqlite3 *db = open_database(":memory:");
    sqlite3_stmt *stmt = NULL;
    exec_ok(db, "CREATE TABLE cache_probe(id INTEGER PRIMARY KEY, n INTEGER);"
                "INSERT INTO cache_probe VALUES (1,10),(2,20)");
    const char *sql = "SELECT n FROM cache_probe WHERE id=?";
    expect(db, SQLITE_OK, sqlite3_prepare_v2(db, sql, -1, &stmt, NULL));
    for (int i = 0; i < 10; ++i) {
        int id = i % 2 + 1;
        expect(db, SQLITE_OK, sqlite3_bind_int(stmt, 1, id));
        expect(db, SQLITE_ROW, sqlite3_step(stmt));
        assert(sqlite3_column_int(stmt, 0) == id * 10);
        expect(db, SQLITE_DONE, sqlite3_step(stmt));
        expect(db, SQLITE_OK, sqlite3_reset(stmt));
    }
    exec_ok(db, "DROP TABLE cache_probe; CREATE TABLE cache_probe(id INTEGER PRIMARY KEY, n INTEGER);"
                "INSERT INTO cache_probe VALUES (2,99)");
    expect(db, SQLITE_OK, sqlite3_bind_int(stmt, 1, 2));
    expect(db, SQLITE_ROW, sqlite3_step(stmt));
    assert(sqlite3_column_int(stmt, 0) == 99);
    expect(db, SQLITE_DONE, sqlite3_step(stmt));
    expect(db, SQLITE_OK, sqlite3_finalize(stmt));
    expect(db, SQLITE_OK, sqlite3_close(db));
}

static void qualify(const char *path) {
    const unsigned char raw[] = {'a', 0, 255, 'z'};
    sqlite3 *db = open_database(path);
    sqlite3_stmt *stmt = NULL;
    exec_ok(db, "CREATE TABLE data(id INTEGER PRIMARY KEY, message TEXT, data BLOB, number REAL);");
    const char *tail = NULL;
    const char *batch = "INSERT INTO data VALUES (?,?,?,?);  SELECT id FROM data";
    expect(db, SQLITE_OK, sqlite3_prepare_v2(db, batch, -1, &stmt, &tail));
    assert(tail && !strcmp(tail, "  SELECT id FROM data"));
    assert(sqlite3_bind_parameter_count(stmt) == 4);
    expect(db, SQLITE_RANGE, sqlite3_bind_int(stmt, 5, 0));
    expect(db, SQLITE_OK, sqlite3_bind_int64(stmt, 1, LLONG_MIN));
    expect(db, SQLITE_OK, sqlite3_bind_text(stmt, 2, "a\0z", 3, SQLITE_TRANSIENT));
    expect(db, SQLITE_OK, sqlite3_bind_blob(stmt, 3, raw, sizeof raw, SQLITE_TRANSIENT));
    expect(db, SQLITE_OK, sqlite3_bind_double(stmt, 4, -2.5));
    expect(db, SQLITE_DONE, sqlite3_step(stmt));
    assert(sqlite3_changes(db) == 1);
    expect(db, SQLITE_OK, sqlite3_reset(stmt));
    expect(db, SQLITE_OK, sqlite3_clear_bindings(stmt));
    expect(db, SQLITE_OK, sqlite3_bind_int(stmt, 1, 2));
    expect(db, SQLITE_OK, sqlite3_bind_null(stmt, 2));
    expect(db, SQLITE_DONE, sqlite3_step(stmt));
    expect(db, SQLITE_OK, sqlite3_finalize(stmt));

    exec_ok(db, "BEGIN; SAVEPOINT mid; DELETE FROM data; ROLLBACK TO mid; RELEASE mid;");
    assert(!sqlite3_get_autocommit(db));
    exec_ok(db, "ROLLBACK");
    assert(sqlite3_get_autocommit(db));
    exec_ok(db, "BEGIN IMMEDIATE; UPDATE data SET number=0 WHERE id=2; COMMIT");

    expect(db, SQLITE_OK, sqlite3_prepare_v2(db, "SELECT id,message,data,number FROM data ORDER BY id", -1, &stmt, NULL));
    expect(db, SQLITE_ROW, sqlite3_step(stmt));
    assert(sqlite3_column_count(stmt) == 4 && !strcmp(sqlite3_column_name(stmt, 1), "message"));
    assert(sqlite3_column_type(stmt, 0) == SQLITE_INTEGER && sqlite3_column_int64(stmt, 0) == LLONG_MIN);
    assert(sqlite3_column_type(stmt, 1) == SQLITE_TEXT && sqlite3_column_bytes(stmt, 1) == 3);
    assert(!memcmp(sqlite3_column_text(stmt, 1), "a\0z", 3));
    assert(sqlite3_column_type(stmt, 2) == SQLITE_BLOB && sqlite3_column_bytes(stmt, 2) == sizeof raw);
    assert(!memcmp(sqlite3_column_blob(stmt, 2), raw, sizeof raw));
    assert(sqlite3_column_type(stmt, 3) == SQLITE_FLOAT && sqlite3_column_double(stmt, 3) == -2.5);
    expect(db, SQLITE_ROW, sqlite3_step(stmt));
    assert(sqlite3_column_int(stmt, 0) == 2 && sqlite3_column_type(stmt, 1) == SQLITE_NULL);
    expect(db, SQLITE_DONE, sqlite3_step(stmt));
    expect(db, SQLITE_BUSY, sqlite3_close(db));
    expect(db, SQLITE_OK, sqlite3_finalize(stmt));

    int calls = 0;
    expect(db, SQLITE_OK, sqlite3_exec(db, "/* ; ? */ SELECT 'a;b' AS tag, NULL AS empty;",
                                        row_cb, &calls, NULL));
    assert(calls == 1);
    char *message = NULL;
    expect(db, SQLITE_ABORT, sqlite3_exec(db, "SELECT 1", stop_cb, NULL, &message));
    assert(message);
    sqlite3_free(message);
    expect(db, SQLITE_OK, sqlite3_prepare_v2(db, "SELECT id FROM data", -1, &stmt, NULL));
    expect(db, SQLITE_OK, sqlite3_close_v2(db));
    assert(sqlite3_finalize(stmt) == SQLITE_OK);
}

int main(int argc, char **argv) {
    assert(argc == 2);
    prepared_reuse();
    qualify(":memory:");
    qualify(argv[1]);
    sqlite3 *reopened = open_database(argv[1]);
    sqlite3_stmt *statement = NULL;
    expect(reopened, SQLITE_OK, sqlite3_prepare_v2(reopened, "SELECT count(*) FROM data", -1, &statement, NULL));
    expect(reopened, SQLITE_ROW, sqlite3_step(statement));
    assert(sqlite3_column_int(statement, 0) == 2);
    expect(reopened, SQLITE_OK, sqlite3_finalize(statement));
    assert(sqlite3_close(reopened) == SQLITE_OK);

    pthread_t thread;
    assert(!pthread_create(&thread, NULL, independent_connection, NULL));
    independent_connection(NULL);
    assert(!pthread_join(thread, NULL));
    puts("SQLite C client, typed parameters, transactions, callbacks and threaded connections: PASS");
}
