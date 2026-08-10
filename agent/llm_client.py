"""Single OpenAI-SDK client for all configured LLM providers.

Gemini and Groq both expose OpenAI-compatible endpoints, so we don't need a
separate SDK — just point base_url at the provider and use its API key. Shared
by the agent service, model-governance scripts, and the demo scripts so there
is exactly one place that knows how to reach each provider.
"""
import os
import time
from openai import OpenAI, RateLimitError

_ENDPOINTS = {
    "openai": {"base_url": None, "api_key_env": "OPENAI_API_KEY"},
    "gemini": {
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "api_key_env": "GEMINI_API_KEY",
    },
    "groq": {"base_url": "https://api.groq.com/openai/v1", "api_key_env": "GROQ_API_KEY"},
}


def is_provider_configured(provider: str) -> bool:
    """Return True if `provider` is known and its API key env var is non-empty."""
    cfg = _ENDPOINTS.get(provider)
    if not cfg:
        return False
    return bool(os.environ.get(cfg["api_key_env"], "").strip())


def get_client(provider: str) -> OpenAI:
    if provider not in _ENDPOINTS:
        raise ValueError(f"unknown provider '{provider}', expected one of {list(_ENDPOINTS)}")
    cfg = _ENDPOINTS[provider]
    api_key = os.environ.get(cfg["api_key_env"])
    if not api_key:
        raise RuntimeError(f"{cfg['api_key_env']} is not set — copy .env.example to .env and fill it in")
    kwargs = {"api_key": api_key, "timeout": 30.0, "max_retries": 0}
    if cfg["base_url"]:
        kwargs["base_url"] = cfg["base_url"]
    return OpenAI(**kwargs)


def chat(provider: str, model_id: str, prompt: str, system: str | None = None) -> str:
    """One real, non-streaming chat completion. Used wherever we need a plain
    text-in/text-out call (MLflow pyfunc model, demo scripts)."""
    client = get_client(provider)
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    for attempt in range(3):
        try:
            resp = client.chat.completions.create(model=model_id, messages=messages, temperature=0.2)
            return resp.choices[0].message.content or ""
        except RateLimitError:
            if attempt == 2:
                raise
            time.sleep(15 * (attempt + 1))
