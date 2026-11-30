# R06 · Tài liệu Bàn giao Sản phẩm — Product Classifier V2 (Desktop Windows)

- **Phiên bản ứng viên:** `0.4.0-rc.1` (Windows x64, chưa ký số — bản nội bộ)
- **Engine AI mặc định:** V2 Baseline (`v2-po-direction-1`), 1 GPU (`CUDA:0`), duy trì 4 model đã chốt (`Qwen/Qwen3.5-4B` NF4, `RapidOCR`, `YuNet`, `CLIP openai/clip-vit-base-patch32`).
- **Phạm vi sử dụng hiện tại:** **Pilot nội bộ có giám sát** sau khi hoàn tất các cổng nghiệm thu G5-B, G6 và G7. **Chưa phải bản phát hành production tự động hóa hoàn toàn.**

> **Cảnh báo vận hành quan trọng (Pilot có giám sát):**
> 1. Ứng dụng tách biệt hoàn toàn giữa **Chế độ thử nghiệm (Demo — giả lập cục bộ, KHÔNG phải AI thật)** và **Phân loại bằng AI thật (C05 đã được quản trị viên phê duyệt)**.
> 2. Trong giai đoạn pilot hiện tại, **nhân viên bắt buộc phải rà soát thủ công mọi dòng `PER`, `FIX` và `FAILED`** trước khi sử dụng kết quả cho bất kỳ thao tác nghiệp vụ nào.

---

## 1. Hướng dẫn Bắt đầu Nhanh cho Nhân viên (Employee Quick-Start)

Nhân viên **không cần** cài Python, Git, VS Code, không cần mở PowerShell và **không cần** nhập API token hay mã phê duyệt.

1. Nhấp đúp biểu tượng **Product Classifier V2** (nền xanh ngọc) trên **Desktop** hoặc **Start Menu**.
2. Cửa sổ điều khiển nhỏ sẽ xuất hiện (`Demo cục bộ` hoặc `C05 đã cấu hình`) và trình duyệt tự động mở giao diện tại `http://127.0.0.1:8595`.
3. Ở góc trên bên phải có thể đổi **Giao diện Tối / Sáng** (lựa chọn tự lưu trên trình duyệt). Phím tắt chuyển màn hình nhanh: `Alt+1` đến `Alt+7`.
4. Chọn **Phân loại mới** → kéo thả tệp `.csv` hoặc `.xlsx` → kiểm tra xem trước → nhấn **Phân loại bằng AI thật** (khi đã được quản trị viên bật) hoặc **Chạy thử nghiệm (Giả lập)** để làm quen quy trình.
5. Theo dõi tiến độ ở màn hình **Đang xử lý**, kiểm tra chi tiết từng dòng tại **Kết quả chi tiết**, và tải đủ 5 tệp tại **Trung tâm xuất tệp**.
6. Khi làm việc xong, đóng tab trình duyệt và nhấn **Thoát ứng dụng** trên cửa sổ Desktop Host.

---

## 2. Cài đặt và Nâng cấp Ứng dụng Windows

### Cài đặt mới (không cần quyền Administrator)
1. Xác minh tệp `ProductClassifierV2-0.4.0-rc.1-x64-Setup.exe` khớp SHA-256 trong `SHA256.json`.
2. Nhấp đúp `Setup.exe`. *(Vì bản nội bộ chưa ký số `signed: false`, nếu Windows SmartScreen hiển thị cảnh báo, xác minh lại nguồn nội bộ rồi chọn **More info → Run anyway**.)*
3. Bộ cài tự cài vào `%LOCALAPPDATA%\Programs\ProductClassifierV2` (tài khoản hiện tại, không hỏi UAC Admin) và tạo lối tắt ở Desktop & Start Menu.
4. Nếu dùng bản di động: giải nén `ProductClassifierV2-0.4.0-rc.1-x64-Portable.zip` vào bất kỳ thư mục nào có quyền ghi (hỗ trợ đường dẫn tiếng Việt) và nhấp đúp `ProductClassifierV2.exe`.

