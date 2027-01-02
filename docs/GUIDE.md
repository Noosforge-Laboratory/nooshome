# Hướng dẫn NoosHome (Ubuntu 24.04 trở lên)

## Cài
```bash
~/nooshome/deploy/install.sh            # dịch vụ của riêng bạn, không cần sudo, chỉ mở 127.0.0.1:8787
~/nooshome/nooshome.sh setup-code       # mã dùng một lần để tạo tài khoản đầu tiên
```
Mở http://127.0.0.1:8787, nhập mã, tự đặt tên và mật khẩu.

## Các bước cần sudo
```bash
sudo bash ~/nooshome/deploy/sudo-once.sh        # hoàn tác: thêm chữ undo ở cuối
```
Gồm ba bước, chạy riêng cũng được: `lan-dns.sh` (AdGuard phục vụ Wi-Fi, tường lửa chỉ mở cho mạng nhà), `harden.sh` (phần web không còn thấy Docker), và Tailscale cổng 8445. Bước 1 và 2 tự hoàn tác nếu kiểm tra sau khi sửa không đạt.

Trước khi chạy `harden.sh`, helper đã là phần duy nhất **gọi** Docker, nhưng phần web vẫn chạy cùng người dùng nên về lý thuyết vẫn với tới Docker. Sau `harden.sh`, hệ điều hành chặn hẳn.

## Lệnh hay dùng
| Việc | Lệnh |
|---|---|
| Xem nhanh máy, chỉ đọc | `./nooshome.sh check` |
| Bản demo tách biệt, số giả | `./nooshome.sh demo` rồi mở http://127.0.0.1:8786 |
| Chạy tay, không cài | `./nooshome.sh helper` và `./nooshome.sh serve` ở hai cửa sổ |
| Test | `./run-tests.sh`; thêm `NOOSHOME_DOCKER_TEST=1` để dùng container tạm |
| Đo tài nguyên | `python3 tests/load.py 15 PID_WEB PID_HELPER` |
| Dung lượng mỗi ngày | `./nooshome.sh cost` |
| Backup / kiểm tra / phục hồi | `./nooshome.sh backup`, `verify FILE`, `restore FILE THƯ_MỤC_MỚI` |
| Cho phép điều khiển container | `./nooshome.sh allow container TÊN` (`deny` để thu hồi) |
| Bật, tắt truy cập Wi-Fi | nút trong Cài đặt, hoặc `./nooshome.sh lan enable --address IP --allow MẠNG/24` |
| Bật, tắt terminal trong trình duyệt | `./nooshome.sh terminal enable` (hoặc `disable`), rồi `systemctl --user restart nooshome` |
| Bật, tắt trang NoosPire | `./nooshome.sh noospire enable` (hoặc `disable`) |
| Đếm mọi app, gồm QUIC và container | `sudo bash deploy/measure-apps.sh` (gỡ: thêm `undo`) |
| Xem sức khoẻ ổ đĩa (SMART), mỗi giờ một lần | `sudo apt install smartmontools`, rồi `sudo bash deploy/measure-disks.sh` (gỡ: thêm `undo`) |
| Quên mật khẩu | `./nooshome.sh reset-password TÊN` |
| Gỡ, giữ dữ liệu | `./deploy/uninstall.sh` |

Không có bước build: giao diện là file tĩnh, thư viện ngoài duy nhất là xterm.js 6.0.0 (MIT) cho terminal, đã chép sẵn vào `web/`.

Phục hồi: `restore` ghi ra thư mục mới và không đụng dữ liệu đang chạy. Dừng dịch vụ, đổi thư mục dữ liệu sang bản vừa phục hồi, chạy lại. File backup không chứa mật khẩu AdGuard, router hay token, nên phải nhập lại.

## Bot và token Claude
Token của Claude Code được đếm tự động từ `~/.claude/projects`. NoosHome chỉ giữ con số, model, thư mục và giờ. Bot thì khai báo trong `config.json` (thư mục dữ liệu), rồi `systemctl --user restart nooshome`:
```json
"bots": [
  {"unit": "my-bot.service", "name": "My bot", "tokens": {"type": "jsonl", "path": "~/my-bot/data/usage.jsonl"}}
]
```
- `unit`: dịch vụ systemd của người dùng, file nằm trong `~/.config/systemd/user`. Bỏ `tokens` nếu bot không ghi lại token.
- `jsonl`: bot ghi thêm một dòng cho mỗi lượt gọi: `{"t": 1767200000, "model": "…", "input": 1, "cache_write": 2, "cache_read": 3, "output": 4}`.
- `sqlite`: bot có sẵn bảng `llm_use(day, requests, tokens_in, tokens_out, usd)`. File chỉ được mở để đọc.

