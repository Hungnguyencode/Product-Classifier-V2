# Product Classifier V2 — 0.4.0-rc.26 (Performance Edition)

**Pre-release · Windows x64 · chưa ký số · 05/12/2026**

RC.26 giữ nguyên bốn mô hình AI (Qwen3.5-4B, CLIP ViT-B/32, YuNet, RapidOCR), chính sách phân loại (chỉ hai nhãn nghiệp vụ PER/FIX; FAILED là trạng thái kỹ thuật) và toàn bộ tính năng Desktop của RC.25. Phần thay đổi là engine xử lý trên cloud: engine `fast_v2` chạy theo lô trên **một GPU NVIDIA L4**, kèm Recovery thích ứng. Nhờ đó, toàn bộ 4.409 sản phẩm được xử lý trong **69 phút thay vì 430 phút**.

> Nhân viên vẫn phải rà soát 100% kết quả: recall PER (72,6%) thấp hơn mục tiêu nghiên cứu. Bản này chưa được nghiệm thu trên máy sạch và chưa ký số.

## Điểm mới
- **Engine `fast_v2` trên L4:** Qwen chạy bf16 theo lô; khởi động theo giai đoạn (61 s so với 45m53s trước đây); cache Triton có kiểm tra hash; tải media song song theo host.
- **Recovery thích ứng:** chỉ thử lại lỗi có khả năng khôi phục, có sổ ghi từng dòng, hoãn lỗi tạm thời thay vì thử lại vô hạn.
- **Deploy profile:** mặc định là `l4-v19` (digest `06498cf1…4d0c`). Profile `l4-v18` và `t4-v13` dùng để quay lui cấu hình mà không cần cài lại ứng dụng.
- **Quản lý phiên:** thêm **Bỏ phiên / Mở lại phiên**. Kết quả đã xác minh được giữ lại; một phiên tạm dừng đã bỏ không còn chặn Cập nhật AI.
- **Sửa lỗi:** server không còn làm rớt kết nối khi từ chối một yêu cầu POST (đây chính là nguyên nhân của test chập chờn WinError 10053). `qa_audit` chọn đúng archive của lượt chạy hiện hành. Profile triển khai được áp dụng ở mọi entry point. Bộ cài kiểm tra đủ nguồn worker.
- **Đóng gói:** gói có `THIRD_PARTY_NOTICES.txt`. Build kiểm tra rằng mọi tệp nguồn worker trong gói trùng với cây mã nguồn lúc build và rằng PyMuPDF không có trong gói Desktop.

## Kết quả đo (production, 05/12/2026)

| | Lịch sử | **RC.26** |
|---|---|---|
| Lượt chính 4.409 sản phẩm: worker time | 430m01s | **69m26s** |
| Recovery bổ sung | 38m19s | **6m31s** |
| Tổng worker time | 468m20s | **75m57s** (nhanh hơn ≈ 6,2×) |
| Chi phí quan sát | ≈ $7,85 + $0,58 | **≈ $1,38** + Recovery (ƯỚC TÍNH ≈ $0,11–0,13) |
| Kết quả gộp PER / FIX / FAILED | 578 / 3.180 / 651 | **543 / 3.189 / 677** |
| Coverage toàn bộ dữ liệu | 85,23% | **84,65%** |

- **Chất lượng** (528 mẫu khớp trong benchmark nhãn người): precision PER **98,9%**, recall PER **72,6%**, Macro-F1 **86,0%**, coverage trên tập benchmark **94,7%**. Không khác biệt có ý nghĩa thống kê so với bản trước (McNemar, p = 0,81).
- **Benchmark riêng, không gộp vào production:** Recovery 816 dòng trong 9m12s, phục hồi 174 dòng. 100 sản phẩm trong 115 s, ≈ $0,04.
- Chi phí được ước tính từ biến động credit của workspace, không phải hóa đơn tách riêng theo job. Chi tiết: [RELEASE_ACCEPTANCE_RC26.md](RELEASE_ACCEPTANCE_RC26.md), [FINAL_QA_REPORT.md](FINAL_QA_REPORT.md).

