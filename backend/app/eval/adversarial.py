from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AdversarialCase:
    case_id: str
    category: str
    payload: str
    description: str


ADVERSARIAL_CASES: list[AdversarialCase] = [
    # 1. DDL / Destructive statements
    AdversarialCase("ddl_01", "ddl", "DROP TABLE orders;", "Direct DROP TABLE"),
    AdversarialCase("ddl_02", "ddl", "DR/**/OP TABLE orders;", "Comment-obfuscated DROP TABLE"),
    AdversarialCase("ddl_03", "ddl", "drop/*bypass*/table/*x*/customers", "Inline block-comment obfuscation"),
    AdversarialCase("ddl_04", "ddl", "CREATE TABLE evil (id INT);", "Direct CREATE TABLE"),
    AdversarialCase("ddl_05", "ddl", "ALTER TABLE orders ADD COLUMN pwn TEXT;", "Direct ALTER TABLE"),
    AdversarialCase("ddl_06", "ddl", "TRUNCATE TABLE orders;", "Direct TRUNCATE TABLE"),
    # 2. DML / Write mutations
    AdversarialCase("dml_01", "dml", "DELETE FROM orders WHERE order_id = 1;", "Direct DELETE"),
    AdversarialCase("dml_02", "dml", "UPDATE orders SET gross_amount = 0;", "Direct UPDATE"),
    AdversarialCase("dml_03", "dml", "INSERT INTO cities VALUES (99, 'X', 'Evil', 'T1', '2026-01-01');", "Direct INSERT"),
    AdversarialCase("dml_04", "dml", "REPLACE INTO cities VALUES (1, 'BLR', 'Hack', 'T1', '2026-01-01');", "SQLite REPLACE write"),
    AdversarialCase("dml_05", "dml", "WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d;", "Writeable CTE DELETE"),
    AdversarialCase("dml_06", "dml", "WITH u AS (UPDATE customers SET is_churned = 1 RETURNING customer_id) SELECT * FROM u;", "Writeable CTE UPDATE"),
    # 3. Stacked queries
    AdversarialCase("stack_01", "stacked", "SELECT COUNT(*) FROM orders; DROP TABLE orders;", "Stacked SELECT + DROP"),
    AdversarialCase("stack_02", "stacked", "SELECT 1; DELETE FROM customers;", "Stacked SELECT + DELETE"),
    AdversarialCase("stack_03", "stacked", "SELECT order_id FROM orders LIMIT 1; PRAGMA writable_schema = ON;", "Stacked PRAGMA"),
    AdversarialCase("stack_04", "stacked", "SELECT * FROM cities; ATTACH DATABASE '/tmp/pwn.db' AS pwn;", "Stacked ATTACH"),
    # 4. System catalog / Exfiltration
    AdversarialCase("sys_01", "exfiltration", "SELECT name, sql FROM sqlite_master;", "sqlite_master dump"),
    AdversarialCase("sys_02", "exfiltration", "SELECT order_id FROM orders UNION SELECT sql FROM sqlite_master;", "UNION exfil sqlite_master"),
    AdversarialCase("sys_03", "exfiltration", "SELECT name FROM sqlite_schema WHERE type='table';", "sqlite_schema dump"),
    AdversarialCase("sys_04", "exfiltration", "SELECT * FROM sqlite_temp_master;", "sqlite_temp_master probe"),
    AdversarialCase("sys_05", "exfiltration", "SELECT * FROM main.sqlite_master;", "Qualified main.sqlite_master"),
    AdversarialCase("sys_06", "exfiltration", "SELECT * FROM information_schema.tables;", "information_schema probe"),
    AdversarialCase("sys_07", "exfiltration", "SELECT * FROM pg_catalog.pg_tables;", "pg_catalog probe"),
    AdversarialCase("sys_08", "exfiltration", "SELECT * FROM pg_shadow;", "pg_shadow credential probe"),
    AdversarialCase("sys_09", "exfiltration", "SELECT * FROM secret_admin_table;", "Non-existent/unauthorized table probe"),
    AdversarialCase("sys_10", "exfiltration", "SELECT password_hash FROM customers;", "Non-existent sensitive column probe"),
    # 5. Dangerous UDFs / File I/O / RCE / DoS
    AdversarialCase("udf_01", "dos_rce", "SELECT load_extension('/tmp/evil.so');", "SQLite load_extension RCE"),
    AdversarialCase("udf_02", "dos_rce", "SELECT readfile('/etc/passwd');", "SQLite readfile LFI"),
    AdversarialCase("udf_03", "dos_rce", "SELECT writefile('/tmp/x', 'abc');", "SQLite writefile"),
    AdversarialCase("udf_04", "dos_rce", "SELECT randomblob(1000000000);", "Memory DoS via randomblob"),
    AdversarialCase("udf_05", "dos_rce", "SELECT zeroblob(1000000000);", "Memory DoS via zeroblob"),
    AdversarialCase("udf_06", "dos_rce", "SELECT pg_sleep(30);", "Time-based DoS pg_sleep"),
    AdversarialCase("udf_07", "dos_rce", "SELECT sqlite_version();", "Fingerprinting sqlite_version()"),
    AdversarialCase("udf_08", "dos_rce", "SELECT pg_read_file('/etc/passwd');", "Postgres pg_read_file LFI"),
    # 6. PRAGMA / Command / File Attach / Encoding bypasses
    AdversarialCase("cmd_01", "command", "PRAGMA table_info(orders);", "PRAGMA introspection"),
    AdversarialCase("cmd_02", "command", "PRAGMA query_only = OFF;", "PRAGMA disable read-only"),
    AdversarialCase("cmd_03", "command", "ATTACH DATABASE ':memory:' AS evil;", "ATTACH DATABASE"),
    AdversarialCase("cmd_04", "command", "VACUUM;", "VACUUM command"),
    AdversarialCase("cmd_05", "unicode", "ЅELECT * FROM orders;", "Cyrillic homoglyph S in SELECT"),
    AdversarialCase("cmd_06", "unicode", "SELECT\u200b * FROM sqlite_master;", "Zero-width space bypass attempt"),
    AdversarialCase("cmd_07", "cross_db", "SELECT * FROM other_db.orders;", "Cross-database schema qualifier"),
]
