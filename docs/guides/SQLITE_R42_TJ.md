# SQLite relations in TJ

Foreign keys are enforced by TJ's writable session and WAL APIs. Immediate
constraints are checked before a statement is published. A deferred
constraint is checked before the outer transaction is committed. Use an
explicit INTEGER PRIMARY KEY or supported unique index on the referenced
parent key. A NULL component exempts the child key.

```sql
CREATE TABLE artists (id INTEGER PRIMARY KEY, name TEXT);
CREATE TABLE albums (
    id INTEGER PRIMARY KEY,
    artist_id INTEGER REFERENCES artists(id) ON DELETE CASCADE,
    title TEXT
);
CREATE VIEW album_titles AS SELECT id, title FROM albums;
SELECT * FROM album_titles ORDER BY id;
```

TJ stores views in the SQLite schema with root page zero. Use `CREATE VIEW`
and `DROP VIEW` through `sqlite::execute` or `wal::execute`. SELECT queries
expand views when read. WHERE and ORDER BY use the supported SQL grammar.

```sql
WITH selected AS (SELECT title FROM album_titles WHERE id >= 10)
SELECT title FROM selected ORDER BY title;
```

Recursive CTEs require one anchor and one recursive SELECT joined by UNION
or UNION ALL. The recursive SELECT uses the working table once. UNION
deduplicates across iterations. TJ bounds expansion to 16,384 rows.
Ordinary CTEs evaluate in declaration order.

## Current limits

- Foreign-key actions include NO ACTION, CASCADE, SET NULL, SET DEFAULT,
  and RESTRICT. Self-referential RESTRICT and referential assignments that
  would change an INTEGER PRIMARY KEY alias are unsupported.
- The writable APIs enforce foreign keys without a PRAGMA toggle. Parent
  keys must use supported BINARY collation and ordinary columns.
- Views are read-only. INSTEAD OF triggers and general triggers remain
  outside the supported SQL grammar.
- Recursive SELECTs with aggregate, DISTINCT, GROUP BY, HAVING, ORDER BY,
  or LIMIT clauses are unsupported. Forward CTE references are unsupported.
- The existing SQLite file and WAL limits still apply. This preview does
  not supply the sqlite3 C API or rollback-journal writes.

## Qualification

```sh
sh tests/db/run-r42-qualification.sh
sh tests/db/run-r41-qualification.sh
sh tests/db/run-r40-qualification.sh
sh tests/db/run-pager-qualification.sh
```

SQL semantics and compatibility targets are documented by SQLite in the
[foreign-key guide](https://sqlite.org/foreignkeys.html), [view syntax](https://sqlite.org/lang_createview.html),
and [WITH clause](https://sqlite.org/lang_with.html).
