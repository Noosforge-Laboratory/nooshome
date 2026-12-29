# NoosHome
Bảng điều khiển mạng nhà và máy chủ: một trang cho biết cái gì đang chạy, cái gì hỏng và vì sao. Có tiếng Việt và tiếng Anh.

[English](README.md) · [Hướng dẫn](docs/GUIDE.md) · [API](docs/API.md) · [Tiến độ](PROGRESS.md) · [Bảo mật](SECURITY.md)

![Tổng quan, số liệu demo](docs/images/home.png)

## Làm được gì
- **Máy chủ:** CPU, RAM, ổ đĩa, nhiệt độ, chương trình, dịch vụ systemd, có lịch sử
- **Mọi máy:** nhiều máy trên một trang, có lịch sử và cảnh báo. Agent nhỏ chỉ gửi số đo, không nhận lệnh. Lưu địa chỉ SSH để mở terminal sang máy khác
- **Lưu lượng:** theo giờ, ngày, tháng, chương trình và container
- **Đang làm:** phiên Claude Code, chương trình trong terminal, kết nối SSH
- **Dịch vụ:** container và stack Compose. Luôn xem trước rồi mới làm; cập nhật stack lỗi thì tự quay lại nếu còn image cũ
- **Mạng:** thiết bị, cổng đang mở, mọi trang web máy đang chạy, kiểm tra router và DNS
- **AdGuard Home:** số liệu, rule, tạm dừng, và 7 bước tìm "vì sao vẫn còn quảng cáo"
- **Cảnh báo:** Telegram hoặc webhook, báo một tin khi hồi phục
- **Terminal:** shell trong trình duyệt, chỉ cho Owner, mặc định tắt

## Dùng thử
Cần Linux và Python 3.12 trở lên.
```bash
git clone https://github.com/Noosforge-Laboratory/nooshome.git && cd nooshome
./nooshome.sh demo                 # số giả, http://127.0.0.1:8786
```

## Cài
```bash
deploy/install.sh                  # dịch vụ của riêng bạn, không cần sudo, chỉ mở 127.0.0.1:8787
./nooshome.sh setup-code           # mã dùng một lần để tạo tài khoản đầu tiên
```
Dịch vụ chạy thẳng từ thư mục này, nên hãy đặt nó ở chỗ cố định. Vào từ xa thì dùng VPN như Tailscale. **Đừng mở ra Internet.** Xem [SECURITY.md](SECURITY.md).

## Giấy phép
[Apache-2.0](LICENSE). Phần đi kèm: [phông chữ](web/FONT-LICENSES.txt), [xterm.js](web/XTERM-LICENSE.txt).
