#include "sqlite3.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void check(int condition, sqlite3 *db, const char *stage) {
    if (condition) return;
    fprintf(stderr, "%s: %s\n", stage, sqlite3_errmsg(db));
    exit(1);
}

static sqlite3 *open_db(const char *path) {
    sqlite3 *db = NULL;
    int rc = sqlite3_open(path, &db);
    check(rc == SQLITE_OK, db, path);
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

static void sql(sqlite3 *db, const char *statement) {
    int rc = sqlite3_exec(db, statement, print_row, NULL, NULL);
    check(rc == SQLITE_OK, db, statement);
}

typedef struct {
    sqlite3_int64 sum;
} Total;

typedef struct {
    int step, inverse, value, final, destroyed;
} Events;

static void sum_step(sqlite3_context *context, int count, sqlite3_value **values) {
    Events *events = sqlite3_user_data(context);
    ++events->step;
    Total *total = sqlite3_aggregate_context(context, sizeof(*total));
    if (total && count == 1) total->sum += sqlite3_value_int64(values[0]);
}

static void sum_inverse(sqlite3_context *context, int count, sqlite3_value **values) {
    Events *events = sqlite3_user_data(context);
    ++events->inverse;
    Total *total = sqlite3_aggregate_context(context, 0);
    if (!total || count != 1) {
        sqlite3_result_error(context, "invalid inverse state", -1);
        return;
    }
    total->sum -= sqlite3_value_int64(values[0]);
}

static void sum_result(sqlite3_context *context) {
    Total *total = sqlite3_aggregate_context(context, 0);
    sqlite3_result_int64(context, total ? total->sum : 0);
}

static void sum_value(sqlite3_context *context) {
    Events *events = sqlite3_user_data(context);
    ++events->value;
    sum_result(context);
}

static void sum_final(sqlite3_context *context) {
    Events *events = sqlite3_user_data(context);
    ++events->final;
    sum_result(context);
}

static void destroy(void *data) {
    ++((Events *)data)->destroyed;
}

static void extensions(void) {
    sqlite3 *db = open_db(":memory:");
    Events aggregate = {0}, window = {0};
    check(sqlite3_create_function_v2(db, "ext_sum", 1, SQLITE_UTF8, &aggregate,
                                      NULL, sum_step, sum_final, destroy) == SQLITE_OK,
          db, "register aggregate");
    check(sqlite3_create_window_function(db, "ext_roll", 1, SQLITE_UTF8, &window,
                                         sum_step, sum_final, sum_value, sum_inverse, destroy) == SQLITE_OK,
          db, "register window");
    sql(db, "CREATE TABLE samples(id INTEGER PRIMARY KEY, grp TEXT, qty INTEGER);"
            "INSERT INTO samples VALUES(1,'a',2),(2,'a',4),(3,'a',8),(4,'b',1),(5,'b',3)");
    sql(db, "SELECT grp,ext_sum(qty*2) FILTER(WHERE qty>=2) AS amount "
            "FROM samples GROUP BY grp ORDER BY grp");
    sql(db, "SELECT ext_sum(qty) AS empty FROM samples WHERE qty<0");
    sql(db, "SELECT ext_sum(7) AS singleton");
    sql(db, "SELECT id, ext_roll(qty) OVER (PARTITION BY grp ORDER BY id "
            "ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS roll FROM samples ORDER BY id");
    check(aggregate.step == 5 && aggregate.final == 4, db, "aggregate callback lifecycle");
    check(window.step == 5 && window.inverse == 1 && window.value == 5 && window.final == 2,
          db, "window callback lifecycle");
    check(sqlite3_close(db) == SQLITE_OK, NULL, "close after extensions");
    check(aggregate.destroyed == 1 && window.destroyed == 1, NULL, "destroy callbacks");
}

static void backup(const char *command, const char *from, const char *to) {
    sqlite3 *source = open_db(from), *destination = open_db(to);
    sqlite3_backup *job = sqlite3_backup_init(destination, "main", source, "main");
    check(job != NULL, destination, "create backup");
    int rc = sqlite3_backup_step(job, 1);
    check(rc == SQLITE_OK, destination, "copy first page");
    int total = sqlite3_backup_pagecount(job);
    check(total > 1 && sqlite3_backup_remaining(job) == total - 1, destination, "backup progress");
    if (!strcmp(command, "--backup")) {
        rc = sqlite3_backup_step(job, -1);
        check(rc == SQLITE_DONE && sqlite3_backup_remaining(job) == 0, destination, "finish copying pages");
    } else if (!strcmp(command, "--backup-readonly")) {
        rc = sqlite3_backup_step(job, -1);
        check(rc == SQLITE_READONLY, destination, "reject WAL size change");
    }
    check(sqlite3_backup_finish(job) == (rc == SQLITE_READONLY ? rc : SQLITE_OK),
          destination, "release backup");
    check(sqlite3_close(source) == SQLITE_OK, NULL, "close source");
    check(sqlite3_close(destination) == SQLITE_OK, NULL, "close destination");
}

int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1], "--extensions")) {
        extensions();
        return 0;
    }
    if (argc == 4 && !strncmp(argv[1], "--backup", 8)) {
        backup(argv[1], argv[2], argv[3]);
        return 0;
    }
    if (argc < 3) return 2;
    sqlite3 *db = open_db(argv[1]);
    for (int i = 2; i < argc; ++i) {
        if (*argv[i] == '!') {
            check(sqlite3_exec(db, argv[i] + 1, NULL, NULL, NULL) != SQLITE_OK,
                  db, "unexpected SQL success");
        } else {
            sql(db, argv[i]);
        }
    }
    check(sqlite3_close(db) == SQLITE_OK, NULL, "close connection");
    return 0;
}
