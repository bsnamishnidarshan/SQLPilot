"""Pre-build schema embeddings, FK graphs, and FTS5 cell-value indexes."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings
from app.core_schema.registry import SchemaRegistry
from app.core_schema.schema_linker import build_embedder
from app.eval.datasets import _seed_spider_clean_dbs
from data.seed_enterprise_db import seed_database


def main() -> None:
    parser = argparse.ArgumentParser(description="Pre-build SQLPilot schema and value indexes.")
    parser.add_argument("--no-fallback", action="store_true", help="Require sentence-transformers download/load.")
    args = parser.parse_args()

    t0 = time.perf_counter()
    settings = get_settings()
    data_dir = Path(settings.sandbox_data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)

    ent_db = data_dir / "enterprise_quickcommerce.sqlite"
    if not ent_db.exists():
        seed_database(ent_db, seed=42)

    _seed_spider_clean_dbs(data_dir / "spider_bench")

    embedder = build_embedder(settings.embedding_model, allow_fallback=not args.no_fallback)
    registry = SchemaRegistry(embedder=embedder, embedding_model=settings.embedding_model)
    discovered = registry.discover_directory(data_dir)
    spider_discovered = registry.discover_directory(data_dir / "spider_bench")

    elapsed = round(time.perf_counter() - t0, 2)
    print(f"Indexed {len(discovered) + len(spider_discovered)} databases in {elapsed}s: {discovered + spider_discovered}")
    for entry in registry.all_entries():
        print(
            f"  - {entry.schema.db_id}: {len(entry.schema.tables)} tables, "
            f"{entry.schema.total_rows:,} rows, hash={entry.schema.schema_hash}"
        )
    registry.close()


if __name__ == "__main__":
    main()
