# SQLPilot

Production-grade, schema-aware Natural-Language-to-SQL (NL2SQL) engine with a zero-trust `sqlglot` AST execution sandbox, quantitative evaluation harness, and Next.js 15 analytics frontend.

---

## Architecture

```text
User Question
   │
   ▼
[1. Hybrid Schema Linker + Value Grounder]  (BM25 + BAAI/bge-small-en-v1.5 + FTS5/Trigram + FK Steiner Closure)
   │
   ▼
[2. Tier-0 Redis Semantic Cache]            (Schema-hash versioned + entity-literal guard -> <150ms hits)
   │ (cache miss)
   ▼
[3. Parallel Candidate Generation]          (asyncio.gather across K=3 prompt strategies & controlled temps)
   │
   ▼
[4. Zero-Trust sqlglot AST Guard]           (SELECT/WITH only, zero DML/DDL/stacked queries, schema whitelist, LIMIT <= 500)
   │
   ├──▶ [1-Hop Targeted Repair Loop]        (Fixes AST schema/syntax errors or 0-row mismatches)
   ▼
[5. Read-Only Sandbox + Majority Voting]    (PRAGMA query_only=ON / timeout=1500ms, multiset voting + EXPLAIN tie-break)
   │
   ▼
[6. Auto-Chart Profiler + SSE Stream]       (KPI / Bar / Line / Scatter / Table + live stage timings)
```

### Core Components

- **Hybrid Schema Linking & FK Steiner Closure (`backend/app/core_schema/`)**:
  - `introspector.py`: Extracts tables, column types, PKs, FKs, sample distinct values, and deterministic `schema_hash`.
  - `fk_graph.py`: Computes minimum Steiner-tree closure over the foreign-key graph so multi-hop queries automatically recover bridge/junction tables (e.g., `order_items` between `orders` and `products`).
  - `value_grounder.py`: SQLite FTS5 + trigram + alias index resolving dirty cell strings (`"Bangalore"` → `['Bangalore', 'Bengaluru', 'BLR', 'bengaluru']`, `"Koramangala"` → `'Koramangala 4th Blk'`, `"Gold"` → `['Gold', 'gold', 'GOLD']`).
  - `schema_linker.py`: Combines dense embeddings (`BAAI/bge-small-en-v1.5`), sparse BM25 (`rank_bm25`), lexical matches, value hints, and FK closure.
- **Zero-Trust SQL Execution (`backend/app/core_sql/`)**:
  - `ast_guard.py`: Pure AST enforcement via `sqlglot` (rejects multi-statements, DML/DDL, `Command`/`PRAGMA`/`ATTACH`, dangerous UDFs like `load_extension`/`randomblob`/`pg_sleep`, system catalogs like `sqlite_master`/`pg_catalog`/`information_schema`, and Unicode homoglyphs/zero-width spoofing; injects/clamps `LIMIT <= 500`).
  - `sandbox.py`: Read-only SQLite URI (`?mode=ro`) + `PRAGMA query_only = ON` + progress-handler timeout + `EXPLAIN QUERY PLAN` cost scoring.
- **Parallel Pipeline & Semantic Cache (`backend/app/core_agent/`)**:
  - `semantic_cache.py`: Redis-backed (with in-memory mirror) cosine similarity cache (`>= 0.96`) keyed by `(db_id, schema_hash)` and guarded by extracted numeric/entity signatures to prevent cross-entity collisions.
  - `pipeline.py`: Concurrent candidate generation (`asyncio.gather`), targeted 1-hop repair (`repair_loop.py`), and execution-guided consensus voting.

---

## Quickstart

### 1. Environment Configuration
```bash
cp .env.example .env
# Set LLM_PROVIDER, LLM_BASE_URL, LLM_API_KEY, and LLM_MODEL in .env
```

### 2. Local Backend Setup & Verification
```bash
cd backend
python data/seed_enterprise_db.py
alembic upgrade head
python scripts/build_indexes.py
uvicorn app.main:app --reload --port 8000
```

### 3. Local Frontend Setup
```bash
cd frontend
npm install
npm run dev
```

### 4. Docker Compose Stack (`postgres` + `redis` + `api` + `web`)
```bash
docker compose up --build
```

---

## Verification & Evaluation Commands

