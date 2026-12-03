"""Trò chuyện với các triết gia ngay trên terminal, không cần Slack.

Dùng để thử và tinh chỉnh persona:
    python -m agora_bot.cli                 # channel dai-hoi
    python -m agora_bot.cli --channel phuong-dong

Trong lúc chat:
    Kant, Mill: có nên nói dối để cứu bạn không?
    /debate Tự do ý chí có tồn tại? | Spinoza, Sartre | 2
    /moi        (bắt đầu cuộc trò chuyện mới)
    /thoat
"""

from __future__ import annotations

import argparse
import logging
import textwrap
import time

from .channels import ChannelDirectory
from .config import load_settings
from .conversation import Turn
from .engine import Engine
from .llm import Claude
from .personas import GUIDE_ID, Persona, PersonaRegistry


def main() -> None:
    parser = argparse.ArgumentParser(description="Chat với các triết gia Agora trên terminal")
    parser.add_argument("--channel", default="dai-hoi", help="tên group trong channels.yaml")
    parser.add_argument("-v", "--verbose", action="store_true", help="in log (router, chi phí)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="  · %(name)s: %(message)s")

    settings = load_settings(require_slack=False)
    registry = PersonaRegistry.load(settings.personas_dir)
    cfg = ChannelDirectory.load(settings.channels_file, registry).for_name(args.channel)
    claude = Claude(settings)
    engine = Engine(registry, claude)
    turns: list[Turn] = []

    def post(persona: Persona, text: str) -> Turn:
        print(f"\n{persona.display_name}:")
        for para in text.split("\n"):
            print(textwrap.fill(para, width=100, initial_indent="  ", subsequent_indent="  ") if para else "")
        turn = Turn(f"{time.time():.6f}", persona.id, persona.display_name, text)
        turns.append(turn)
        return turn

    print(f"Agora: #{cfg.key} ({cfg.title}). Thành viên: "
          + ", ".join(registry.get(m).display_name for m in cfg.members))
    print("Gõ /thoat để thoát, /moi để bắt đầu lại.\n")

    while True:
        try:
            text = input("\nBạn: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        if text in ("/thoat", "/quit", "/exit"):
            break
        if text == "/moi":
            turns.clear()
            print("(Đã bắt đầu cuộc trò chuyện mới)")
            continue
        try:
            if text.startswith("/debate"):
                parts = [p.strip() for p in text[len("/debate"):].split("|")]
                topic = parts[0]
                names = next((p for p in parts[1:] if p and not p.isdigit()), "")
                rounds = next((int(p) for p in parts[1:] if p.isdigit()), 2)
                if names:
                    speakers, unknown = registry.resolve_list(names)
                    speakers = [s for s in speakers if s != GUIDE_ID]
                    if unknown:
                        print(f"Không nhận ra: {', '.join(unknown)}")
                        continue
                else:
                    speakers = engine.router.choose_debaters(cfg, topic, 3)
                turns.clear()
                post(registry.guide, f"Tranh luận: {topic}. Tham gia: "
                     + ", ".join(registry.get(s).display_name for s in speakers))
                engine.debate(cfg, topic, speakers, max(1, min(rounds, 5)),
                              fetch=lambda: list(turns), post=post)
            else:
                turns.append(Turn(f"{time.time():.6f}", None, "Người dùng", text))
                engine.answer(cfg, turns, text, post=post)
        except Exception as exc:  # noqa: BLE001
            print(f"\n[Lỗi] {type(exc).__name__}: {exc}")
        if args.verbose:
            print(f"\n  · chi phí ước tính hôm nay: ${claude.budget.spent_today:.3f}")

    print("\nTạm biệt!")


if __name__ == "__main__":
    main()