### Nâng cấp lên phiên bản mới
1. **Đóng hẳn** ứng dụng Product Classifier V2 đang chạy (bộ cài sẽ tự chặn nâng cấp với mã `2` nếu ứng dụng còn mở).
2. Chạy tệp `Setup.exe` của phiên bản mới. Bộ cài nâng cấp nguyên tử hai pha (`app-next` → `app-backup` → `app`) và tự khôi phục bản cũ nếu gặp sự cố đĩa/quyền ghi.
3. Toàn bộ dữ liệu lịch sử phiên, kết quả xuất và cấu hình tại `%LOCALAPPDATA%\ProductClassifierV2` được **giữ nguyên hoàn toàn**.

---

## 3. Yêu cầu Tệp Đầu vào CSV/XLSX và Ánh xạ Cột

- **Định dạng hỗ trợ:** `.csv` (dấu chấm phẩy `;` hoặc dấu phẩy `,`, khuyến nghị UTF-8 BOM) và `.xlsx` (Excel hiện đại), dung lượng tối đa **15 MiB**.
- **Dòng tiêu đề:** Bắt buộc nằm ở dòng đầu tiên của bảng; không được có hai cột trùng tên sau khi chuẩn hóa và không được có dữ liệu nằm trong cột không có tiêu đề.
- **6 trường chuẩn của hệ thống:**
  1. `provider` *(bắt buộc)* — Nhà cung cấp / xưởng in (tự nhận diện thêm: `supplier`, `vendor`).
  2. `title` *(bắt buộc)* — Tiêu đề sản phẩm (tự nhận diện thêm: `product name`, `product title`).
  3. `product_type` *(bắt buộc)* — Loại / danh mục sản phẩm (tự nhận diện thêm: `type`, `product category`).
  4. `size` *(bắt buộc)* — Kích thước sản phẩm (tự nhận diện thêm: `product size`).
  5. `designs` *(bắt buộc ít nhất 1 trong 2 cột ảnh)* — Đường dẫn ảnh thiết kế; nhiều ảnh cách nhau bằng dấu `|` (tự nhận diện: `design`, `design url`, `design urls`, `artwork`).
  6. `thumbnail` *(tùy chọn nếu đã có `designs`)* — Đường dẫn ảnh thu nhỏ dự phòng (tự nhận diện: `thumbnail url`, `preview url`).
- Nếu tên cột trong tệp không trùng gợi ý tự động (ví dụ tiêu đề tiếng Việt), màn hình **Phân loại mới** sẽ gắn nhãn `Cần chọn` để nhân viên ánh xạ thủ công tới đúng cột nguồn. Có thể chọn `Bỏ qua cột này (null)` cho một trong hai cột media.

---

## 4. Chọn Worksheet và Khoảng Dòng Dữ liệu

- **Worksheet (`.xlsx`):** Khi tệp Excel có nhiều sheet, chọn đúng sheet cần xử lý trong ô **Worksheet Excel** (mặc định mở sheet đang active). Với `.csv`, không có worksheet (`sheet: null`).
- **Đánh số dòng (1-based, bỏ dòng tiêu đề):**
  - Dòng dữ liệu `1` là dòng đầu tiên ngay sau dòng tiêu đề (tức dòng 2 trong Excel).
  - Các dòng trống xen giữa được giữ nguyên tọa độ nguồn nhưng không sinh sản phẩm thừa.
- **Chọn phạm vi:** Chọn **Toàn bộ tệp (`1–N`)** hoặc **Khoảng dòng tùy chọn** (`Từ dòng` đến `Đến dòng`, bao gồm cả hai cận).
- Sau khi chọn xong, nhấn **Cập nhật xem trước & Xác thực** để kiểm tra tối đa 5 dòng xem trước kèm số `Dòng nguồn` chính xác và tổng số sản phẩm đã chọn.
- Khi phiên đã bắt đầu, lựa chọn worksheet, ánh xạ cột và khoảng dòng được **đóng băng bất biến** cho toàn bộ các lượt Checkpoint/Resume của phiên đó. Muốn đổi phạm vi, cần tạo phiên mới.

---

## 5. Ý nghĩa Phân loại `PER`, `FIX` và `FAILED`

