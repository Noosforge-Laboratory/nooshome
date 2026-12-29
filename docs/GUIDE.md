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
| Quên mật khẩu | `./nooshome.sh reset-password TÊN` |
| Gỡ, giữ dữ liệu | `./deploy/uninstall.sh` |

Không có bước build: giao diện là file tĩnh, thư viện ngoài duy nhất là xterm.js 6.0.0 (MIT) cho terminal, đã chép sẵn vào `web/`.

Phục hồi: `restore` ghi ra thư mục mới và không đụng dữ liệu đang chạy. Dừng dịch vụ, đổi thư mục dữ liệu sang bản vừa phục hồi, chạy lại. File backup không chứa mật khẩu AdGuard, router hay token, nên phải nhập lại.

## Máy khác
Bật cổng agent (`./nooshome.sh agents enable --address IP --allow MẠNG/24`), tạo mã ghép nối trong Cài đặt, chép `agent/nooshome_agent.py` sang máy kia rồi chạy `pair 'MÃ'` và `run`. Agent chỉ gửi số đo, không nhận lệnh.

## Docker Compose (tùy chọn)
`export DOCKER_GID=$(getent group docker | cut -d: -f3); docker compose -f deploy/compose.yaml up -d`. Chế độ này không thấy systemd và chỉ thấy ổ chứa dữ liệu.

---
**English.** Install with `deploy/install.sh`, then `nooshome.sh setup-code` and open http://127.0.0.1:8787. `sudo bash deploy/sudo-once.sh` does the root-only steps (add `undo` to reverse). All commands in the table work as written; the app itself has a VI/EN button.
