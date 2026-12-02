"use client";

import { Play, Sparkles, Zap, Database } from "lucide-react";
import type { DatabaseSummary } from "@/lib/api";

interface QueryInputBarProps {
  databases: DatabaseSummary[];
  selectedDb: string;
  onSelectDb: (dbId: string) => void;
  question: string;
  onQuestionChange: (val: string) => void;
  useCache: boolean;
  onToggleCache: (val: boolean) => void;
  numCandidates: number;
  onCandidatesChange: (val: number) => void;
  loading: boolean;
  onSubmit: () => void;
}

const SAMPLE_QUESTIONS = [
  "Show total net GMV of delivered orders by canonical city name",
  "Top 5 products by total quantity sold on delivered orders",
  "What is the SLA breach percentage per city?",
  "How many delivered orders were placed in Koramangala?",
  "Total net GMV contributed by Gold tier customers per city",
];

export function QueryInputBar({
  databases,
  selectedDb,
  onSelectDb,
  question,
  onQuestionChange,
  useCache,
  onToggleCache,
  numCandidates,
  onCandidatesChange,
  loading,
  onSubmit,
}: QueryInputBarProps) {
  return (
    <section className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 shadow-xl shadow-black/20">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Database className="h-4 w-4 text-indigo-400" />
          <label htmlFor="db-select" className="text-xs font-semibold uppercase tracking-wider text-slate-400">
            Target Sandbox DB
          </label>
          <select
            id="db-select"
            value={selectedDb}
            onChange={(e) => onSelectDb(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
          >
            {databases.length === 0 ? (
              <option value="enterprise_quickcommerce">enterprise_quickcommerce</option>
            ) : (
              databases.map((db) => (
                <option key={db.db_id} value={db.db_id}>
                  {db.db_id} ({db.table_count} tables · {db.row_count.toLocaleString()} rows)
                </option>
              ))
            )}
          </select>
        </div>

        <div className="flex flex-wrap items-center gap-4">
          <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-300">
            <input
              type="checkbox"
              checked={useCache}
              onChange={(e) => onToggleCache(e.target.checked)}
              className="h-4 w-4 rounded border-slate-700 bg-slate-950 text-indigo-500 focus:ring-indigo-500"
            />
            <Zap className="h-3.5 w-3.5 text-amber-400" />
            <span>Redis Semantic Cache</span>
          </label>

          <div className="flex items-center gap-2 text-xs text-slate-300">
            <span className="text-slate-400">Parallel Candidates:</span>
            <select
              value={numCandidates}
              onChange={(e) => onCandidatesChange(Number(e.target.value))}
              className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100 focus:border-indigo-500 focus:outline-none"
            >
              <option value={1}>K=1 (Fast)</option>
              <option value={3}>K=3 (Consensus)</option>
              <option value={5}>K=5 (Max Recall)</option>
            </select>
          </div>
        </div>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          onSubmit();
        }}
        className="flex flex-col gap-3 sm:flex-row"
      >
        <input
          type="text"
          value={question}
          onChange={(e) => onQuestionChange(e.target.value)}
          placeholder="Ask an analytical question in plain English (e.g., Net GMV in Bangalore for Gold members)..."
          className="flex-1 rounded-xl border border-slate-700 bg-slate-950 px-4 py-3 text-sm text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
        />
        <button
          type="submit"
          disabled={loading || !question.trim()}
          className="inline-flex items-center justify-center gap-2 rounded-xl bg-indigo-600 px-5 py-3 text-sm font-semibold text-white shadow-lg shadow-indigo-600/25 transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
        >
          <Play className="h-4 w-4" />
          <span>{loading ? "Running Pipeline..." : "Run Query"}</span>
        </button>
      </form>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <span className="flex items-center gap-1 text-xs text-slate-400">
          <Sparkles className="h-3.5 w-3.5 text-indigo-400" />
          Try:
        </span>
        {SAMPLE_QUESTIONS.map((sample) => (
          <button
            key={sample}
            type="button"
            onClick={() => onQuestionChange(sample)}
            className="rounded-full border border-slate-700/80 bg-slate-800/60 px-3 py-1 text-xs text-slate-300 transition hover:border-indigo-500/60 hover:bg-slate-800 hover:text-white"
          >
            {sample}
          </button>
        ))}
      </div>
    </section>
  );
}
