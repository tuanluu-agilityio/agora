"""Nạp persona từ thư mục personas/ và nhận diện tên triết gia trong tin nhắn."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import yaml

GUIDE_ID = "nguoi_dan_duong"

# Tên gọi khác mà người dùng có thể gõ (ngoài name / display_name / id).
EXTRA_ALIASES: dict[str, list[str]] = {
    "socrates": ["Xô-crát", "Socrate"],
    "aristotle": ["Aristoteles", "A-ri-xtốt", "Aristote"],
    "marx": ["Mác", "Các Mác"],
    "khong_tu": ["Khổng Phu Tử", "Khổng Khâu"],
    "lao_tu": ["Lão Đam"],
    "trang_tu": ["Trang Chu"],
    "han_phi_tu": ["Hàn Phi"],
    "vuong_duong_minh": ["Vương Thủ Nhân"],
    "tran_nhan_tong": ["Điều Ngự Giác Hoàng", "Phật hoàng Trần Nhân Tông"],
    "marcus_aurelius": ["Marcus"],
    "beauvoir": ["Simone"],
    GUIDE_ID: ["Dẫn Đường", "Người dẫn đường", "guide"],
}


def normalize(text: str) -> str:
    """Chuẩn hoá để so sánh tên: bỏ dấu, chữ thường, gộp khoảng trắng."""
    text = text.replace("đ", "d").replace("Đ", "D").replace("ø", "o").replace("Ø", "O")
    text = unicodedata.normalize("NFD", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    text = re.sub(r"[_\-\.]+", " ", text.lower())
    return re.sub(r"\s+", " ", text).strip()


@dataclass
class Persona:
    id: str
    name: str
    display_name: str
    icon_emoji: str
    group: str
    era: str
    school: str
    rivals: list[str]
    topics: list[str]
    body: str
    aliases: set[str] = field(default_factory=set)

    @property
    def is_guide(self) -> bool:
        return self.id == GUIDE_ID

    def short_card(self) -> str:
        """Một dòng mô tả cho router."""
        topics = ", ".join(self.topics[:6])
        return f"- {self.id}: {self.display_name} ({self.school}; {self.era}). Chủ đề: {topics}"


_FRONTMATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*\n(.*)\Z", re.DOTALL)


def _parse_file(path: Path) -> Persona:
    raw = path.read_text(encoding="utf-8")
    m = _FRONTMATTER.match(raw)
    if not m:
        raise ValueError(f"{path.name}: thiếu phần frontmatter '---'")
    meta = yaml.safe_load(m.group(1)) or {}
    persona = Persona(
        id=meta["id"],
        name=meta["name"],
        display_name=meta.get("display_name") or meta["name"],
        icon_emoji=meta.get("icon_emoji") or ":speech_balloon:",
        group=meta.get("group", ""),
        era=str(meta.get("era", "")),
        school=str(meta.get("school", "")),
        rivals=list(meta.get("rivals") or []),
        topics=list(meta.get("topics") or []),
        body=m.group(2).strip(),
    )
    if persona.id != path.stem:
        raise ValueError(f"{path.name}: id '{persona.id}' không khớp tên file")

    aliases = {persona.id, persona.name, persona.display_name, *EXTRA_ALIASES.get(persona.id, [])}
    # Tên phương Tây: cho phép gọi bằng họ (Camus, Sartre, Arendt…)
    if persona.group != "phuong-dong" and not persona.is_guide:
        aliases.add(persona.name.split()[-1])
    persona.aliases = {normalize(a) for a in aliases if a}
    return persona


class PersonaRegistry:
    def __init__(self, personas: dict[str, Persona], shared_rules: str):
        self.personas = personas
        self.shared_rules = shared_rules
        self._alias_index: dict[str, str] = {}
        for p in personas.values():
            for a in p.aliases:
                self._alias_index.setdefault(a, p.id)

    @classmethod
    def load(cls, directory: Path) -> "PersonaRegistry":
        personas = {}
        for path in sorted(directory.glob("*.md")):
            if path.name.startswith("_"):
                continue
            p = _parse_file(path)
            personas[p.id] = p
        if GUIDE_ID not in personas:
            raise ValueError(f"Thiếu persona {GUIDE_ID}.md")
        shared = (directory / "_shared_rules.md").read_text(encoding="utf-8")
        # Bỏ đoạn ghi chú '> ...' dành cho người đọc file, không gửi cho model
        shared = re.sub(r"^>.*\n", "", shared, flags=re.MULTILINE)
        return cls(personas, shared)

    def get(self, persona_id: str) -> Persona:
        return self.personas[persona_id]

    @property
    def guide(self) -> Persona:
        return self.personas[GUIDE_ID]

    def resolve(self, name: str) -> str | None:
        """Tên người dùng gõ -> id persona (khớp chính xác sau khi bỏ dấu)."""
        return self._alias_index.get(normalize(name))

    def resolve_list(self, text: str) -> tuple[list[str], list[str]]:
        """'Kant, Mill và Lão Tử' -> (ids tìm thấy, tên không nhận ra)."""
        parts = re.split(r",|;|&|/|\+|\bvà\b|\band\b|\bvoi\b|\bvới\b", text)
        found, unknown = [], []
        for part in parts:
            part = part.strip()
            if not part:
                continue
            pid = self.resolve(part)
            if pid:
                if pid not in found:
                    found.append(pid)
            else:
                unknown.append(part)
        return found, unknown

    def parse_addressed(self, text: str) -> tuple[list[str], str]:
        """Nhận diện kiểu gọi đích danh ở đầu tin: 'Kant, Mill: câu hỏi…'.

        Chỉ coi là gọi đích danh khi MỌI phần trước dấu ':' đều là tên triết gia,
        để tránh nhầm với câu bình thường có dấu hai chấm.
        """
        m = re.match(r"^\s*(?:hỏi|hoi|mời|moi)?\s*([^:\n]{1,120}):\s*(.+)$", text, re.DOTALL | re.IGNORECASE)
        if not m:
            return [], text
        found, unknown = self.resolve_list(m.group(1))
        if found and not unknown:
            return found, m.group(2).strip()
        return [], text

    def system_prompt(self, persona: Persona, *, channel_name: str, member_ids: list[str], time_mode: str) -> str:
        members = ", ".join(self.personas[m].display_name for m in member_ids if m != persona.id)
        shared = (
            self.shared_rules.replace("{channel_name}", channel_name)
            .replace("{channel_members}", members or "(không có ai khác)")
            .replace("{time_mode}", time_mode)
        )
        body = persona.body
        if persona.is_guide:
            everyone = ", ".join(p.display_name for p in self.personas.values() if not p.is_guide)
            body = body.replace("{all_members}", everyone)
        return f"{shared}\n\n---\n\n# Nhân vật của bạn: {persona.display_name}\n\n{body}\n"
