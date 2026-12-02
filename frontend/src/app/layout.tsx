import type { Metadata } from "next";
import Link from "next/link";
import { Database, ShieldCheck, BarChart3, Terminal } from "lucide-react";
import "./globals.css";

export const metadata: Metadata = {
  title: "SQLPilot — Zero-Trust NL2SQL Analytics Engine",
  description:
    "Schema-aware Natural-Language-to-SQL engine with sqlglot AST guardrail, parallel self-consistency voting, and quantitative benchmark harness.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-[#090d16] text-slate-100 antialiased">
        <header className="sticky top-0 z-30 border-b border-slate-800/80 bg-[#090d16]/90 backdrop-blur">
          <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-3 sm:px-6">
            <Link href="/" className="flex items-center gap-2.5">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-white shadow-sm shadow-indigo-500/30">
                <Database className="h-4 w-4" />
              </div>
              <div>
                <span className="text-base font-semibold tracking-tight text-white">SQLPilot</span>
                <span className="ml-2 rounded bg-indigo-500/15 px-1.5 py-0.5 text-[10px] font-medium text-indigo-300 ring-1 ring-indigo-500/30">
                  Zero-Trust NL2SQL
                </span>
              </div>
            </Link>

            <nav className="flex items-center gap-1 sm:gap-2">
              <Link
                href="/"
                className="flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium text-slate-300 transition hover:bg-slate-800/70 hover:text-white"
              >
                <Terminal className="h-4 w-4 text-indigo-400" />
                <span>Analytics Copilot</span>
              </Link>
              <Link
                href="/security"
                className="flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium text-slate-300 transition hover:bg-slate-800/70 hover:text-white"
              >
                <ShieldCheck className="h-4 w-4 text-emerald-400" />
                <span>AST Sandbox</span>
              </Link>
              <Link
                href="/benchmarks"
                className="flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium text-slate-300 transition hover:bg-slate-800/70 hover:text-white"
              >
                <BarChart3 className="h-4 w-4 text-amber-400" />
                <span>Benchmarks</span>
              </Link>
            </nav>
          </div>
        </header>
        <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6">{children}</main>
      </body>
    </html>
  );
}
