from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class ColumnInfo:
    name: str
    data_type: str
    nullable: bool
    is_pk: bool
    fk_target: str | None = None  # "table.column"
    sample_values: list[str] = field(default_factory=list)
    distinct_count: int = 0


@dataclass(slots=True)
class ForeignKeyEdge:
    from_table: str
    from_column: str
    to_table: str
    to_column: str

    def as_join_sql(self) -> str:
        return f"{self.from_table}.{self.from_column} = {self.to_table}.{self.to_column}"


@dataclass(slots=True)
class TableInfo:
    name: str
    row_count: int
    primary_keys: list[str]
    columns: list[ColumnInfo]

    def column_names(self) -> list[str]:
        return [c.name for c in self.columns]

    def get_column(self, col_name: str) -> ColumnInfo | None:
        for col in self.columns:
            if col.name.lower() == col_name.lower():
                return col
        return None


@dataclass(slots=True)
class DatabaseSchema:
    db_id: str
    dialect: str
    db_path: str
    schema_hash: str
    tables: dict[str, TableInfo]
    foreign_keys: list[ForeignKeyEdge]
    business_rules: list[str] = field(default_factory=list)

    @property
    def total_rows(self) -> int:
        return sum(t.row_count for t in self.tables.values())

    def all_table_names(self) -> list[str]:
        return list(self.tables.keys())

    def to_ddl(self, selected_tables: list[str] | None = None, include_samples: bool = True) -> str:
        """Render clean DDL + optional sample values for a subset of tables."""
        target_names = selected_tables if selected_tables is not None else list(self.tables.keys())
        target_set = set(target_names)
        chunks: list[str] = []
        for tname in target_names:
            table = self.tables.get(tname)
            if table is None:
                continue
            col_lines: list[str] = []
            for col in table.columns:
                parts = [f"  {col.name} {col.data_type}"]
                if col.is_pk and len(table.primary_keys) == 1:
                    parts.append("PRIMARY KEY")
                if not col.nullable:
                    parts.append("NOT NULL")
                if col.fk_target:
                    ref_t, ref_c = col.fk_target.split(".", 1)
                    parts.append(f"REFERENCES {ref_t}({ref_c})")
                line = " ".join(parts)
                if include_samples and col.sample_values:
                    samples = ", ".join(repr(v) for v in col.sample_values[:5])
                    line += f"  -- samples: {samples}"
                col_lines.append(line)
            if len(table.primary_keys) > 1:
                col_lines.append(f"  PRIMARY KEY ({', '.join(table.primary_keys)})")
            chunks.append(f"CREATE TABLE {table.name} (\n" + ",\n".join(col_lines) + "\n);")

        relevant_fks = [
            fk.as_join_sql()
            for fk in self.foreign_keys
            if fk.from_table in target_set and fk.to_table in target_set
        ]
        if relevant_fks:
            chunks.append("-- Foreign Key Join Paths:\n-- " + "\n-- ".join(relevant_fks))
        return "\n\n".join(chunks)

    def to_compact_prompt(self, selected_tables: list[str] | None = None) -> str:
        """Render token-efficient standard SQL CREATE TABLE DDL (~50% fewer tokens)."""
        target_names = selected_tables if selected_tables is not None else list(self.tables.keys())
        target_set = set(target_names)
        lines: list[str] = []
        for tname in target_names:
            table = self.tables.get(tname)
            if table is None:
                continue
            col_strs: list[str] = []
            for col in table.columns:
                parts = [col.name, col.data_type]
                if col.is_pk and len(table.primary_keys) == 1:
                    parts.append("PRIMARY KEY")
                if col.fk_target:
                    ref_t, ref_c = col.fk_target.split(".", 1)
                    parts.append(f"REFERENCES {ref_t}({ref_c})")
                col_strs.append(" ".join(parts))
            lines.append(f"CREATE TABLE {table.name} ({', '.join(col_strs)});")
        relevant_fks = [
            fk.as_join_sql()
            for fk in self.foreign_keys
            if fk.from_table in target_set and fk.to_table in target_set
        ]
        if relevant_fks:
            lines.append("-- FK_JOINS: " + "; ".join(relevant_fks))
        return "\n".join(lines)
