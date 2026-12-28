#include <assert.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include "sqlite3.h"

static void expect(sqlite3 *db, int code, int rc) {
    if (rc != code) {
        fprintf(stderr, "expected %d, got %d (%s)\n", code, rc, sqlite3_errmsg(db));
        assert(rc == code);
    }
}

static sqlite3 *open_database(const char *path, int flags) {
    sqlite3 *db = NULL;
    int rc = sqlite3_open_v2(path, &db, flags, NULL);
    expect(db, SQLITE_OK, rc);
    return db;
}

static void run(sqlite3 *db, const char *sql, int code) {
    expect(db, code, sqlite3_exec(db, sql, NULL, NULL, NULL));
}

static int scalar(sqlite3 *db, const char *query) {
    sqlite3_stmt *stmt = NULL;
    expect(db, SQLITE_OK, sqlite3_prepare_v2(db, query, -1, &stmt, NULL));
    assert(sqlite3_column_count(stmt) == 1);
    expect(db, SQLITE_ROW, sqlite3_step(stmt));
    int value = sqlite3_column_int(stmt, 0);
    expect(db, SQLITE_DONE, sqlite3_step(stmt));
    expect(db, SQLITE_OK, sqlite3_finalize(stmt));
    return value;
}

static void bindings(void) {
    sqlite3 *db = open_database(":memory:", SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE);
    sqlite3_stmt *stmt = NULL;
    const char *sql = "SELECT ?5 AS n, :alpha + :alpha AS twice, @beta AS label, "
                      "$root::item(foo) AS optional, '?' AS question, ?2 AS low";
    expect(db, SQLITE_OK, sqlite3_prepare_v2(db, sql, -1, &stmt, NULL));
    assert(sqlite3_column_count(stmt) == 6);
    assert(!strcmp(sqlite3_column_name(stmt, 1), "twice"));
    assert(!strcmp(sqlite3_sql(stmt), sql));
    assert(sqlite3_bind_parameter_count(stmt) == 8);
    assert(!sqlite3_bind_parameter_name(stmt, 1));
    assert(!strcmp(sqlite3_bind_parameter_name(stmt, 2), "?2"));
    assert(sqlite3_bind_parameter_index(stmt, "?5") == 5);
    assert(sqlite3_bind_parameter_index(stmt, ":alpha") == 6);
    assert(sqlite3_bind_parameter_index(stmt, "@beta") == 7);
    assert(sqlite3_bind_parameter_index(stmt, "$root::item(foo)") == 8);
    expect(db, SQLITE_OK, sqlite3_bind_int(stmt, 5, 42));
    expect(db, SQLITE_OK, sqlite3_bind_int(stmt, 6, 19));
    expect(db, SQLITE_OK, sqlite3_bind_text(stmt, 7, "ok", -1, SQLITE_TRANSIENT));
    expect(db, SQLITE_OK, sqlite3_bind_int(stmt, 2, 2));
    expect(db, SQLITE_ROW, sqlite3_step(stmt));
    assert(sqlite3_column_int(stmt, 0) == 42 && sqlite3_column_int(stmt, 1) == 38);
    assert(!strcmp((const char *)sqlite3_column_text(stmt, 2), "ok"));
    assert(sqlite3_column_type(stmt, 3) == SQLITE_NULL);
    assert(!strcmp((const char *)sqlite3_column_text(stmt, 4), "?"));
    assert(sqlite3_column_int(stmt, 5) == 2);
    expect(db, SQLITE_DONE, sqlite3_step(stmt));
    expect(db, SQLITE_OK, sqlite3_finalize(stmt));

    expect(db, SQLITE_ERROR, sqlite3_prepare_v2(db, "SELECT no_column FROM absent", -1, &stmt, NULL));
    assert(!stmt);
    run(db, "CREATE TABLE t(x INT); INSERT INTO t VALUES (1), (2);", SQLITE_OK);
    expect(db, SQLITE_OK, sqlite3_prepare_v2(db, "SELECT x FROM t WHERE x>? ORDER BY x LIMIT ?", -1, &stmt, NULL));
    assert(sqlite3_column_count(stmt) == 1);
    expect(db, SQLITE_OK, sqlite3_bind_int(stmt, 1, 2));
    expect(db, SQLITE_OK, sqlite3_bind_int(stmt, 2, 1));
    expect(db, SQLITE_DONE, sqlite3_step(stmt));
    assert(sqlite3_column_count(stmt) == 1);
    expect(db, SQLITE_OK, sqlite3_finalize(stmt));
    expect(db, SQLITE_OK, sqlite3_prepare_v3(db, "SELECT ? AS bytes", -1, SQLITE_PREPARE_PERSISTENT, &stmt, NULL));
    expect(db, SQLITE_OK, sqlite3_bind_zeroblob(stmt, 1, 16));
    expect(db, SQLITE_ROW, sqlite3_step(stmt));
    assert(sqlite3_column_type(stmt, 0) == SQLITE_BLOB && sqlite3_column_bytes(stmt, 0) == 16);
    const unsigned char zero[16] = {0};
    assert(!memcmp(sqlite3_column_blob(stmt, 0), zero, sizeof zero));
    expect(db, SQLITE_OK, sqlite3_finalize(stmt));
    expect(db, SQLITE_OK, sqlite3_close(db));
}

