"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { BarChart2, Table as TableIcon } from "lucide-react";
import type { ChartSpec } from "@/lib/api";

interface AutoChartPanelProps {
  columns: string[];
  rows: Record<string, unknown>[];
  chartSpec: ChartSpec;
}

const COLORS = ["#6366f1", "#10b981", "#f59e0b"];

export function AutoChartPanel({ columns, rows, chartSpec }: AutoChartPanelProps) {
  const yKeys = chartSpec.y_keys || [];
  const xKey = chartSpec.x_key || columns[0] || "";

  return (
    <section className="flex flex-col gap-4 rounded-2xl border border-slate-800 bg-slate-900/70 p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <BarChart2 className="h-4 w-4 text-emerald-400" />
          <h2 className="text-sm font-semibold text-white">{chartSpec.title || "Query Output"}</h2>
        </div>
        <span className="rounded-full bg-slate-800 px-2.5 py-0.5 text-xs text-slate-300">
          {rows.length} row{rows.length === 1 ? "" : "s"} · Auto-Chart:{" "}
          <strong className="text-indigo-300">{chartSpec.chart_type.toUpperCase()}</strong>
        </span>
      </div>

      {rows.length > 0 && chartSpec.chart_type === "kpi" && (
        <div className="grid gap-3 sm:grid-cols-3">
          {columns.map((col) => (
            <div
              key={col}
              className="rounded-xl border border-indigo-500/30 bg-indigo-950/20 p-4"
            >
              <div className="text-xs font-medium uppercase tracking-wider text-slate-400">
                {col}
              </div>
              <div className="mt-1 text-2xl font-bold text-white">
                {typeof rows[0][col] === "number"
                  ? (rows[0][col] as number).toLocaleString(undefined, {
                      maximumFractionDigits: 2,
                    })
                  : String(rows[0][col] ?? "NULL")}
              </div>
            </div>
          ))}
        </div>
      )}

      {rows.length > 0 && chartSpec.chart_type === "bar" && xKey && yKeys.length > 0 && (
        <div className="h-72 w-full rounded-xl border border-slate-800 bg-slate-950/60 p-3">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={rows}>
              <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
              <XAxis dataKey={xKey} stroke="#94a3b8" fontSize={11} />
              <YAxis stroke="#94a3b8" fontSize={11} />
              <Tooltip
                contentStyle={{
                  backgroundColor: "#0f172a",
                  borderColor: "#334155",
                  color: "#f8fafc",
                }}
              />
              {yKeys.map((yk, idx) => (
                <Bar key={yk} dataKey={yk} fill={COLORS[idx % COLORS.length]} radius={[6, 6, 0, 0]} />
              ))}
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}

      {rows.length > 0 && chartSpec.chart_type === "line" && xKey && yKeys.length > 0 && (
        <div className="h-72 w-full rounded-xl border border-slate-800 bg-slate-950/60 p-3">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={rows}>
              <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
              <XAxis dataKey={xKey} stroke="#94a3b8" fontSize={11} />
              <YAxis stroke="#94a3b8" fontSize={11} />
              <Tooltip
                contentStyle={{
                  backgroundColor: "#0f172a",
                  borderColor: "#334155",
                  color: "#f8fafc",
                }}
              />
              {yKeys.map((yk, idx) => (
                <Line
                  key={yk}
                  type="monotone"
                  dataKey={yk}
                  stroke={COLORS[idx % COLORS.length]}
                  strokeWidth={2}
                  dot={{ r: 3 }}
                />
              ))}
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}

      {rows.length > 0 && chartSpec.chart_type === "scatter" && xKey && yKeys.length > 0 && (
        <div className="h-72 w-full rounded-xl border border-slate-800 bg-slate-950/60 p-3">
          <ResponsiveContainer width="100%" height="100%">
            <ScatterChart>
              <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
              <XAxis dataKey={xKey} name={xKey} stroke="#94a3b8" fontSize={11} />
              <YAxis dataKey={yKeys[0]} name={yKeys[0]} stroke="#94a3b8" fontSize={11} />
              <Tooltip
                contentStyle={{
                  backgroundColor: "#0f172a",
                  borderColor: "#334155",
                  color: "#f8fafc",
                }}
              />
              <Scatter data={rows} fill="#6366f1" />
            </ScatterChart>
          </ResponsiveContainer>
        </div>
      )}

      <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-950/60">
        <div className="flex items-center gap-1.5 border-b border-slate-800 px-3 py-2 text-xs font-semibold text-slate-400">
          <TableIcon className="h-3.5 w-3.5 text-slate-400" />
          <span>Data Table ({rows.length} rows)</span>
        </div>
        {columns.length === 0 ? (
          <div className="p-4 text-xs text-slate-500">No rows returned yet.</div>
        ) : (
          <table className="min-w-full divide-y divide-slate-800 text-left text-xs">
            <thead className="bg-slate-900/90 text-slate-300">
              <tr>
                {columns.map((c) => (
                  <th key={c} className="px-3 py-2 font-mono font-semibold">
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60 text-slate-200">
              {rows.slice(0, 50).map((row, idx) => (
                <tr key={idx} className="hover:bg-slate-900/40">
                  {columns.map((c) => (
                    <td key={c} className="whitespace-nowrap px-3 py-2 font-mono">
                      {row[c] === null || row[c] === undefined ? (
                        <span className="text-slate-500">NULL</span>
                      ) : (
                        String(row[c])
                      )}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}