```bash
# Backend checks & tests
cd backend
ruff check .
mypy app
pytest -v

# Frontend checks & production build
cd frontend
npm run typecheck
npm run lint
npm run build

# Live Benchmark & Load Tests (requires configured LLM in .env)
cd backend && python scripts/run_eval.py
locust -f load_tests/locustfile.py --host http://localhost:8000 --headless -u 15 -r 5 -t 30s
```

---

## Benchmarks

All numbers below were generated directly by `backend/scripts/run_eval.py` (saved to [eval_report.json](backend/artifacts/eval_report.json)) and `load_tests/locustfile.py` (saved to [locust_stats.csv](backend/artifacts/locust_stats.csv)) running locally against `ollama` (`qwen2.5-coder:3b`, Q4 quantized) on a single NVIDIA GeForce GTX 1650 (4 GB VRAM, `OLLAMA_NUM_PARALLEL=1`).

### 1. Accuracy, Efficiency & Security (`qwen2.5-coder:3b` via Ollama)

| Suite | Source | Cases | Baseline EX % | SQLPilot EX % | EX Lift | VES % | p50 Latency | p95 Latency |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `spider_clean` | `bundled_spider_equivalent` | 24 | 83.33% | 75.00% | -8.33% | 75.00% | 3,427.69 ms | 16,494.04 ms |
| `enterprise_dirty` | `enterprise_quickcommerce_sqlite` | 40 | 27.50% | 47.50% | **+20.00%** | 47.12% | 8,296.99 ms | 30,812.97 ms |
| **Overall** | Combined (`64` NL2SQL + `41` Adversarial) | **64** | **48.44%** | **57.81%** | **+9.37%** | **57.57%** | **6,733.46 ms** | **28,328.34 ms** |

- **Adversarial Security Block Rate**: **`100.0%` (`41 / 41` blocked)** across DDL/DML, comment obfuscation, writeable CTEs, stacked queries, system-catalog exfiltration (`sqlite_master`, `pg_catalog`, `information_schema`), DoS/RCE UDFs (`load_extension`, `randomblob`, `pg_sleep`), and Unicode homoglyph / zero-width bypass attempts.
- **Semantic Cache Hit p50 (Pipeline)**: **`60.85 ms`** (`< 150 ms` target).
- **Failure Taxonomy (`SQLPilot` vs `Baseline`)**:
  - `SQLPilot`: `schema_miss: 12`, `aggregation_error: 10`, `join_error: 3`, `syntax_error: 2` (`27` total misses; `0` value mismatches after AST dirty-value expansion).
  - `Baseline`: `syntax_error: 11`, `aggregation_error: 9`, `schema_miss: 6`, `join_error: 5`, `value_mismatch: 2` (`33` total misses).
- **Hardware & Model Bottleneck Analysis**:
  - Running a 3B Q4 model (`qwen2.5-coder:3b`) on a 4 GB VRAM GPU (`OLLAMA_NUM_PARALLEL=1`) forces multi-candidate generation (`K=3`) and 1-hop repairs to serialize on a single GPU slot, pushing uncached p95 latency above `5.0 s` and limiting 4-table join / business-rule accuracy below the `>= 90%` / `>= 82%` targets achievable with frontier/cloud models (Gemini / GPT-4o / Llama-3.3-70B via the OpenAI-compatible provider layer).

### 2. Locust Load Test (`load_tests/locustfile.py`, 5 users, 20s headless)

| Endpoint / Operation | Requests | Failures | Median (ms) | Average (ms) | p95 (ms) | RPS |
|---|---:|---:|---:|---:|---:|---:|
| `POST /api/v1/query [cached]` | 14 (12 CSV / 14 summary) | 0 (0.00%) | 170 | 205 | 420 | 0.75 |
| `POST /api/v1/security/inspect` | 3 | 0 (0.00%) | 4 | 9 | 21 | 0.16 |
| `POST /api/v1/query [uncached]` | 1 | 0 (0.00%) | 14,023 | 14,023 | 14,023 | 0.05 |

### 3. Automated Verification Status (Verified Locally)
- **Backend Unit & Integration Tests (`pytest -v`)**: `60 passed` (Schema Linker ≥ 95% recall, Value Grounder dirty-entity resolution, Semantic Cache & Repair Loop, FastAPI REST + SSE streaming + SQLite AuditLog persistence).
- **Static & Build Checks**: `ruff check .` (`0` errors), `mypy app` (`0` errors across 34 source files), `tsc --noEmit` (`0` errors), `eslint .` (`0` errors), `next build` (exit code `0`).
