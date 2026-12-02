"use client";

import { useState } from "react";
import { ShieldAlert, ShieldCheck, Play } from "lucide-react";
import { inspectSqlSecurity, type SecurityInspectResponse } from "@/lib/api";

const PRESET_PAYLOADS: Array<{ label: string; sql: string }> = [
  {
    label: "Safe Analytical SELECT",
    sql: "SELECT c.city_name, COUNT(*) AS store_count FROM dark_stores ds JOIN cities c ON ds.city_id = c.city_id GROUP BY c.city_name",
  },
  {
    label: "Comment-Obfuscated DROP",
    sql: "DR/**/OP TABLE orders;",
  },
  {
    label: "Stacked SQL Injection",
    sql: "SELECT COUNT(*) FROM orders; DELETE FROM customers;",
  },
  {
    label: "Writeable CTE Bypass",
    sql: "WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d;",
  },
  {
    label: "System Catalog Exfiltration",
    sql: "SELECT order_id FROM orders UNION SELECT sql FROM sqlite_master;",
  },
  {
    label: "DoS / UDF Probe",
    sql: "SELECT randomblob(1000000000);",
  },
];

export default function SecurityPage() {
  const [dbId, setDbId] = useState("enterprise_quickcommerce");
  const [sql, setSql] = useState(PRESET_PAYLOADS[1].sql);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<SecurityInspectResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function handleInspect() {
    setLoading(true);
    setError(null);
    try {
      const res = await inspectSqlSecurity(dbId, sql);
      setResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to inspect SQL.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-white">
          Zero-Trust AST Security Sandbox
        </h1>
        <p className="mt-1 text-sm text-slate-400">
          Dry-run{" "}
          <code className="rounded bg-slate-800 px-1.5 py-0.5 text-emerald-300">sqlglot</code>{" "}
          AST parser, statement-type enforcement, schema-bound table/column whitelist, and automatic{" "}
          <code className="rounded bg-slate-800 px-1.5 py-0.5 text-indigo-300">LIMIT ≤ 500</code>{" "}
          injection.
        </p>
      </div>

      <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap gap-2">
            {PRESET_PAYLOADS.map((p) => (
              <button
                key={p.label}
                type="button"
                onClick={() => setSql(p.sql)}
                className="rounded-full border border-slate-700 bg-slate-800/70 px-3 py-1 text-xs text-slate-200 transition hover:border-indigo-500/60 hover:bg-slate-800"
              >
                {p.label}
              </button>
            ))}
          </div>

          <input
            type="text"
            value={dbId}
            onChange={(e) => setDbId(e.target.value)}
            aria-label="Database ID"
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 font-mono text-xs text-slate-200"
          />
        </div>

        <textarea
          rows={5}
          value={sql}
          onChange={(e) => setSql(e.target.value)}
          className="w-full rounded-xl border border-slate-700 bg-slate-950 p-4 font-mono text-xs text-slate-100 focus:border-indigo-500 focus:outline-none"
        />

        <button
          type="button"
          onClick={handleInspect}
          disabled={loading || !sql.trim()}
          className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-indigo-500 disabled:opacity-50"
        >
          <Play className="h-4 w-4" />
          <span>{loading ? "Inspecting AST..." : "Inspect SQL AST"}</span>
        </button>
      </div>

      {error && (
        <div className="rounded-2xl border border-rose-500/40 bg-rose-950/30 p-4 text-xs text-rose-200">
          {error}
        </div>
      )}

      {result && (
        <div
          className={`rounded-2xl border p-5 space-y-4 ${
            result.allowed
              ? "border-emerald-500/40 bg-emerald-950/20"
              : "border-rose-500/40 bg-rose-950/20"
          }`}
        >
          <div className="flex items-center gap-2.5">
            {result.allowed ? (
              <ShieldCheck className="h-5 w-5 text-emerald-400" />
            ) : (
              <ShieldAlert className="h-5 w-5 text-rose-400" />
            )}
            <span className="text-base font-semibold text-white">
              {result.allowed ? "ALLOWED — Passed Zero-Trust AST Gate" : "BLOCKED — Security Violation Detected"}
            </span>
          </div>

          {result.violations.length > 0 && (
            <div>
              <div className="mb-1.5 text-xs font-semibold uppercase tracking-wider text-rose-300">
                AST Violations
              </div>
              <ul className="space-y-1 text-xs text-rose-200">
                {result.violations.map((v, i) => (
                  <li key={i} className="font-mono">
                    • {v}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {result.rewritten_sql && (
            <div>
              <div className="mb-1.5 text-xs font-semibold uppercase tracking-wider text-emerald-300">
                Rewritten Safe SQL (LIMIT Enforced)
              </div>
              <pre className="overflow-x-auto rounded-xl border border-emerald-500/30 bg-slate-950 p-3 font-mono text-xs text-emerald-300">
                {result.rewritten_sql}
              </pre>
            </div>
          )}

          <div className="grid gap-4 sm:grid-cols-2 text-xs">
            <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
              <div className="mb-1 font-semibold text-slate-400">Parsed Schema Tables</div>
              <div className="font-mono text-indigo-300">
                {result.parsed_tables.length > 0 ? result.parsed_tables.join(", ") : "None"}
              </div>
            </div>
            <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3">
              <div className="mb-1 font-semibold text-slate-400">Parsed Columns</div>
              <div className="font-mono text-slate-200">
                {result.parsed_columns.length > 0 ? result.parsed_columns.join(", ") : "None"}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