Hệ thống tuân thủ nghiêm ngặt **hợp đồng phân loại nhị phân** (chỉ có đúng 2 nhãn nghiệp vụ):

| Mã hệ thống | Hiển thị tiếng Việt | Màu đại diện | Ý nghĩa nghiệp vụ & kỹ thuật |
|---|---|---|---|
| **`PER`** | **Cá nhân hóa** | Xanh lá | Artwork dùng để in chứa ảnh người thật mang tính cá nhân (kể cả không thấy mặt), tên riêng/họ gia đình/thông điệp cá nhân hóa rõ ràng, collage kỷ niệm hoặc chủ thể cá nhân hóa có bằng chứng độc lập. Không yêu cầu sản phẩm phải có khung chỉnh sửa/placeholder. |
| **`FIX`** | **Cố định** | Xanh dương | Đồ họa thương mại, họa tiết lặp, typography chung, phong cảnh, fan art cố định không mang dấu hiệu cá nhân hóa độc lập. |
| **`FAILED`** | **Lỗi xử lý** | Đỏ | **Trạng thái kỹ thuật, KHÔNG phải nhãn nghiệp vụ thứ ba.** Xảy ra khi toàn bộ URL ảnh không tải/giải mã được (403, 404, timeout, hỏng tệp, thiếu media) hoặc mô hình không trả kết quả hợp lệ. Trong tệp xuất, cột `classification` của dòng `failed` luôn **để trống** — tuyệt đối không tự ép thành `FIX`. |

- Cờ **`Cần rà soát` (`needs_review = true`)** là metadata hỗ trợ ưu tiên kiểm tra (khi bằng chứng nhập nhằng hoặc có lỗi media một phần), **không phải nhãn phân loại thứ ba**.

---

## 6. Checkpoint, Tiếp tục (Resume) và Phục hồi Sự cố

- **Tiến độ trung thực:** Với phiên AI thật chạy trên GPU từ xa, hệ thống **không bịa thanh tiến độ theo từng giây**. Số dòng `processed / row_count` và bộ đếm `PER / FIX / FAILED` chỉ cập nhật sau khi tải và xác minh xong gói kết quả + checksum SQLite từ máy chủ.
- **Tạm dừng an toàn (`INTERRUPTED` / `PARTIAL`):** Khi phiên đạt giới hạn lượt (`max_rows` hoặc `max_seconds`), toàn bộ dòng đã xử lý được khóa trong `checkpoint.sqlite3`. Nhân viên có thể tải bản xuất một phần (`PARTIAL`) hoặc nhấn **Tiếp tục phiên** để chạy nốt các dòng còn lại mà không làm lại phần đã xong.
- **Tắt và mở lại ứng dụng:** Toàn bộ phiên C05 và phiên Demo đã hoàn tất được lưu trên đĩa tại `%LOCALAPPDATA%\ProductClassifierV2\jobs\`. Mở lại ứng dụng, vào **Lịch sử phiên** để nhấn **Mở lại**, **Theo dõi** hoặc **Tiếp tục** (không gọi mạng khi đọc danh sách cục bộ).
- **Trạng thái `UNKNOWN` (Tạm mất xác nhận từ xa):** Hệ thống khóa nút tạo phiên trùng (HTTP `409 Conflict`). **Không tạo phiên mới để chạy lại**; chỉ nhấn **Theo dõi lại** để kiểm tra lại lượt cũ đã gửi.

---

## 7. Năm Tệp Xuất Kết quả và Lược đồ Cột

Mọi phiên hoàn tất (hoặc xuất một phần có ghi nhãn `PARTIAL`) đều tạo đủ **5 tệp nguyên tử** tại **Trung tâm xuất tệp**:

1. `Personalized.csv` — Chỉ các dòng `status=completed`, `classification=PER`.
2. `Fixed.csv` — Chỉ các dòng `status=completed`, `classification=FIX`.
3. `Failed.csv` — Chỉ các dòng `status=failed`, `classification` **trống**.
4. `Combined.csv` — Toàn bộ dòng đã xử lý theo đúng thứ tự `row_index` gốc (UTF-8 BOM, phân tách `;`).
5. `Combined.xlsx` — Sổ tính Excel định dạng sẵn (tiêu đề cố định nền Teal, AutoFilter, tô màu `PER`/`FIX`/`failed`, wrap text cho `reason`/`errors`, định dạng `0.0%` cho `confidence`).

- **Quy tắc bảo toàn:** Với phiên hoàn tất, luôn thỏa mãn `PER + FIX + FAILED = tổng số dòng đã chọn`, mỗi `row_index` xuất hiện đúng 1 lần, giữ nguyên 6 cột gốc.
- **Bảo vệ chống công thức độc hại (Formula Injection):** Mọi ô văn bản bắt đầu bằng `=`, `+`, `-`, `@` được tự động chèn dấu nháy đơn `'` khi xuất CSV/XLSX để Excel không thực thi công thức ngoài ý muốn.
- **Lược đồ cột chuẩn:** `provider`, `title`, `product_type`, `size`, `thumbnail`, `designs`, `row_index`, `status`, `classification`, `needs_review`, `confidence`, `reason`, `source_used`, `errors` *(và bổ sung `source_sheet`, `source_data_row` ở cuối khi phiên dùng bộ chọn R03-UX-01)*.

