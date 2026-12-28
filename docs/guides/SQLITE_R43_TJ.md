# SQLite SQL in TJ R43

Use `sqlite::execute` for a writable in-memory session, or `wal::execute`
for a WAL transaction. Use the corresponding query API for SELECT.

## Expressions

Arithmetic, CASE, comparison, LIKE with ESCAPE, null checks, boolean
operators, and scalar functions are available in supported SQL statements.
A single-source SELECT can project scalar expressions. UPDATE assignments,
VALUES, WHERE, CHECK, and supported joins use the expression evaluator.

```sql
CREATE TABLE stock (
    id INTEGER PRIMARY KEY,
    available INTEGER,
    reserved INTEGER,
    CHECK (reserved <= available)
);
UPDATE stock SET reserved = reserved + 1 WHERE reserved < available;
SELECT id, COALESCE(available - reserved, 0) AS remaining
FROM stock ORDER BY remaining DESC;
```

Scalar functions include ABS, COALESCE, HEX, IFNULL, LENGTH, LOWER, NULLIF,
TYPEOF, and UPPER. The arithmetic implementation supports integer overflow
promotion to binary64, integer and real division, NULL propagation, and
division by zero yielding NULL. SQLite has additional expression grammar,
functions, collations, and numeric formatting edge cases.

## Triggers

TJ recognizes CREATE TRIGGER and DROP TRIGGER. Trigger definitions survive
reopen and are stored in SQLite catalog rows. BEFORE and AFTER triggers work
with supported INSERT, UPDATE, and DELETE statements. INSTEAD OF triggers
can direct supported view writes to base tables. Trigger bodies support
INSERT, UPDATE, DELETE, and SELECT RAISE(ABORT, message). OLD and NEW values
are passed to statements as typed parameters.

```sql
CREATE TABLE stock_audit (id INTEGER, before_qty INTEGER, after_qty INTEGER);

CREATE TRIGGER stock_changed
AFTER UPDATE OF reserved ON stock
WHEN OLD.reserved IS NOT NEW.reserved
BEGIN
    INSERT INTO stock_audit VALUES (NEW.id, OLD.reserved, NEW.reserved);
END;
```

RAISE(ABORT) discards the staged statement and its trigger effects. The engine
limits trigger depth and execution work. Active triggers do not re-enter.
An unsupported trigger statement, a BEFORE trigger editing its own target
row, or a foreign-key action that would invoke a trigger reports an error.
SQLite offers additional trigger forms and configurable recursion.

## Windows

A single-source SELECT supports inline OVER specifications with PARTITION
BY and ORDER BY. Ranking, NTILE, LAG, LEAD, FIRST_VALUE, LAST_VALUE,
NTH_VALUE, COUNT, SUM, AVG, MIN, and MAX are available. Aggregate and value
windows use the default peer frame or an explicit ROWS frame.

```sql
SELECT id, reserved,
       SUM(reserved) OVER (
           ORDER BY id ROWS BETWEEN 2 PRECEDING AND CURRENT ROW
       ) AS running_three
FROM stock ORDER BY id;
```

Named windows, FILTER, EXCLUDE, explicit RANGE and GROUPS frames, and
windows on joined or grouped result sets remain outside the supported grammar.

## Compatibility status

R43 retains the existing native SQLite file and WAL implementation. Full
parity still requires broader statement and schema support, virtual tables,
rollback-journal writes, more file formats and encodings, and the sqlite3 C API.
SQLite is used as a differential test oracle only.

```sh
sh tests/db/run-r43-qualification.sh
sh tests/db/run-r42-qualification.sh
sh tests/db/run-r40-qualification.sh
sh tests/db/run-pager-qualification.sh
```

SQLite references include the [expression grammar](https://sqlite.org/lang_expr.html),
[trigger syntax](https://sqlite.org/lang_createtrigger.html), and
[window function behavior](https://sqlite.org/windowfunctions.html).
