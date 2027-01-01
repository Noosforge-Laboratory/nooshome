<a id="top"></a>

<div align="center">

<img src="web/icon.svg" alt="NoosHome" width="96">

<h1>NoosHome</h1>

<p><b>Bảng điều khiển mạng nhà và máy chủ, tự chạy trên máy của bạn, có tiếng Việt và tiếng Anh</b></p>

<p>Một trang cho biết cái gì đang chạy, cái gì hỏng và vì sao.<br>Chạy trên máy của bạn và luôn hỏi trước khi thay đổi.</p>

<p>
<img src="https://img.shields.io/badge/Python-3.12+-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.12+">
<img src="https://img.shields.io/badge/JavaScript-no_build-F7DF1E?style=flat-square&logo=javascript&logoColor=black" alt="JavaScript">
<img src="https://img.shields.io/badge/SQLite-history-003B57?style=flat-square&logo=sqlite&logoColor=white" alt="SQLite">
<img src="https://img.shields.io/badge/systemd-user_services-30302f?style=flat-square&logo=systemd&logoColor=white" alt="systemd">
<img src="https://img.shields.io/badge/Docker-optional-2496ED?style=flat-square&logo=docker&logoColor=white" alt="Docker">
<a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-2EAD33?style=flat-square" alt="Apache-2.0"></a>
</p>

<p>
<a href="#cách-dùng"><b>Xem demo</b></a> · <a href="#cài-đặt"><b>Cài đặt</b></a> · <a href="#kiến-trúc"><b>Kiến trúc</b></a> · <a href="docs/API.md"><b>API</b></a> · <a href="#tài-liệu"><b>Tài liệu</b></a> · <a href="README.md"><b>English</b></a>
</p>

</div>

---

> **Trạng thái:** v0.3, giai đoạn đầu. Được làm và dùng trên một laptop Ubuntu. Theo dõi máy thứ hai và agent Windows chưa được thử trên máy thật. [PROGRESS.md](PROGRESS.md) ghi rõ phần nào đã thử thật, phần nào mới mô phỏng.

