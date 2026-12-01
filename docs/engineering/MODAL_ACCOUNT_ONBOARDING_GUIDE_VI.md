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

## Bước 2 — Thêm tài khoản Modal mới

1. Trên thanh điều hướng bên trái, chọn **Cài đặt & Kết nối** (phím tắt `Alt + 7`).
2. Trong thẻ **Kết nối Cloud (Quản lý tài khoản Modal)**, nhấn nút **+ Thêm tài khoản Modal**.
3. Điền thông tin phạm vi làm việc (không có bất kỳ ô mật khẩu hay token nào trên trình duyệt):
   - **Tên hồ sơ**: để trống để tự lấy theo tên workspace thực, hoặc đặt tên gợi nhớ (ví dụ `company-pilot`, chỉ gồm chữ thường, số, dấu `-`).
   - **Tên ứng dụng AI trên Modal**: ví dụ `pc-company-v2`.
   - **Môi trường Modal**:
     - Gói **Modal Starter**: dùng mặc định `main` (Modal Starter không hỗ trợ tạo environment tùy chỉnh mới).
     - Gói **Team / Enterprise**: có thể dùng `main` hoặc tên environment riêng do IT tạo (ví dụ `pilot`).
   - **Tên miền HTTPS ảnh được phép**: liệt kê các tên miền chứa ảnh sản phẩm công ty, phân tách bằng dấu phẩy (ví dụ `cdn.company.com, images.company.com`).
   - **Mã đơn vị vận hành / Mã phê duyệt hạ tầng / Mã phê duyệt dữ liệu / Hạn hiệu lực**: điền theo phê duyệt nội bộ (để trống Hạn hiệu lực sẽ tự đặt +90 ngày theo múi giờ máy).
4. Chọn **1 trong 2 phương thức xác thực an toàn**:
   - **Cách A — Đăng nhập Modal qua trình duyệt (Khuyến nghị)**:
     1. Nhấn **Đăng nhập Modal qua trình duyệt (Khuyến nghị)**.
     2. Ứng dụng tạo phiên xác thực chính thức (`TokenFlow`) với Modal và mở trang `https://modal.com/...` (hoặc hiển thị nút **Mở trang đăng nhập Modal** kèm mã xác nhận phiên).
     3. Đăng nhập tài khoản Modal công ty trên chính trang web chính thức của Modal (hỗ trợ Google / GitHub / SSO / MFA) và chọn đúng **workspace công ty** để cấp quyền.
     4. Khi hoàn tất trên trang Modal, máy chủ cục bộ của ứng dụng tự nhận chứng thực qua kênh gRPC trực tiếp của Modal, lưu tệp chứng thực cục bộ với quyền chỉ tài khoản Windows hiện tại (`icacls`), **không đưa token qua trình duyệt**, rồi tự động chuyển sang Bước 3.
   - **Cách B — Nhập chứng thực cục bộ / tệp IT qua Cửa sổ bảo mật Windows (Fallback)**:
     - Dùng khi IT cấp sẵn Service User API Token (`ak-...` / `as-...`), tệp JSON chứng thực của IT, hoặc mạng nội bộ chặn phiên đăng nhập trình duyệt.
     - Nhấn **Nhập chứng thực cục bộ / tệp IT (Cửa sổ bảo mật)** trên trình duyệt (hoặc nút **Chứng thực Modal** ngay trên cửa sổ Windows **Product Classifier V2**).
     - Cửa sổ bảo mật native của Windows mở ra (tách hoàn toàn khỏi trình duyệt): dán `Token ID` + `Token Secret` (ẩn ký tự) hoặc nhấn **Nhập tệp JSON do IT cấp...** → nhấn **Xác minh & Lưu hồ sơ**.

---

## Bước 3 — Xác minh Workspace & Kiểm tra hạ tầng (Chỉ đọc)

Ngay sau khi thêm tài khoản (hoặc bất kỳ lúc nào nhấn **Kiểm tra hạ tầng Workspace**), ứng dụng thực hiện kiểm tra **chỉ đọc** (không deploy, không gọi GPU, chi phí `$0.00`) và tách rõ hai trạng thái:

1. **Đã xác thực tài khoản Modal (`workspace` thực khớp máy chủ)** — chứng thực hợp lệ trên đúng workspace đích.
2. **Trạng thái sẵn sàng chạy AI** qua 6 hạng mục:
   - **Workspace xác minh** (từ `TokenInfoGet` trên máy chủ Modal)
   - **Môi trường (`environment`)** hiện có trên workspace
   - **Ứng dụng AI (`<app>`)** gồm `run_gpu` và `check_connection_scope`
   - **Lưu trữ (`<app>-jobs`, `<app>-models`, `<app>-attempts`)**
   - **Bộ nhớ đệm 4 mô hình AI** trong `<app>-models` (`Qwen3.5-4B`, `CLIP`, `YuNet`, `RapidOCR`)
   - **Secret phạm vi (`<app>-scope`)**