---

## 8. Cách Đọc Cột Độ tin cậy AI (`confidence`) trong Excel

- Cột `confidence` trong `Combined.xlsx` hiển thị dạng phần trăm (ví dụ `92.5%`, giá trị số gốc vẫn giữ là `0.925`).
- **Độ tin cậy AI (`confidence`) KHÔNG phải là độ chính xác đo kiểm thực tế (measured accuracy).** Đây chỉ là mức tự tin tự ước lượng của mô hình VLM cho riêng sản phẩm đó; mô hình vẫn có thể tự tin cao trên một nhận định sai (đặc biệt là bỏ sót trường hợp cá nhân hóa tinh tế).
- **Quy trình bắt buộc trong giai đoạn Pilot:**
  - Nhân viên **rà soát thủ công toàn bộ các dòng `PER`, `FIX` và `FAILED`** trước khi chốt dữ liệu nghiệp vụ.
  - Ưu tiên kiểm tra trước các dòng có `needs_review = TRUE`, các dòng có `confidence` thấp, các dòng `source_used = thumbnail` (chỉ dùng ảnh thu nhỏ dự phòng), và toàn bộ `Failed.csv`.
  - Giao diện **Kết quả chi tiết** không tải ảnh trực tiếp ra trình duyệt để bảo vệ ranh giới media được phê duyệt; nhân viên đối chiếu ảnh gốc qua hệ thống nội bộ đã được cấp quyền khi cần xác minh.

---

## 9. Xử lý Sự cố Vận hành Thường gặp (Troubleshooting)

| Triệu chứng | Nguyên nhân phổ biến | Cách xử lý |
|---|---|---|
| Hộp thoại *"Ứng dụng đang chạy..."* khi nhấp đúp lối tắt | Đã có một phiên bản Product Classifier V2 đang mở (Windows Mutex bảo vệ chống trùng). | Mở lại cửa sổ Product Classifier V2 trên thanh Taskbar và bấm **Mở giao diện** (hoặc mở lại URL ghi trong `%LOCALAPPDATA%\ProductClassifierV2\port.txt`). |
| Không mở được cổng `8595` | Có phần mềm khác chiếm cổng `8595`. | Ứng dụng tự động thử cổng kế tiếp trong dải `8595–8615` và ghi cổng thực tế vào cửa sổ Desktop Host + `port.txt`. |
| Chỉ thấy nút **Chạy thử nghiệm (Giả lập)**, không bấm được **Phân loại bằng AI thật** | Chưa có tệp cấu hình quản trị hợp lệ tại `%LOCALAPPDATA%\ProductClassifierV2\config\admin.json` hoặc thiếu cờ phê duyệt. | Liên hệ quản trị viên kiểm tra `admin.json` (xem Mục 10). |
| Lỗi `400` *"tên miền HTTPS chưa được phê duyệt"* | Cột `designs` hoặc `thumbnail` chứa đường dẫn HTTP thường hoặc domain nằm ngoài `media_hosts`. | Kiểm tra lại dữ liệu URL trong tệp nguồn hoặc báo quản trị viên xem xét bổ sung domain được phép. |
| Lỗi `409` *"Đang có một phiên phân loại chưa kết thúc"* | Có phiên AI thật khác đang `RUNNING` hoặc `UNKNOWN`. | Vào **Lịch sử phiên** → bấm **Theo dõi** phiên cũ đến khi hoàn tất hoặc `PARTIAL` trước khi gửi phiên mới. |
| Trạng thái `UNKNOWN` | Mất kết nối tạm thời hoặc không xác nhận được phản hồi từ Modal/Kaggle. | **Tuyệt đối không tạo phiên mới.** Bấm **Theo dõi lại** để truy vấn lại trạng thái phiên cũ. |
| Ứng dụng không cho thoát khi bấm **Thoát ứng dụng** | Có phiên Demo cục bộ đang xử lý dở. | Chờ vài giây cho phiên Demo chạy xong rồi bấm thoát lại. |
| Cảnh báo Windows SmartScreen khi mở `Setup.exe` | Bản nội bộ `0.4.0-rc.1` chưa ký số Authenticode (`signed: false`). | Chỉ chạy tệp đã đối chiếu đúng SHA-256 trong `SHA256.json`; không tắt SmartScreen hệ thống. |

