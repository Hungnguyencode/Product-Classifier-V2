# Hướng dẫn bàn giao & Onboarding tài khoản Modal cho Leader (Product Classifier V2)

Tài liệu này dành cho PO hướng dẫn trực tiếp Leader / quản trị viên vận hành quy trình trọn vẹn trên Windows mà **không cần cài Python, không cần mở PowerShell, không cần soạn tay tệp JSON hay chỉnh sửa mã nguồn**.

> **Cam kết bảo mật cốt lõi**
> - Bộ cài sạch (`Setup.exe` / `Portable.zip`) **không chứa sẵn tài khoản của PO** hay bất kỳ chứng thực nào.
> - Ứng dụng **không thu thập mật khẩu Modal** và **không truyền raw token qua API trình duyệt, log hay Git**.
> - Việc liên kết tài khoản chỉ xác minh danh tính workspace thực trên máy chủ Modal và kiểm tra hạ tầng ở chế độ **chỉ đọc** — **không tự deploy, không tự tải model và không tự gọi GPU**.
> - Không sao chép credential, cache mô hình hay dữ liệu cá nhân sang workspace công ty.

---

## Bước 1 — Cài đặt ứng dụng trên Windows

1. Kiểm tra mã kiểm toàn vẹn **SHA-256** của tệp cài đặt theo tệp `SHA256.json` đi kèm bản phát hành.
2. Chọn một trong hai cách triển khai:
   - **Bản cài đặt (`ProductClassifierV2-<version>-x64-Setup.exe`)**: Nhấp đúp để cài vào tài khoản người dùng Windows hiện tại (không cần quyền Administrator). Sau khi cài, mở **Product Classifier V2** từ Desktop hoặc Start Menu.
   - **Bản Portable (`ProductClassifierV2-<version>-x64-Portable.zip`)**: Giải nén vào thư mục nội bộ và chạy `ProductClassifierV2.exe`.
3. Khi ứng dụng mở lần đầu:
   - Cửa sổ điều khiển **Product Classifier V2** (Windows) xuất hiện kèm trình duyệt web cục bộ (`http://127.0.0.1:8595`).
   - Mặc định ứng dụng ở trạng thái **Chưa kết nối (0 hồ sơ)** và chạy ở **Chế độ thử nghiệm (Demo)** an toàn.

---

## Bước 2 — Thêm tài khoản Modal mới (1 chạm, không cần phê duyệt compute trước)

1. Trên thanh điều hướng bên trái, chọn **Cài đặt & Kết nối** (phím tắt `Alt + 7`).
2. Trong thẻ **Tài khoản Modal & Kết nối AI**, nhấn nút **+ Thêm tài khoản**.
3. Chọn **1 trong 2 phương thức xác thực an toàn** (không có bất kỳ ô mật khẩu hay token nào trên trình duyệt; không yêu cầu điền mã phê duyệt compute hay danh sách tên miền ngay lúc liên kết tài khoản):
   - **Cách A — Đăng nhập Modal qua trình duyệt (Khuyến nghị)**:
     1. Nhấn **Đăng nhập Modal qua trình duyệt**.
     2. Ứng dụng tạo phiên xác thực chính thức (`TokenFlow`) với Modal và mở trang `https://modal.com/...` (hoặc hiển thị nút **Mở trang đăng nhập Modal** kèm mã xác nhận phiên).
     3. Đăng nhập tài khoản Modal công ty trên chính trang web chính thức của Modal (hỗ trợ Google / GitHub / SSO / MFA) và chọn đúng **workspace công ty** để cấp quyền.
     4. Khi hoàn tất trên trang Modal, máy chủ cục bộ của ứng dụng tự nhận chứng thực qua kênh gRPC trực tiếp của Modal, lưu tệp chứng thực cục bộ với quyền chỉ tài khoản Windows hiện tại (`icacls`), **không đưa token qua trình duyệt**, và đặt mặc định `provider_permitted=false` (chỉ xác thực danh tính & kiểm tra chỉ đọc).
   - **Cách B — Nhập token / tệp IT qua Cửa sổ bảo mật Windows (Fallback)**:
     - Dùng khi IT cấp sẵn Service User API Token (`ak-...` / `as-...`), tệp JSON chứng thực của IT, hoặc mạng nội bộ chặn phiên đăng nhập trình duyệt.
     - Nhấn **Nhập token / tệp IT (Windows)** trên trình duyệt (hoặc nút **Chứng thực Modal** ngay trên cửa sổ Windows **Product Classifier V2**).
     - Cửa sổ bảo mật native của Windows mở ra (tách hoàn toàn khỏi trình duyệt): dán `Token ID` + `Token Secret` (ẩn ký tự) hoặc nhấn **Nhập tệp JSON do IT cấp...** → nhấn **Xác minh & Lưu hồ sơ**.

