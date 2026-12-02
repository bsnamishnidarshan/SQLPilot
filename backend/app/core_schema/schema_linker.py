from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np
from rank_bm25 import BM25Okapi

from app.core_schema.fk_graph import ForeignKeyGraph
from app.core_schema.models import DatabaseSchema, ForeignKeyEdge
from app.core_schema.value_grounder import ValueGrounder, ValueMatch


class TextEmbedder(Protocol):
    """Protocol for dense text embedders."""

    def encode(self, texts: list[str]) -> np.ndarray:
        """Encode texts into L2-normalized float32 embeddings of shape (N, D)."""
        ...


class SentenceTransformerEmbedder:
    """Wrapper around sentence-transformers with L2 normalization."""

    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5") -> None:
        from sentence_transformers import SentenceTransformer

        self.model_name = model_name
        self._model = SentenceTransformer(model_name)

    def encode(self, texts: list[str]) -> np.ndarray:
        vecs = self._model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        return np.asarray(vecs, dtype=np.float32)


class HashNGramEmbedder:
    """Zero-download deterministic dense char-trigram fallback embedder for offline unit tests."""

    def __init__(self, dim: int = 384) -> None:
        self.dim = dim

    def encode(self, texts: list[str]) -> np.ndarray:
        mat = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row_idx, text in enumerate(texts):
            clean = re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()
            padded = f"  {clean}  "
            for i in range(max(1, len(padded) - 2)):
                tri = padded[i : i + 3]
                digest = hashlib.blake2b(tri.encode("utf-8"), digest_size=4).digest()
                bucket = int.from_bytes(digest, "little") % self.dim
                mat[row_idx, bucket] += 1.0
            for tok in clean.split():
                digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=4).digest()
                bucket = int.from_bytes(digest, "little") % self.dim
                mat[row_idx, bucket] += 2.0
            norm = float(np.linalg.norm(mat[row_idx]))
            if norm > 0:
                mat[row_idx] /= norm
        return mat


def _tokenize_for_bm25(text: str) -> list[str]:
    # Split camelCase and snake_case into searchable tokens
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    return [t for t in re.findall(r"[a-z0-9]+", spaced.lower()) if len(t) >= 2]


@dataclass(slots=True)
class LinkedSchema:
    selected_tables: list[str]
    anchor_tables: list[str]
    bridge_tables: list[str]
    fk_edges: list[ForeignKeyEdge]
    value_matches: list[ValueMatch]
    table_scores: dict[str, float]
    pruned_ddl: str
    compact_prompt: str = ""
    business_rules: list[str] = field(default_factory=list)


