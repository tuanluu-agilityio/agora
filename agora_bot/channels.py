"""Cấu hình group (channel) đọc từ channels.yaml."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from .personas import GUIDE_ID, PersonaRegistry


@dataclass
class ChannelConfig:
    key: str
    title: str
    time_mode: str
    members: list[str]          # đã gồm Người Dẫn Đường
    max_speakers: int
    allow_guests: bool

    @property
    def philosophers(self) -> list[str]:
        return [m for m in self.members if m != GUIDE_ID]


class ChannelDirectory:
    def __init__(self, configs: dict[str, ChannelConfig], fallback: ChannelConfig):
        self.configs = configs
        self.fallback = fallback

    @classmethod
    def load(cls, path: Path, registry: PersonaRegistry) -> "ChannelDirectory":
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        defaults = data.get("defaults", {})
        always = list(defaults.get("always_present", [GUIDE_ID]))
        all_ids = [pid for pid in registry.personas if pid not in always]

        def build(key: str, spec: dict) -> ChannelConfig:
            members = spec.get("members", "all")
            members = all_ids if members == "all" else list(members)
            unknown = [m for m in members if m not in registry.personas]
            if unknown:
                raise ValueError(f"channels.yaml (#{key}): không có persona {unknown}")
            return ChannelConfig(
                key=key,
                title=spec.get("title", key),
                time_mode=spec.get("time_mode", "xuyen_thoi_gian"),
                members=always + [m for m in members if m not in always],
                max_speakers=int(spec.get("max_speakers", defaults.get("max_speakers", 3))),
                allow_guests=bool(spec.get("allow_guests", defaults.get("allow_guests", True))),
            )

        configs = {key: build(key, spec or {}) for key, spec in (data.get("channels") or {}).items()}
        # Channel không có trong cấu hình (vd #general) -> mọi triết gia, xuyên thời gian.
        fallback = build("_khac", {"title": "Agora", "members": "all", "time_mode": "xuyen_thoi_gian"})
        return cls(configs, fallback)

    def for_name(self, channel_name: str) -> ChannelConfig:
        cfg = self.configs.get(channel_name)
        if cfg:
            return cfg
        return ChannelConfig(**{**self.fallback.__dict__, "key": channel_name, "title": channel_name})