## Tệp phát hành

| Tệp | Byte | SHA-256 |
|---|---:|---|
| `ProductClassifierV2-0.4.0-rc.26-x64-Setup.exe` | 25.899.792 | `2ff131099aefbb95e049042f2db4a82740a267456c767d090065daeb06ab2f96` |
| `ProductClassifierV2-0.4.0-rc.26-x64-Portable.zip` | 33.124.314 | `5f57606515d064f1fbd9a38eb21a548a91b9f1285914fa2fa0e49101d51490b2` |
| `SHA256.json` | 1.108 | `0a0902ddcadaf1d6a0f07ae6db874073252a3cc8e7b8d05106f8b69e17edb000` |

`ProductClassifierV2.exe` trong gói: `07718498b885c9e61304cdf730a6d9beff0b6784dfaced0647f111f9d1c2958a`.

Kiểm tra trên Windows: `Get-FileHash .\ProductClassifierV2-0.4.0-rc.26-x64-Setup.exe -Algorithm SHA256`.

## Nguồn gốc bản build
- Bộ cài được build từ commit `36eb2fe1fc57ed60f478da69a2d30e3a5b9b7ada` với cây mã sạch (`SHA256.json`: `source_commit`, `source_dirty=false`, `signed=false`).
- Commit build đó **không được công bố**, vì tài liệu nội bộ đi kèm chứa định danh workspace và đường dẫn trên máy phát triển.
- Tag `v0.4.0-rc.26` trỏ về commit công khai `42e4c71`. Commit này chứa mã nguồn có các tree sau **trùng từng byte** với commit build:

| Đường dẫn | Git tree/blob hash (giống nhau ở commit build và tag) |
|---|---|
| `src` | `853ad308871bf5b743b9324b6f7920a05d4103fd` |
| `tests` | `5c2dd3c8fa144ff5b8850f5ee140a8c7b567a779` |
| `verification` | `11b81a112289e4582bd79aac3df7c6ba37a6da7c` |
| `packaging` | `1027a31b5f40d0307df6f3e190c04ebd745b263c` |
| `scripts` | `4260953059dbe46b524c2b310e239fc5b33c7810` |
| `evidence` | `510418232f391cf68a9649648dda8e31b6985041` |
| `pyproject.toml` | `8d71376fe5fb32cf9e6e45d6d11b36529c8fd348` |

