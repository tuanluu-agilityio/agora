"""Gọi Claude API: sinh lời thoại triết gia, điều phối (router), theo dõi chi phí."""

from __future__ import annotations

import datetime as dt
import json
import logging
import threading

import anthropic

from .config import Settings

log = logging.getLogger(__name__)

# Các model hỗ trợ tham số `fallbacks` phía server (tự chạy lại trên model khác
# nếu model chính từ chối một yêu cầu vô hại do bộ lọc an toàn quá nhạy).
_FALLBACK_MODELS = ("claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5")
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


class BudgetExceeded(Exception):
    pass


class Refused(Exception):
    pass


class DailyBudget:
    """Ước tính chi phí theo ngày từ `usage` và chặn khi vượt trần."""

    def __init__(self, limit_usd: float, price_in: float, price_out: float):
        self.limit = limit_usd
        self.price_in = price_in
        self.price_out = price_out
        self._day = dt.date.today()
        self._spent = 0.0
        self._lock = threading.Lock()

    def _roll(self) -> None:
        today = dt.date.today()
        if today != self._day:
            self._day, self._spent = today, 0.0

    def check(self) -> None:
        with self._lock:
            self._roll()
            if self.limit > 0 and self._spent >= self.limit:
                raise BudgetExceeded(f"Đã dùng ~${self._spent:.2f} hôm nay (trần ${self.limit:.2f})")

    def add(self, usage) -> float:
        cache_write = getattr(usage, "cache_creation_input_tokens", 0) or 0
        cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
        cost = (
            (usage.input_tokens + cache_write * 1.25 + cache_read * 0.1) * self.price_in
            + usage.output_tokens * self.price_out
        ) / 1_000_000
        with self._lock:
            self._roll()
            self._spent += cost
            spent = self._spent
        log.info(
            "usage in=%s out=%s cache_read=%s cache_write=%s ~$%.4f (hôm nay ~$%.2f)",
            usage.input_tokens, usage.output_tokens, cache_read, cache_write, cost, spent,
        )
        return cost

    @property
    def spent_today(self) -> float:
        with self._lock:
            self._roll()
            return self._spent


class Claude:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.client = anthropic.Anthropic(max_retries=3)
        self.budget = DailyBudget(
            settings.daily_budget_usd, settings.price_input_per_mtok, settings.price_output_per_mtok
        )

    @staticmethod
    def _fallback_kwargs(model: str) -> dict:
        if model.startswith(_FALLBACK_MODELS):
            return {"betas": [_FALLBACK_BETA], "fallbacks": "default"}
        return {}

    def _create(self, *, model: str, effort: str, system: str, user_content: str,
                max_tokens: int, output_format: dict | None = None):
        self.budget.check()
        output_config: dict = {"effort": effort}
        if output_format:
            output_config["format"] = output_format
        response = self.client.beta.messages.create(
            model=model,
            max_tokens=max_tokens,
            # System prompt (quy tắc chung + persona) ổn định -> cache để rẻ và nhanh hơn.
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            output_config=output_config,
            messages=[{"role": "user", "content": user_content}],
            **self._fallback_kwargs(model),
        )
        self.budget.add(response.usage)
        if response.stop_reason == "refusal":
            raise Refused(getattr(response.stop_details, "category", None) or "refusal")
        text = "".join(b.text for b in response.content if b.type == "text").strip()
        if response.stop_reason == "max_tokens":
            log.warning("Câu trả lời bị cắt do max_tokens (request_id=%s)", response._request_id)
        return text

    def speak(self, system: str, user_content: str) -> str:
        return self._create(
            model=self.settings.model,
            effort=self.settings.persona_effort,
            system=system,
            user_content=user_content,
            max_tokens=self.settings.max_tokens,
        )

    def choose_json(self, system: str, user_content: str, schema: dict) -> dict:
        text = self._create(
            model=self.settings.router_model,
            effort=self.settings.router_effort,
            system=system,
            user_content=user_content,
            max_tokens=4000,
            output_format={"type": "json_schema", "schema": schema},
        )
        return json.loads(text)