---

## Bước 3 — Kết nối hoặc Thiết lập AI (1 chạm, không cần nhập file trước)

1. Nếu workspace **đã có sẵn hạ tầng AI**:
   - Chọn tài khoản trong danh sách và nhấn **Kết nối**.
   - Ứng dụng tự nhận diện workspace, môi trường, ứng dụng triển khai tương thích và xác minh quyền tài khoản thực tế, sau đó chuyển sang trạng thái **Đã kết nối · Modal**.
2. Nếu workspace **chưa có hạ tầng AI**:
   - Nhấn nút **Thiết lập AI** (duy nhất 1 nút).
   - Đọc ngắn gọn tên workspace và chi phí dự kiến (~5–10 phút, ước tính `~\$0.07–\$0.20` một lần duy nhất cho CPU build + 1 lượt GPU T4 tải 4 mô hình), đánh dấu xác nhận và nhấn **Bắt đầu thiết lập AI**.
   - Hệ thống tự điều phối triển khai ứng dụng, khởi tạo bộ nhớ đệm 4 mô hình (`Qwen3.5-4B`, `CLIP`, `YuNet`, `RapidOCR`) và tự động kết nối sẵn sàng.

---

## Bước 4 — Nhập CSV/Excel & Chạy phân loại AI thật

1. Nhấn **Mở Phân loại mới** (hoặc chọn **Phân loại mới** ở thanh bên trái, `Alt + 2`).
2. Kéo thả hoặc chọn tệp `.csv` / `.xlsx` (ví dụ Root CSV `4.409` dòng). Hệ thống mặc định chọn **Toàn bộ tệp** và tự động khớp 6 cột chuẩn (`provider`, `title`, `product_type`, `size`, `thumbnail`, `designs`).
3. Nhấn **Phân loại bằng AI thật** một lần duy nhất:
   - Backend tự nhận diện các nguồn ảnh HTTPS hợp lệ trong tệp, áp dụng chính sách bảo vệ SSRF/HTTPS/IP công cộng ở tầng hệ thống (người dùng không cần chọn từng tên miền hay quay lại Cài đặt).
   - Hệ thống tự động chia nhiều lượt GPU (`300s`/lượt) và tự tiếp tục nối tiếp qua checkpoint SQLite cho đến khi hoàn tất toàn bộ tệp (ví dụ `PER + FIX + FAILED = 4.409`).
   - Nếu gặp gián đoạn thực sự (mất mạng, tắt máy), mở lại ứng dụng → kết nối lại đúng tài khoản → nhấn **Tiếp tục** (`Resume`) để chạy tiếp an toàn mà không mất hay trùng dòng nào.
4. Vào **Kết quả chi tiết** (`Alt + 5`) để rà soát 100% dòng pilot, và **Trung tâm xuất tệp** (`Alt + 6`) để tải đủ 5 tệp (`Combined.xlsx`, `Combined.csv`, `Personalized.csv`, `Fixed.csv`, `Failed.csv`).

---

## Bước 6 — Ngắt kết nối sau khi hoàn tất ca làm việc

