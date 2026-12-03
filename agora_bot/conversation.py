"""Đọc lịch sử thread từ Slack và dựng prompt cho triết gia."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass

from .personas import Persona, PersonaRegistry

METADATA_EVENT = "agora_persona"
USER_LABEL = "Người dùng"


@dataclass
class Turn:
    ts: str
    speaker_id: str | None      # None = người dùng
    label: str
    text: str

    @property
    def is_user(self) -> bool:
        return self.speaker_id is None


def clean_slack_text(text: str, mention_names: dict[str, str] | None = None) -> str:
    """Làm sạch text Slack. mention_names: user_id -> tên thay thế ('' để xoá, vd @Agora)."""
    for uid, name in (mention_names or {}).items():
        text = text.replace(f"<@{uid}>", name)
    # <https://link|nhãn> -> nhãn ; <https://link> -> link
    text = re.sub(r"<(https?://[^|>]+)\|([^>]+)>", r"\2", text)
    text = re.sub(r"<(https?://[^>]+)>", r"\1", text)
    return re.sub(r"[ \t]{2,}", " ", html.unescape(text)).strip()


def messages_to_turns(messages: list[dict], registry: PersonaRegistry, *,
                      mention_names: dict[str, str], bot_users: dict[str, str]) -> list[Turn]:
    """Nhận diện ai nói câu nào.

    bot_users: user_id của bot triết gia có app riêng -> persona id.
    Tin của Agora/triết gia luôn kèm metadata; bot_users là đường dự phòng.
    """
    turns: list[Turn] = []
    for m in messages:
        meta = m.get("metadata") or {}
        pid = None
        if meta.get("event_type") == METADATA_EVENT:
            pid = (meta.get("event_payload") or {}).get("persona_id")
        elif m.get("bot_id") and m.get("user") in bot_users:
            pid = bot_users[m["user"]]
        if pid:
            if pid in registry.personas:
                p = registry.get(pid)
                turns.append(Turn(m["ts"], pid, p.display_name, clean_slack_text(m.get("text", ""), mention_names)))
            continue
        if m.get("bot_id") or m.get("subtype"):
            continue  # bot khác hoặc tin hệ thống
        text = clean_slack_text(m.get("text", ""), mention_names)
        if text:
            turns.append(Turn(m["ts"], None, USER_LABEL, text))
    return turns


def _trim(turns: list[Turn], limit: int) -> list[Turn]:
    if len(turns) > limit:
        turns = turns[:1] + turns[-(limit - 1):]   # luôn giữ tin mở đầu
    return turns


def fetch_thread(client, registry: PersonaRegistry, *, channel: str, thread_ts: str, limit: int,
                 mention_names: dict[str, str], bot_users: dict[str, str]) -> list[Turn]:
    """Lấy toàn bộ một thread."""
    messages: list[dict] = []
    cursor = None
    while True:
        resp = client.conversations_replies(
            channel=channel, ts=thread_ts, include_all_metadata=True, limit=200, cursor=cursor
        )
        messages.extend(resp.get("messages", []))
        cursor = (resp.get("response_metadata") or {}).get("next_cursor")
        if not resp.get("has_more") or not cursor:
            break
    turns = messages_to_turns(messages, registry, mention_names=mention_names, bot_users=bot_users)
    return _trim(turns, limit)


def fetch_recent(client, registry: PersonaRegistry, *, channel: str, limit: int,
                 mention_names: dict[str, str], bot_users: dict[str, str]) -> list[Turn]:
    """Lấy các tin gần nhất của một cuộc trò chuyện (dùng cho tin nhắn riêng/DM)."""
    resp = client.conversations_history(channel=channel, include_all_metadata=True, limit=limit)
    messages = list(reversed(resp.get("messages", [])))   # API trả về mới nhất trước
    return messages_to_turns(messages, registry, mention_names=mention_names, bot_users=bot_users)


def render_transcript(turns: list[Turn]) -> str:
    if not turns:
        return "(chưa có gì)"
    return "\n\n".join(f"[{t.label}]: {t.text}" for t in turns)


def build_turn_prompt(persona: Persona, turns: list[Turn], instruction: str) -> str:
    return (
        "Cuộc trò chuyện trong thread này tới giờ:\n"
        f"<transcript>\n{render_transcript(turns)}\n</transcript>\n\n"
        f"{instruction}\n\n"
        f"Bây giờ đến lượt bạn, {persona.display_name}. Chỉ viết lời nói của bạn: "
        "không ghi tên mình ở đầu, không mô tả hành động trong ngoặc."
    )


def strip_self_label(persona: Persona, text: str) -> str:
    """Bỏ tiền tố '[Kant]:' nếu model lỡ tự ghi."""
    for label in {persona.display_name, persona.name}:
        text = re.sub(rf"^\s*\[?\*?{re.escape(label)}\*?\]?\s*:\s*", "", text)
    return text.strip()
