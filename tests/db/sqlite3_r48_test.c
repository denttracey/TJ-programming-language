#include "sqlite3.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void check(int condition, sqlite3 *db, const char *stage) {
    if (condition) return;
    fprintf(stderr, "%s: %s\n", stage, sqlite3_errmsg(db));
    exit(1);
}

static sqlite3 *open_database(const char *path) {
    sqlite3 *db = NULL;
    int rc = sqlite3_open(path, &db);
    check(rc == SQLITE_OK, db, path);
    return db;
}

static void exec_sql(sqlite3 *db, const char *sql) {
    check(sqlite3_exec(db, sql, NULL, NULL, NULL) == SQLITE_OK, db, sql);
}

static void close_database(sqlite3 *db) {
    check(sqlite3_close(db) == SQLITE_OK, NULL, "close database");
}

static sqlite3_int64 integer_sql(sqlite3 *db, const char *sql) {
    sqlite3_stmt *stmt = NULL;
    check(sqlite3_prepare_v2(db, sql, -1, &stmt, NULL) == SQLITE_OK, db, sql);
    check(sqlite3_step(stmt) == SQLITE_ROW, db, sql);
    sqlite3_int64 value = sqlite3_column_int64(stmt, 0);
    check(sqlite3_finalize(stmt) == SQLITE_OK, db, "finalize");
    return value;
}

static void mirror(sqlite3_context *ctx, int count, sqlite3_value **args) {
    if (count != 1) {
        sqlite3_result_error(ctx, "wrong arity", -1);
        return;
    }
    sqlite3_value *copy = sqlite3_value_dup(args[0]);
    if (!copy) {
        sqlite3_result_error_nomem(ctx);
        return;
    }
    sqlite3_result_value(ctx, copy);
    sqlite3_value_free(copy);
}

static void zero_blob(sqlite3_context *ctx, int count, sqlite3_value **args) {
    if (count != 1 || sqlite3_result_zeroblob64(ctx, (sqlite3_uint64)sqlite3_value_int64(args[0])))
        sqlite3_result_error_toobig(ctx);
}

static void extension_tests(void) {
    sqlite3 *db = open_database(":memory:");
    check(sqlite3_create_function(db, "tj_mirror", 1, SQLITE_UTF8, NULL, mirror, NULL, NULL) == SQLITE_OK,
          db, "register mirror");
    check(sqlite3_create_function(db, "tj_zero_blob", 1, SQLITE_UTF8, NULL, zero_blob, NULL, NULL) == SQLITE_OK,
          db, "register zeroblob callback");
    sqlite3_stmt *stmt = NULL;
    const char *sql = "VALUES(tj_mirror(x'ff000a'),tj_zero_blob(7)),(tj_mirror(NULL),tj_zero_blob(0))";
    check(sqlite3_prepare_v2(db, sql, -1, &stmt, NULL) == SQLITE_OK, db, sql);
    check(sqlite3_db_handle(stmt) == db && sqlite3_stmt_readonly(stmt) && !sqlite3_stmt_busy(stmt),
          db, "statement metadata before stepping");
    check(sqlite3_step(stmt) == SQLITE_ROW && sqlite3_stmt_busy(stmt), db, "active row");
    const unsigned char exact[] = {0xff,0,10};
    check(sqlite3_column_bytes(stmt, 0) == 3 && !memcmp(sqlite3_column_blob(stmt, 0), exact, 3),
          db, "copied blob callback result");
    const unsigned char zeros[7] = {0};
    check(sqlite3_column_bytes(stmt, 1) == 7 && !memcmp(sqlite3_column_blob(stmt, 1), zeros, 7),
          db, "zero-filled callback result");
    check(sqlite3_step(stmt) == SQLITE_ROW && sqlite3_column_type(stmt, 0) == SQLITE_NULL &&
          sqlite3_column_type(stmt, 1) == SQLITE_BLOB && sqlite3_column_bytes(stmt, 1) == 0,
          db, "typed empty callback results");
    check(sqlite3_step(stmt) == SQLITE_DONE && !sqlite3_stmt_busy(stmt), db, "statement completed");
    check(sqlite3_finalize(stmt) == SQLITE_OK, db, "finalize read statement");
    exec_sql(db, "CREATE TABLE x(id INTEGER PRIMARY KEY, tag TEXT NOT NULL CHECK(tag<>'blocked'));"
                 "CREATE UNIQUE INDEX uniq ON x(tag); INSERT INTO x VALUES(1,'a')");
    check(sqlite3_prepare_v2(db, "INSERT OR IGNORE INTO x VALUES (1,'dup'),(2,'a'),(3,'b'),(4,NULL),(5,'blocked')",
                             -1, &stmt, NULL) == SQLITE_OK && !sqlite3_stmt_readonly(stmt),
          db, "prepare write");
    check(sqlite3_step(stmt) == SQLITE_DONE && sqlite3_changes64(db) == 1 &&
          sqlite3_total_changes64(db) == 2, db, "ignored row and index conflicts");
    check(sqlite3_finalize(stmt) == SQLITE_OK, db, "finalize write");
    exec_sql(db, "INSERT INTO x VALUES(7,'b'),(8,'c') ON CONFLICT DO NOTHING");
    check(sqlite3_changes64(db) == 1 && sqlite3_total_changes64(db) == 3,
          db, "ON CONFLICT DO NOTHING");
    check(integer_sql(db, "SELECT sum(id) FROM x") == 12, db, "rows after conflict handling");
    close_database(db);
}

