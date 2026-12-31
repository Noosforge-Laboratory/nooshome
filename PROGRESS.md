# Tiến độ (v0.3.0, 2026-12-29)
"Thật" = chạy với chương trình thật trên máy này. "Mô phỏng" = máy chủ giả trong test.

| Tính năng | Triển khai | Kiểm thử | Còn cần xác minh |
|---|---|---|---|
| Đo máy, process, ổ, mạng; lịch sử có khoảng trống | xong | thật, so với `free` và `df` | pin (máy không báo số), 30 ngày dữ liệu thật |
| Lưu lượng: theo giờ, ngày, tháng, app, container, giờ cao điểm, kết nối đang mở | xong | thật cho máy này; số cả nhà: mô phỏng | nhiều modem nhà mạng không có số byte ở trang web; cả nhà cần router OpenWrt |
| Tốc độ 2 giây/lần, máy đang đo, máy đang bật | xong | thật | |
| Cổng mạng: cổng, mục đích, PID, ai vào được; báo khi có cổng mới | xong | thật, so với `ss` | |
| Trang Link: mọi trang web đang chạy trên máy, kèm link localhost, Wi-Fi, Tailscale, Internet | xong | thật | |
| Thử chặn quảng cáo không cần đăng nhập | xong | thật | |
| Đếm mọi app gồm QUIC (`measure-apps.sh`) | xong | thật: tải 8.000.000 byte TCP, đếm được 8.000.300 | QUIC chưa có phép thử riêng; app sống dưới 2 giây không đọc được tên |
| Docker qua helper riêng, xem trước rồi mới làm | xong | thật, container tạm | |
| Cập nhật stack, tự quay lại khi hỏng | xong | thật, stack tạm | chưa dùng với stack đang chạy thật |
| Router, DNS, HTTPS, dịch vụ, chỉ ra chỗ hỏng | xong | gói DNS thật; sự cố mô phỏng | |
| Hướng dẫn 7 bước "vì sao còn quảng cáo" | xong | mô phỏng | chạy với điện thoại thật |
| AdGuard: số liệu, rule, tạm dừng, DNS phía trên | xong | thật, một bản AdGuard tạm; đổi DNS phía trên: mô phỏng | bản đang dùng: cần đăng nhập |
| Router OpenWrt: đọc, tạm dừng thiết bị | xong | mô phỏng | cần router OpenWrt; router hiện tại khai báo tay |
| Cảnh báo, một tin báo hồi phục | xong | mô phỏng | gửi Telegram/webhook thật |
| Tài khoản, 3 vai trò, nhật ký, che bí mật | xong | thật qua HTTP | |
| Truy cập Wi-Fi bằng HTTPS | xong, đang bật | thật từ chính máy này | mở từ điện thoại, sau bước sudo |
| Trang Đang làm: phiên Claude, chương trình trong terminal, SSH | xong | thật | |
| Trang Bot & AI: bot, token Claude, dịch vụ đang làm việc | xong | thật | |
| Terminal trong trình duyệt, riêng Owner | xong, mặc định tắt | shell thật, thử trong Chrome | |
| Backup, phục hồi, phát hiện file hỏng | xong | thật | |
| Trang Mọi máy: agent gửi thêm ổ đĩa, nhiệt độ, dịch vụ lỗi, container; cảnh báo theo từng máy | xong | Linux: thật trên cùng máy; cảnh báo: mô phỏng | chưa chạy trên máy thứ hai; Windows chưa chạy thật |
| SSH từ danh sách máy đã lưu | xong | thật: khóa SSH tạm vào một sshd tạm trên cùng máy | chưa vào máy thứ hai |
| Tự động hóa | xong, mặc định chỉ đề xuất | mô phỏng | |
| Hẹn tắt máy | xong, đang khóa | chỉ thử phần từ chối | chưa thử tắt thật |
| `lan-dns.sh`, `harden.sh`, `sudo-once.sh` | xong | phần sửa cấu hình trên file mẫu, cú pháp | chưa chạy bằng sudo |
| Compose | xong | thật: helper thấy Docker, web thì không | bản thử tắt mạng host |
| Giao diện VI/EN, sáng/tối, 390 và 1440 px | xong | thật, nhìn ảnh chụp, không tràn ngang | không phải mọi trang ở mọi tổ hợp |

## Test
`./run-tests.sh` chạy mọi nhóm song song. GitHub Actions chạy lại trên Python 3.12 và 3.14. Hai test Docker chỉ chạy khi đặt `NOOSHOME_DOCKER_TEST=1`.

## Tài nguyên, đo 15 phút với một trang nhận số liên tục
| | Đo được | Mục tiêu |
|---|---|---|
| CPU | 1,07 % một nhân | < 3 % |
| RAM (đỉnh RSS) | 73 MB (web 44, helper 29) | < 250 MiB |
| Dữ liệu | 415.000 dòng thô mỗi ngày | gộp và dọn tự động |

Đo lại 1 phút sau khi thêm lưu lượng 2 giây/lần và cổng mạng: 1.27 % CPU, 66.1 MB.

Chỉ tính process NoosHome và lệnh con đã kết thúc, không tính phần việc Docker và systemd làm để trả lời.

## Giới hạn
- Không quét mạng, nên thiết bị chưa từng nói chuyện với laptop sẽ không hiện.
- Laptop ngủ thì không đo và không báo được. Khoảng đó hiện là "không có số đo".
- Trước khi chạy `harden.sh`, web và helper cùng một người dùng, nên việc tách Docker chưa được hệ điều hành ép buộc.
- Chứng chỉ LAN tự ký, trình duyệt sẽ cảnh báo lần đầu.
