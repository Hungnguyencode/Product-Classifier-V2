# Changelog

Số liệu ĐO lấy từ job, log hoặc billing thật; xem tài liệu phát hành từng bản để biết điều kiện đo.

## 0.4.0-rc.27: ứng viên, chưa phát hành (10/12/2026)
Chi tiết: [RELEASE_NOTES_RC27.md](RELEASE_NOTES_RC27.md).
- **Policy C** (`v2-rc27-qa-refined-3`): FIX là thiết kế bán lại nguyên trạng, gồm athlete/celebrity merch và fan art; PER là nội dung làm riêng cho khách. Đúng từng byte bản đã chạy thí nghiệm trên 11.965 sản phẩm.
- **Ép đầu câu trả lời JSON** (`{"classification":"`) cho prompt đóng gói: sửa lỗi Qwen bf16 viết văn xuôi trước JSON (`QWEN_INVALID_OUTPUT` 34 → 0 trên mẫu 160 dòng).
- **Cờ `needs_review` mới** cho ca khó; không đổi nhãn, trần confidence 0,6. Hiệu quả thấp (bắt 3/18 lỗi trên mẫu).
- **Bảo mật worker:** Pillow 13.0.0, PyMuPDF 1.26.7, requests 2.33.0. Media của khách chỉ mở bằng decoder JPEG, PNG, WEBP, GIF, BMP, TIFF, AVIF.
- Benchmark L4, 160 dòng (ĐO): 16,9 s/20 sản phẩm (RC.26: 19,0); đúng 112/140 nhãn người sau quyết định PO về Key Fob (RC.26: 84).
- Cập nhật AI, job thật và quay lui đã kiểm trên môi trường Modal thử nghiệm riêng.
- **Kết nối:** hồ sơ hết hạn phê duyệt báo rõ "Hết hạn phê duyệt" và cho gia hạn bằng Thiết lập AI mà không cần nhập tệp; tách lỗi token bị từ chối, lỗi mạng và worker khác phiên bản; thông báo lỗi không còn bị xóa sau 1 giây.
- **Thiết lập AI một luồng:** tệp có nguồn ảnh mới được xác nhận ngay khi bấm chạy (hộp Xác nhận nguồn ảnh); app tự nhả và kết nối lại, không còn phải Ngắt kết nối → Thiết lập AI → Kết nối.
- **Phê duyệt hết hạn khi job Cloud còn chạy** (có từ RC.26):
  - Kết nối giới hạn "Chỉ theo dõi" để đồng bộ job đã gửi; không gửi phiên mới, không tiếp tục, không mở rộng nguồn ảnh.
  - Owner/Manager gia hạn bằng Thiết lập AI: giữ nguyên scope của phiên tạm dừng, rồi Tiếp tục chạy chính phiên đó từ checkpoint.
  - Không tự gia hạn; giữ giới hạn 7 ngày. Worker không đổi, không cần Cập nhật AI.
- Không đổi: 4 mô hình, BF16 + FLA, engine `fast_v2`, profile `l4-v19`, Recovery, checkpoint, Pause/Resume, 5 tệp xuất.
- Chưa kiểm: cài trên máy sạch, tốc độ production, profile T4/NF4.

## 0.4.0-rc.26: Performance Edition (05/12/2026)
Chi tiết: [RELEASE_NOTES_RC26.md](RELEASE_NOTES_RC26.md).
- Engine `fast_v2` trên **một GPU L4** (bf16, batching, khởi động theo giai đoạn, cache Triton có kiểm hash, media song song).
- Recovery thích ứng có ledger từng dòng.
- 4.409 sản phẩm: lượt chính 430 phút → **69 phút**, khởi động 45m53s → 61 s, chi phí ≈ $8,43 → ≈ $1,5 (ĐO).
- Chất lượng tương đương bản trước: precision PER 0,989, recall PER 0,726 (528 nhãn người).

## 0.4.0-rc.25: Desktop Edition (04/12/2026)
- Ứng dụng Windows WebView2, bộ cài Setup (per-user) và Portable, phát hành trên GitHub Releases.
- Worker T4 NF4; lưu tài khoản Modal, phiên và job cục bộ; tự mở trình duyệt khi thiếu WebView2.

## RC.01–RC.24
Quản lý phiên, giao diện, checkpoint, xử lý nền (RC.01–RC.19); Recovery và media lớn (RC.20–RC.23); benchmark T4/L4 (RC.24).