Gói token trả trước (cổng trung gian có trả `tokens_total`, `tokens_remaining`, `expires_at`) thì thêm mục dưới đây. NoosHome hỏi mỗi 10 phút, khoá API nằm yên trong file riêng và chỉ gửi tới đúng `url` đó:
```json
"token_plans": [{"name": "Gateway", "url": "https://gateway.example/v1/usage", "key_file": "~/.config/my-bot/llm_key", "used_by": ["My bot"]}]
```

## Cảnh báo qua Telegram
Bật trong Cài đặt, hoặc trong `config.json`. `token_file` cho phép dùng chung token với một bot có sẵn mà không phải chép token ra. `mute` là tên máy hay mục không cần nhắn, ví dụ laptop hay tắt; sự cố của chúng vẫn hiện trên trang.
```json
"notify": {"telegram": {"enabled": true, "chat": "123456789", "token_file": "~/.config/my-bot/telegram_token"}, "mute": ["my-laptop"]}
```
Mất Internet thì tin được gửi khi có mạng lại. Máy chủ tắt hẳn thì không gửi được.

Giờ yên lặng: thêm `"quiet": {"enabled": true, "from": 23, "to": 7}` vào `notify`. Trong khoảng đó chỉ chuyện nghiêm trọng được gửi ngay, phần còn lại chờ tới sáng; sự cố đã tự hết thì bỏ qua.

## Bot Telegram
Tạo bot với @BotFather, lấy số Telegram ID của bạn, rồi:
```bash
./nooshome.sh bot token                     # dán token rồi Enter, token không hiện ra màn hình
./nooshome.sh bot enable --chat 123456789   # bot chỉ trả lời đúng ID này, trong chat riêng
./nooshome.sh bot profile                   # đặt ảnh, mô tả và danh sách lệnh
systemctl --user restart nooshome
```
Mở bot, gõ `/menu`. Bot tự gọi ra Telegram nên không mở cổng nào. Tin nhắn vẫn đi qua máy chủ Telegram.

**Ai bấm được gì.** Ai cầm được tài khoản Telegram đó là bấm được mọi nút, nên hãy bật mật khẩu hai lớp cho Telegram. Thao tác có thể gây gián đoạn luôn hiện bản xem trước, nút hết hạn sau 2 phút và chỉ dùng một lần. Bot không mở được terminal, tài khoản, mật khẩu hay cài đặt mạng.

**Cho phép từng thứ.** Nút chỉ chạy với những gì bạn đã cho phép trong shell:
```bash
./nooshome.sh allow unit my-bot.service     # khởi động lại, bật, tắt một dịch vụ
./nooshome.sh allow power                   # tắt, khởi động lại máy; cần bật thêm power.schedule_enabled
./nooshome.sh allow desk volume             # có sẵn: volume, night, screen
./nooshome.sh allow desk lamp --file lamp.json
sudo bash deploy/bot-rights.sh              # RustDesk, WARP, AdGuard và nguồn máy (gỡ: thêm undo)
```
`lamp.json` là lệnh cố định của riêng bạn. `ask: true` thì phải xác nhận, `group` là tên máy khác nếu lệnh dành cho máy đó:
```json
{"name": "Đèn bàn", "state": ["lamp", "status"], "do": {"on": {"name": "Bật", "run": ["lamp", "on"]}, "off": {"name": "Tắt", "run": ["lamp", "off"], "ask": true}}}
```

**Chatbot.** Cần khoá API của Claude hoặc cổng tương thích, để trong một file riêng:
```json
"bot": {"digest": ["07:30", "21:00"], "chat": {"url": "https://api.anthropic.com", "model": "claude-sonnet-5-6", "key_file": "~/.config/my-bot/llm_key", "daily_tokens": 300000, "min_per_call": 0}}
```
Câu hỏi được gửi kèm số đo hiện tại của máy, tên container, dịch vụ và nhắc việc. Nhật ký chỉ gửi khi cần và đã che bí mật. Chatbot không tự chạy thao tác nào, nó chỉ đưa nút cho bạn bấm. Một số cổng trung gian tính mức tối thiểu cho mỗi lượt gọi; đặt số đó vào `min_per_call` để hạn mức ngày đếm đúng.

**Biểu đồ.** Nút 📈 hoặc `/bieudo` gửi ảnh giống trên web. Cần `python3-pil` (Ubuntu Desktop có sẵn); thiếu thì bot vẽ bằng chữ.

