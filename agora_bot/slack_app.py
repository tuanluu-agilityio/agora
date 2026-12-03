"""Kết nối Slack (Bolt, Socket Mode).

Phương án lai:
- App chung "Agora": @Agora, /debate, /trietgia, nói thay mọi triết gia chưa có app riêng.
- Một số triết gia có app riêng (@Kant, @Nietzsche…): gọi trực tiếp, nhắn riêng (DM).
Tất cả chạy trong MỘT chương trình; mỗi tin nhắn chỉ được xử lý một lần dù nhiều app cùng nhận.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections import OrderedDict, defaultdict
from dataclasses import dataclass

from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from .channels import ChannelConfig, ChannelDirectory
from .config import Settings, load_settings
from .conversation import (METADATA_EVENT, USER_LABEL, Turn, clean_slack_text, fetch_recent,
                           fetch_thread)
from .engine import Engine
from .llm import BudgetExceeded, Claude, Refused
from .personas import GUIDE_ID, Persona, PersonaRegistry

log = logging.getLogger("agora")

THINKING_REACTION = "thinking_face"
POST_INTERVAL_SEC = 1.1   # Slack giới hạn khoảng 1 tin/giây mỗi channel
MAX_DEBATERS = 5
MAX_ROUNDS = 5
DM_HISTORY_LIMIT = 30

DEBATE_USAGE = (
    "*Cách dùng /debate*\n"
    "`/debate Chủ đề` (Agora tự chọn 3 người đối lập nhất)\n"
    "`/debate Chủ đề | Socrates, Nietzsche, Lão Tử` (tự chọn người)\n"
    "`/debate Chủ đề | Kant, Mill | 3` (thêm số vòng, tối đa 5, mặc định 2)"
)

DM_INSTRUCTION = (
    "Đây là cuộc trò chuyện riêng (tin nhắn trực tiếp) giữa bạn và người dùng, không có triết gia nào khác. "
    "Hãy đáp lại tin nhắn mới nhất của họ một cách tự nhiên, theo đúng con người bạn."
)


@dataclass
class Identity:
    """Một Slack app đang kết nối: app chung Agora (persona_id=None) hoặc app của một triết gia."""
    persona_id: str | None
    app: App
    client: WebClient
    bot_user_id: str
    app_token: str

    @property
    def label(self) -> str:
        return self.persona_id or "agora"


class SlackAgora:
    def __init__(self, settings: Settings, registry: PersonaRegistry,
                 channels: ChannelDirectory, engine: Engine):
        self.settings = settings
        self.registry = registry
        self.channels = channels
        self.engine = engine

        self.main = self._connect(None, settings.slack_bot_token, settings.slack_app_token)
        self.persona_apps: dict[str, Identity] = {}
        for pid, (bot_token, app_token) in settings.persona_apps.items():
            if pid not in registry.personas:
                log.warning("Bỏ qua token cho '%s': không có personas/%s.md", pid, pid)
                continue
            if pid == GUIDE_ID:
                log.warning("Người Dẫn Đường đã nói qua app Agora, không cần app riêng. Bỏ qua.")
                continue
            self.persona_apps[pid] = self._connect(pid, bot_token, app_token)

        # user_id của bot triết gia -> persona id ; user_id -> tên để làm sạch text
        self.bot_users = {i.bot_user_id: pid for pid, i in self.persona_apps.items()}
        self.mention_names = {self.main.bot_user_id: ""}
        self.mention_names.update({uid: registry.get(pid).display_name for uid, pid in self.bot_users.items()})

        self._channel_names: dict[str, str] = {}
        self._locks: dict[tuple[str, str], threading.Lock] = defaultdict(threading.Lock)
        self._guard = threading.Lock()
        self._seen: OrderedDict[tuple[str, str], None] = OrderedDict()
        self._active_debates: set[tuple[str, str]] = set()
        self._fallback_warned: set[tuple[str, str]] = set()

        self._register_main()
        for ident in self.persona_apps.values():
            self._register_persona(ident)

    # ---------- khởi tạo ----------

    @staticmethod
    def _connect(persona_id: str | None, bot_token: str, app_token: str) -> Identity:
        app = App(token=bot_token)
        bot_user_id = app.client.auth_test()["user_id"]
        return Identity(persona_id, app, app.client, bot_user_id, app_token)

    def start(self) -> None:
        identities = [self.main, *self.persona_apps.values()]
        for ident in identities:
            SocketModeHandler(ident.app, ident.app_token).connect()
        log.info("Agora sẵn sàng: %d nhân vật; app riêng: %s; channel cấu hình: %s",
                 len(self.registry.personas),
                 ", ".join(self.registry.get(p).display_name for p in self.persona_apps) or "(chưa có)",
                 ", ".join(self.channels.configs))
        threading.Event().wait()

    # ---------- tiện ích ----------

    def _first_time(self, channel: str, ts: str) -> bool:
        """Chống xử lý trùng: nhiều app có thể cùng nhận một tin nhắn."""
        key = (channel, ts)
        with self._guard:
            if key in self._seen:
                return False
            self._seen[key] = None
            while len(self._seen) > 5000:
                self._seen.popitem(last=False)
            return True

    def _lock(self, channel: str, thread_ts: str) -> threading.Lock:
        with self._guard:
            return self._locks[(channel, thread_ts)]

    def channel_config(self, client: WebClient, channel_id: str) -> ChannelConfig:
        name = self._channel_names.get(channel_id)
        if name is None:
            try:
                name = client.conversations_info(channel=channel_id)["channel"]["name"]
            except SlackApiError:
                name = channel_id
            self._channel_names[channel_id] = name
        return self.channels.for_name(name)

    def mentioned_personas(self, text: str) -> list[str]:
        found = []
        for uid in re.findall(r"<@([A-Z0-9]+)(?:\|[^>]*)?>", text):
            pid = self.bot_users.get(uid)
            if pid and pid not in found:
                found.append(pid)
        return found

    def post(self, channel: str, thread_ts: str | None, persona: Persona, text: str) -> Turn:
        """Gửi lời của một nhân vật: bằng app riêng nếu có, nếu không thì qua Agora."""
        metadata = {"event_type": METADATA_EVENT, "event_payload": {"persona_id": persona.id}}
        common = dict(channel=channel, thread_ts=thread_ts, text=text, metadata=metadata,
                      unfurl_links=False, unfurl_media=False)
        ident = self.persona_apps.get(persona.id)
        resp = None
        if ident:
            try:
                resp = ident.client.chat_postMessage(**common)
            except SlackApiError as exc:
                if exc.response.get("error") not in ("not_in_channel", "channel_not_found"):
                    raise
                if (persona.id, channel) not in self._fallback_warned:
                    self._fallback_warned.add((persona.id, channel))
                    log.warning("@%s chưa ở channel %s; tạm nói qua Agora. Gõ /invite @%s trong channel đó.",
                                persona.display_name, channel, persona.display_name)
        if resp is None:
            resp = self.main.client.chat_postMessage(
                **common, username=persona.display_name, icon_emoji=persona.icon_emoji
            )
        time.sleep(POST_INTERVAL_SEC)
        return Turn(resp["ts"], persona.id, persona.display_name, text)

    @staticmethod
    def _react(client: WebClient, channel: str, ts: str, add: bool) -> None:
        try:
            if add:
                client.reactions_add(channel=channel, timestamp=ts, name=THINKING_REACTION)
            else:
                client.reactions_remove(channel=channel, timestamp=ts, name=THINKING_REACTION)
        except SlackApiError:
            pass

    def _problem_text(self, exc: Exception) -> str:
        if isinstance(exc, BudgetExceeded):
            return ("Hôm nay Agora đã chạm trần chi phí đã đặt, nên các triết gia xin nghỉ tới ngày mai. "
                    "Bạn có thể tăng `AGORA_DAILY_BUDGET_USD` trong file .env nếu muốn.")
        if isinstance(exc, Refused):
            return "Câu này mình chưa thể chuyển tới các triết gia được. Bạn thử diễn đạt theo cách khác nhé."
        return "Xin lỗi, Agora vừa gặp trục trặc kỹ thuật. Bạn thử lại sau ít phút nhé."

    def _post_problem(self, channel: str, thread_ts: str | None, exc: Exception) -> None:
        try:
            self.post(channel, thread_ts, self.registry.guide, self._problem_text(exc))
        except SlackApiError:
            log.exception("Không gửi được thông báo lỗi")

    # ---------- tin nhắn trong channel ----------

    def on_user_event(self, event: dict, receiver: Identity) -> None:
        """Điểm vào chung cho mọi tin nhắn người dùng, từ bất kỳ app nào."""
        if event.get("subtype") or event.get("bot_id"):
            return
        channel, ts = event["channel"], event["ts"]
        if not self._first_time(channel, ts):
            return
        if event.get("channel_type") == "im":
            if receiver.persona_id:
                self.handle_dm(event, receiver)
            return
        self.handle_channel_message(event, receiver)

    def handle_channel_message(self, event: dict, receiver: Identity) -> None:
        channel, ts = event["channel"], event["ts"]
        thread_ts = event.get("thread_ts") or ts
        if (channel, thread_ts) in self._active_debates:
            return   # vòng tranh luận sẽ tự đọc tin chen ngang này

        raw = event.get("text", "")
        explicit = self.mentioned_personas(raw)
        agora_mentioned = f"<@{self.main.bot_user_id}>" in raw
        client = receiver.client

        if not explicit and not agora_mentioned and not event.get("thread_ts"):
            return   # tin thường ở channel, không gọi ai

        with self._lock(channel, thread_ts):
            turns = fetch_thread(client, self.registry, channel=channel, thread_ts=thread_ts,
                                 limit=self.settings.history_limit,
                                 mention_names=self.mention_names, bot_users=self.bot_users)
            # Tin trong thread mà không gọi ai: chỉ trả lời nếu là thread Agora đang tham gia.
            if not explicit and not agora_mentioned and not any(not t.is_user for t in turns):
                return
            # @Tên được thay bằng tên triết gia, @Agora bị xoá (xem mention_names)
            latest_text = clean_slack_text(raw, self.mention_names)
            if not any(t.ts == ts for t in turns) and latest_text:
                turns.append(Turn(ts, None, USER_LABEL, latest_text))

            self._react(client, channel, ts, add=True)
            try:
                cfg = self.channel_config(client, channel)
                self.engine.answer(
                    cfg, turns, latest_text,
                    post=lambda persona, text: self.post(channel, thread_ts, persona, text),
                    explicit=explicit,
                )
            except Exception as exc:   # noqa: BLE001 - luôn báo lại cho người dùng
                log.exception("Lỗi khi trả lời")
                self._post_problem(channel, thread_ts, exc)
            finally:
                self._react(client, channel, ts, add=False)

    # ---------- tin nhắn riêng (DM) với triết gia có app riêng ----------

    def handle_dm(self, event: dict, ident: Identity) -> None:
        channel, ts = event["channel"], event["ts"]
        thread_ts = event.get("thread_ts")
        persona = self.registry.get(ident.persona_id)
        cfg = ChannelConfig(key=f"tin-nhan-rieng-voi-{persona.id}", title=f"Trò chuyện riêng với {persona.display_name}",
                            time_mode="xuyen_thoi_gian", members=[persona.id], max_speakers=1, allow_guests=False)
        with self._lock(channel, thread_ts or "dm"):
            self._react(ident.client, channel, ts, add=True)
            try:
                if thread_ts:
                    turns = fetch_thread(ident.client, self.registry, channel=channel, thread_ts=thread_ts,
                                         limit=self.settings.history_limit,
                                         mention_names=self.mention_names, bot_users=self.bot_users)
                else:
                    turns = fetch_recent(ident.client, self.registry, channel=channel, limit=DM_HISTORY_LIMIT,
                                         mention_names=self.mention_names, bot_users=self.bot_users)
                if not any(t.ts == ts for t in turns):
                    turns.append(Turn(ts, None, USER_LABEL, clean_slack_text(event.get("text", ""), self.mention_names)))
                text = self.engine.speak(persona.id, cfg, turns, DM_INSTRUCTION)
                if text:
                    ident.client.chat_postMessage(
                        channel=channel, thread_ts=thread_ts, text=text, unfurl_links=False,
                        metadata={"event_type": METADATA_EVENT, "event_payload": {"persona_id": persona.id}},
                    )
            except Exception as exc:   # noqa: BLE001
                log.exception("Lỗi khi trả lời tin nhắn riêng")
                try:
                    ident.client.chat_postMessage(channel=channel, thread_ts=thread_ts, text=self._problem_text(exc))
                except SlackApiError:
                    pass
            finally:
                self._react(ident.client, channel, ts, add=False)

    # ---------- tranh luận ----------

    def parse_debate(self, text: str, cfg: ChannelConfig) -> tuple[str, list[str], int, str | None]:
        """Trả về (chủ đề, người tranh luận, số vòng, lỗi)."""
        text = clean_slack_text(text, self.mention_names)   # cho phép gõ @Kant trong /debate
        parts = [p.strip() for p in text.split("|")]
        topic, names, rounds = parts[0], "", 2
        for p in parts[1:]:
            if re.fullmatch(r"\d+", p):
                rounds = int(p)
            elif p:
                names = p
        rounds = max(1, min(rounds, MAX_ROUNDS))
        if not topic:
            return "", [], rounds, DEBATE_USAGE
        if not names:
            n = min(3, len(cfg.philosophers))
            return topic, self.engine.router.choose_debaters(cfg, topic, n), rounds, None
        speakers, unknown = self.registry.resolve_list(names.replace("@", ""))
        speakers = [s for s in speakers if s != GUIDE_ID]
        if not cfg.allow_guests:
            speakers = [s for s in speakers if s in cfg.members]
        if unknown:
            return topic, [], rounds, f"Mình không nhận ra: {', '.join(unknown)}. Gõ `/trietgia` để xem tên các triết gia."
        if len(speakers) < 2:
            return topic, [], rounds, "Cần ít nhất 2 triết gia để tranh luận."
        return topic, speakers[:MAX_DEBATERS], rounds, None

    def run_debate(self, channel: str, topic: str, speakers: list[str], rounds: int, cfg: ChannelConfig) -> None:
        names = ", ".join(self._name_or_mention(s) for s in speakers)
        intro = (f"*Tranh luận:* {topic}\n*Tham gia:* {names}\n*Số vòng:* {rounds}\n"
                 "_Bạn có thể chen vào bất cứ lúc nào bằng cách trả lời trong thread này._")
        root = self.post(channel, None, self.registry.guide, intro)
        key = (channel, root.ts)
        self._active_debates.add(key)
        try:
            with self._lock(*key):
                self.engine.debate(
                    cfg, topic, speakers, rounds,
                    fetch=lambda: fetch_thread(self.main.client, self.registry, channel=channel, thread_ts=root.ts,
                                               limit=self.settings.history_limit,
                                               mention_names=self.mention_names, bot_users=self.bot_users),
                    post=lambda persona, text: self.post(channel, root.ts, persona, text),
                )
        except Exception as exc:   # noqa: BLE001
            log.exception("Lỗi trong tranh luận")
            self._post_problem(channel, root.ts, exc)
        finally:
            self._active_debates.discard(key)

    def _name_or_mention(self, pid: str) -> str:
        ident = self.persona_apps.get(pid)
        return f"<@{ident.bot_user_id}>" if ident else self.registry.get(pid).display_name

    # ---------- đăng ký handler ----------

    def _register_main(self) -> None:
        app, ident = self.main.app, self.main

        @app.event("app_mention")
        def on_mention(event):
            self.on_user_event(event, ident)

        @app.event("message")
        def on_message(event):
            self.on_user_event(event, ident)

        @app.command("/debate")
        def on_debate(ack, command, respond):
            ack()
            channel = command["channel_id"]
            cfg = self.channel_config(ident.client, channel)
            try:
                topic, speakers, rounds, error = self.parse_debate(command.get("text", "").strip(), cfg)
            except Exception as exc:   # noqa: BLE001
                log.exception("Lỗi khi chuẩn bị tranh luận")
                respond(response_type="ephemeral", text=f"Không mở được tranh luận: {exc}")
                return
            if error:
                respond(response_type="ephemeral", text=error)
                return
            try:
                self.run_debate(channel, topic, speakers, rounds, cfg)
            except SlackApiError as exc:
                if exc.response.get("error") == "not_in_channel":
                    respond(response_type="ephemeral",
                            text="Agora chưa ở trong channel này. Gõ `/invite @Agora` rồi thử lại nhé.")
                else:
                    raise

        @app.command("/trietgia")
        def on_list(ack, command, respond):
            ack()
            cfg = self.channel_config(ident.client, command["channel_id"])
            lines = [f"*{cfg.title}* (#{cfg.key})"]
            for pid in cfg.members:
                p = self.registry.get(pid)
                lines.append(f"{p.icon_emoji} {self._name_or_mention(pid)}: {p.school}")
            if self.persona_apps:
                lines.append("\n_Triết gia có app riêng (gọi thẳng @tên, nhắn riêng được):_ "
                             + ", ".join(self._name_or_mention(p) for p in self.persona_apps))
            lines += [
                "",
                "*Cách dùng*",
                "• `@Agora câu hỏi`: Agora tự chọn triết gia phù hợp",
                "• `@Agora Kant, Mill: câu hỏi`: hỏi đích danh (gọi được cả triết gia ở group khác)",
                "• `@Tên câu hỏi`: gọi thẳng triết gia có app riêng",
                "• Trả lời trong thread để nói tiếp, không cần @",
                "• `/debate Chủ đề | Tên, Tên | số vòng`: mở tranh luận",
            ]
            respond(response_type="ephemeral", text="\n".join(lines))

    def _register_persona(self, ident: Identity) -> None:
        app = ident.app

        @app.event("app_mention")
        def on_mention(event):
            self.on_user_event(event, ident)

        @app.event("message")
        def on_message(event):
            self.on_user_event(event, ident)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = load_settings()
    registry = PersonaRegistry.load(settings.personas_dir)
    channels = ChannelDirectory.load(settings.channels_file, registry)
    engine = Engine(registry, Claude(settings))
    SlackAgora(settings, registry, channels, engine).start()
