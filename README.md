# Agora: trò chuyện với các triết gia trên Slack

Agora là một bot Slack, trong đó mỗi triết gia là một nhân vật có giọng điệu và tư tưởng riêng. Bạn có thể hỏi họ về triết học và mọi chuyện trong cuộc sống, gọi đích danh từng người, hoặc mở các cuộc tranh luận nhiều vòng.

```
agora/
├── personas/            # tính cách từng triết gia (sửa thoải mái)
│   ├── _shared_rules.md # quy tắc chung cho mọi nhân vật
│   └── <tên>.md
├── channels.yaml        # group nào có những triết gia nào
├── slack_manifest.yaml  # cấu hình Slack app chung "Agora"
├── slack_manifests/     # manifest cho app riêng của từng triết gia (tuỳ chọn)
├── avatars/             # ảnh đại diện mặc định cho app triết gia
├── agora_bot/           # code
└── .env.example         # mẫu file cấu hình bí mật
```

---

## Bước 1: Tạo workspace và các channel

1. Vào **https://slack.com/get-started** rồi chọn *Create a new workspace* (gói Free là đủ).
2. Tạo các channel sau. Tên phải **không dấu và đúng y như dưới đây**, vì code dựa vào tên channel để chọn nhóm triết gia:
   - `dai-hoi`: tất cả triết gia, cho phép tranh luận xuyên thời gian
   - `tay-co-dai`: phương Tây cổ đại
   - `phuong-dong`: phương Đông
   - `can-dai`: cận đại
   - `hien-dai`: hiện đại

## Bước 2: Tạo Slack app từ manifest

1. Vào **https://api.slack.com/apps** và chọn **Create New App**, rồi **From a manifest**.
2. Chọn workspace vừa tạo.
3. Chọn tab **YAML**, xoá nội dung mẫu, **dán toàn bộ file `slack_manifest.yaml`**. Bấm *Next* rồi *Create*.
4. **Tạo App-Level Token** (dùng cho Socket Mode):
   - Ở trang app, vào *Basic Information*, kéo xuống *App-Level Tokens* và bấm *Generate Token and Scopes*.
   - Đặt tên `socket`, thêm scope `connections:write`, rồi bấm *Generate*.
   - Sao chép token bắt đầu bằng `xapp-…`.
5. **Cài app vào workspace:**
   - Vào *Install App* (hoặc *OAuth & Permissions*), bấm *Install to Workspace* rồi *Allow*.
   - Sao chép **Bot User OAuth Token** bắt đầu bằng `xoxb-…`.
6. **Mời bot vào từng channel:** mở mỗi channel và gõ `/invite @Agora`.

> Socket Mode giúp bot chạy được ngay trên máy bạn: không cần tên miền, không cần mở cổng mạng.

## Bước 3: Lấy Claude API key

Vào **https://platform.claude.com**, mở mục **API Keys**, tạo key mới (bắt đầu bằng `sk-ant-…`) và nạp một ít credit.

## Bước 4: Cấu hình và chạy

Cần Python 3.10 trở lên.

```bash
cd agora
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # rồi mở .env, điền 3 giá trị xoxb-, xapp-, sk-ant-
python -m agora_bot
```

Khi thấy dòng `Agora sẵn sàng: ...` là bot đã hoạt động. Lưu ý: tắt terminal thì bot cũng dừng.

---

## Bước 5 (tuỳ chọn): Cho vài triết gia app riêng

Mặc định, mọi triết gia nói qua app **Agora**. Nếu muốn **gọi thẳng `@Kant`**, **nhắn riêng (DM)** với một triết gia, hoặc muốn họ có **hồ sơ riêng** trong workspace, hãy tạo app riêng cho người đó.

> **Gói Slack Free giới hạn khoảng 10 app**, nên chọn tối đa khoảng 8 triết gia và để dư một chỗ. Người Dẫn Đường không cần app riêng vì `@Agora` đã là họ.

Với **mỗi** triết gia (ví dụ Lão Tử, id `lao_tu`):

1. **Tạo app:** vào https://api.slack.com/apps, chọn **Create New App**, rồi **From a manifest**. Chọn workspace, tab **YAML**, dán nội dung file `slack_manifests/lao_tu.yaml`, rồi bấm *Create*.
2. **Đặt ảnh đại diện:** vào *Basic Information*, kéo xuống *Display Information*, mục **App icon**, tải lên `avatars/lao_tu.png` (hoặc ảnh bạn thích, tối thiểu 512×512). Bấm *Save Changes*.
3. **Lấy token `xapp-`:** vào *Basic Information*, mục *App-Level Tokens*, bấm *Generate Token and Scopes*. Thêm scope `connections:write`, bấm *Generate*, rồi Copy.
4. **Cài app và lấy token `xoxb-`:** vào *OAuth & Permissions*, bấm *Install to Workspace*, rồi *Allow*. Copy **Bot User OAuth Token**.
5. **Thêm vào `.env`** (tên viết HOA theo id):
   ```
   SLACK_BOT_TOKEN__LAO_TU=xoxb-...
   SLACK_APP_TOKEN__LAO_TU=xapp-...
   ```
6. **Mời vào channel** của group mình và `#dai-hoi`: `/invite @Lão Tử`.
   Nếu chưa mời vào channel nào đó, triết gia vẫn nói được ở đó, nhưng dưới danh nghĩa Agora.
