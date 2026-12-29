<img src="web/icon.svg" width="96" alt="">

# NoosHome

Bảng điều khiển mạng nhà và máy chủ, tự chạy trên máy của bạn, có tiếng Việt và tiếng Anh.

[English](README.md) · **Tiếng Việt**

> **Trạng thái:** v0.3, giai đoạn đầu. Được làm và dùng trên một laptop Ubuntu. Theo dõi máy thứ hai và agent Windows chưa được thử trên máy thật. [PROGRESS.md](PROGRESS.md) ghi rõ phần nào đã thử thật, phần nào mới mô phỏng.

![Tổng quan: cái gì đang chạy và cái gì cần xem](docs/images/home.png)

| Mọi máy | Đang làm |
|---|---|
| ![Nhiều máy trên một trang](docs/images/machines.png) | ![Các phiên Claude Code và chương trình trong terminal](docs/images/work.png) |

Ảnh chụp với số liệu demo, giao diện tiếng Anh.

## Tính năng

- **Máy chủ:** CPU, RAM, ổ đĩa, nhiệt độ, chương trình và dịch vụ systemd, có lịch sử
- **Mọi máy:** nhiều máy trên một trang, có lịch sử và cảnh báo. Agent nhỏ chỉ gửi số đo, không nhận lệnh
- **Lưu lượng:** dữ liệu đã dùng theo giờ, ngày, tháng, chương trình và container
- **Đang làm:** phiên Claude Code, chương trình trong terminal, kết nối SSH
- **Dịch vụ:** container Docker và stack Compose. Luôn xem trước rồi mới làm; cập nhật stack lỗi thì tự quay lại nếu còn image cũ
- **Mạng:** thiết bị, cổng đang mở, mọi trang web máy đang chạy, kiểm tra router và DNS
- **AdGuard Home:** số liệu, rule, tạm dừng, và 7 bước tìm "vì sao vẫn còn quảng cáo"
- **Cảnh báo:** Telegram hoặc webhook, báo một tin khi hồi phục
- **Terminal:** shell trong trình duyệt, hoặc SSH sang máy đã lưu. Chỉ cho Owner, mặc định tắt

## Cài đặt

Cần Linux có systemd, Python 3.12 trở lên, `git`, `curl` và `openssl`. Docker không bắt buộc.

1. Tải về một thư mục cố định. Các dịch vụ chạy thẳng từ đó.

   ```sh
   git clone https://github.com/Noosforge-Laboratory/nooshome.git
   cd nooshome
   ```

2. Cài thành dịch vụ của riêng bạn, không cần `sudo`.

   ```sh
   deploy/install.sh
   ```

3. Lấy mã dùng một lần để tạo tài khoản đầu tiên.

   ```sh
   ./nooshome.sh setup-code
   ```

4. Mở http://127.0.0.1:8787, nhập mã, rồi đặt tên và mật khẩu.

Muốn gỡ mà giữ dữ liệu, chạy `deploy/uninstall.sh`.

## Cách dùng

Muốn xem thử mà chưa cài, chạy bản demo rồi mở http://127.0.0.1:8786. Nó không đụng tới thứ gì thật.

```sh
./nooshome.sh demo
```

| Việc | Lệnh |
|---|---|
| Xem nhanh máy này, chỉ đọc | `./nooshome.sh check` |
| Cho phép khởi động lại một container từ trang web | `./nooshome.sh allow container TÊN` |
| Bật terminal trong trình duyệt | `./nooshome.sh terminal enable` |
| Nhận số đo từ máy khác | `./nooshome.sh agents enable --address IP` |
| Backup lịch sử, cài đặt và tài khoản | `./nooshome.sh backup` |

Sau khi bật terminal hoặc cổng agent, chạy `systemctl --user restart nooshome`.

## Giới hạn

- Chỉ chạy trên Linux. Agent cho máy khác có mã cho Windows, nhưng chưa chạy trên máy Windows thật.
- Chỉ đo lưu lượng của chính máy đang cài. Số của cả nhà cần router chạy OpenWrt.
- Không quét mạng, nên thiết bị chưa từng liên lạc với máy này sẽ không hiện.
- Khi máy ngủ thì không đo và không gửi cảnh báo được.

## Tài liệu

- [Hướng dẫn](docs/GUIDE.md): lệnh hay dùng và các bước cần `sudo`
- [API](docs/API.md) (tiếng Anh)
- [Nhật ký thay đổi](CHANGELOG.md) (tiếng Anh)
- [Tiến độ và tình trạng kiểm thử](PROGRESS.md)

Viết bằng thư viện chuẩn của Python và JavaScript thuần, không có bước build.

## Đóng góp

Đọc [CONTRIBUTING.md](CONTRIBUTING.md) của dự án (tiếng Anh) và [hướng dẫn chung của Noosforge](https://github.com/Noosforge-Laboratory/.github/blob/main/CONTRIBUTING.vi.md).

## Bảo mật

**Đừng mở NoosHome ra Internet.** Vào từ xa thì dùng VPN như Tailscale. Muốn báo lỗi bảo mật, làm theo [SECURITY.md](SECURITY.md) và đừng mở issue công khai.

## Giấy phép

[Apache-2.0](LICENSE). Phần đi kèm: [phông chữ](web/FONT-LICENSES.txt) theo SIL Open Font License, [xterm.js](web/XTERM-LICENSE.txt) theo MIT.
