from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, Field


class SQLGenerationSchema(BaseModel):
    reasoning: str = Field(default="", description="Brief schema & join reasoning.")
    sql: str = Field(description="Single read-only SELECT or WITH CTE SQL query.")


@dataclass(slots=True)
class LLMResponse:
    sql: str
    reasoning: str
    raw_text: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: float
    model: str


class LLMClientProtocol(Protocol):
    async def generate_sql(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
    ) -> LLMResponse:
        ...


_SQL_FENCE_RE = re.compile(r"```(?:sql)?\s*(.*?)```", re.IGNORECASE | re.DOTALL)
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.IGNORECASE | re.DOTALL)


def extract_sql_from_text(text: str) -> tuple[str, str]:
    """Extract SQL and optional reasoning from JSON or markdown-fenced LLM output."""
    cleaned = text.strip()

    # 1. Try direct JSON or fenced JSON
    json_candidate = cleaned
    json_match = _JSON_FENCE_RE.search(cleaned)
    if json_match:
        json_candidate = json_match.group(1)
    if json_candidate.startswith("{") and json_candidate.endswith("}"):
        try:
            data = json.loads(json_candidate)
            if isinstance(data, dict) and isinstance(data.get("sql"), str):
                return data["sql"].strip().rstrip(";") + ";", str(data.get("reasoning", ""))
        except json.JSONDecodeError:
            pass

    # 2. Try ```sql ... ``` fence
    sql_match = _SQL_FENCE_RE.search(cleaned)
    if sql_match:
        sql_body = sql_match.group(1).strip()
        return sql_body, ""

    # 3. Heuristic: grab from first WITH / SELECT keyword
    stmt_match = re.search(r"\b(WITH|SELECT)\b", cleaned, re.IGNORECASE)
    if stmt_match:
        return cleaned[stmt_match.start() :].strip(), ""

    return cleaned, ""


class OpenAICompatibleLLMClient:
    """Async OpenAI/Gemini/Groq/Together/Ollama/vLLM client using httpx."""

    def __init__(
        self,
        provider: str = "openai",
        base_url: str = "https://api.openai.com/v1",
        api_key: str = "",
        model: str = "gpt-4o-mini",
        timeout_seconds: float = 20.0,
    ) -> None:
        self.provider = provider.lower()
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds),
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    def _resolved_base_url(self) -> str:
        if self.provider == "ollama" and not self.base_url.endswith("/v1"):
            return f"{self.base_url}/v1"
        if self.provider == "gemini" and "generativelanguage.googleapis.com" in self.base_url and "openai" not in self.base_url:
            return "https://generativelanguage.googleapis.com/v1beta/openai"
        return self.base_url

    async def generate_sql(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.0,
    ) -> LLMResponse:
        t0 = time.perf_counter()
        url = f"{self._resolved_base_url()}/chat/completions"
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": temperature,
            "max_tokens": 160,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if self.provider in {"openai", "groq", "together", "gemini", "ollama"}:
            payload["response_format"] = {"type": "json_object"}

        resp = await self._client.post(url, headers=headers, json=payload)
        if resp.status_code == 400 and "response_format" in payload:
            # Fallback if provider/model rejects json_object
            payload.pop("response_format", None)
            resp = await self._client.post(url, headers=headers, json=payload)

        resp.raise_for_status()
        data = resp.json()
        raw_text = str(data["choices"][0]["message"]["content"] or "")
        usage = data.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
        completion_tokens = int(usage.get("completion_tokens") or 0)
        sql, reasoning = extract_sql_from_text(raw_text)
        # Strip trailing semicolon for clean sqlglot parsing consistency
        sql = sql.strip().rstrip(";").strip()
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return LLMResponse(
            sql=sql,
            reasoning=reasoning,
            raw_text=raw_text,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=elapsed_ms,
            model=self.model,
        )