7. Khởi động lại bot (`Ctrl+C` rồi `python -m agora_bot`). Log khởi động sẽ liệt kê các triết gia có app riêng.

**Gợi ý chọn:** những người bạn hay trò chuyện nhất, ví dụ Socrates, Marcus Aurelius, Khổng Tử, Lão Tử, Kant, Nietzsche, Camus.

Muốn đổi người thì xoá app cũ (*Basic Information*, kéo xuống cuối, chọn *Delete App*) và xoá 2 dòng token trong `.env`. Persona không thay đổi gì.

---

## Cách dùng trên Slack

| Bạn gõ | Điều gì xảy ra |
|---|---|
| `@Agora Làm sao để bớt lo âu về tương lai?` | Agora tự chọn 1–3 triết gia phù hợp và có góc nhìn khác nhau |
| `@Agora Mọi người nghĩ sao về cái chết? Cho mình nghe nhiều quan điểm nhé` | Muốn nghe nhiều góc nhìn: Agora chọn thêm người, tối đa `max_speakers` của channel (mặc định 6, #dai-hoi là 8). Chỉnh trong `channels.yaml` |
| `@Agora Kant, Mill: có nên nói dối để cứu bạn?` | Hỏi đích danh, gọi được cả triết gia ở group khác |
| Trả lời trong thread | Nói tiếp, không cần @Agora; các triết gia nhớ cả thread |
| `@Agora Người Dẫn Đường: chủ nghĩa hiện sinh là gì?` | Nhờ giải thích thuật ngữ, tóm tắt, hoặc gợi ý nên hỏi ai |
| `/debate Tự do ý chí có tồn tại?` | Tranh luận 2 vòng, Agora tự chọn 3 người đối lập nhất |
| `/debate Hạnh phúc là gì? \| Epicurus, Marcus Aurelius, Nietzsche \| 3` | Tự chọn người và số vòng (tối đa 5) |
| `@Kant có nên nói dối không?` | Gọi thẳng triết gia có app riêng, Slack tự gợi ý tên khi gõ `@` |
| Nhắn riêng (DM) cho `@Kant` | Trò chuyện 1-1. Triết gia nhớ khoảng 30 tin gần nhất |
| `/trietgia` | Xem danh sách triết gia trong channel (chỉ bạn thấy) |

Trong lúc tranh luận, bạn có thể **chen vào** bằng cách trả lời trong thread. Người nói tiếp theo sẽ trả lời bạn trước. Khi tranh luận xong, Người Dẫn Đường sẽ tóm tắt lại.

Khi bot đang suy nghĩ, tin nhắn của bạn sẽ có reaction 🤔.

---

## Thử persona ngay trên terminal (không cần Slack)

Cách này giúp tinh chỉnh tính cách triết gia nhanh hơn. Chỉ cần `ANTHROPIC_API_KEY` trong `.env`.

```bash
python -m agora_bot.cli                       # như channel #dai-hoi
python -m agora_bot.cli --channel phuong-dong -v   # -v: xem router chọn ai, chi phí
```

## Tuỳ chỉnh

- **Sửa tính cách:** mở `personas/<tên>.md` và sửa trực tiếp. Khởi động lại bot để áp dụng.
- **Thêm triết gia:** sao chép một file persona, đổi `id` cho khớp với tên file, rồi thêm `id` vào `channels.yaml`.
- **Thêm group:** tạo channel mới trên Slack, thêm một mục vào `channels.yaml`, rồi `/invite @Agora`. Channel không có trong cấu hình (ví dụ `#general`) sẽ có mặt tất cả triết gia.
- **Model và chi phí** (trong `.env`):
  - `AGORA_MODEL`: mặc định `claude-opus-5-5`
  - `AGORA_ROUTER_MODEL`: model chọn người trả lời. Đặt `claude-haiku-5-5` để rẻ hơn.
  - `AGORA_PERSONA_EFFORT`: `low` trả lời nhanh hơn, `high` sâu hơn
  - `AGORA_DAILY_BUDGET_USD`: trần chi phí mỗi ngày, mặc định $5. Vượt trần thì bot tạm nghỉ đến hôm sau.

**Chi phí ước tính** với Claude Opus 5.5 ($4 / $20 cho mỗi triệu token input/output): khoảng $0.02–0.05 cho một câu trả lời, $0.2–0.5 cho một cuộc tranh luận 3 người × 2 vòng. Đây chỉ là ước tính; số liệu chính xác xem trong Console của Claude.

## Chạy 24/7

Muốn bot luôn bật mà không cần mở máy, hãy chạy trên một VPS nhỏ hoặc dịch vụ cloud bất kỳ (Railway, Fly.io, Render, Cloud Run…). Lệnh chạy vẫn là `python -m agora_bot` cùng ba biến môi trường. Socket Mode không cần mở cổng hay tên miền.

## Lưu ý

- Đây là **mô phỏng** dựa trên tác phẩm của các triết gia, không phải lời thật của họ. Trích dẫn có thể chưa chính xác tuyệt đối.
- Gói Slack Free chỉ giữ lịch sử tin nhắn 90 ngày.
- Không chia sẻ file `.env`.
