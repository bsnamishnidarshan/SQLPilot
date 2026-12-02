from __future__ import annotations

from app.core_agent.llm_client import LLMClientProtocol, LLMResponse
from app.core_schema.schema_linker import LinkedSchema

REPAIR_SYSTEM_PROMPT = """You are a senior SQL reliability engineer fixing a broken SQLite SQL query.
Return STRICT JSON: {"sql": "<fixed SELECT/WITH SQL>", "reasoning": "<1-sentence diagnosis>"}.
Rules:
- Read-only SELECT or WITH CTE only.
- Use ONLY exact table and column names from the provided Schema.
- If a Value Hint points to another table (e.g. dark_stores.locality), JOIN that table via FK_JOINS.
- Fix missing joins, wrong column names, ambiguous column names, or GROUP BY / value casing issues."""


async def repair_sql_candidate(
    llm: LLMClientProtocol,
    question: str,
    failed_sql: str,
    error_message: str,
    linked_schema: LinkedSchema,
) -> LLMResponse:
    """Run a targeted 1-hop repair given exact AST or DB execution diagnostics."""
    value_hints = "\n".join(
        f"- {vm.table}.{vm.column} matched literal(s): {vm.matched_values} (for '{vm.query_phrase}')"
        for vm in linked_schema.value_matches
    )
    rules_text = "\n".join(f"- {r}" for r in linked_schema.business_rules)
    schema_text = linked_schema.pruned_ddl or linked_schema.compact_prompt
    user_prompt = (
        f"Question: {question}\n\n"
        f"Failed SQL:\n{failed_sql}\n\n"
        f"Diagnostic / Error:\n{error_message}\n\n"
        f"Relevant Schema:\n{schema_text}\n\n"
        + (f"Verified Cell Value Hints:\n{value_hints}\n\n" if value_hints else "")
        + (f"Business Rules:\n{rules_text}\n" if rules_text else "")
    )
    return await llm.generate_sql(
        system_prompt=REPAIR_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        temperature=0.0,
    )
