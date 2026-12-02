"use client";

import { CheckCircle2, Clock, Loader2, Zap } from "lucide-react";

interface PipelineTraceBarProps {
  stages: Record<string, number>;
  activeStage: string | null;
  totalMs: number | null;
  cacheHit: boolean | null;
  confidence: number | null;
  loading: boolean;
}

const STAGE_ORDER: Array<{ key: string; label: string }> = [
  { key: "schema_link_ms", label: "Schema Link & Value Ground" },
  { key: "cache_lookup_ms", label: "Semantic Cache" },
  { key: "generation_ms", label: "Parallel LLM Gen" },
  { key: "ast_guard_ms", label: "sqlglot AST Guard" },
  { key: "execute_ms", label: "RO Sandbox Exec" },
  { key: "repair_ms", label: "1-Hop Repair" },
];

export function PipelineTraceBar({
  stages,
  activeStage,
  totalMs,
  cacheHit,
  confidence,
  loading,
}: PipelineTraceBarProps) {
  return (
    <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
          <Clock className="h-3.5 w-3.5 text-indigo-400" />
          <span>Live Pipeline Trace</span>
          {loading && activeStage && (
            <span className="inline-flex items-center gap-1 rounded-full bg-indigo-500/15 px-2 py-0.5 text-[11px] font-medium text-indigo-300">
              <Loader2 className="h-3 w-3 animate-spin" />
              {activeStage}
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          {cacheHit !== null && (
            <span
              className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 font-medium ${
                cacheHit
                  ? "bg-amber-500/15 text-amber-300 ring-1 ring-amber-500/30"
                  : "bg-slate-800 text-slate-300"
              }`}
            >
              {cacheHit && <Zap className="h-3 w-3" />}
              {cacheHit ? "Semantic Cache Hit" : "Fresh Execution"}
            </span>
          )}
          {confidence !== null && (
            <span className="rounded-full bg-emerald-500/15 px-2.5 py-0.5 font-medium text-emerald-300 ring-1 ring-emerald-500/30">
              Vote Confidence: {Math.round(confidence * 100)}%
            </span>
          )}
          {totalMs !== null && (
            <span className="rounded-full bg-indigo-500/15 px-2.5 py-0.5 font-semibold text-indigo-200 ring-1 ring-indigo-500/30">
              Total: {totalMs.toFixed(1)} ms
            </span>
          )}
        </div>
      </div>

      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
        {STAGE_ORDER.map((stage) => {
          const val = stages[stage.key];
          const done = val !== undefined;
          return (
            <div
              key={stage.key}
              className={`rounded-xl border px-3 py-2 text-xs transition ${
                done
                  ? "border-emerald-500/30 bg-emerald-950/20 text-slate-200"
                  : "border-slate-800 bg-slate-950/60 text-slate-500"
              }`}
            >
              <div className="flex items-center justify-between gap-1">
                <span className="truncate font-medium">{stage.label}</span>
                {done && <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-400" />}
              </div>
              <div className="mt-1 font-mono text-[11px] text-slate-400">
                {done ? `${val.toFixed(1)} ms` : "—"}
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
