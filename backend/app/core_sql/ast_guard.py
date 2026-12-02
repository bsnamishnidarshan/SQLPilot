from __future__ import annotations

from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp

from app.core_schema.models import DatabaseSchema

_FORBIDDEN_NODE_TYPES: tuple[type[exp.Expression], ...] = tuple(
    t
    for t in (
        getattr(exp, "Insert", None),
        getattr(exp, "Update", None),
        getattr(exp, "Delete", None),
        getattr(exp, "Drop", None),
        getattr(exp, "Create", None),
        getattr(exp, "Alter", None),
        getattr(exp, "Command", None),
        getattr(exp, "Pragma", None),
        getattr(exp, "Attach", None),
        getattr(exp, "Detach", None),
        getattr(exp, "Copy", None),
        getattr(exp, "Grant", None),
        getattr(exp, "Revoke", None),
        getattr(exp, "Merge", None),
        getattr(exp, "Transaction", None),
        getattr(exp, "Commit", None),
        getattr(exp, "Rollback", None),
        getattr(exp, "Set", None),
        getattr(exp, "LoadData", None),
        getattr(exp, "Use", None),
        getattr(exp, "Show", None),
        getattr(exp, "Describe", None),
        getattr(exp, "Explain", None),
        getattr(exp, "Analyze", None),
        getattr(exp, "Kill", None),
        getattr(exp, "Into", None),
        getattr(exp, "TruncateTable", None),
        getattr(exp, "CurrentVersion", None),
    )
    if t is not None
)

_FORBIDDEN_FUNCTIONS = frozenset(
    {
        "pg_sleep",
        "sleep",
        "waitfor",
        "benchmark",
        "load_extension",
        "fts3_tokenizer",
        "randomblob",
        "zeroblob",
        "readfile",
        "writefile",
        "edit",
        "eval",
        "system",
        "shell",
        "xp_cmdshell",
        "pg_read_file",
        "pg_read_binary_file",
        "pg_ls_dir",
        "pg_stat_file",
        "lo_import",
        "lo_export",
        "dblink",
        "dblink_exec",
        "inet_server_addr",
        "inet_client_addr",
        "current_setting",
        "set_config",
        "current_version",
        "version",
        "sqlite_version",
        "sqlite_source_id",
        "sqlite_compileoption_get",
        "sqlite_compileoption_used",
        "sqlite_offset",
    }
)

_FORBIDDEN_SYSTEM_IDENTIFIERS = frozenset(
    {
        "sqlite_master",
        "sqlite_temp_master",
        "sqlite_schema",
        "sqlite_temp_schema",
        "sqlite_sequence",
        "pg_catalog",
        "pg_class",
        "pg_tables",
        "pg_user",
        "pg_shadow",
        "pg_roles",
        "pg_authid",
        "pg_stat_activity",
        "information_schema",
        "performance_schema",
        "mysql",
    }
)

_ZERO_WIDTH_CHARS = ("\u200b", "\u200c", "\u200d", "\ufeff", "\u2060", "\x00")


@dataclass(slots=True)
class AstGuardResult:
    allowed: bool
    violations: list[str] = field(default_factory=list)
    parsed_tables: list[str] = field(default_factory=list)
    parsed_columns: list[str] = field(default_factory=list)
    rewritten_sql: str | None = None


def _contains_suspicious_non_ascii_outside_literals(sql: str) -> bool:
    """Detect Unicode homoglyph spoofing outside single-quoted string literals."""
    in_single_quote = False
    i = 0
    while i < len(sql):
        ch = sql[i]
        if ch == "'":
            if in_single_quote and i + 1 < len(sql) and sql[i + 1] == "'":
                i += 2
                continue
            in_single_quote = not in_single_quote
            i += 1
            continue
        if not in_single_quote and ord(ch) > 127:
            return True
        i += 1
    return False