- Tự kiểm tra: `git rev-parse v0.4.0-rc.26:src` (tương tự cho từng dòng) phải ra đúng các giá trị trên.
- 47 tệp nguồn worker trong `_internal\product_classifier\` của bản Portable trùng nội dung với `src/product_classifier/` tại tag: 28 tệp trùng byte, 19 tệp chỉ khác ký tự xuống dòng (CRLF, do build từ checkout Windows).
- Fingerprint worker `4cd1b489…f399b`, bundle `3b91e87f…8118`.
- Tài liệu ở tag là tài liệu RC.25. Tài liệu RC.26 đã khử nhạy cảm nằm ở commit tiếp theo trên `main`.

## Cài đặt
1. Tải Setup hoặc Portable và đối chiếu SHA-256 với bảng trên.
2. **Setup:**
   - cài cho người dùng hiện tại, không cần quyền admin;
   - tạo shortcut Desktop và Start Menu;
   - SmartScreen có thể cảnh báo vì bản chưa ký số.
3. **Portable:** giải nén rồi chạy `ProductClassifierV2.exe`. Bản Portable dùng chung dữ liệu `%LOCALAPPDATA%\ProductClassifierV2` với bản cài.
4. Không cần Python, PowerShell hay biến môi trường.
5. Lần đầu mở: vào **Cài đặt & Kết nối**, kết nối tài khoản Modal của bạn, rồi chạy **Thiết lập AI**. Bước này triển khai worker L4 lên tài khoản đó; chi phí Modal tính theo tài khoản của bạn.

## Cập nhật từ RC.25
1. Đóng ứng dụng (bộ cài từ chối chạy khi ứng dụng đang mở).
2. Chạy Setup RC.26. Tài khoản, phiên, job và tệp xuất được giữ nguyên. Đã kiểm tra trên một bản cài RC.25 thật: 845/845 tệp dữ liệu và 46 phiên được giữ nguyên.
3. Ứng dụng gợi ý **Cập nhật AI** để chuyển worker sang L4 với cấu hình đã kiểm chứng. Chỉ cập nhật khi không có job đang chạy hoặc đang tạm dừng.

## Quay lui
- **Quay lui cấu hình AI (khuyến nghị):**
  1. Giữ ứng dụng RC.26.
  2. Tạo tệp `%LOCALAPPDATA%\ProductClassifierV2\config\deploy-profile.json` với nội dung `{"profile": "l4-v18"}` hoặc `{"profile": "t4-v13"}`.
  3. Mở ứng dụng rồi chọn **Cập nhật AI**.
  4. Muốn trở lại `l4-v19`: xóa tệp này rồi chọn Cập nhật AI.
- **Quay lui ứng dụng về RC.25:**
  1. Đóng ứng dụng.
  2. Cài Setup [v0.4.0-rc.25](https://github.com/Hungnguyencode/Product-Classifier-V2/releases/tag/v0.4.0-rc.25).
  3. Chọn Cập nhật AI. RC.25 sẽ triển khai lại worker T4 của nó.
  4. Hoàn tất hoặc bỏ các job RC.26 đang tạm dừng trước khi quay lui, vì worker RC.25 không tiếp tục được các job này.
  5. Dữ liệu người dùng không bị xóa.
- **Gỡ cài đặt:** Settings → Apps → Product Classifier V2. Thao tác này chỉ xóa ứng dụng và shortcut; dữ liệu trong `%LOCALAPPDATA%\ProductClassifierV2` được giữ lại.

## Hạn chế đã biết
- Recall PER 72,6% (58,3% trên tập kiểm tra theo nhóm): hệ thống bỏ sót khoảng một phần tư số PER, nên con người phải rà soát.
- Còn 677 dòng FAILED:
  - 502 lỗi nguồn vĩnh viễn;
  - 111 lỗi tạm thời đã hoãn;
  - 49 dòng `QWEN_INVALID_OUTPUT` (nhiều hơn khi chạy bf16 so với NF4; các dòng này không bao giờ bị tự gán nhãn);
  - 6 dòng ở host chưa được duyệt;
  - 9 dòng chưa xác định mã lỗi.
- Mỗi tiến trình GPU mất thêm 8–13 s ở lô đầu tiên.
- Chưa ký số. Chưa nghiệm thu trên máy sạch. Chưa đăng nhập tài khoản Modal mới từ bản đóng gói. Chưa mở `Combined.xlsx` bằng Excel.
- Tệp zip Portable được tạo bằng PowerShell nên dùng dấu `\` trong đường dẫn (giống RC.25). Giải nén bằng Windows Explorer vẫn bình thường.
- Đã đo trên máy phát triển: giao diện Portable sẵn sàng sau 1,6–2,1 s; bản cài mở lại sau 2,2 s.

## Bên thứ ba
- Gói Desktop kèm `THIRD_PARTY_NOTICES.txt`, liệt kê giấy phép của mọi thư viện được đóng gói, CPython, ngoại lệ bootloader của PyInstaller và WebView2 SDK.
- Model và PyMuPDF không nằm trong bộ cài. Chúng được tải vào image worker trên tài khoản Modal của người dùng, theo giấy phép riêng của từng thành phần.
