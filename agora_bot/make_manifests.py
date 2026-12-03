"""Tạo Slack App Manifest cho các triết gia muốn có app riêng.

    python -m agora_bot.make_manifests            # tạo cho tất cả triết gia
    python -m agora_bot.make_manifests kant camus # chỉ vài người

Kết quả: slack_manifests/<id>.yaml. Mỗi file dán vào api.slack.com/apps -> From a manifest.
"""

from __future__ import annotations

import sys

import yaml

from .config import ROOT
from .personas import GUIDE_ID, Persona, PersonaRegistry

GROUP_COLORS = {
    "tay-co-dai": "#7a4b2a",
    "phuong-dong": "#8c2f2f",
    "can-dai": "#2f4f7a",
    "hien-dai": "#3d3d3d",
}


def manifest(p: Persona) -> dict:
    return {
        "display_information": {
            "name": p.display_name[:35],
            "description": f"{p.school} · Agora"[:140],
            "background_color": GROUP_COLORS.get(p.group, "#3b2f2a"),
        },
        "features": {
            "app_home": {
                "home_tab_enabled": False,
                "messages_tab_enabled": True,            # cho phép nhắn riêng (DM)
                "messages_tab_read_only_enabled": False,
            },
            "bot_user": {"display_name": p.display_name[:80], "always_online": True},
        },
        "oauth_config": {
            "scopes": {
                "bot": [
                    "app_mentions:read",   # nhận @Tên
                    "channels:history",    # đọc thread để nhớ cuộc trò chuyện
                    "channels:read",       # biết đang ở group nào
                    "chat:write",          # gửi tin
                    "im:history",          # đọc tin nhắn riêng
                    "reactions:write",     # hiện 🤔 khi đang nghĩ
                ]
            }
        },
        "settings": {
            "event_subscriptions": {"bot_events": ["app_mention", "message.im"]},
            "interactivity": {"is_enabled": False},
            "org_deploy_enabled": False,
            "socket_mode_enabled": True,
            "token_rotation_enabled": False,
        },
    }


def main() -> None:
    registry = PersonaRegistry.load(ROOT / "personas")
    wanted = sys.argv[1:] or [pid for pid in registry.personas if pid != GUIDE_ID]
    out_dir = ROOT / "slack_manifests"
    out_dir.mkdir(exist_ok=True)
    for pid in wanted:
        if pid not in registry.personas or pid == GUIDE_ID:
            print(f"Bỏ qua '{pid}' (không có persona hoặc không cần app riêng)")
            continue
        p = registry.get(pid)
        header = (f"# Slack App Manifest cho {p.display_name} (Agora)\n"
                  "# Dán vào https://api.slack.com/apps -> Create New App -> From a manifest -> YAML\n"
                  f"# Sau khi cài, thêm vào .env:\n"
                  f"#   SLACK_BOT_TOKEN__{pid.upper()}=xoxb-...\n"
                  f"#   SLACK_APP_TOKEN__{pid.upper()}=xapp-...\n")
        body = yaml.safe_dump(manifest(p), allow_unicode=True, sort_keys=False)
        (out_dir / f"{pid}.yaml").write_text(header + body, encoding="utf-8")
        print(f"Đã tạo slack_manifests/{pid}.yaml")


if __name__ == "__main__":
    main()
