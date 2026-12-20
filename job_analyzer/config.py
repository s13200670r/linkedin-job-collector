from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv


ROOT_DIR = Path(__file__).resolve().parent.parent


def load_env() -> None:
    """Load an optional, untracked .env (for example ANTHROPIC_API_KEY) without overriding real variables."""
    load_dotenv(ROOT_DIR / ".env", override=False)
