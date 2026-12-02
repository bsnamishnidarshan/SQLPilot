"use client";

import { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { EvalComparisonView } from "@/components/EvalComparisonView";
import { fetchLatestEval, type EvalReport } from "@/lib/api";

export default function BenchmarksPage() {
  const [report, setReport] = useState<EvalReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  async function loadReport() {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchLatestEval();
      setReport(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to fetch benchmark report.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadReport();
  }, []);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white">
            Quantitative Evaluation Benchmarks
          </h1>
          <p className="mt-1 text-sm text-slate-400">
            Live metrics read directly from{" "}
            <code className="rounded bg-slate-800 px-1.5 py-0.5 text-indigo-300">
              artifacts/eval_report.json
            </code>{" "}
            — Zero-Shot Baseline vs SQLPilot across Spider-Clean, Dirty Enterprise, and Adversarial suites.
          </p>
        </div>

        <button
          type="button"
          onClick={loadReport}
          className="inline-flex items-center gap-2 rounded-xl border border-slate-700 bg-slate-900 px-4 py-2 text-xs font-semibold text-slate-200 transition hover:bg-slate-800"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          <span>Refresh Report</span>
        </button>
      </div>

      {error && (
        <div className="rounded-2xl border border-rose-500/40 bg-rose-950/30 p-4 text-xs text-rose-200">
          {error}
        </div>
      )}

      {report && (
        <>
          {report.status === "no_eval_run_yet" && (
            <div className="rounded-2xl border border-amber-500/40 bg-amber-950/20 p-4 text-xs text-amber-200">
              {report.message}
            </div>
          )}

          <EvalComparisonView report={report} />

          {report.suites && report.suites.length > 0 && (
            <div className="overflow-x-auto rounded-2xl border border-slate-800 bg-slate-900/70">
              <table className="min-w-full divide-y divide-slate-800 text-left text-xs">
                <thead className="bg-slate-900 text-slate-300">
                  <tr>
                    <th className="px-4 py-3">Suite</th>
                    <th className="px-4 py-3">Source</th>
                    <th className="px-4 py-3">Cases</th>
                    <th className="px-4 py-3">Baseline EX %</th>
                    <th className="px-4 py-3">SQLPilot EX %</th>
                    <th className="px-4 py-3">Lift</th>
                    <th className="px-4 py-3">VES %</th>
                    <th className="px-4 py-3">p50 / p95 (ms)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70 text-slate-200">
                  {report.suites.map((s) => (
                    <tr key={s.suite}>
                      <td className="px-4 py-3 font-mono font-semibold text-indigo-300">{s.suite}</td>
                      <td className="px-4 py-3 text-slate-400">{s.source}</td>
                      <td className="px-4 py-3">{s.num_examples}</td>
                      <td className="px-4 py-3">{s.baseline_ex_pct}%</td>
                      <td className="px-4 py-3 font-semibold text-emerald-400">
                        {s.sqlpilot_ex_pct}%
                      </td>
                      <td className="px-4 py-3 text-emerald-300">
                        {s.ex_lift_pct >= 0 ? "+" : ""}
                        {s.ex_lift_pct}%
                      </td>
                      <td className="px-4 py-3 text-indigo-300">{s.ves_pct}%</td>
                      <td className="px-4 py-3 font-mono">
                        {s.latency_p50_ms} / {s.latency_p95_ms}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </div>
  );
}
