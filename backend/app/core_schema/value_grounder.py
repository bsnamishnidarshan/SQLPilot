from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from app.core_schema.models import DatabaseSchema

_STOPWORDS = frozenset(
    {
        "a", "an", "the", "in", "on", "at", "by", "for", "of", "to", "from", "with",
        "and", "or", "not", "is", "are", "was", "were", "be", "been", "being",
        "what", "which", "who", "whom", "whose", "where", "when", "why", "how",
        "many", "much", "show", "me", "list", "give", "find", "get", "top", "most",
        "least", "best", "worst", "total", "sum", "average", "avg", "count", "max",
        "min", "number", "orders", "order", "revenue", "gmv", "sales", "customers",
        "customer", "products", "product", "riders", "rider", "stores", "store",
        "last", "past", "this", "month", "quarter", "year", "week", "day", "days",
        "per", "each", "every", "all", "across", "between", "over", "under",
        "more", "than", "less", "greater", "higher", "lower", "have", "has", "had",
        "city", "cities", "dark", "currently", "name", "names", "code", "codes",
    }
)

# Canonical city/entity alias groups so abbreviations and renames resolve cleanly
_ALIAS_GROUPS: list[set[str]] = [
    {"bengaluru", "bangalore", "blr"},
    {"mumbai", "bombay", "bom"},
    {"new delhi", "delhi", "del"},
    {"hyderabad", "hyd"},
    {"pune", "pnq"},
    {"chennai", "madras", "maa"},
    {"ev scooter", "ev-scooter", "ev_scooter", "electric scooter"},
    {"petrol bike", "petrol_bike"},
]

_ALIAS_MAP: dict[str, set[str]] = {}
for _grp in _ALIAS_GROUPS:
    for _term in _grp:
        _ALIAS_MAP[_term] = _grp


def _normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _trigrams(text: str) -> set[str]:
    padded = f"  {text}  "
    return {padded[i : i + 3] for i in range(max(0, len(padded) - 2))}


