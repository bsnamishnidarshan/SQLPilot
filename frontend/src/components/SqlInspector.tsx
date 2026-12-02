"use client";

import { Code2, GitMerge, ShieldCheck, Tag } from "lucide-react";
import type { ValueHint } from "@/lib/api";

interface SqlInspectorProps {
  sql: string;
  linkedTables: string[];
  bridgeTables: string[];
  valueHints: ValueHint[];
  explainPlan: string[];
  candidatesEvaluated: number;
  repairsTriggered: number;
}

export function SqlInspector({
  sql,
  linkedTables,
  bridgeTables,
  valueHints,
  explainPlan,
  candidatesEvaluated,
  repairsTriggered,
}: SqlInspectorProps) {
  return (
    <section className="flex flex-col gap-4 rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Code2 className="h-4 w-4 text-indigo-400" />
          <h2 className="text-sm font-semibold text-white">Validated SQL & Grounding</h2>
        </div>
        <div className="flex items-center gap-2 text-xs">
          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-0.5 font-medium text-emerald-300 ring-1 ring-emerald-500/30">
            <ShieldCheck className="h-3.5 w-3.5" />
            AST Verified Read-Only
          </span>
          <span className="rounded-full bg-slate-800 px-2.5 py-0.5 text-slate-300">
            {candidatesEvaluated} candidate{candidatesEvaluated === 1 ? "" : "s"}
          </span>
          {repairsTriggered > 0 && (
            <span className="rounded-full bg-amber-500/15 px-2.5 py-0.5 text-amber-300">
              {repairsTriggered} repair{repairsTriggered === 1 ? "" : "s"}
            </span>
          )}
        </div>
      </div>

      <pre className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-950 p-4 font-mono text-xs leading-relaxed text-emerald-300">
        {sql || "-- Run a query to inspect generated SQL"}
      </pre>

      <div className="grid gap-3 sm:grid-cols-2">
        <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
          <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-slate-400">
            <GitMerge className="h-3.5 w-3.5 text-indigo-400" />
            <span>Linked Tables & FK Steiner Bridges</span>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {linkedTables.length === 0 ? (
              <span className="text-xs text-slate-500">None yet</span>
            ) : (
              linkedTables.map((t) => {
                const isBridge = bridgeTables.includes(t);
                return (
                  <span
                    key={t}
                    className={`rounded-md px-2 py-0.5 font-mono text-[11px] ${
                      isBridge
                        ? "bg-amber-500/15 text-amber-300 ring-1 ring-amber-500/30"
                        : "bg-indigo-500/15 text-indigo-300 ring-1 ring-indigo-500/30"
                    }`}
                  >
                    {t}
                    {isBridge ? " (FK bridge)" : ""}
                  </span>
                );
              })
            )}
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
          <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-slate-400">
            <Tag className="h-3.5 w-3.5 text-emerald-400" />
            <span>FTS5 Grounded Cell Values</span>
          </div>
          {valueHints.length === 0 ? (
            <span className="text-xs text-slate-500">No dirty cell-value hints needed</span>
          ) : (
            <div className="flex flex-col gap-1">
              {valueHints.slice(0, 4).map((vh, i) => (
                <div key={`${vh.table}-${vh.column}-${i}`} className="text-xs text-slate-300">
                  <span className="font-mono text-indigo-300">
                    {vh.table}.{vh.column}
                  </span>{" "}
                  →{" "}
                  <span className="font-mono text-emerald-300">
                    {vh.matched_values.join(", ")}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {explainPlan.length > 0 && (
        <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-3">
          <div className="mb-1.5 text-xs font-semibold text-slate-400">EXPLAIN QUERY PLAN</div>
          <ul className="space-y-1 font-mono text-[11px] text-slate-300">
            {explainPlan.map((line, i) => (
              <li key={i}>• {line}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
