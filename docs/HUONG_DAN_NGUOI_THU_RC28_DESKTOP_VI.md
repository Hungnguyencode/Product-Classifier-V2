# Hướng dẫn người thử: Desktop RC.28 bản mới (kết nối lúc mở app, nguồn ảnh HTTPS công khai)

> **Người thử phải dùng bản Desktop mới** (bộ cài trong `dist\RC28\`, xem SHA256 bên dưới). Bản Desktop cũ (`20928da`, Setup `cfc6ee51…`) không hiểu chế độ nguồn ảnh mới: sau khi production lên v23, bản cũ sẽ lại hỏi xác nhận nguồn ảnh và có thể đưa bạn sang Thiết lập AI. Không dùng bản cũ để thử.

Nhập tệp, chạy, Tạm dừng/Tiếp tục, Recovery, xuất file, Policy C và cách gán nhãn PER/FIX **không đổi**. Tài liệu này chỉ ghi những điểm mới.

## 1. Cài đặt

1. Đóng ứng dụng.
2. Đối chiếu SHA256 của tệp tải về (PowerShell: `Get-FileHash .\<tên tệp> -Algorithm SHA256`):
   - `ProductClassifierV2-0.4.0-rc.28-x64-Setup.exe`: `ccdf8c04022796338b67968bc0c4a172bef7e151707b77e757643f89cdd68e34`
   - `ProductClassifierV2-0.4.0-rc.28-x64-Portable.zip`: `c6411be5d7076efb724359820413ac2ca8a56f28957c25efcb2d30aeccbb3248`
3. Chạy Setup (không cần quyền admin). Tài khoản Modal, lịch sử phiên và tệp xuất trong `%LOCALAPPDATA%\ProductClassifierV2` được giữ nguyên.
4. Số phiên bản vẫn là `0.4.0-rc.28`. Để chắc đã cài đúng bản mới, kiểm tra SHA256 của `%LOCALAPPDATA%\Programs\ProductClassifierV2\app\ProductClassifierV2.exe` là `1c8fa3c22f1bc21209f2bb6de66ec666c328ac6d81eb9707522564418f4776ef`.

## 2. Mở ứng dụng

- Khi đã có kết nối Modal được lưu và đã xác minh trước đó, ứng dụng dùng được ngay. Huy hiệu ghi **"Đã kết nối · đang xác minh"** trong vài giây, trong lúc ứng dụng kiểm tra lại ở nền.
- Trong lúc đó các nút Kết nối / Kiểm tra / Ngắt kết nối bị khóa. Không có trạng thái "Demo" thoáng qua.
- Nếu bấm **Chạy** khi việc xác minh chưa xong, ứng dụng chờ kết quả xác minh rồi mới gửi. Mọi kiểm tra trước khi gửi giữ nguyên.
- Nếu xác minh thất bại, trạng thái chuyển sang chưa kết nối và ghi lý do (ví dụ mất mạng, token bị từ chối). Bấm Kết nối lại.

## 3. Cập nhật AI (Owner/Manager, làm một lần)

Sau khi cài bản mới, worker trên Modal vẫn là v22. Ứng dụng vẫn gửi phiên được, nhưng chỉ tải ảnh từ danh sách tên miền cũ cho đến khi cập nhật. Owner/Manager vào **Cài đặt & Kết nối** → **Cập nhật AI** khi không có phiên đang chạy hoặc tạm dừng. Bước này:

1. Đưa worker lên v23 và xác minh worker.
2. Chuyển phạm vi nguồn ảnh sang **mọi tên miền HTTPS công khai (cổng 443)**.
3. Ghi một bản ghi kiểm toán trong `config\modal-scope-audit\` (danh sách tên miền cũ, mã băm phạm vi cũ và mới).

Phê duyệt và hạn phê duyệt giữ nguyên.

## 4. Nguồn ảnh

- **Không còn hộp "Xác nhận nguồn ảnh".** Tệp có tên miền mới vẫn chạy bình thường. Ứng dụng không chuyển sang Cài đặt và không mở Thiết lập AI vì tên miền mới.
- Worker luôn chặn:
  - tên miền trỏ tới localhost, mạng nội bộ, loopback, link-local hoặc metadata;
  - URL không phải HTTPS cổng 443;
  - URL có tài khoản/mật khẩu hoặc sai dạng;
  - chuyển hướng tới những đích như trên.

  Mỗi URL được thử tối đa 4 yêu cầu (tối đa 3 lần chuyển hướng) và mọi bước đều được kiểm lại.
- Đường dẫn `http://` không bao giờ tải qua http/cổng 80. Như ở v22, worker thử lại cùng đường dẫn qua `https://` cổng 443.
- Dòng có ảnh bị chặn mà không còn ảnh nào khác dùng được sẽ ra **FAILED**, kèm một trong các lý do sau. Các dòng khác không bị ảnh hưởng.
  - `MEDIA_ADDRESS_BLOCKED`: tên miền trỏ tới địa chỉ không công khai.
  - `MEDIA_URL_BLOCKED`: không phải HTTPS cổng 443, có tài khoản/mật khẩu, sai dạng hoặc chuyển hướng không hợp lệ.
  - `MEDIA_HOST_NOT_APPROVED`: chỉ gặp khi worker vẫn là v22 (chưa Cập nhật AI) và tên miền nằm ngoài danh sách cũ.

## 5. Các thông báo mới khi bấm Chạy

- **"Worker AI trên Modal là phiên bản cũ, chưa hỗ trợ chế độ nguồn ảnh HTTPS công khai…"**: phạm vi đã ở chế độ mới nhưng worker là v22 (ví dụ sau khi quay lui). Không có dữ liệu nào được gửi. Báo Owner/Manager.
- **"Phạm vi AI của tài khoản này chưa bật nguồn ảnh…"**: hồ sơ được thiết lập trước bản này và chưa từng có nguồn ảnh. Không có dữ liệu nào được gửi. Owner/Manager bấm Cập nhật AI (hoặc Thiết lập AI nếu worker đã là bản mới nhất).

## 6. Báo lỗi

Gửi kèm:
- mã phiên (16 ký tự);
- ảnh chụp màn hình;
- tệp `%LOCALAPPDATA%\ProductClassifierV2\desktop.log`.

Không gửi token Modal và không gửi dữ liệu khách hàng qua kênh chat.
