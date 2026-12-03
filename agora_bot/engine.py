"""Logic hội thoại, không phụ thuộc Slack (dùng chung cho bot Slack và CLI)."""

from __future__ import annotations

import logging
from typing import Callable

from .channels import ChannelConfig
from .conversation import Turn, build_turn_prompt, strip_self_label
from .llm import Claude
from .personas import GUIDE_ID, Persona, PersonaRegistry
from .router import Router

log = logging.getLogger(__name__)

PostFn = Callable[[Persona, str], Turn]
FetchFn = Callable[[], list[Turn]]

QA_INSTRUCTION = (
    "Hãy đáp lại tin nhắn mới nhất của người dùng. Nếu sau tin đó đã có triết gia khác trả lời trước bạn, "
    "đừng lặp lại ý họ: hãy phản biện, bổ sung, hoặc nhìn từ một góc khác, và gọi tên họ khi phản biện. "
    "Nếu bạn đồng ý với ai, nói rõ bạn khác họ ở điểm nào."
)


def debate_instruction(topic: str, rnd: int, total: int, interjection: bool) -> str:
    text = f"Đây là cuộc tranh luận về chủ đề: «{topic}». Vòng {rnd}/{total}. "
    if rnd == 1:
        text += ("Hãy nêu lập trường của bạn rõ ràng, có lý lẽ. Nếu đã có người nói trước bạn, "
                 "phản biện ít nhất một điểm của họ. ")
    elif rnd < total:
        text += ("Hãy phản biện trực tiếp ít nhất một người đã nói (gọi tên họ) và đào sâu chỗ bất đồng, "
                 "đừng nhắc lại lập trường cũ. ")
    else:
        text += ("Đây là vòng cuối: chốt lại lập trường của bạn trong vài câu. Có thể thừa nhận điểm mạnh "
                 "của đối phương, nhưng nói rõ vì sao bạn vẫn giữ quan điểm. ")
    text += "Giữ ngắn gọn, khoảng 80–150 từ."
    if interjection:
        text = ("Người dùng vừa chen vào cuộc tranh luận (tin [Người dùng] gần nhất): hãy trả lời họ trước, "
                "rồi mới tiếp tục tranh luận. ") + text
    return text


def summary_instruction(topic: str) -> str:
    return (f"Cuộc tranh luận về «{topic}» vừa kết thúc. Hãy tóm tắt cho người dùng theo đúng cấu trúc "
            "tóm tắt trong hướng dẫn của bạn (câu hỏi gốc, mỗi người nói gì, điểm bất đồng cốt lõi, câu hỏi cho bạn).")


class Engine:
    def __init__(self, registry: PersonaRegistry, claude: Claude):
        self.registry = registry
        self.claude = claude
        self.router = Router(claude, registry)

    def speak(self, persona_id: str, cfg: ChannelConfig, turns: list[Turn], instruction: str) -> str:
        persona = self.registry.get(persona_id)
        system = self.registry.system_prompt(
            persona, channel_name=cfg.key, member_ids=cfg.members, time_mode=cfg.time_mode
        )
        text = self.claude.speak(system, build_turn_prompt(persona, turns, instruction))
        return strip_self_label(persona, text)

    def pick_responders(self, cfg: ChannelConfig, turns: list[Turn], latest_text: str,
                        explicit: list[str] | None = None) -> list[str]:
        """explicit: triết gia được @nhắc trực tiếp (app riêng), luôn ưu tiên."""
        addressed = list(explicit or [])
        for pid in self.registry.parse_addressed(latest_text)[0]:
            if pid not in addressed:
                addressed.append(pid)
        if not addressed and not latest_text.strip():
            return [GUIDE_ID]   # chỉ @Agora mà không hỏi gì -> Người Dẫn Đường chào và hướng dẫn
        if addressed:
            if not cfg.allow_guests:
                addressed = [p for p in addressed if p in cfg.members]
            if addressed:
                return addressed
        return self.router.choose_responders(cfg, turns)

    def answer(self, cfg: ChannelConfig, turns: list[Turn], latest_text: str, post: PostFn,
               explicit: list[str] | None = None) -> None:
        """Trả lời tin mới nhất của người dùng: chọn người nói rồi lần lượt nói."""
        speakers = self.pick_responders(cfg, turns, latest_text, explicit)
        for pid in speakers:
            text = self.speak(pid, cfg, turns, QA_INSTRUCTION)
            if text:
                turns.append(post(self.registry.get(pid), text))

    def debate(self, cfg: ChannelConfig, topic: str, speakers: list[str], rounds: int,
               fetch: FetchFn, post: PostFn) -> None:
        """Chạy tranh luận nhiều vòng; mỗi lượt đọc lại thread để thấy người dùng chen vào."""
        last_seen = None
        for rnd in range(1, rounds + 1):
            for pid in speakers:
                turns = fetch()
                interjection = any(
                    t.is_user and (last_seen is None or float(t.ts) > float(last_seen)) for t in turns
                )
                if turns:
                    last_seen = turns[-1].ts
                text = self.speak(pid, cfg, turns, debate_instruction(topic, rnd, rounds, interjection))
                if text:
                    last_seen = post(self.registry.get(pid), text).ts
        turns = fetch()
        summary = self.speak(GUIDE_ID, cfg, turns, summary_instruction(topic))
        if summary:
            post(self.registry.guide, summary)
