from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from .profile import resolve_profile_path


ROOT_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    api_key: str
    model: str
    base_url: str | None
    profile_path: Path
    max_results: int = 10
    max_tool_rounds: int = 30


def load_settings() -> Settings:
    load_dotenv(ROOT_DIR / ".env")
    provider = os.getenv("AI_PROVIDER", "openrouter").strip().casefold()
    if provider == "openrouter":
        api_key = os.getenv("OPENROUTER_API_KEY", "").strip()
        model = os.getenv("OPENROUTER_MODEL", "openrouter/free").strip()
        base_url = "https://openrouter.ai/api/v1"
        key_name = "OPENROUTER_API_KEY"
    elif provider == "openai":
        api_key = os.getenv("OPENAI_API_KEY", "").strip()
        model = os.getenv("OPENAI_MODEL", "gpt-6.3-astra").strip()
        base_url = None
        key_name = "OPENAI_API_KEY"
    else:
        raise RuntimeError("AI_PROVIDER must be either 'openrouter' or 'openai'.")
    if not api_key:
        raise RuntimeError(f"{key_name} is missing. Copy .env.example to .env and add your API key.")
    return Settings(
        api_key=api_key,
        model=model,
        base_url=base_url,
        profile_path=resolve_profile_path(ROOT_DIR)[0],
    )
