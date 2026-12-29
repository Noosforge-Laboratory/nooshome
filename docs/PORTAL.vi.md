# Noosforge Portal

[English](PORTAL.md)

Portal ở https://portal.noosforge.workers.dev là nơi thành viên Noosforge mở các hệ thống của nhóm và đưa dự án của mình lên chạy. App chạy trên máy của chủ máy, trong container bị khóa.

## Đưa dự án lên

1. Repo phải nằm trong tổ chức Noosforge trên GitHub.
2. Thêm file `nooshome.toml` vào thư mục gốc của nhánh chính:

   ```toml
   [app]
   kind = "node"               # node, python hoặc static
   install = ["npm ci"]        # có mạng, chỉ tới kho thư viện
   build = ["npm run build"]   # không có mạng
   start = "node server.js"    # nghe ở 127.0.0.1, cổng 8080
   ```

   Trang tĩnh chỉ cần `kind = "static"` và `folder = "dist"`.
3. Đăng nhập portal bằng GitHub, chọn **Deploy dự án**, rồi nhập tên repo và tên app.
4. Chủ máy duyệt app một lần trong NoosHome. Sau đó mỗi commit mới trên nhánh chính tự được đưa lên. Nếu bản mới không chạy được, bản cũ vẫn chạy tiếp.

App mở ở `https://apps.noosforge.workers.dev/TÊN/`. Chỉ thành viên mở được, cho tới khi chủ máy chuyển sang công khai.

## App có gì

| | |
|---|---|
| Môi trường | Node.js 24 hoặc Python 3.12 |
| Bộ nhớ | 512 MB. Hai app chạy cùng lúc |
| Địa chỉ | App nằm dưới `/TÊN/`, nên hãy dùng link tương đối hoặc biến `BASE_PATH` |
| Ai đang vào | Header `X-Noos-User` chứa tên GitHub của thành viên đã đăng nhập |
| Kích thước | Gửi lên tối đa 4 MB, trả về tối đa 20 MB, mỗi yêu cầu 25 giây |

App không có Internet, không có WebSocket và không giữ lại file sau khi khởi động lại. Đừng để mật khẩu hay khóa trong repo.

Mọi app dùng chung một địa chỉ, nên mã trong app này có thể mở app khác với tư cách người đang xem. Đừng lưu dữ liệu riêng tư trong app.

## Cách hoạt động

- Máy chạy app không mở cổng nào ra Internet. Máy tự gọi ra portal, và yêu cầu đi ngược lại trên đường đó.
- Không thể vào NoosHome, terminal hay dịch vụ khác qua portal.
- Danh sách repo đã duyệt nằm trên máy. Portal không thêm vào được.
- `npm` và `pip` chạy trong container chỉ tới được kho thư viện. App chạy không có mạng, ổ đĩa chỉ đọc và không có đặc quyền.

Sơ đồ và các bước cài đặt nằm trong [bản tiếng Anh](PORTAL.md#set-it-up).