**Agent.** Nhắn việc, Claude Code trên máy này làm rồi trả lời. Mặc định tắt, vì nó mở rộng quyền của người cầm tài khoản Telegram: từ vài nút cố định thành gần như mọi việc bạn làm được trên máy.
```bash
./nooshome.sh bot agent-on       # tắt: bot agent-off. Cần Claude Code đã đăng nhập ở ~/.local/bin/claude
```
- Nhắn bình thường thì chatbot tự giao khi cần, hoặc gõ `/lam việc cần làm`. Trả lời vào tin của agent để nói tiếp.
- Lúc đầu agent chỉ đọc file, tìm trên web và chạy lệnh không thay đổi gì. Muốn sửa, cài hay chạy gì khác, nó nêu ra trước và bạn bấm **Cho làm**. Sau đó nó chạy ở chế độ auto của Claude Code, cùng với các quy tắc trong cài đặt của bạn.
- Cả hai bước đều chặn đọc khoá SSH, token, mật khẩu trình duyệt, `.env` và các cuộc trò chuyện Claude khác. Đây là danh sách chặn theo đường dẫn, nên bí mật để ở chỗ lạ thì phải tự thêm vào `bot.agent.deny`. Lệnh đã được duyệt vẫn có thể đọc file theo cách mà danh sách này không thấy.
- Agent đọc được file và vào được web, nên một trang web xấu có thể tìm cách lừa nó. Hãy đọc kỹ phần nó xin làm trước khi bấm.
- Nó dùng hạn mức gói Claude của bạn, mỗi lần một việc, tối đa 10 phút khi đọc và 30 phút khi làm.
- Muốn nó dùng khoá API thay cho gói Claude thì đặt `bot.agent.key_file` (và `bot.agent.url` nếu đi qua cổng trung gian) trong `config.json`, rồi khởi động lại `nooshome-bot`. Khi đó những gì agent đọc sẽ đi qua máy chủ ấy, chat hết hạn mức ngày thì không tự chuyển sang agent, và qua cổng trung gian thì agent tìm web bằng trang Bing.

**Cloudflare.** Có trên trang web (chỉ Owner) và trong bot. Nối được nhiều tài khoản, xem chung một chỗ. Mỗi tài khoản cần một token riêng, không dùng chung đăng nhập của `wrangler` vì quyền đó quá rộng.
```bash
./nooshome.sh cloudflare link            # in ra địa chỉ tạo token, các quyền cần thiết đã được chọn sẵn
./nooshome.sh cloudflare add my-lab      # dán token rồi Enter. Gỡ: cloudflare remove my-lab
```
Lệnh `add` tự khởi động lại NoosHome và bot. Cả hai hiện Worker, lượt truy cập, lỗi, các lần đưa lên và dung lượng D1. Quay về bản cũ phải bấm xác nhận, và chỉ đổi code, không đổi dữ liệu. Không đưa code mới lên từ đây được. Token loại đầu sửa được Worker nên hãy giữ như mật khẩu; chỉ cần xem thì dùng loại thứ hai. Gói trả phí không có giới hạn 100.000 lượt mỗi ngày: đặt `"cloudflare": {"daily_requests": 0}`.

File gửi cho bot nằm ở `~/NoosHome-inbox` (tối đa 20 MB mỗi file). Ghi chú và nhắc việc nằm trong backup, file thì không.

## Máy khác
Trang **Mọi máy** có đủ các bước:
1. Trên máy chủ: `./nooshome.sh agents enable --address IP` (địa chỉ Wi-Fi hoặc Tailscale của máy chủ), rồi `systemctl --user restart nooshome`. Tường lửa có thể vẫn chặn cổng 8789.
2. Tạo mã ghép nối trên trang, chép `agent/nooshome_agent.py` sang máy kia, chạy `pair 'MÃ'` rồi `run`.

Agent chỉ gửi số đo, không nhận lệnh: CPU, RAM, ổ đĩa, nhiệt độ, mạng, tên dịch vụ bị lỗi, tên và trạng thái container (nếu người dùng chạy agent đọc được Docker). Windows chưa gửi nhiệt độ, dịch vụ và container.

Để agent tự chạy trên Linux, tạo `~/.config/systemd/user/nooshome-agent.service` rồi chạy `systemctl --user enable --now nooshome-agent`:
```ini
[Service]
ExecStart=/usr/bin/python3 %h/nooshome_agent.py run
Restart=always
RestartSec=30
[Install]
WantedBy=default.target
```

**SSH:** lưu địa chỉ máy trên cùng trang để mở terminal sang máy đó. NoosHome dùng khóa và `~/.ssh/config` sẵn có, không lưu mật khẩu hay khóa.

## Docker Compose (tùy chọn)
`export DOCKER_GID=$(getent group docker | cut -d: -f3); docker compose -f deploy/compose.yaml up -d`. Chế độ này không thấy systemd và chỉ thấy ổ chứa dữ liệu.

---
**English.** Install with `deploy/install.sh`, then `nooshome.sh setup-code` and open http://127.0.0.1:8787. `sudo bash deploy/sudo-once.sh` does the root-only steps (add `undo` to reverse). All commands in the table work as written; the app itself has a VI/EN button.