1. Đảm bảo không còn phiên AI nào ở trạng thái đang chạy (`STARTING`/`RUNNING`) hoặc chưa xác định (`UNKNOWN`).
2. Vào **Cài đặt & Kết nối → Kết nối Cloud**, nhấn **Ngắt kết nối**.
3. Ứng dụng đóng phiên SDK Modal và trở về chế độ Demo ngoại tuyến. **Hồ sơ cục bộ và toàn bộ lịch sử job cục bộ vẫn được giữ nguyên** (có thể mở xem và tải lại kết quả ngoại tuyến bất kỳ lúc nào).

---

## Bước 7 — Xóa hồ sơ cục bộ & Phân biệt 4 mức độ kết thúc

Khi muốn gỡ tài khoản khỏi máy trạm (ví dụ đổi máy, đổi nhân sự hoặc kết thúc pilot):

1. Đảm bảo không còn phiên nào đang hoạt động hoặc `UNKNOWN` (hệ thống tự chặn xóa để bảo vệ việc đối soát).
2. Chọn hồ sơ cần gỡ trong **Kết nối Cloud** → nhấn **Xóa hồ sơ cục bộ**.
3. Đọc bảng phân biệt 4 mức độ, gõ chính xác **tên hồ sơ** vào ô xác nhận → nhấn **Xác nhận xóa cục bộ**.

### Bảng phân biệt bắt buộc (4 thao tác độc lập)

| Thao tác | Tác động trên máy trạm này | Tác động lên lịch sử job cục bộ | Tác động lên Modal Cloud |
| --- | --- | --- | --- |
| **1. Ngắt kết nối (Disconnect)** | Đóng phiên làm việc hiện tại; giữ hồ sơ & tệp chứng thực. | Giữ nguyên 100%. | Không thay đổi. |
| **2. Xóa hồ sơ cục bộ (Delete Local Profile)** | Xóa hồ sơ khỏi `modal-profiles.json` và xóa tệp `modal-credentials/<id>.json`. | Giữ nguyên 100% (vẫn xem được ngoại tuyến). | Không thu hồi token, không xóa app/Volume. |
| **3. Thu hồi token phía Modal (Revoke Token)** | Không thực hiện tự động từ app. | Không ảnh hưởng. | Quản trị viên vào **Modal Dashboard → Settings → API Tokens** để thu hồi (Revoke) token đã cấp. |
| **4. Dừng / gỡ tài nguyên Cloud (Stop Cloud Resources)** | Không thực hiện tự động từ app. | Không ảnh hưởng. | Quản trị viên vào **Modal Dashboard** để dừng App, đóng/xóa Secret `<app>-scope`, Volume (`-jobs`, `-models`) hoặc Dict (`-attempts`) sau khi đối soát và kiểm kê retention. |

---

## Xử lý nhanh các tình huống thường gặp

- **Mạng nội bộ chặn trang đăng nhập trình duyệt Modal**: Chuyển sang **Cách B (Cửa sổ bảo mật Windows)** để nhập API Token do IT cấp hoặc chọn tệp JSON chứng thực của IT.
- **Lỗi `ENVIRONMENT_CREATE_UNSUPPORTED` khi thiết lập lần đầu**: Workspace đang dùng gói Modal Starter (chỉ có sẵn environment `main`). Đổi trường **Môi trường Modal** về `main`.
- **Lỗi `JOB_ACTIVE_OR_UNKNOWN` khi đổi/ngắt/xóa hồ sơ**: Mở mục **Đang xử lý** hoặc **Lịch sử phiên**, kết nối lại đúng hồ sơ gốc và nhấn **Theo dõi lại** để đối soát hoàn tất trước khi chuyển hoặc xóa hồ sơ.
- **Không thể nhấn Tiếp tục (Resume) trên phiên cũ**: Kiểm tra xem bạn đã kết nối đúng workspace/app/environment gốc của phiên đó chưa. Ứng dụng chặn Resume chéo workspace để bảo toàn tính toàn vẹn dữ liệu.