static void copy_pages(sqlite3 *src, sqlite3 *dst) {
    sqlite3_backup *backup = sqlite3_backup_init(dst, "main", src, "main");
    check(backup != NULL, dst, "backup init");
    check(sqlite3_backup_step(backup, 0) == SQLITE_OK && sqlite3_backup_remaining(backup) > 1,
          dst, "physical backup progress");
    check(sqlite3_backup_step(backup, -1) == SQLITE_DONE && sqlite3_backup_remaining(backup) == 0,
          dst, "physical backup completion");
    check(sqlite3_backup_finish(backup) == SQLITE_OK, dst, "backup finish");
}

static void memory_backups(const char *source, const char *destination, const char *roundtrip) {
    sqlite3 *file = open_database(source);
    sqlite3 *one = open_database(":memory:");
    sqlite3 *two = open_database(":memory:");
    sqlite3 *target = open_database(destination);
    sqlite3 *again = open_database(roundtrip);
    copy_pages(file, one);
    copy_pages(one, two);
    copy_pages(two, target);

    sqlite3_int64 first_size, second_size;
    unsigned char *first = sqlite3_serialize(file, "main", &first_size, 0);
    unsigned char *second = sqlite3_serialize(two, "main", &second_size, 0);
    check(first && second && first_size == second_size && first_size > 512, two, "serialize exact image");
    check(!memcmp(first + 100, second + 100, (size_t)first_size - 100), two,
          "preserved data bytes through memory-to-memory backup");
    sqlite3_free(first);

    sqlite3 *loaded = open_database(":memory:");
    check(sqlite3_deserialize(loaded, "main", second, second_size, second_size,
                              SQLITE_DESERIALIZE_FREEONCLOSE | SQLITE_DESERIALIZE_READONLY) == SQLITE_OK,
          loaded, "deserialize opaque image");
    check(sqlite3_db_readonly(loaded, "main") == 1, loaded, "readonly deserialize");
    copy_pages(loaded, again);

    sqlite3_int64 no_copy = -1;
    unsigned char *ptr = sqlite3_serialize(loaded, "main", &no_copy, SQLITE_SERIALIZE_NOCOPY);
    check(ptr == NULL && no_copy == second_size, loaded, "memory image has paged representation");
    close_database(loaded);
    close_database(again);
    close_database(target);
    close_database(two);
    close_database(one);
    close_database(file);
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

int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1], "--extensions")) {
        extension_tests();
        return 0;
    }
    if (argc == 5 && !strcmp(argv[1], "--memory-backups")) {
        memory_backups(argv[2], argv[3], argv[4]);
        return 0;
    }
    if (argc < 3) return 2;
    sqlite3 *db = open_database(argv[1]);
    for (int i = 2; i < argc; ++i) {
        int expect_error = argv[i][0] == '!';
        const char *sql = argv[i] + expect_error;
        int rc = sqlite3_exec(db, sql, print_row, NULL, NULL);
        check(expect_error ? rc != SQLITE_OK : rc == SQLITE_OK, db, sql);
    }
    close_database(db);
    return 0;
}
