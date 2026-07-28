"""
LLM Service
===========
Location: app/services/llm_service.py

Unified wrapper for Claude, Groq, OpenAI.
All agents call this — never import SDKs directly in agents.

Usage:
    from app.services.llm_service import LLMService
    llm    = LLMService()
    text   = llm.generate("Your prompt here")
    parsed = llm.generate_json("Return JSON for...")
"""

# ── Phase 5 Prompts ────────────────────────────────────────────────────────────

DIFF_PROMPT = """
You are a corrigendum diff agent. Compare the original tender summary with the provided corrigendum text chunk.

Original summary:
{original_summary}

Corrigendum chunk:
{corrigendum_chunk}

Task: Identify CHANGES, ADDITIONS, or REMOVALS. For each change, output JSON in this format:
{{
  "changes": [
    {{
      "clause": "string",
      "change_type": "MODIFIED | ADDED | REMOVED",
      "original_value": "string or null",
      "new_value": "string or null",
      "severity": "CRITICAL | MINOR | INFO",
      "affects_eligibility": bool,
      "affects_timeline": bool,
      "affects_budget": bool,
      "summary": "one-line plain description"
    }}
  ]
}}

Rules:
1. Return ONLY valid JSON. No conversational filler or text before/after.
2. Be extremely concise in 'summary' and 'new_value' fields.
3. If no changes in this chunk, return {{"changes": []}}.
"""

import hashlib
import json
import re
import time
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from app.core.config import settings
from app.core.logger import get_logger

logger = get_logger(__name__)

# ── Module-level LRU response cache (thread-safe) ──────────────────────────────
_CACHE: OrderedDict = OrderedDict()
_CACHE_LOCK  = threading.Lock()
_CACHE_MAX   = 200  # max entries before LRU eviction
_CACHE_HITS  = 0
_CACHE_MISSES = 0


def _cache_key(prompt: str, system: str, max_tokens: int) -> str:
    content = f"{prompt}|||{system}|||{max_tokens}"
    return hashlib.md5(content.encode(), usedforsecurity=False).hexdigest()


def _cache_get(key: str):
    global _CACHE_HITS, _CACHE_MISSES
    with _CACHE_LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
            _CACHE_HITS += 1
            return _CACHE[key]
        _CACHE_MISSES += 1
    return None


def get_cache_stats() -> dict:
    """Return current LRU cache metrics (size, hits, misses)."""
    with _CACHE_LOCK:
        return {
            "size":     len(_CACHE),
            "hits":     _CACHE_HITS,
            "misses":   _CACHE_MISSES,
            "hit_rate": round(_CACHE_HITS / (_CACHE_HITS + _CACHE_MISSES), 3)
                        if (_CACHE_HITS + _CACHE_MISSES) else 0.0,
        }


def _cache_set(key: str, value: str) -> None:
    with _CACHE_LOCK:
        if key in _CACHE:
            _CACHE.move_to_end(key)
        _CACHE[key] = value
        if len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)


@dataclass
class TokenUsage:
    """Accumulates token consumption across all LLM calls in one service instance."""
    input_tokens:  int = 0
    output_tokens: int = 0

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens

    def log_summary(self) -> None:
        logger.info(
            f"[LLM] Token usage — input: {self.input_tokens:,} | "
            f"output: {self.output_tokens:,} | total: {self.total:,}"
        )