---

## 10. Cấu hình Quản trị viên & Phê duyệt Nhà cung cấp

Quản trị viên cấu hình **một lần duy nhất** trên máy đã được phê duyệt bằng cách đặt tệp JSON bên ngoài thư mục cài đặt tại:
`%LOCALAPPDATA%\ProductClassifierV2\config\admin.json`

### Mẫu cấu hình cho Modal (mặc định khuyến nghị sau G5-A)
```json
{
  "provider": "modal",
  "kaggle_owner": "ten-to-chuc-hop-le",
  "written_approval": "MA-PHE-DUYET-VAN-BAN-PO",
  "provider_permitted": true,
  "data_approval": "MA-PHE-DUYET-DU-LIEU-PO",
  "media_hosts": ["approved-media-host.example.com"],
  "qwen_devices": [0],
  "max_seconds": 300,
  "poll_interval_seconds": 10,
  "auto_resume": false,
  "modal_app": "ten-modal-app-da-duyet",
  "modal_environment": "main"
}
```

### Nguyên tắc bảo mật bắt buộc
- **Không đặt token/mật khẩu trong `admin.json`, Git hay tệp sản phẩm.** Xác thực Modal/Kaggle được quản lý riêng bằng credential CLI chính thức ngoài ứng dụng (ví dụ `~/.modal.toml` hoặc `%USERPROFILE%\.kaggle\kaggle.json`) với quyền đọc giới hạn cho tài khoản Windows vận hành.
- Giao diện người dùng và API `/api/config` **không bao giờ** hiển thị `written_approval`, `data_approval` hay token.
- Phê duyệt dữ liệu (`data_approval`) và nhà cung cấp (`provider_permitted`) chỉ được bật sau khi có văn bản duyệt thực tế của PO/công ty cho đúng phạm vi dữ liệu; không tái sử dụng mã phê duyệt của đợt nghiệm thu cũ cho dữ liệu mới.
- Nếu `admin.json` bị sai cú pháp JSON hoặc thiếu điều kiện phê duyệt, ứng dụng tự động khóa chế độ AI thật và lùi an toàn về **Chế độ thử nghiệm (Demo)** (không ghi lộ nội dung cấu hình ra `desktop.log`).
- Chẩn đoán kỹ thuật chi tiết (`job_id`, `remote_ref`, `attempt`, `raw_error`) nằm riêng trong mục thu gọn **Cài đặt & Quản trị → Khu vực Quản trị viên & Kiểm thử kỹ thuật (C03 / C05)**.

---

## 11. Lưu trữ Dữ liệu, Thời hạn Lưu giữ (Retention) và Dọn dẹp

