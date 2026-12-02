from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

from app.core_schema.models import (
    ColumnInfo,
    DatabaseSchema,
    ForeignKeyEdge,
    TableInfo,
)

ENTERPRISE_BUSINESS_RULES: list[str] = [
    "Net GMV (or net revenue) = SUM(gross_amount - discount_amount - refund_amount) on orders.",
    "order_status has mixed case ('DELIVERED'/'delivered', 'RTO', 'CANCELLED'); match case-insensitively with UPPER(order_status) or IN (...).",
    "SLA breach occurs when actual_minutes > promised_minutes on delivered orders.",
    "Net rider payout = base_pay + incentive_pay - penalty_deduction in rider_payouts.",
    "For city-level grouping or canonical city names, always JOIN cities via dark_stores.city_id = cities.city_id and use cities.city_name (never GROUP BY dark_stores.city).",
]


def _quote_ident(ident: str) -> str:
    return '"' + ident.replace('"', '""') + '"'


def introspect_sqlite(
    db_id: str,
    db_path: Path,
    sample_limit: int = 8,
    business_rules: list[str] | None = None,
) -> DatabaseSchema:
    """Introspect a SQLite database into a structured DatabaseSchema."""
    resolved = db_path.resolve()
    uri = f"file:{resolved.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        table_rows = cur.execute(
            """
            SELECT name FROM sqlite_master
            WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
            ORDER BY name
            """
        ).fetchall()

        tables: dict[str, TableInfo] = {}
        foreign_keys: list[ForeignKeyEdge] = []

        for row in table_rows:
            tname = str(row["name"])
            qt = _quote_ident(tname)

            row_count_res = cur.execute(f"SELECT COUNT(*) AS cnt FROM {qt}").fetchone()
            row_count = int(row_count_res["cnt"]) if row_count_res else 0

            fk_rows = cur.execute(f"PRAGMA foreign_key_list({qt})").fetchall()
            fk_by_col: dict[str, str] = {}
            for fk in fk_rows:
                from_col = str(fk["from"])
                to_table = str(fk["table"])
                to_col = str(fk["to"]) if fk["to"] else "id"
                fk_by_col[from_col] = f"{to_table}.{to_col}"
                foreign_keys.append(
                    ForeignKeyEdge(
                        from_table=tname,
                        from_column=from_col,
                        to_table=to_table,
                        to_column=to_col,
                    )
                )

            pragma_cols = cur.execute(f"PRAGMA table_info({qt})").fetchall()
            primary_keys: list[str] = []
            col_infos: list[ColumnInfo] = []

            for c in sorted(pragma_cols, key=lambda r: int(r["cid"])):
                cname = str(c["name"])
                ctype = str(c["type"] or "TEXT").upper()
                notnull = bool(c["notnull"])
                pk_idx = int(c["pk"])
                is_pk = pk_idx > 0
                if is_pk:
                    primary_keys.append(cname)

                qc = _quote_ident(cname)
                sample_values: list[str] = []
                distinct_count = 0
                if row_count > 0:
                    # Bounded sampling for fast startup even on large tables
                    sample_rows = cur.execute(
                        f"SELECT DISTINCT {qc} AS val FROM {qt} WHERE {qc} IS NOT NULL LIMIT {sample_limit}"
                    ).fetchall()
                    sample_values = [str(sr["val"])[:80] for sr in sample_rows]
                    if "TEXT" in ctype or "CHAR" in ctype or "VARCHAR" in ctype or ctype == "":
                        dist_row = cur.execute(
                            f"SELECT COUNT(*) AS dcnt FROM (SELECT DISTINCT {qc} FROM {qt} WHERE {qc} IS NOT NULL LIMIT 501)"
                        ).fetchone()
                        distinct_count = int(dist_row["dcnt"]) if dist_row else 0

                col_infos.append(
                    ColumnInfo(
                        name=cname,
                        data_type=ctype,
                        nullable=not notnull and not is_pk,
                        is_pk=is_pk,
                        fk_target=fk_by_col.get(cname),
                        sample_values=sample_values,
                        distinct_count=distinct_count,
                    )
                )

            tables[tname] = TableInfo(
                name=tname,
                row_count=row_count,
                primary_keys=primary_keys,
                columns=col_infos,
            )

        canonical_payload = {
            tname: {
                "columns": [(c.name, c.data_type, c.is_pk, c.fk_target) for c in t.columns],
            }
            for tname, t in sorted(tables.items())
        }
        schema_hash = hashlib.sha256(
            json.dumps(canonical_payload, sort_keys=True).encode("utf-8")
        ).hexdigest()[:16]

        rules = business_rules
        if rules is None and "quickcommerce" in db_id.lower():
            rules = list(ENTERPRISE_BUSINESS_RULES)

        return DatabaseSchema(
            db_id=db_id,
            dialect="sqlite",
            db_path=str(resolved),
            schema_hash=schema_hash,
            tables=tables,
            foreign_keys=foreign_keys,
            business_rules=rules or [],
        )
    finally:
        conn.close()
