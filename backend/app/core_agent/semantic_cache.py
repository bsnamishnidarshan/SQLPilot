from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any

import numpy as np

from app.core_schema.schema_linker import TextEmbedder, cosine_similarity

_NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?\b")
_QUOTED_RE = re.compile(r"['\"]([^'\"]+)['\"]")


def _extract_entity_signature(question: str, grounded_values: list[str] | None = None) -> tuple[str, ...]:
    """Extract numbers, quoted strings, and grounded entity literals to prevent false cache hits."""
    tokens: set[str] = set()
    for num in _NUMBER_RE.findall(question):
        tokens.add(f"num:{num}")
    for q in _QUOTED_RE.findall(question):
        tokens.add(f"lit:{q.lower().strip()}")
    if grounded_values:
        for gv in grounded_values:
            tokens.add(f"val:{gv.lower().strip()}")
    return tuple(sorted(tokens))


@dataclass(slots=True)
class CachedQueryEntry:
    question: str
    db_id: str
    schema_hash: str
    sql: str
    embedding: list[float]
    entity_signature: tuple[str, ...]
    created_at: float


class SemanticQueryCache:
    """Redis-backed (with in-memory fallback) schema-versioned semantic SQL cache."""

    def __init__(
        self,
        embedder: TextEmbedder,
        redis_url: str = "redis://localhost:6379/0",
        similarity_threshold: float = 0.96,
        ttl_seconds: int = 86400,
    ) -> None:
        self.embedder = embedder
        self.redis_url = redis_url
        self.similarity_threshold = similarity_threshold
        self.ttl_seconds = ttl_seconds
        self._memory_store: dict[str, list[CachedQueryEntry]] = {}
        self._redis_client: Any = None
        self._redis_available: bool | None = None

    async def _get_redis(self) -> Any | None:
        if self._redis_available is False:
            return None
        if self._redis_client is None:
            try:
                import redis.asyncio as aioredis

                client = aioredis.from_url(
                    self.redis_url,
                    encoding="utf-8",
                    decode_responses=True,
                    socket_connect_timeout=0.4,
                    socket_timeout=0.4,
                )
                await client.ping()
                self._redis_client = client
                self._redis_available = True
            except Exception:
                self._redis_available = False
                return None
        return self._redis_client

    async def ping(self) -> bool:
        try:
            if self._redis_client is None:
                self._redis_available = None
            client = await self._get_redis()
            if client is None:
                return False
            await client.ping()
            return True
        except Exception:
            self._redis_available = False
            return False

    def _bucket_key(self, db_id: str, schema_hash: str) -> str:
        return f"sqlpilot:semcache:{db_id}:{schema_hash}"

    async def lookup(
        self,
        db_id: str,
        schema_hash: str,
        question: str,
        grounded_values: list[str] | None = None,
    ) -> CachedQueryEntry | None:
        """Find a semantically equivalent cached query for the exact schema version."""
        q_vec = self.embedder.encode([question])[0]
        q_sig = _extract_entity_signature(question, grounded_values)
        bucket = self._bucket_key(db_id, schema_hash)

        entries: list[CachedQueryEntry] = []
        redis_client = await self._get_redis()
        if redis_client is not None:
            try:
                raw_items = await redis_client.lrange(bucket, 0, 200)
                for raw in raw_items:
                    obj = json.loads(raw)
                    entries.append(
                        CachedQueryEntry(
                            question=obj["question"],
                            db_id=obj["db_id"],
                            schema_hash=obj["schema_hash"],
                            sql=obj["sql"],
                            embedding=obj["embedding"],
                            entity_signature=tuple(obj.get("entity_signature", [])),
                            created_at=float(obj.get("created_at", 0.0)),
                        )
                    )
            except Exception:
                entries = self._memory_store.get(bucket, [])
        else:
            entries = self._memory_store.get(bucket, [])

        best_entry: CachedQueryEntry | None = None
        best_sim = -1.0
        for entry in entries:
            if entry.entity_signature != q_sig:
                continue
            sim = cosine_similarity(q_vec, np.asarray(entry.embedding, dtype=np.float32))
            if sim >= self.similarity_threshold and sim > best_sim:
                best_sim = sim
                best_entry = entry

        return best_entry

    async def store(
        self,
        db_id: str,
        schema_hash: str,
        question: str,
        sql: str,
        grounded_values: list[str] | None = None,
    ) -> None:
        q_vec = self.embedder.encode([question])[0]
        q_sig = _extract_entity_signature(question, grounded_values)
        bucket = self._bucket_key(db_id, schema_hash)
        entry = CachedQueryEntry(
            question=question,
            db_id=db_id,
            schema_hash=schema_hash,
            sql=sql,
            embedding=[float(x) for x in q_vec.tolist()],
            entity_signature=q_sig,
            created_at=time.time(),
        )

        # Always keep memory store updated as fast local mirror
        mem_list = self._memory_store.setdefault(bucket, [])
        mem_list = [e for e in mem_list if not (e.question == question and e.entity_signature == q_sig)]
        mem_list.insert(0, entry)
        self._memory_store[bucket] = mem_list[:200]

        redis_client = await self._get_redis()
        if redis_client is not None:
            try:
                payload = json.dumps(
                    {
                        "question": entry.question,
                        "db_id": entry.db_id,
                        "schema_hash": entry.schema_hash,
                        "sql": entry.sql,
                        "embedding": entry.embedding,
                        "entity_signature": list(entry.entity_signature),
                        "created_at": entry.created_at,
                    }
                )
                await redis_client.lpush(bucket, payload)
                await redis_client.ltrim(bucket, 0, 199)
                await redis_client.expire(bucket, self.ttl_seconds)
            except Exception:
                pass

    async def invalidate_db(self, db_id: str) -> None:
        prefix = f"sqlpilot:semcache:{db_id}:"
        for key in [k for k in self._memory_store if k.startswith(prefix)]:
            del self._memory_store[key]
        redis_client = await self._get_redis()
        if redis_client is not None:
            try:
                keys = await redis_client.keys(f"{prefix}*")
                if keys:
                    await redis_client.delete(*keys)
            except Exception:
                pass
