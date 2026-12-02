"use client";

import { useEffect, useState } from "react";
import { AlertTriangle, History, Layers } from "lucide-react";
import { AutoChartPanel } from "@/components/AutoChartPanel";
import { PipelineTraceBar } from "@/components/PipelineTraceBar";
import { QueryInputBar } from "@/components/QueryInputBar";
import { SqlInspector } from "@/components/SqlInspector";
import {
  fetchDatabases,
  fetchDatabaseSchema,
  fetchQueryHistory,
  streamQueryPipeline,
  type DatabaseSchemaResponse,
  type DatabaseSummary,
  type QueryHistoryItem,
  type QueryResponse,
} from "@/lib/api";

export default function HomePage() {
  const [databases, setDatabases] = useState<DatabaseSummary[]>([]);
  const [selectedDb, setSelectedDb] = useState("enterprise_quickcommerce");
  const [schemaInfo, setSchemaInfo] = useState<DatabaseSchemaResponse | null>(null);
  const [question, setQuestion] = useState(
    "Show total net GMV of delivered orders by canonical city name"
  );
  const [useCache, setUseCache] = useState(true);
  const [numCandidates, setNumCandidates] = useState(3);
  const [loading, setLoading] = useState(false);
  const [activeStage, setActiveStage] = useState<string | null>(null);
  const [liveStages, setLiveStages] = useState<Record<string, number>>({});
  const [result, setResult] = useState<QueryResponse | null>(null);
  const [history, setHistory] = useState<QueryHistoryItem[]>([]);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    fetchDatabases()
      .then((dbs) => {
        setDatabases(dbs);
        if (dbs.length > 0 && !dbs.some((d) => d.db_id === selectedDb)) {
          setSelectedDb(dbs[0].db_id);
        }
      })
      .catch(() => {});

    fetchQueryHistory(10)
      .then(setHistory)
      .catch(() => {});
  }, [selectedDb]);

  useEffect(() => {
    fetchDatabaseSchema(selectedDb)
      .then(setSchemaInfo)
      .catch(() => setSchemaInfo(null));
  }, [selectedDb]);

  async function handleRunQuery() {
    setLoading(true);
    setErrorMsg(null);
    setLiveStages({});
    setActiveStage("initializing");

    try {
      const res = await streamQueryPipeline(
        {
          db_id: selectedDb,
          question,
          use_cache: useCache,
          num_candidates: numCandidates,
        },
        (ev) => {
          if (ev.event === "stage_start" && typeof ev.data.stage === "string") {
            setActiveStage(ev.data.stage);
          } else if (ev.event === "schema_linked" && typeof ev.data.duration_ms === "number") {
            setLiveStages((prev) => ({ ...prev, schema_link_ms: ev.data.duration_ms as number }));
          } else if (ev.event === "candidates_generated" && typeof ev.data.duration_ms === "number") {
            setLiveStages((prev) => ({ ...prev, generation_ms: ev.data.duration_ms as number }));
          } else if (ev.event === "ast_verified") {
            setActiveStage("ast_verified");
          } else if (ev.event === "executed") {
            setActiveStage("executed");
          }
        }
      );
      setResult(res);
      setLiveStages(res.stage_timings_ms);
      if (res.error) {
        setErrorMsg(res.error);
      }
      fetchQueryHistory(10).then(setHistory).catch(() => {});
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to execute query.");
    } finally {
      setLoading(false);
      setActiveStage(null);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-1">
        <h1 className="text-2xl font-bold tracking-tight text-white">
          NL2SQL Analytics Copilot
        </h1>
        <p className="text-sm text-slate-400">
          Hybrid BM25 + dense schema linking, FK Steiner closure, FTS5 dirty-value grounding, parallel self-consistency voting, and zero-trust{" "}
          <code className="rounded bg-slate-800 px-1.5 py-0.5 text-indigo-300">sqlglot</code>{" "}
          sandbox execution.
        </p>
      </div>

      <QueryInputBar
        databases={databases}
        selectedDb={selectedDb}
        onSelectDb={setSelectedDb}
        question={question}
        onQuestionChange={setQuestion}
        useCache={useCache}
        onToggleCache={setUseCache}
        numCandidates={numCandidates}
        onCandidatesChange={setNumCandidates}
        loading={loading}
        onSubmit={handleRunQuery}
      />

      <PipelineTraceBar
        stages={result ? result.stage_timings_ms : liveStages}
        activeStage={activeStage}
        totalMs={result?.total_ms ?? null}
        cacheHit={result?.cache_hit ?? null}
        confidence={result?.confidence ?? null}
        loading={loading}
      />

      {errorMsg && (
        <div className="flex items-start gap-3 rounded-2xl border border-rose-500/40 bg-rose-950/30 p-4 text-sm text-rose-200">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
          <div>
            <div className="font-semibold">Execution / Pipeline Notice</div>
            <div className="mt-0.5 text-xs text-rose-300">{errorMsg}</div>
          </div>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-12">
        <div className="space-y-6 lg:col-span-7">
          <AutoChartPanel
            columns={result?.columns ?? []}
            rows={result?.rows ?? []}
            chartSpec={
              result?.chart_spec ?? {
                chart_type: "table",
                title: "Query Output",
                reason: "Awaiting query execution",
              }
            }
          />
        </div>

        <div className="space-y-6 lg:col-span-5">
          <SqlInspector
            sql={result?.sql ?? ""}
            linkedTables={result?.linked_tables ?? []}
            bridgeTables={result?.bridge_tables ?? []}
            valueHints={result?.value_hints ?? []}
            explainPlan={result?.explain_plan ?? []}
            candidatesEvaluated={result?.candidates_evaluated ?? 0}
            repairsTriggered={result?.repairs_triggered ?? 0}
          />
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
          <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-white">
            <Layers className="h-4 w-4 text-indigo-400" />
            <span>Introspected Schema ({schemaInfo?.tables.length ?? 0} tables)</span>
          </div>
          {schemaInfo ? (
            <div className="grid max-h-64 gap-2 overflow-y-auto pr-1 sm:grid-cols-2">
              {schemaInfo.tables.map((t) => (
                <div
                  key={t.name}
                  className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 text-xs"
                >
                  <div className="flex items-center justify-between font-mono font-semibold text-indigo-300">
                    <span>{t.name}</span>
                    <span className="text-[10px] text-slate-500">
                      {t.row_count.toLocaleString()} rows
                    </span>
                  </div>
                  <div className="mt-1.5 flex flex-wrap gap-1">
                    {t.columns.map((c) => (
                      <span
                        key={c.name}
                        className="rounded bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] text-slate-300"
                      >
                        {c.name}
                        {c.is_pk ? "*" : ""}
                      </span>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="text-xs text-slate-500">Connect API to browse introspected schema.</div>
          )}
        </section>

        <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
          <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-white">
            <History className="h-4 w-4 text-emerald-400" />
            <span>Recent Audit Log</span>
          </div>
          {history.length === 0 ? (
            <div className="text-xs text-slate-500">No executed queries logged yet.</div>
          ) : (
            <div className="max-h-64 space-y-2 overflow-y-auto pr-1">
              {history.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setQuestion(item.question)}
                  className="w-full rounded-xl border border-slate-800 bg-slate-950/70 p-3 text-left text-xs transition hover:border-indigo-500/40"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate font-medium text-slate-200">{item.question}</span>
                    <span className="shrink-0 font-mono text-[11px] text-slate-400">
                      {item.total_ms.toFixed(0)} ms
                    </span>
                  </div>
                  <div className="mt-1 truncate font-mono text-[11px] text-emerald-400/90">
                    {item.generated_sql || item.error}
                  </div>
                </button>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