def _trigram_sim(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    ta, tb = _trigrams(a), _trigrams(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


@dataclass(slots=True)
class ValueMatch:
    table: str
    column: str
    matched_values: list[str]
    query_phrase: str
    score: float


@dataclass(slots=True)
class _IndexedCell:
    table: str
    column: str
    raw_value: str
    norm_value: str


class ValueGrounder:
    """SQLite FTS5 + trigram cell-value matcher for dirty DB literals."""

    def __init__(self, schema: DatabaseSchema, max_distinct_per_col: int = 300) -> None:
        self.schema = schema
        self.max_distinct_per_col = max_distinct_per_col
        self._cells: list[_IndexedCell] = []
        self._norm_to_cells: dict[str, list[_IndexedCell]] = {}
        self._fts_conn = sqlite3.connect(":memory:")
        self._build_index()

    def _build_index(self) -> None:
        self._fts_conn.execute(
            "CREATE VIRTUAL TABLE fts_cells USING fts5(cell_idx UNINDEXED, table_col UNINDEXED, norm_text)"
        )
        db_uri = f"file:{Path(self.schema.db_path).resolve().as_posix()}?mode=ro"
        src = sqlite3.connect(db_uri, uri=True)
        try:
            cur = src.cursor()
            fts_rows: list[tuple[int, str, str]] = []
            for tname, table in self.schema.tables.items():
                qt = '"' + tname.replace('"', '""') + '"'
                for col in table.columns:
                    # Skip IDs, dates, pure numeric columns, emails/phones
                    lname = col.name.lower()
                    if lname.endswith("_id") or lname in {"email", "phone", "sku"}:
                        continue
                    is_text = (
                        "TEXT" in col.data_type
                        or "CHAR" in col.data_type
                        or col.data_type == ""
                    )
                    if not is_text:
                        continue
                    qc = '"' + col.name.replace('"', '""') + '"'
                    rows = cur.execute(
                        f"SELECT DISTINCT {qc} FROM {qt} WHERE {qc} IS NOT NULL LIMIT {self.max_distinct_per_col + 1}"
                    ).fetchall()
                    if not rows or len(rows) > self.max_distinct_per_col:
                        continue
                    for (val,) in rows:
                        raw = str(val).strip()
                        if not raw or len(raw) > 100:
                            continue
                        # Skip ISO date strings so dates don't pollute entity matching
                        if re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:\s+\d{2}:\d{2}:\d{2})?", raw):
                            continue
                        norm = _normalize(raw)
                        if not norm:
                            continue
                        idx = len(self._cells)
                        cell = _IndexedCell(table=tname, column=col.name, raw_value=raw, norm_value=norm)
                        self._cells.append(cell)
                        self._norm_to_cells.setdefault(norm, []).append(cell)
                        fts_rows.append((idx, f"{tname}.{col.name}", norm))

            if fts_rows:
                self._fts_conn.executemany(
                    "INSERT INTO fts_cells(cell_idx, table_col, norm_text) VALUES (?, ?, ?)",
                    fts_rows,
                )
                self._fts_conn.commit()
        finally:
            src.close()

    def close(self) -> None:
        self._fts_conn.close()

    def _extract_candidate_phrases(self, question: str) -> list[str]:
        tokens = re.findall(r"[A-Za-z0-9_.-]+", question)
        phrases: list[str] = []
        seen: set[str] = set()
        for n in (3, 2, 1):
            for i in range(len(tokens) - n + 1):
                chunk = tokens[i : i + n]
                norm_chunk = _normalize(" ".join(chunk))
                if not norm_chunk or len(norm_chunk) < 2:
                    continue
                words = norm_chunk.split()
                if all(w in _STOPWORDS for w in words):
                    continue
                if n == 1 and words[0] in _STOPWORDS:
                    continue
                if norm_chunk not in seen:
                    seen.add(norm_chunk)
                    phrases.append(norm_chunk)
        return phrases

    def match_question(self, question: str, top_k: int = 8) -> list[ValueMatch]:
        """Ground natural-language phrases in the question to concrete DB cell values."""
        phrases = self._extract_candidate_phrases(question)
        if not phrases or not self._cells:
            return []

        # Map (table, column) -> best score, phrase, and collected dirty variants
        grouped: dict[tuple[str, str], tuple[float, str, set[str]]] = {}

        for phrase in phrases:
            expanded_terms = _ALIAS_MAP.get(phrase, {phrase})
            # 1. Exact & alias lookup
            for term in expanded_terms:
                if term in self._norm_to_cells:
                    for cell in self._norm_to_cells[term]:
                        score = 1.0 if term == phrase else 0.97
                        key = (cell.table, cell.column)
                        prev_score, prev_phrase, vals = grouped.get(key, (0.0, phrase, set()))
                        vals.add(cell.raw_value)
                        if score >= prev_score:
                            grouped[key] = (score, phrase, vals)
                        else:
                            grouped[key] = (prev_score, prev_phrase, vals)

            # 2. FTS5 token/prefix lookup for partial phrases like "Koramangala" -> "Koramangala 4th Blk"
            fts_tokens = [t for t in phrase.split() if len(t) >= 3 and t not in _STOPWORDS]
            if fts_tokens:
                fts_query = " AND ".join(f"{t}*" for t in fts_tokens)
                try:
                    hits = self._fts_conn.execute(
                        "SELECT cell_idx FROM fts_cells WHERE norm_text MATCH ? LIMIT 25",
                        (fts_query,),
                    ).fetchall()
                except sqlite3.OperationalError:
                    hits = []
                for (cell_idx,) in hits:
                    cell = self._cells[int(cell_idx)]
                    tri_sim = _trigram_sim(phrase, cell.norm_value)
                    cell_words = cell.norm_value.split()
                    if len(fts_tokens) == 1 and (fts_tokens[0] not in cell_words or tri_sim < 0.38):
                        continue
                    sim = max(
                        tri_sim,
                        0.85 if all(t in cell_words for t in fts_tokens) else 0.0,
                    )
                    if sim >= 0.58:
                        key = (cell.table, cell.column)
                        prev_score, prev_phrase, vals = grouped.get(key, (0.0, phrase, set()))
                        vals.add(cell.raw_value)
                        if sim > prev_score:
                            grouped[key] = (sim, phrase, vals)
                        else:
                            grouped[key] = (prev_score, prev_phrase, vals)

            # 3. Trigram fuzzy fallback for slight typos (e.g. "Bengalru", "Koramngala")
            if len(phrase) >= 5:
                for cell in self._cells:
                    if abs(len(cell.norm_value) - len(phrase)) > 12:
                        continue
                    sim = _trigram_sim(phrase, cell.norm_value)
                    if sim >= 0.58:
                        key = (cell.table, cell.column)
                        prev_score, prev_phrase, vals = grouped.get(key, (0.0, phrase, set()))
                        vals.add(cell.raw_value)
                        if sim > prev_score:
                            grouped[key] = (sim, phrase, vals)
                        else:
                            grouped[key] = (prev_score, prev_phrase, vals)

        # If a matched column also has other case/alias variants in the same alias group, pull them in
        results: list[ValueMatch] = []
        for (table, column), (score, phrase, vals) in grouped.items():
            expanded_vals = set(vals)
            for v in list(vals):
                nv = _normalize(v)
                if nv in self._norm_to_cells:
                    for c in self._norm_to_cells[nv]:
                        if c.table == table and c.column == column:
                            expanded_vals.add(c.raw_value)
                if nv in _ALIAS_MAP:
                    for alias in _ALIAS_MAP[nv]:
                        for c in self._norm_to_cells.get(alias, []):
                            if c.table == table and c.column == column:
                                expanded_vals.add(c.raw_value)
            results.append(
                ValueMatch(
                    table=table,
                    column=column,
                    matched_values=sorted(expanded_vals),
                    query_phrase=phrase,
                    score=round(score, 4),
                )
            )

        results.sort(key=lambda m: (-m.score, m.table, m.column))
        return results[:top_k]

    def variants_for(self, table: str, column: str, value: str) -> list[str]:
        """Return all indexed dirty casing/alias variants in (table, column) matching value."""
        norm = _normalize(value)
        if not norm:
            return []
        terms = _ALIAS_MAP.get(norm, {norm})
        t_low, c_low = table.lower(), column.lower()
        found: set[str] = set()
        for term in terms:
            for cell in self._norm_to_cells.get(term, []):
                if cell.table.lower() == t_low and cell.column.lower() == c_low:
                    found.add(cell.raw_value)
        return sorted(found)