> **Tác giả:** Nguyễn Huỳnh Đăng Nhựt ([@nhdnhut](https://github.com/nhdnhut))

> **Vì sao làm**
>
> Một máy chủ ở nhà có container, dịch vụ, router, DNS và chặn quảng cáo, mỗi thứ một trang, một nhật ký riêng. Khi có thứ ngừng chạy, bạn phải lục từng nơi. NoosHome gom tất cả vào một trang, chỉ ra phần bị hỏng và cho xem bằng chứng.

![Tổng quan: cái gì đang chạy và cái gì cần xem](docs/images/home.png)

| Mọi máy | Đang làm |
|---|---|
| ![Nhiều máy trên một trang](docs/images/machines.png) | ![Các phiên Claude Code và chương trình trong terminal](docs/images/work.png) |

![Portal: app của thành viên chờ chủ máy duyệt](docs/images/portal.png)

Ảnh chụp thật từ chế độ demo, dùng số liệu giả lập, giao diện tiếng Anh.

## Tính năng

| Phần | Làm được gì |
|---|---|
| **Máy chủ** | CPU, RAM, ổ đĩa và sức khoẻ ổ (SMART, cần một việc nhỏ chạy quyền root), nhiệt độ, chương trình và dịch vụ systemd, có lịch sử |
| **Mọi máy** | Nhiều máy trên một trang, có lịch sử và cảnh báo. Agent nhỏ chỉ gửi số đo, không nhận lệnh |
| **Lưu lượng** | Dữ liệu đã dùng theo giờ, ngày, tháng, chương trình và container |
| **Đang làm** | Phiên Claude Code, chương trình trong terminal, kết nối SSH |
| **Bot & AI** | Các bot chạy nền, token Claude theo ngày, bot, model và thư mục, dịch vụ nào đang làm việc. Cách khai báo ở [Hướng dẫn](docs/GUIDE.md) |
| **Dịch vụ** | Container Docker và stack Compose. Luôn xem trước rồi mới làm; cập nhật stack lỗi thì tự quay lại nếu còn image cũ |
| **Mạng** | Thiết bị, cổng đang mở, mọi trang web máy đang chạy, kiểm tra router và DNS. Bật máy đang tắt từ xa (Wake-on-LAN) |
| **Uptime** | Kiểm tra trang web (cả chữ phải có trong trang), cổng và DNS, có % trả lời trong 24 giờ, 7 và 30 ngày. Có trang trạng thái chỉ xem, mặc định tắt |
| **AdGuard Home** | Số liệu, rule, tạm dừng, và 7 bước tìm "vì sao vẫn còn quảng cáo" |
| **Cảnh báo** | Telegram, ntfy, Discord hoặc webhook, báo một tin khi hồi phục. Có lịch bảo trì hằng tuần để tắt tin |
| **Bot Telegram** | Xem mọi thứ và bấm các nút đó ngay trên điện thoại. Có bản tin hai lần mỗi ngày, biểu đồ, nhắc việc, ghi chú và chatbot. Có thể bật thêm agent (Claude Code) để tìm kiếm và làm việc trên máy, nó hỏi trước khi thay đổi gì. Mặc định tắt |
| **Terminal** | Shell trong trình duyệt, hoặc SSH sang máy đã lưu. Chỉ cho Owner, mặc định tắt |
| **Portal** | Thành viên tổ chức GitHub của bạn xin đưa dự án lên chạy. Bạn duyệt một lần, app chạy tại đây trong container bị khóa. Mặc định tắt |

## Kiến trúc

```mermaid
flowchart LR
  you["Trình duyệt của bạn"] -- "127.0.0.1:8787<br/>Wi-Fi :8788" --> web["Trang web"]
  web --> db[("SQLite")]
  web -- "socket nội bộ" --> helper["Helper"]
  helper --> sys["Docker · systemd"]
  web -- "socket nội bộ" --> term["Terminal"]
  agent["Agent trên máy khác"] -- "HMAC · TLS :8789<br/>chỉ gửi số đo" --> web
  tg["Telegram"] -- "bot tự gọi ra,<br/>không mở cổng" --- bot["Bot"] -- "socket nội bộ" --> web
  web --> alert["Telegram · webhook"]
```

| Lớp | Cách làm |
|---|---|
| Giao diện | JavaScript thuần, không có bước build |
| Trang web | Thư viện chuẩn của Python, cập nhật trực tiếp bằng server-sent events |
| Helper | Phần duy nhất nói chuyện với Docker và systemd. Chỉ nhận một danh sách thao tác ngắn |
| Terminal | Dịch vụ riêng, nên shell đang mở không mất khi khởi động lại trang web |
| Bot Telegram | Dịch vụ riêng. Nó hỏi trang chính qua socket nội bộ, chỉ với một danh sách yêu cầu cố định |
| Lưu trữ | SQLite trong thư mục cá nhân của bạn |
| Agent | Một file Python. Gửi số đo có chữ ký, không nhận lệnh |

Phần Wi-Fi, terminal và agent mặc định tắt.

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

| Tài liệu | Nội dung |
|---|---|
| [Hướng dẫn](docs/GUIDE.md) | Lệnh hay dùng và các bước cần `sudo` |
| [API](docs/API.md) | Các endpoint và giao thức của agent (tiếng Anh) |
| [Portal](docs/PORTAL.vi.md) | Đưa dự án lên, giới hạn và cách hoạt động |
| [Nhật ký thay đổi](CHANGELOG.md) | Thay đổi ở từng phiên bản (tiếng Anh) |
| [Tiến độ](PROGRESS.md) | Phần nào đã thử thật, phần nào mới mô phỏng |

## Đóng góp

Đọc [CONTRIBUTING.md](CONTRIBUTING.md) của dự án (tiếng Anh) và [hướng dẫn chung của Noosforge](https://github.com/Noosforge-Laboratory/.github/blob/main/CONTRIBUTING.vi.md).

## Bảo mật

**Đừng mở NoosHome ra Internet.** Vào từ xa thì dùng VPN như Tailscale. Muốn báo lỗi bảo mật, làm theo [SECURITY.md](SECURITY.md) và đừng mở issue công khai.

## Giấy phép

[Apache-2.0](LICENSE). Phần đi kèm: [phông chữ](web/FONT-LICENSES.txt) theo SIL Open Font License, [xterm.js](web/XTERM-LICENSE.txt) theo MIT.

---

<p align="center"><sub>Thực hiện bởi <b><a href="https://github.com/Noosforge-Laboratory">Noosforge</a></b> · <a href="#top">Về đầu trang ↑</a></sub></p>