- **Vị trí lưu cục bộ:**
  - Nhị phân ứng dụng (chỉ đọc với người dùng thường): `%LOCALAPPDATA%\Programs\ProductClassifierV2\app\`
  - Dữ liệu vận hành & nhật ký: `%LOCALAPPDATA%\ProductClassifierV2\`
    - `config\admin.json` — cấu hình quản trị một lần.
    - `jobs\c05_*\` — từng phiên AI thật (`job.json`, `input.json`, `result-a*.zip`, `exports\`).
    - `jobs\demo_*\` — từng phiên Demo cục bộ (`input.*`, `demo-result.json`, `exports\`).
    - `desktop.log` — nhật ký vòng đời máy chủ xoay vòng tự động (tối đa `256 KiB × 3` tệp, không ghi token hay nội dung sản phẩm).
- **Quy tắc Retention & Dọn dẹp:**
  - Mỗi đợt dữ liệu production/pilot phải có thời hạn lưu giữ ghi rõ trong văn bản phê duyệt PO.
  - Khi đến hạn dọn dẹp: đối chiếu chính xác `job_id` cần xóa trong `jobs\`, xóa đúng prefix tương ứng trên bộ lưu trữ từ xa (nếu có), giữ lại biên bản tổng hợp/bằng chứng kiểm toán theo thỏa thuận và không xóa nhầm dữ liệu của phiên khác.
  - Với job tích hợp `bdb23ab6521a41f4`, áp dụng riêng checklist retention hạn `2026-12-07 23:59:59 UTC+7` tại [R05_R06_CODEX_AUDIT_INDEX.md](engineering/R05_R06_CODEX_AUDIT_INDEX.md#8-checklist-retention-dọn-dẹp-cho-job-bdb23ab6521a41f4).

---

## 12. Gỡ cài đặt và Rollback về Phiên bản Trước

### Gỡ cài đặt an toàn
1. Đóng ứng dụng Product Classifier V2.
2. Mở **Windows Settings → Apps → Installed apps → Product Classifier V2 → Uninstall** (hoặc chạy `%LOCALAPPDATA%\Programs\ProductClassifierV2\Uninstall.exe`).
3. Trình gỡ cài đặt kiểm tra tệp sở hữu `.pcv2-install`, xóa sạch thư mục nhị phân `app\`, lối tắt Desktop/Start Menu và khóa Registry `HKCU`, đồng thời **giữ nguyên 100% dữ liệu người dùng tại `%LOCALAPPDATA%\ProductClassifierV2`**.
4. Chỉ xóa thủ công `%LOCALAPPDATA%\ProductClassifierV2` nếu đã sao lưu xong toàn bộ kết quả xuất và được phép xóa dữ liệu.

### Rollback về phiên bản trước
1. Đóng ứng dụng Product Classifier V2 đang chạy.
2. Chạy trực tiếp tệp `ProductClassifierV2-<phiên_bản_trước>-x64-Setup.exe` (đã xác minh SHA-256). Bộ cài sẽ thay thế nguyên tử thư mục `app\` bằng bản trước và cập nhật lại Registry mà **không làm mất `config\admin.json` hay lịch sử phiên**.
3. Hoặc giải nén `ProductClassifierV2-<phiên_bản_trước>-x64-Portable.zip` để chạy dự phòng ngay lập tức (dùng chung `%LOCALAPPDATA%\ProductClassifierV2`).

---

## 13. Kiến trúc Đóng gói & Hướng dẫn Build Tái lập

Chi tiết đầy đủ nằm tại [R04_WINDOWS_PACKAGING.md](engineering/R04_WINDOWS_PACKAGING.md). Tóm tắt nhanh:
- **Thành phần:** PyInstaller `6.16.0` (`--onedir --windowed --noupx`) + Tkinter desktop host (`packaging/windows/desktop.py`) + Localhost UI 7 màn hình (`src/product_classifier/ui_assets/`) + NSIS `v3.12` Unicode non-admin (`packaging/windows/setup.nsi`).
- **Môi trường build chuẩn:** CPython `3.12.6` Windows AMD64 với đúng phụ thuộc ghim trong `packaging/windows/requirements-build.txt` + NSIS `v3.12`.
- **Lệnh build tái lập trên cây mã sạch:**
  ```powershell
  powershell -ExecutionPolicy Bypass -File packaging/windows/build.ps1 `
      -Python "runtime/r04-build-env/Scripts/python.exe" `
      -MakeNsis "<ĐƯỜNG_DẪN>\makensis.exe" `
      -Version "0.4.0-rc.1"
  ```