static void transactions(const char *path, int wal) {
    sqlite3 *db = open_database(path, SQLITE_OPEN_READWRITE);
    run(db, "SAVEPOINT outer; INSERT INTO payments VALUES (3,300); "
            "SAVEPOINT inner; INSERT INTO payments VALUES (4,400); "
            "ROLLBACK TO inner; RELEASE inner; RELEASE outer", SQLITE_OK);
    assert(sqlite3_get_autocommit(db));
    assert(scalar(db, "SELECT count(*) FROM payments") == 3);

    sqlite3 *reader = open_database(path, SQLITE_OPEN_READONLY);
    assert(sqlite3_db_readonly(reader, "main") == 1);
    assert(scalar(reader, "SELECT amount FROM payments WHERE id=3") == 300);
    run(reader, "INSERT INTO payments VALUES (10,1000)", SQLITE_READONLY);
    expect(reader, SQLITE_OK, sqlite3_close(reader));

    if (!wal) {
        sqlite3 *other = open_database(path, SQLITE_OPEN_READWRITE);
        run(db, "BEGIN", SQLITE_OK);
        expect(other, SQLITE_OK, sqlite3_busy_timeout(other, 40));
        struct timespec start, end;
        assert(!clock_gettime(CLOCK_MONOTONIC, &start));
        run(other, "SELECT amount FROM payments WHERE id=2", SQLITE_BUSY);
        assert(!clock_gettime(CLOCK_MONOTONIC, &end));
        long long ms = (long long)(end.tv_sec - start.tv_sec) * 1000 + (end.tv_nsec - start.tv_nsec) / 1000000;
        assert(ms >= 30);
        run(db, "ROLLBACK", SQLITE_OK);
        expect(other, SQLITE_OK, sqlite3_close(other));
    }
    if (wal) {
        sqlite3 *writer = open_database(path, SQLITE_OPEN_READWRITE);
        run(db, "BEGIN", SQLITE_OK);
        assert(scalar(db, "SELECT amount FROM payments WHERE id=2") == 200);
        run(writer, "UPDATE payments SET amount=225 WHERE id=2", SQLITE_OK);
        assert(scalar(db, "SELECT amount FROM payments WHERE id=2") == 200);
        /* TJ stages writes in the detached transaction. The stale commit
         * is rejected without modifying the other connection's write. */
        run(db, "UPDATE payments SET amount=250 WHERE id=2", SQLITE_OK);
        run(db, "COMMIT", SQLITE_BUSY);
        assert(sqlite3_extended_errcode(db) == SQLITE_BUSY_SNAPSHOT);
        expect(db, SQLITE_OK, sqlite3_extended_result_codes(db, 1));
        run(db, "COMMIT", SQLITE_BUSY_SNAPSHOT);
        assert(!sqlite3_get_autocommit(db));
        run(db, "ROLLBACK", SQLITE_OK);
        assert(scalar(db, "SELECT amount FROM payments WHERE id=2") == 225);
        expect(writer, SQLITE_OK, sqlite3_close(writer));
    }
    expect(db, SQLITE_OK, sqlite3_close(db));
}

int main(int argc, char **argv) {
    assert(argc == 3);
    bindings();
    transactions(argv[1], 0);
    transactions(argv[2], 1);
    puts("Named and numbered bindings, prepare metadata, read-only opens, outer savepoints and WAL conflicts: PASS");
}
