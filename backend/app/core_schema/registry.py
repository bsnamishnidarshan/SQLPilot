from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.core_schema.introspector import introspect_sqlite
from app.core_schema.models import DatabaseSchema
from app.core_schema.schema_linker import SchemaLinker, TextEmbedder, build_embedder
from app.core_schema.value_grounder import ValueGrounder


@dataclass(slots=True)
class IndexedDatabase:
    schema: DatabaseSchema
    value_grounder: ValueGrounder
    linker: SchemaLinker


class SchemaRegistry:
    """In-memory registry of introspected databases and pre-built retrieval indexes."""

    def __init__(self, embedder: TextEmbedder | None = None, embedding_model: str = "BAAI/bge-small-en-v1.5") -> None:
        self.embedder: TextEmbedder = embedder or build_embedder(embedding_model, allow_fallback=True)
        self._databases: dict[str, IndexedDatabase] = {}

    def register_sqlite(
        self,
        db_id: str,
        db_path: Path,
        business_rules: list[str] | None = None,
    ) -> IndexedDatabase:
        schema = introspect_sqlite(db_id=db_id, db_path=db_path, business_rules=business_rules)
        grounder = ValueGrounder(schema)
        linker = SchemaLinker(schema=schema, embedder=self.embedder, value_grounder=grounder)
        entry = IndexedDatabase(schema=schema, value_grounder=grounder, linker=linker)
        if db_id in self._databases:
            self._databases[db_id].value_grounder.close()
        self._databases[db_id] = entry
        return entry

    def discover_directory(self, data_dir: Path) -> list[str]:
        """Discover and index all .sqlite / .db files in data_dir."""
        registered: list[str] = []
        if not data_dir.exists():
            return registered
        for path in sorted(data_dir.iterdir()):
            if path.is_file() and path.suffix.lower() in {".sqlite", ".db"}:
                if path.stem == "sqlpilot_app":
                    continue
                self.register_sqlite(db_id=path.stem, db_path=path)
                registered.append(path.stem)
        return registered

    def get(self, db_id: str) -> IndexedDatabase | None:
        return self._databases.get(db_id)

    def list_ids(self) -> list[str]:
        return list(self._databases.keys())

    def all_entries(self) -> list[IndexedDatabase]:
        return list(self._databases.values())

    def close(self) -> None:
        for entry in self._databases.values():
            entry.value_grounder.close()
        self._databases.clear()
