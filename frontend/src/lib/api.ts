export interface DatabaseSummary {
  db_id: string;
  dialect: string;
  table_count: number;
  row_count: number;
  schema_hash: string;
  business_rules: string[];
}

export interface ColumnSchema {
  name: string;
  data_type: string;
  nullable: boolean;
  is_pk: boolean;
  fk_target?: string | null;
  sample_values: string[];
}

export interface TableSchema {
  name: string;
  row_count: number;
  primary_keys: string[];
  columns: ColumnSchema[];
}

export interface ForeignKeyEdge {
  from_table: string;
  from_column: string;
  to_table: string;
  to_column: string;
}

export interface DatabaseSchemaResponse {
  db_id: string;
  dialect: string;
  schema_hash: string;
  tables: TableSchema[];
  fk_edges: ForeignKeyEdge[];
  business_rules: string[];
}

export interface ChartSpec {
  chart_type: "kpi" | "bar" | "line" | "scatter" | "table" | string;
  x_key?: string | null;
  y_keys?: string[] | null;
  title: string;
  reason: string;
}

export interface ValueHint {
  table: string;
  column: string;
  matched_values: string[];
  query_phrase: string;
  score: number;
}

export interface QueryResponse {
  db_id: string;
  question: string;
  sql: string;
  columns: string[];
  rows: Record<string, unknown>[];
  row_count: number;
  chart_spec: ChartSpec;
  explain_plan: string[];
  stage_timings_ms: Record<string, number>;
  total_ms: number;
  cache_hit: boolean;
  confidence: number;
  linked_tables: string[];
  bridge_tables: string[];
  value_hints: ValueHint[];
  candidates_evaluated: number;
  repairs_triggered: number;
  tokens_total: number;
  error?: string | null;
}

export interface QueryHistoryItem {
  id: number;
  db_id: string;
  question: string;
  generated_sql: string;
  ast_allowed: boolean;
  row_count: number;
  cache_hit: boolean;
  confidence: number;
  total_ms: number;
  error?: string | null;
  created_at: string;
}

export interface SecurityInspectResponse {
  allowed: boolean;
  violations: string[];
  parsed_tables: string[];
  parsed_columns: string[];
  rewritten_sql?: string | null;
}

export interface SuiteEvalSummary {
  suite: string;
  source: string;
  num_examples: number;
  baseline_ex_pct: number;
  sqlpilot_ex_pct: number;
  ex_lift_pct: number;
  ves_pct: number;
  latency_p50_ms: number;
  latency_p95_ms: number;
}

export interface EvalReport {
  status?: string;
  message?: string;
  generated_at?: string;
  model?: string;
  provider?: string;
  total_examples?: number;
  baseline_ex_pct: number | null;
  sqlpilot_ex_pct: number | null;
  ex_lift_pct: number | null;
  ves_pct: number | null;
  security_cases_total?: number;
  security_cases_blocked?: number;
  security_block_rate_pct: number | null;
  latency_p50_ms: number | null;
  latency_p95_ms: number | null;
  latency_p99_ms: number | null;
  cache_hit_p50_ms: number | null;
  failure_taxonomy: Record<string, number>;
  baseline_failure_taxonomy?: Record<string, number>;
  suites: SuiteEvalSummary[];
  sample_failures?: Array<{
    example_id: string;
    suite: string;
    question: string;
    failure_type: string;
    pred_sql: string;
    gold_sql: string;
    error?: string | null;
  }>;
}

export interface StreamEvent {
  event: string;
  data: Record<string, unknown>;
}

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export async function fetchDatabases(): Promise<DatabaseSummary[]> {
  const res = await fetch(`${API_BASE}/api/v1/databases`, { cache: "no-store" });
  if (!res.ok) throw new Error(`Failed to load databases (${res.status})`);
  return res.json() as Promise<DatabaseSummary[]>;
}

export async function fetchDatabaseSchema(dbId: string): Promise<DatabaseSchemaResponse> {
  const res = await fetch(`${API_BASE}/api/v1/databases/${encodeURIComponent(dbId)}/schema`, {
    cache: "no-store",
  });
  if (!res.ok) throw new Error(`Failed to load schema (${res.status})`);
  return res.json() as Promise<DatabaseSchemaResponse>;
}

export async function fetchQueryHistory(limit = 15): Promise<QueryHistoryItem[]> {
  const res = await fetch(`${API_BASE}/api/v1/query/history?limit=${limit}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`Failed to load history (${res.status})`);
  return res.json() as Promise<QueryHistoryItem[]>;
}

export async function inspectSqlSecurity(
  dbId: string,
  sql: string
): Promise<SecurityInspectResponse> {
  const res = await fetch(`${API_BASE}/api/v1/security/inspect`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ db_id: dbId, sql }),
  });
  if (!res.ok) throw new Error(`Inspection failed (${res.status})`);
  return res.json() as Promise<SecurityInspectResponse>;
}

export async function fetchLatestEval(): Promise<EvalReport> {
  const res = await fetch(`${API_BASE}/api/v1/eval/latest`, { cache: "no-store" });
  if (!res.ok) throw new Error(`Failed to fetch eval report (${res.status})`);
  return res.json() as Promise<EvalReport>;
}

export async function streamQueryPipeline(
  payload: {
    db_id: string;
    question: string;
    use_cache: boolean;
    num_candidates: number;
  },
  onEvent: (ev: StreamEvent) => void
): Promise<QueryResponse> {
  const res = await fetch(`${API_BASE}/api/v1/query/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });

  if (!res.ok || !res.body) {
    const text = await res.text();
    throw new Error(text || `Streaming request failed (${res.status})`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let finalResult: QueryResponse | null = null;

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const blocks = buffer.split("\n\n");
    buffer = blocks.pop() || "";

    for (const block of blocks) {
      const lines = block.split("\n");
      let eventName = "message";
      let dataStr = "";
      for (const line of lines) {
        if (line.startsWith("event: ")) {
          eventName = line.slice(7).trim();
        } else if (line.startsWith("data: ")) {
          dataStr += line.slice(6);
        }
      }
      if (!dataStr) continue;
      const parsed = JSON.parse(dataStr) as Record<string, unknown>;
      onEvent({ event: eventName, data: parsed });
      if (eventName === "result") {
        finalResult = parsed as unknown as QueryResponse;
      } else if (eventName === "error") {
        throw new Error(String(parsed.detail || "Pipeline error"));
      }
    }
  }

  if (!finalResult) {
    throw new Error("Stream ended without a final query result.");
  }
  return finalResult;
}