- Nếu cả 6 hạng mục đều xanh (**Đã sẵn sàng kết nối & chạy AI**) → bỏ qua Bước 4, đi thẳng sang **Bước 5**.
- Nếu workspace mới chưa có hạ tầng (**Đã xác thực tài khoản — Chưa triển khai AI** hoặc **Chưa có bộ nhớ đệm 4 mô hình**) → thực hiện **Bước 4** với quyền quản trị viên.

---

## Bước 4 — Thiết lập AI lần đầu cho Workspace mới (Chỉ khi Admin xác nhận)

> **Lưu ý quan trọng trước khi thực hiện**
> - Quy trình này sử dụng **đúng mã AI hiện có của sản phẩm** (4 mô hình ghim revision/hash, hợp đồng `PER`/`FIX`/`FAILED` và 5 tệp export giữ nguyên).
> - Không có bước nào chạy tự động. Quản trị viên phải đọc kỹ **Quyền yêu cầu** và **Chi phí dự kiến**, đánh dấu xác nhận và gõ đúng tên workspace đích trước khi kích hoạt từng bước.

### Bước 4.1 — Tạo Secret phạm vi & Triển khai ứng dụng AI (CPU build, không gọi GPU)
- **Quyền yêu cầu**: tạo/cập nhật Secret `<app>-scope`, tạo Volume/Dict và triển khai App `<app>` trong environment đích.
- **Chi phí dự kiến**: build container image trên CPU của Modal (~2–5 phút lần đầu, ước tính `~$0.02–$0.08` CPU; thường nằm trong hạn mức miễn phí hàng tháng của Modal Starter). **Không gọi GPU.**
- **Thao tác**:
  1. Đánh dấu ô xác nhận quản trị viên.
  2. Gõ chính xác tên workspace đích vào ô xác nhận.
  3. Nhấn **Bước 1: Tạo Secret & Triển khai AI** và chờ trạng thái chuyển sang **Hoàn tất**.

### Bước 4.2 — Khởi tạo bộ nhớ đệm 4 mô hình AI (1 lượt GPU T4 duy nhất)
- **Quyền yêu cầu**: gọi hàm `run_gpu` (khóa chống trùng `preflight-hf04`) và ghi vào Volume `<app>-models`.
- **Chi phí dự kiến**: chạy 1 lượt **NVIDIA T4** duy nhất (~3–6 phút, ước tính `~$0.05–$0.12`) để tải 4 mô hình đã ghim từ nguồn gốc và kiểm tra checksum, chiếm ~10–12 GB trên Volume `<app>-models`.
- **Thao tác**:
  1. Đánh dấu ô xác nhận và nhập chính xác tên workspace đích.
  2. Nhấn **Bước 2: Khởi tạo Cache 4 mô hình (GPU T4)** và chờ **Hoàn tất**.
  3. Bảng kiểm tự cập nhật sang **Đã sẵn sàng kết nối & chạy AI** (4/4 mô hình).

---

## Bước 5 — Kết nối & Chạy phân loại sản phẩm

1. Trong thẻ **Kết nối Cloud**, chọn hồ sơ công ty trong danh sách và nhấn **Kết nối**.
2. Xác nhận khung **Thông tin kết nối đã xác minh** hiển thị đúng `Workspace`, `Môi trường`, `Ứng dụng triển khai (vN)` và trạng thái **Đã kết nối · Modal**.
3. (Tùy chọn) Nhấn **Kiểm tra kết nối** bất kỳ lúc nào để xác minh lại scope và deployment.
4. Chuyển sang mục **Phân loại mới** (`Alt + 2`):
   - Tải tệp `.xlsx` hoặc `.csv`, chọn bảng tính, kiểm tra ánh xạ 6 cột (`provider`, `title`, `product_type`, `size`, `designs`, `thumbnail`) và khoảng dòng.
   - Nhấn **Bắt đầu phân loại AI thật**.
   - Nếu phiên tạm dừng (`PARTIAL`) hoặc cần khởi động lại máy: mở lại ứng dụng → kết nối lại **đúng hồ sơ/workspace gốc** → nhấn **Tiếp tục phiên (Resume)**. Ứng dụng tự chặn Resume nếu chọn nhầm workspace khác.
5. Vào **Kết quả chi tiết** (`Alt + 5`) để rà soát 100% dòng pilot, và **Trung tâm xuất tệp** (`Alt + 6`) để tải đủ 5 tệp (`Combined.xlsx`, `Combined.csv`, `Personalized.csv`, `Fixed.csv`, `Failed.csv`).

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
