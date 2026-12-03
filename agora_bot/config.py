"""Đọc cấu hình từ biến môi trường (file .env)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    slack_bot_token: str
    slack_app_token: str
    model: str
    router_model: str
    persona_effort: str
    router_effort: str
    max_tokens: int
    history_limit: int
    daily_budget_usd: float
    price_input_per_mtok: float
    price_output_per_mtok: float
    personas_dir: Path
    channels_file: Path
    # Triết gia có Slack app riêng: persona_id -> (bot token xoxb-, app token xapp-)
    persona_apps: dict[str, tuple[str, str]]


def _persona_apps_from_env() -> dict[str, tuple[str, str]]:
    """Đọc các cặp SLACK_BOT_TOKEN__KANT / SLACK_APP_TOKEN__KANT trong .env."""
    apps = {}
    prefix = "SLACK_BOT_TOKEN__"
    for name, bot in os.environ.items():
        if name.startswith(prefix) and bot.strip():
            key = name[len(prefix):]
            app = os.environ.get(f"SLACK_APP_TOKEN__{key}", "").strip()
            if not app:
                raise SystemExit(f"Có {name} nhưng thiếu SLACK_APP_TOKEN__{key} trong .env")
            apps[key.lower()] = (bot.strip(), app)
    return apps


def _env(name: str, default: str) -> str:
    return os.environ.get(name, "").strip() or default


def load_settings(require_slack: bool = True) -> Settings:
    missing = []
    if require_slack:
        for name in ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN"):
            if not os.environ.get(name):
                missing.append(name)
    if missing:
        raise SystemExit(
            f"Thiếu biến môi trường: {', '.join(missing)}. "
            "Hãy tạo file .env từ .env.example (xem README.md)."
        )

    return Settings(
        slack_bot_token=os.environ.get("SLACK_BOT_TOKEN", ""),
        slack_app_token=os.environ.get("SLACK_APP_TOKEN", ""),
        model=_env("AGORA_MODEL", "claude-opus-5-5"),
        router_model=_env("AGORA_ROUTER_MODEL", "claude-opus-5-5"),
        persona_effort=_env("AGORA_PERSONA_EFFORT", "medium"),
        router_effort=_env("AGORA_ROUTER_EFFORT", "low"),
        max_tokens=int(_env("AGORA_MAX_TOKENS", "8000")),
        history_limit=int(_env("AGORA_HISTORY_LIMIT", "30")),
        daily_budget_usd=float(_env("AGORA_DAILY_BUDGET_USD", "5")),
        price_input_per_mtok=float(_env("AGORA_PRICE_INPUT_PER_MTOK", "4")),
        price_output_per_mtok=float(_env("AGORA_PRICE_OUTPUT_PER_MTOK", "20")),
        personas_dir=ROOT / "personas",
        channels_file=ROOT / "channels.yaml",
        persona_apps=_persona_apps_from_env() if require_slack else {},
    )