class SchemaLinker:
    """Hybrid BM25 + Dense Embedding + Value Grounding + FK Steiner Closure schema linker."""

    def __init__(
        self,
        schema: DatabaseSchema,
        embedder: TextEmbedder,
        value_grounder: ValueGrounder | None = None,
    ) -> None:
        self.schema = schema
        self.embedder = embedder
        self.fk_graph = ForeignKeyGraph(schema)
        self.value_grounder = value_grounder or ValueGrounder(schema)

        self._table_names: list[str] = list(schema.tables.keys())
        self._table_docs: list[str] = []
        tokenized_corpus: list[list[str]] = []

        for tname in self._table_names:
            table = schema.tables[tname]
            col_desc_parts: list[str] = []
            for col in table.columns:
                samples = ", ".join(col.sample_values[:4]) if col.sample_values else ""
                fk_part = f" -> {col.fk_target}" if col.fk_target else ""
                col_desc_parts.append(f"{col.name} ({col.data_type}{fk_part}) [{samples}]")
            doc = f"table {tname}: " + "; ".join(col_desc_parts)
            self._table_docs.append(doc)
            tokenized_corpus.append(_tokenize_for_bm25(doc))

        self._bm25 = BM25Okapi(tokenized_corpus) if tokenized_corpus else None
        self._table_embeddings: np.ndarray = (
            self.embedder.encode(self._table_docs)
            if self._table_docs
            else np.zeros((0, 1), dtype=np.float32)
        )

    def link(
        self,
        question: str,
        top_k: int = 4,
        include_value_grounding: bool = True,
    ) -> LinkedSchema:
        """Retrieve relevant tables, expand FK Steiner closure, and ground cell values."""
        if not self._table_names:
            return LinkedSchema(
                selected_tables=[],
                anchor_tables=[],
                bridge_tables=[],
                fk_edges=[],
                value_matches=[],
                table_scores={},
                pruned_ddl="",
                business_rules=list(self.schema.business_rules),
            )

        # 1. Dense semantic similarity
        q_vec = self.embedder.encode([question])[0]
        dense_raw = self._table_embeddings @ q_vec
        dense_min = float(np.min(dense_raw))
        dense_max = float(np.max(dense_raw))
        dense_norm = (
            (dense_raw - dense_min) / (dense_max - dense_min)
            if dense_max > dense_min
            else np.zeros_like(dense_raw)
        )

        # 2. Sparse BM25 score
        q_tokens = _tokenize_for_bm25(question)
        if self._bm25 is not None and q_tokens:
            bm25_raw = np.asarray(self._bm25.get_scores(q_tokens), dtype=np.float32)
            b_max = float(np.max(bm25_raw))
            bm25_norm = bm25_raw / b_max if b_max > 0 else np.zeros_like(bm25_raw)
        else:
            bm25_norm = np.zeros(len(self._table_names), dtype=np.float32)

        # 3. Direct lexical match bonus on table/column names
        q_token_set = set(q_tokens)
        lexical_bonus = np.zeros(len(self._table_names), dtype=np.float32)
        for idx, tname in enumerate(self._table_names):
            t_tokens = set(_tokenize_for_bm25(tname))
            col_tokens: set[str] = set()
            for col in self.schema.tables[tname].columns:
                col_tokens.update(_tokenize_for_bm25(col.name))
            if t_tokens & q_token_set:
                lexical_bonus[idx] += 0.35
            overlap = len(col_tokens & q_token_set)
            if overlap > 0:
                lexical_bonus[idx] += min(0.30, 0.10 * overlap)

        # 4. Value grounding signal
        value_matches = self.value_grounder.match_question(question) if include_value_grounding else []
        value_bonus = np.zeros(len(self._table_names), dtype=np.float32)
        for vm in value_matches:
            if vm.table in self.schema.tables:
                t_idx = self._table_names.index(vm.table)
                value_bonus[t_idx] = max(value_bonus[t_idx], 0.45 * vm.score)

        # Combine scores
        combined = 0.40 * dense_norm + 0.25 * bm25_norm + lexical_bonus + value_bonus
        ranked_indices = np.argsort(-combined)

        table_scores = {
            self._table_names[i]: round(float(combined[i]), 4)
            for i in ranked_indices
        }

        effective_k = min(max(1, top_k), len(self._table_names))
        anchor_tables = [self._table_names[int(i)] for i in ranked_indices[:effective_k]]

        # Always include any table with a very high value-grounding hit (>= 0.90)
        for vm in value_matches:
            if vm.score >= 0.90 and vm.table not in anchor_tables:
                anchor_tables.append(vm.table)

        # For small schemas (<= 5 tables), include all to avoid unnecessary misses
        if len(self._table_names) <= 5:
            selected_tables = list(self._table_names)
        else:
            selected_tables = self.fk_graph.expand_closure(anchor_tables)

        bridge_tables = [t for t in selected_tables if t not in anchor_tables]
        fk_edges = self.fk_graph.get_join_edges(selected_tables)
        pruned_ddl = self.schema.to_ddl(selected_tables=selected_tables, include_samples=True)
        compact_prompt = self.schema.to_compact_prompt(selected_tables=selected_tables)

        return LinkedSchema(
            selected_tables=selected_tables,
            anchor_tables=anchor_tables,
            bridge_tables=bridge_tables,
            fk_edges=fk_edges,
            value_matches=value_matches,
            table_scores=table_scores,
            pruned_ddl=pruned_ddl,
            compact_prompt=compact_prompt,
            business_rules=list(self.schema.business_rules),
        )


def build_embedder(model_name: str, allow_fallback: bool = True) -> TextEmbedder:
    """Load SentenceTransformerEmbedder, falling back to HashNGramEmbedder only if requested."""
    try:
        return SentenceTransformerEmbedder(model_name)
    except Exception:
        if not allow_fallback:
            raise
        return HashNGramEmbedder()


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0.0 or math.isnan(denom):
        return 0.0
    return float(np.dot(a, b) / denom)
