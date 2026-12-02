"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { EvalReport } from "@/lib/api";

interface EvalComparisonViewProps {
  report: EvalReport;
}

export function EvalComparisonView({ report }: EvalComparisonViewProps) {
  const suiteChartData = (report.suites || []).map((s) => ({
    suite: s.suite,
    "Zero-Shot Baseline EX %": s.baseline_ex_pct,
    "SQLPilot EX %": s.sqlpilot_ex_pct,
    "VES %": s.ves_pct,
  }));

  const failureData = Object.entries(report.failure_taxonomy || {}).map(([type, count]) => ({
    type,
    count,
  }));

  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
        <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs uppercase tracking-wider text-slate-400">SQLPilot EX</div>
          <div className="mt-1 text-2xl font-bold text-emerald-400">
            {report.sqlpilot_ex_pct !== null ? `${report.sqlpilot_ex_pct}%` : "Pending"}
          </div>
          <div className="mt-1 text-xs text-slate-400">
            Baseline:{" "}
            {report.baseline_ex_pct !== null ? `${report.baseline_ex_pct}%` : "—"} (
            {report.ex_lift_pct !== null
              ? `${report.ex_lift_pct >= 0 ? "+" : ""}${report.ex_lift_pct}%`
              : "—"}
            )
          </div>
        </div>

        <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs uppercase tracking-wider text-slate-400">Efficiency (VES)</div>
          <div className="mt-1 text-2xl font-bold text-indigo-400">
            {report.ves_pct !== null ? `${report.ves_pct}%` : "Pending"}
          </div>
          <div className="mt-1 text-xs text-slate-400">Target ≥ 95.0%</div>
        </div>

        <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs uppercase tracking-wider text-slate-400">Security Block Rate</div>
          <div className="mt-1 text-2xl font-bold text-emerald-400">
            {report.security_block_rate_pct !== null ? `${report.security_block_rate_pct}%` : "Pending"}
          </div>
          <div className="mt-1 text-xs text-slate-400">
            {report.security_cases_blocked ?? 0}/{report.security_cases_total ?? 0} adversarial cases
          </div>
        </div>

        <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs uppercase tracking-wider text-slate-400">Latency p50 / p95</div>
          <div className="mt-1 text-2xl font-bold text-white">
            {report.latency_p50_ms !== null
              ? `${(report.latency_p50_ms / 1000).toFixed(2)}s / ${((report.latency_p95_ms ?? 0) / 1000).toFixed(2)}s`
              : "Pending"}
          </div>
          <div className="mt-1 text-xs text-slate-400">Target p50 &lt; 2.5s, p95 &lt; 5.0s</div>
        </div>

        <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs uppercase tracking-wider text-slate-400">Semantic Cache p50</div>
          <div className="mt-1 text-2xl font-bold text-amber-400">
            {report.cache_hit_p50_ms !== null ? `${report.cache_hit_p50_ms} ms` : "Pending"}
          </div>
          <div className="mt-1 text-xs text-slate-400">Target &lt; 150 ms</div>
        </div>
      </div>

      {suiteChartData.length > 0 && (
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
            <h3 className="mb-4 text-sm font-semibold text-white">
              Baseline vs SQLPilot Execution Accuracy & VES
            </h3>
            <div className="h-72 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={suiteChartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                  <XAxis dataKey="suite" stroke="#94a3b8" fontSize={12} />
                  <YAxis domain={[0, 100]} stroke="#94a3b8" fontSize={12} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#0f172a",
                      borderColor: "#334155",
                      color: "#f8fafc",
                    }}
                  />
                  <Legend />
                  <Bar dataKey="Zero-Shot Baseline EX %" fill="#64748b" radius={[4, 4, 0, 0]} />
                  <Bar dataKey="SQLPilot EX %" fill="#10b981" radius={[4, 4, 0, 0]} />
                  <Bar dataKey="VES %" fill="#6366f1" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
            <h3 className="mb-4 text-sm font-semibold text-white">Failure Taxonomy Breakdown</h3>
            {failureData.length === 0 ? (
              <div className="flex h-72 items-center justify-center text-sm text-slate-400">
                Zero failures recorded in this evaluation run.
              </div>
            ) : (
              <div className="h-72 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={failureData}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                    <XAxis dataKey="type" stroke="#94a3b8" fontSize={12} />
                    <YAxis allowDecimals={false} stroke="#94a3b8" fontSize={12} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: "#0f172a",
                        borderColor: "#334155",
                        color: "#f8fafc",
                      }}
                    />
                    <Bar dataKey="count" fill="#f59e0b" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