- Script tự động xác minh tài nguyên giao diện, chặn rò rỉ tệp riêng tư, chạy `ProductClassifierV2.exe --self-check` và sinh bảng kê `SHA256.json` ghi nhận `source_commit`, `source_dirty` và `signed: false`.

---

## 14. Giới hạn Đã biết, Số liệu Nghiên cứu Đóng băng & Danh mục Nghiệm thu Phát hành

### Số liệu nghiên cứu đã đóng băng (chỉ dùng để tham chiếu năng lực, không phóng đại)
Theo báo cáo đóng nghiên cứu [R01_RESEARCH_CLOSEOUT.md](engineering/R01_RESEARCH_CLOSEOUT.md) cho **V2 Baseline (`v2-po-direction-1`, 1 GPU `CUDA:0`)**:
- **Tập phát triển C08 (600 sản phẩm, nhãn PO xác nhận, media đóng băng):** Weighted conditional Accuracy **84,58%**, Precision **93,71%**, Recall **53,43%**, F1 **68,05%**; Weighted all-cohort Accuracy **78,34%**; Raw coverage **94,00%** (36 failed: 34 media / 2 inference); tốc độ trung bình **6,40 s/dòng**.
- **Tập H03 (200 sản phẩm, nhãn tham chiếu AI `ai_generated_unreviewed` — chưa có người gán nhãn độc lập hay PO duyệt):** Weighted conditional Accuracy **90,52%**, Precision **97,19%**, Recall **65,91%**, F1 **78,55%**; Submitted coverage **83,00% raw / 76,96% weighted** (34 failed: 33 media / 1 inference); tốc độ **5,95 s/dòng**.
- **Giới hạn chất lượng:** Recall, F1 và coverage trên H03 chưa đạt các mục tiêu nghiên cứu ban đầu (80% / 84% / 88,05%), và H03 chưa phải xác nhận nhãn người độc lập. Do đó giai đoạn pilot bắt buộc có rà soát thủ công 100% kết quả.

### Danh mục Cổng Nghiệm thu trước khi Phát hành
| Cổng | Trạng thái hiện tại | Điều kiện còn thiếu để đóng |
|---|---|---|
| **G5-A (Modal vận hành cơ bản)** | **ĐẠT** (`4d4c65e` / job `81b0f968f81348ac`) | Đã xác minh PARTIAL 2/4 → restart → COMPLETED 4/4 và 5 tệp xuất. |
| **G5-B (Bảo mật HTTPS & lỗi media trên production)** | **MỞ (`BLOCKED`)** | Chờ chạy probe HTTPS thực tế theo [R03_G5B_SECURITY_ACCEPTANCE.md](engineering/R03_G5B_SECURITY_ACCEPTANCE.md) hoặc quyết định chấp nhận phạm vi của PO. |
| **G6 (Chấp nhận giới hạn chất lượng cho Pilot)** | **MỞ (`BLOCKED`)** | Chờ PO ký văn bản chấp nhận ngoại lệ G6 (giới hạn H03 `ai_generated_unreviewed` và mức Recall/F1/Coverage thực tế) kèm quy trình rà soát 100% PER/FIX/FAILED. |
| **G7 (Đóng gói & Nghiệm thu máy Windows sạch)** | **MỞ (`NOT TESTED` trên máy sạch)** | Đã đạt 12/12 kiểm chứng R04 + 6/6 khoảng trống R05 trên **máy phát triển**; chờ hoàn tất checklist máy sạch độc lập + mở `Combined.xlsx` trong Microsoft Excel native ([R05_LIFECYCLE_AND_CLEAN_MACHINE_QA.md](engineering/R05_LIFECYCLE_AND_CLEAN_MACHINE_QA.md)), đánh giá ký số Authenticode (`signed: false`) và ký duyệt phát hành. |