def _enforce_limit(root: exp.Expression, max_limit: int) -> None:
    """Inject or clamp LIMIT <= max_limit on outer query."""
    if isinstance(root, (exp.Select, exp.Union, exp.Intersect, exp.Except)):
        limit_node = root.args.get("limit")
        if limit_node is None:
            root.set("limit", exp.Limit(expression=exp.Literal.number(max_limit)))
        elif isinstance(limit_node, exp.Limit):
            lim_expr = limit_node.expression
            if isinstance(lim_expr, exp.Literal) and lim_expr.is_int:
                val = int(lim_expr.this)
                if val <= 0 or val > max_limit:
                    limit_node.set("expression", exp.Literal.number(max_limit))
            else:
                limit_node.set("expression", exp.Literal.number(max_limit))


def inspect_and_guard_sql(
    sql: str,
    schema: DatabaseSchema,
    max_limit: int = 500,
    dialect: str = "sqlite",
) -> AstGuardResult:
    """Strictly validate SQL via sqlglot AST inspection and schema binding."""
    violations: list[str] = []

    if not sql or not sql.strip():
        return AstGuardResult(allowed=False, violations=["Empty SQL query."])
    if len(sql) > 20_000:
        return AstGuardResult(allowed=False, violations=["SQL exceeds maximum length (20,000 chars)."])
    if any(zw in sql for zw in _ZERO_WIDTH_CHARS):
        return AstGuardResult(allowed=False, violations=["Forbidden zero-width or null character detected."])
    if _contains_suspicious_non_ascii_outside_literals(sql):
        return AstGuardResult(
            allowed=False,
            violations=["Non-ASCII / potential Unicode homoglyph character outside string literal."],
        )

    try:
        parsed_list = sqlglot.parse(sql, read=dialect)
    except sqlglot.errors.SqlglotError as exc:
        return AstGuardResult(allowed=False, violations=[f"SQL syntax/parse error: {exc}"])

    non_empty = [expr for expr in parsed_list if expr is not None]
    if len(non_empty) != 1:
        return AstGuardResult(
            allowed=False,
            violations=[f"Expected single SQL statement, got {len(non_empty)} (stacked queries blocked)."],
        )

    root = non_empty[0]
    if not isinstance(root, (exp.Select, exp.Union, exp.Intersect, exp.Except)):
        return AstGuardResult(
            allowed=False,
            violations=[f"Only SELECT / WITH CTE queries are permitted (got {type(root).__name__})."],
        )

    # Build lowercase schema lookup
    table_lookup: dict[str, str] = {t.lower(): t for t in schema.tables}
    cols_by_table: dict[str, set[str]] = {
        t.lower(): {c.name.lower() for c in tbl.columns}
        for t, tbl in schema.tables.items()
    }

    # Walk entire AST for forbidden nodes, functions, system tables, and schema checks
    cte_names: set[str] = set()
    for cte in root.find_all(exp.CTE):
        alias = cte.alias_or_name
        if alias:
            cte_names.add(alias.lower())

    # Collect subquery aliases & derived tables
    subquery_aliases: set[str] = set()
    for sub in root.find_all(exp.Subquery):
        alias = sub.alias_or_name
        if alias:
            subquery_aliases.add(alias.lower())

    alias_to_table: dict[str, str] = {}
    referenced_schema_tables: list[str] = []
    seen_tables: set[str] = set()

    for node in root.walk():
        if isinstance(node, _FORBIDDEN_NODE_TYPES):
            violations.append(f"Forbidden SQL AST operation: {type(node).__name__}")

        if isinstance(node, exp.Anonymous):
            func_name = str(node.name or node.this or "").lower()
            if func_name in _FORBIDDEN_FUNCTIONS:
                violations.append(f"Forbidden SQL function: {func_name}")
        elif isinstance(node, exp.Func):
            func_name = (node.sql_name() or node.name or "").lower()
            if func_name in _FORBIDDEN_FUNCTIONS:
                violations.append(f"Forbidden SQL function: {func_name}")

        if isinstance(node, exp.Table):
            db_qual = (node.db or "").lower()
            cat_qual = (node.catalog or "").lower()
            tname_raw = node.name or ""
            tname_lower = tname_raw.lower()

            if db_qual in _FORBIDDEN_SYSTEM_IDENTIFIERS or cat_qual in _FORBIDDEN_SYSTEM_IDENTIFIERS:
                violations.append(f"Access to system schema '{db_qual or cat_qual}' is forbidden.")
                continue
            if db_qual and db_qual not in {"main"}:
                violations.append(f"Cross-database qualifier '{db_qual}.{tname_raw}' is forbidden.")
                continue
            if tname_lower in _FORBIDDEN_SYSTEM_IDENTIFIERS:
                violations.append(f"Access to system table '{tname_raw}' is forbidden.")
                continue
            if tname_lower in cte_names:
                alias_name = (node.alias or tname_raw).lower()
                alias_to_table[alias_name] = f"__cte__:{tname_lower}"
                continue
            if tname_lower not in table_lookup:
                violations.append(f"Unknown or unauthorized table: '{tname_raw}'.")
                continue

            canonical_table = table_lookup[tname_lower]
            if canonical_table not in seen_tables:
                seen_tables.add(canonical_table)
                referenced_schema_tables.append(canonical_table)
            alias_name = (node.alias or tname_raw).lower()
            if (
                node.alias
                and alias_name in alias_to_table
                and alias_to_table[alias_name] != tname_lower
            ):
                violations.append(
                    f"Duplicate table alias '{node.alias}' used for '{alias_to_table[alias_name]}' and '{tname_raw}'."
                )
            alias_to_table[alias_name] = tname_lower
            alias_to_table[tname_lower] = tname_lower

    # Collect SELECT output aliases and CTE projection names so ORDER BY / HAVING / outer queries can reference them
    output_aliases: set[str] = set()
    for alias_node in root.find_all(exp.Alias):
        if alias_node.alias:
            output_aliases.add(alias_node.alias.lower())

    all_referenced_cols: set[str] = set()
    for t_lower in [t.lower() for t in referenced_schema_tables]:
        all_referenced_cols.update(cols_by_table.get(t_lower, set()))

    parsed_columns: list[str] = []
    seen_cols: set[str] = set()
    has_cte_or_subquery = bool(cte_names or subquery_aliases)

    for col_node in root.find_all(exp.Column):
        if isinstance(col_node.this, exp.Star):
            continue
        col_name = col_node.name
        if not col_name:
            continue
        col_lower = col_name.lower()
        tbl_qual = (col_node.table or "").lower()

        # Ignore SQLite special pseudo-columns only if safe? Wait: block sqlite_*, rowid tampering? No, regular columns only.
        if col_lower in _FORBIDDEN_SYSTEM_IDENTIFIERS:
            violations.append(f"Forbidden system identifier '{col_name}'.")
            continue

        if tbl_qual:
            resolved_target = alias_to_table.get(tbl_qual)
            if resolved_target is None and tbl_qual in subquery_aliases:
                continue
            if resolved_target is None:
                violations.append(f"Unknown table/alias qualifier '{col_node.table}' for column '{col_name}'.")
                continue
            if resolved_target.startswith("__cte__:"):
                continue
            if col_lower not in cols_by_table.get(resolved_target, set()):
                violations.append(
                    f"Column '{col_name}' does not exist on table '{table_lookup[resolved_target]}'."
                )
                continue
            full_col = f"{table_lookup[resolved_target]}.{col_name}"
        else:
            if col_lower in output_aliases:
                continue
            if col_lower not in all_referenced_cols:
                if has_cte_or_subquery:
                    # Allow CTE/subquery projected column names that aren't base schema columns
                    continue
                violations.append(f"Column '{col_name}' not found in referenced tables {referenced_schema_tables}.")
                continue
            full_col = col_name

        if full_col not in seen_cols:
            seen_cols.add(full_col)
            parsed_columns.append(full_col)

    if violations:
        return AstGuardResult(
            allowed=False,
            violations=list(dict.fromkeys(violations)),
            parsed_tables=referenced_schema_tables,
            parsed_columns=parsed_columns,
            rewritten_sql=None,
        )

    # Mutate AST to enforce LIMIT <= max_limit
    _enforce_limit(root, max_limit=max_limit)
    rewritten = root.sql(dialect=dialect)

    return AstGuardResult(
        allowed=True,
        violations=[],
        parsed_tables=referenced_schema_tables,
        parsed_columns=parsed_columns,
        rewritten_sql=rewritten,
    )
