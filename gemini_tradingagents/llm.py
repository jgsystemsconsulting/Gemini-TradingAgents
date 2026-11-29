"""OpenAI-compatible chat client (9router or any /v1 endpoint): plain HTTPS (no SDK), disk cache, token and cost accounting, dry-run mode.

Forked from upstream: upstream spoke the Gemini v1beta REST shape; every direct model call now goes
to GD_LLM_BASE_URL (default http://127.0.0.1:20128/v1) in OpenAI chat-completions format.
Class names kept (Gemini/GeminiError) so call sites stay untouched.
"""
import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from .roles import PRICES

BASE_URL = os.environ.get("GD_LLM_BASE_URL", "http://127.0.0.1:20128/v1")
CACHE_DIR = Path(os.environ.get("GD_CACHE_DIR", ".gd_cache"))


class GeminiError(RuntimeError):
    pass


class Usage:
    def __init__(self):
        self.rows = []  # (role, model, in_tokens, out_tokens, usd, seconds)

    def add(self, role, model, tin, tout, secs):
        pin, pout = PRICES.get(model, (0.0, 0.0))
        usd = tin / 1e6 * pin + tout / 1e6 * pout
        self.rows.append((role, model, tin, tout, usd, secs))

    def table(self):
        lines = ["| Role | Model | Input tokens | Output tokens | Cost (USD) | Seconds |", "|---|---|---|---|---|---|"]
        for r in self.rows:
            lines.append(f"| {r[0]} | {r[1]} | {r[2]:,} | {r[3]:,} | {r[4]:.4f} | {r[5]:.1f} |")
        tot = sum(r[4] for r in self.rows)
        lines.append(f"| **Total** | | {sum(r[2] for r in self.rows):,} | {sum(r[3] for r in self.rows):,} | **{tot:.4f}** | {sum(r[5] for r in self.rows):.1f} |")
        return "\n".join(lines)


class Gemini:
    """One client for every role. `dry_run` returns a placeholder instead of calling the API."""

    def __init__(self, api_key=None, dry_run=False, use_cache=True):
        self.api_key = api_key or os.environ.get("GD_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY") or os.environ.get("GEMINI_API_KEY")
        self.dry_run = dry_run
        self.use_cache = use_cache
        self.usage = Usage()
        if not dry_run and not self.api_key:
            raise SystemExit("No GD_LLM_API_KEY found. Put the router key in .env (see .env.example) or run with --dry-run.")

    def ask(self, role, model, system, prompt, json_mode=False, schema=None):
        json_mode = json_mode or schema is not None
        key = hashlib.sha256(json.dumps([model, system, prompt, json_mode, schema]).encode()).hexdigest()[:24]
        cpath = CACHE_DIR / f"{key}.json"
        if self.use_cache and cpath.exists() and not self.dry_run:
            hit = json.loads(cpath.read_text(encoding="utf-8"))
            self.usage.add(role + " (cached)", model, 0, 0, 0.0)
            return hit["text"]
        if self.dry_run:
            text = f"[dry-run: {role} on {model}; prompt was {len(prompt):,} chars]"
            if json_mode:
                text = json.dumps({"dry_run": True, "role": role, "verdict": "NO-GO", "reasons": ["dry run, no model called"]})
            self.usage.add(role + " (dry-run, input estimate)", model, len(prompt) // 4, 0, 0.0)
            return text
        messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        body = {"model": model, "messages": messages}
        if json_mode:
            body["response_format"] = {"type": "json_object"}
            if schema:  # shape guidance in-band; the server only guarantees valid JSON, Python still validates
                messages[0]["content"] += ("\nRespond with ONLY one JSON object having exactly these fields and enum values "
                                           "(never echo the schema itself, no commentary):\n" + json.dumps(schema))
        req = urllib.request.Request(
            f"{BASE_URL}/chat/completions",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"},
        )
        t0 = time.time()
        for attempt in range(4):
            try:
                with urllib.request.urlopen(req, timeout=300) as r:
                    raw = r.read().decode("utf-8", errors="replace").strip()
                # 9router appends an SSE terminator after streamed upstreams ("}data: [DONE]")
                if raw.endswith("data: [DONE]"):
                    raw = raw[: -len("data: [DONE]")].strip()
                data = json.loads(raw)
                break
            except urllib.error.HTTPError as e:
                msg = e.read().decode(errors="ignore")[:400]
                if e.code in (429, 500, 503) and attempt < 3:
                    time.sleep(2 ** attempt * 3)
                    continue
                raise GeminiError(f"LLM API error {e.code} for {model} ({role}): {msg[:200]}")
        choices = data.get("choices") or []
        if not choices:
            raise GeminiError(f"LLM API returned no choices for {model} ({role}): {json.dumps(data)[:200]}")
        text = choices[0].get("message", {}).get("content") or ""
        um = data.get("usage", {})
        details = um.get("completion_tokens_details") or {}
        self.usage.add(role, model, um.get("prompt_tokens", 0), um.get("completion_tokens", 0) + details.get("reasoning_tokens", 0), time.time() - t0)
        if self.use_cache:
            CACHE_DIR.mkdir(exist_ok=True)
            cpath.write_text(json.dumps({"model": model, "text": text}), encoding="utf-8")
        return text


def parse_json(text):
    """Models sometimes wrap JSON in ``` fences; strip them before parsing."""
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1].rsplit("```", 1)[0]
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        return {"verdict": "NO-GO", "reasons": ["model returned unparseable JSON"], "raw": text[:2000]}