class LLMService:
    """
    Single interface for all LLM calls.
    Reads LLM_PROVIDER from .env → routes to correct API.
    Auto-fallback: if primary fails → tries Groq → then OpenAI → raises.

    Clients are created once in __init__ and reused across all calls.
    Token usage is tracked per service instance.
    """

    def __init__(self, provider: str = None):
        self.provider = (provider or settings.LLM_PROVIDER).lower()
        self.usage = TokenUsage()
        self._claude_client = None
        self._groq_client   = None
        self._openai_client = None
        self._init_clients()
        logger.info(f"[LLM] Provider: {self.provider.upper()}")

    def _init_clients(self) -> None:
        """Instantiate SDK clients once; reuse for the lifetime of this service."""
        timeout = float(settings.LLM_REQUEST_TIMEOUT)

        if settings.ANTHROPIC_API_KEY:
            try:
                import anthropic
                self._claude_client = anthropic.Anthropic(
                    api_key=settings.ANTHROPIC_API_KEY,
                    timeout=timeout,
                )
            except ImportError:
                logger.warning("[LLM] anthropic package not installed — Claude unavailable")

        if settings.GROQ_API_KEY:
            try:
                from groq import Groq
                self._groq_client = Groq(
                    api_key=settings.GROQ_API_KEY,
                    timeout=timeout,
                )
            except ImportError:
                logger.warning("[LLM] groq package not installed — Groq unavailable")

        if settings.OPENAI_API_KEY:
            try:
                from openai import OpenAI
                self._openai_client = OpenAI(
                    api_key=settings.OPENAI_API_KEY,
                    timeout=timeout,
                )
            except ImportError:
                logger.warning("[LLM] openai package not installed — OpenAI unavailable")

    # ─────────────────────────────────────────────────────────────────────────
    # PUBLIC METHODS
    # ─────────────────────────────────────────────────────────────────────────

    def generate(self, prompt: str, system: str = "", max_tokens: int = None) -> str:
        """
        Send a prompt to the LLM and get a text response.

        Args:
            prompt:     Main instruction / user message
            system:     System prompt (optional context setter)
            max_tokens: Override default token limit

        Returns:
            str: Raw LLM response text
        """
        mt = max_tokens or settings.MAX_TOKENS

        if settings.LLM_CACHE_ENABLED:
            key = _cache_key(prompt, system, mt)
            cached = _cache_get(key)
            if cached is not None:
                logger.debug("[LLM] Cache hit — skipping API call")
                return cached

        try:
            if self.provider == "claude":
                result = self._call_claude(prompt, system, mt)
            elif self.provider == "groq":
                result = self._call_groq(prompt, system, mt)
            elif self.provider == "openai":
                result = self._call_openai(prompt, system, mt)
            else:
                raise ValueError(f"Unknown LLM provider: {self.provider}")

            if settings.LLM_CACHE_ENABLED:
                _cache_set(key, result)
            return result

        except Exception as primary_error:
            logger.error(f"[LLM] {self.provider} failed: {primary_error}")

            tried  = [self.provider]
            errors = {self.provider: str(primary_error)}

            for fallback in ("groq", "openai", "claude"):
                if fallback in tried:
                    continue
                caller = getattr(self, f"_call_{fallback}", None)
                if caller is None:
                    continue
                key_attr = {
                    "claude": "ANTHROPIC_API_KEY",
                    "groq":   "GROQ_API_KEY",
                    "openai": "OPENAI_API_KEY",
                }[fallback]
                if not getattr(settings, key_attr, None):
                    logger.info(f"[LLM] Skipping {fallback} fallback — no {key_attr} set.")
                    continue

                logger.info(f"[LLM] Trying {fallback} as fallback...")
                try:
                    return caller(prompt, system, mt)
                except Exception as fb_err:
                    logger.error(f"[LLM] {fallback} fallback failed: {fb_err}")
                    tried.append(fallback)
                    errors[fallback] = str(fb_err)

            raise RuntimeError(self._friendly_exhaustion_message(errors))

    @staticmethod
    def _friendly_exhaustion_message(errors: dict) -> str:
        lines = ["", "=" * 66, "All LLM providers failed. Here's what to do:", "=" * 66]
        for provider, err in errors.items():
            short = str(err).splitlines()[0][:160]
            lines.append(f"  - {provider.upper():<7} : {short}")
        lines += [
            "",
            "Unblock options (pick one):",
            "  1. Top up Claude credits  https://console.anthropic.com/settings/billing",
            "  2. Upgrade Groq to Dev tier  https://console.groq.com/settings/billing",
            "  3. Add an OpenAI key to .env (OPENAI_API_KEY=sk-...)",
            "  4. Wait for Groq daily reset (UTC midnight).",
            "=" * 66,
        ]
        return "\n".join(lines)

    def generate_json(self, prompt: str, system: str = "", max_tokens: int = None) -> dict:
        """
        Send a prompt and parse the response as JSON.
        Retries up to 3 times; injects a correction hint from attempt 2 onward.
        Returns {} on all-failed.
        """
        _correction = (
            "\n\n⚠ Your last response was not valid JSON. "
            "Return ONLY the JSON object — no explanation, no markdown, no text outside the braces."
        )
        _backoff = [0, 1, 2]  # seconds to wait before attempt 1, 2, 3

        for attempt in range(1, 4):
            if attempt > 1:
                time.sleep(_backoff[attempt - 1])

            try:
                effective_prompt = prompt + (_correction if attempt > 1 else "")
                raw    = self.generate(effective_prompt, system, max_tokens=max_tokens)
                clean  = self._extract_json(raw)
                result = json.loads(clean)
                if attempt > 1:
                    logger.debug(f"[LLM] JSON parsed on retry attempt {attempt}")
                return result

            except json.JSONDecodeError as e:
                logger.warning(f"[LLM] JSON parse failed (attempt {attempt}/3): {e}")
                if attempt == 3:
                    logger.error("[LLM] All JSON parse attempts failed — returning {}")
                    return {}

        return {}

    # ─────────────────────────────────────────────────────────────────────────
    # PROVIDER IMPLEMENTATIONS
    # ─────────────────────────────────────────────────────────────────────────

    def _call_claude(self, prompt: str, system: str, max_tokens: int) -> str:
        if self._claude_client is None:
            raise RuntimeError("Claude client not initialised — check ANTHROPIC_API_KEY")

        kwargs = {
            "model":      "claude-opus-4-5",
            "max_tokens": max_tokens,
            "messages":   [{"role": "user", "content": prompt}],
        }
        if system:
            kwargs["system"] = system

        logger.info(f"[LLM] Claude API call | max_tokens={max_tokens}")
        response = self._claude_client.messages.create(**kwargs)

        # Track token usage
        if hasattr(response, "usage"):
            self.usage.input_tokens  += response.usage.input_tokens
            self.usage.output_tokens += response.usage.output_tokens
            logger.debug(
                f"[LLM] Claude tokens — in:{response.usage.input_tokens} "
                f"out:{response.usage.output_tokens}"
            )

        return response.content[0].text

    def _call_groq(self, prompt: str, system: str, max_tokens: int) -> str:
        if self._groq_client is None:
            raise RuntimeError("Groq client not initialised — check GROQ_API_KEY")

        model    = settings.GROQ_MODEL
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        logger.info(f"[LLM] Groq API call | model={model} | max_tokens={max_tokens}")

        try:
            response = self._groq_client.chat.completions.create(
                model=model, messages=messages, max_tokens=max_tokens,
            )
            if hasattr(response, "usage") and response.usage:
                self.usage.input_tokens  += response.usage.prompt_tokens or 0
                self.usage.output_tokens += response.usage.completion_tokens or 0
            return response.choices[0].message.content

        except Exception as primary_error:
            error_str  = str(primary_error).lower()
            is_ratelimit = "rate_limit" in error_str or "429" in error_str
            if not is_ratelimit:
                raise

            alt_model = (
                "llama-3.3-70b-versatile"
                if model == "llama-3.1-8b-instant"
                else "llama-3.1-8b-instant"
            )
            logger.warning(f"[LLM] {model} rate-limited; trying {alt_model}...")
            response = self._groq_client.chat.completions.create(
                model=alt_model, messages=messages, max_tokens=max_tokens,
            )
            if hasattr(response, "usage") and response.usage:
                self.usage.input_tokens  += response.usage.prompt_tokens or 0
                self.usage.output_tokens += response.usage.completion_tokens or 0
            return response.choices[0].message.content

    def _call_openai(self, prompt: str, system: str, max_tokens: int) -> str:
        if self._openai_client is None:
            raise RuntimeError("OpenAI client not initialised — check OPENAI_API_KEY")

        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        logger.info(f"[LLM] OpenAI API call | model=gpt-4o | max_tokens={max_tokens}")
        response = self._openai_client.chat.completions.create(
            model="gpt-4o", messages=messages, max_tokens=max_tokens,
        )
        if hasattr(response, "usage") and response.usage:
            self.usage.input_tokens  += response.usage.prompt_tokens or 0
            self.usage.output_tokens += response.usage.completion_tokens or 0
        return response.choices[0].message.content

    # ─────────────────────────────────────────────────────────────────────────
    # HELPERS
    # ─────────────────────────────────────────────────────────────────────────

    def _extract_json(self, text: str) -> str:
        """
        Robustly extract a JSON payload from raw LLM output.

        Handles:
          • ```json / ```JSON / ``` markdown fences
          • Prose before or after the JSON object
          • Fallback: first { ... last } extraction
        """
        # Strip markdown fences (case-insensitive)
        cleaned = re.sub(r'^```(?:json|JSON)?\s*\n?', '', text.strip())
        cleaned = re.sub(r'\n?```\s*$', '', cleaned.strip()).strip()

        # Quick exit: already valid JSON
        try:
            json.loads(cleaned)
            return cleaned
        except json.JSONDecodeError:
            pass

        # Extract outermost JSON object {...} or array [...]
        for opener, closer in [('{', '}'), ('[', ']')]:
            start = cleaned.find(opener)
            end   = cleaned.rfind(closer)
            if start != -1 and end > start:
                candidate = cleaned[start:end + 1]
                try:
                    json.loads(candidate)
                    return candidate
                except json.JSONDecodeError:
                    continue

        return cleaned  # Return as-is; json.loads in caller will raise
