"""Bộ điều phối: chọn triết gia nào lên tiếng."""

from __future__ import annotations

import logging

from .channels import ChannelConfig
from .conversation import Turn, render_transcript
from .llm import Claude
from .personas import GUIDE_ID, PersonaRegistry

log = logging.getLogger(__name__)

# Số triết gia router chọn trong trường hợp thường; chỉ vượt mức này (tới max_speakers
# của channel) khi người dùng muốn nghe nhiều quan điểm.
DEFAULT_SPEAKERS = 3

_ROUTER_RULES = """Bạn là bộ điều phối của Agora, một nhóm chat Slack nơi người dùng (người mới học triết) trò chuyện với các triết gia.
Nhiệm vụ: đọc tin nhắn mới nhất của người dùng và chọn AI sẽ trả lời, theo THỨ TỰ lên tiếng.

Quy tắc:
1. Nếu người dùng gọi tên cụ thể một hay nhiều nhân vật, chọn đúng những người đó (kể cả khi họ không thuộc channel, nếu có trong danh sách khách mời).
2. Nếu người dùng đang đáp lại trực tiếp một triết gia vừa nói trong thread, chọn triết gia đó; có thể thêm MỘT người có góc nhìn đối lập nếu thật sự đáng.
3. Nếu người dùng hỏi nghĩa thuật ngữ, nhờ tóm tắt, hỏi nên hỏi ai, hỏi cách dùng Agora, hoặc chỉ chào hỏi xã giao: chỉ chọn nguoi_dan_duong.
4. Nếu người dùng có dấu hiệu khủng hoảng tinh thần, tuyệt vọng hay muốn tự làm hại bản thân: chỉ chọn nguoi_dan_duong.
5. Còn lại: chọn từ 1 đến {base_speakers} triết gia LIÊN QUAN nhất và có góc nhìn KHÁC NHAU rõ rệt (ưu tiên đối lập). Câu hỏi đơn giản thì 1–2 người là đủ. Không chọn nguoi_dan_duong trong trường hợp này.
6. Nếu người dùng muốn nghe NHIỀU quan điểm (vd "mọi người nghĩ sao", "các triết gia khác thì sao", "cho mình nghe nhiều góc nhìn", "ai cũng được, càng nhiều càng tốt") hoặc nêu một con số cụ thể, được chọn nhiều hơn, tối đa {max_speakers} người. Mỗi người phải mang một góc nhìn thật sự khác, không chọn người chỉ lặp lại ý người trước.
7. Chỉ dùng id trong danh sách bên dưới.

Thành viên channel #{channel}:
{members}
{guests}"""

_DEBATE_RULES = """Bạn là bộ điều phối của Agora. Người dùng muốn xem một cuộc tranh luận về chủ đề dưới đây.
Hãy chọn đúng {n} triết gia trong danh sách có lập trường KHÁC NHAU NHẤT về chủ đề này, sao cho cuộc tranh luận sôi nổi và giúp người mới thấy nhiều hướng suy nghĩ. Không chọn nguoi_dan_duong.
Sắp xếp theo thứ tự nên lên tiếng.

Danh sách:
{members}"""


def _schema(allowed: list[str]) -> dict:
    return {
        "type": "object",
        "properties": {
            "speakers": {"type": "array", "items": {"type": "string", "enum": allowed}},
            "reason": {"type": "string"},
        },
        "required": ["speakers", "reason"],
        "additionalProperties": False,
    }


class Router:
    def __init__(self, claude: Claude, registry: PersonaRegistry):
        self.claude = claude
        self.registry = registry

    def _cards(self, ids: list[str]) -> str:
        return "\n".join(self.registry.get(i).short_card() for i in ids)

    def choose_responders(self, cfg: ChannelConfig, turns: list[Turn]) -> list[str]:
        guests = [p for p in self.registry.personas if p not in cfg.members] if cfg.allow_guests else []
        system = _ROUTER_RULES.format(
            base_speakers=min(DEFAULT_SPEAKERS, max(cfg.max_speakers, 1)),
            max_speakers=max(cfg.max_speakers, 1),
            channel=cfg.key,
            members=self._cards(cfg.members),
            guests=("\nKhách mời (CHỈ chọn khi người dùng gọi đích danh):\n" + self._cards(guests)) if guests else "",
        )
        prompt = (
            "Thread tới giờ (tin cuối cùng là tin mới nhất của người dùng):\n"
            f"<transcript>\n{render_transcript(turns[-12:])}\n</transcript>"
        )
        allowed = cfg.members + guests
        try:
            result = self.claude.choose_json(system, prompt, _schema(allowed))
        except Exception:
            log.exception("Router lỗi, chuyển cho Người Dẫn Đường")
            return [GUIDE_ID]
        log.info("router -> %s (%s)", result.get("speakers"), result.get("reason"))
        speakers: list[str] = []
        for pid in result.get("speakers", []):
            if pid in allowed and pid not in speakers:
                speakers.append(pid)
        # Giới hạn số người nói (người dùng gọi đích danh thì đã xử lý trước router)
        speakers = speakers[: max(cfg.max_speakers, 1)]
        return speakers or [GUIDE_ID]

    def choose_debaters(self, cfg: ChannelConfig, topic: str, n: int) -> list[str]:
        system = _DEBATE_RULES.format(n=n, members=self._cards(cfg.philosophers))
        try:
            result = self.claude.choose_json(system, f"Chủ đề tranh luận: {topic}", _schema(cfg.philosophers))
        except Exception:
            log.exception("Router lỗi khi chọn người tranh luận")
            return cfg.philosophers[:n]
        picked: list[str] = []
        for pid in result.get("speakers", []):
            if pid in cfg.philosophers and pid not in picked:
                picked.append(pid)
        return picked[:n] or cfg.philosophers[:n]
