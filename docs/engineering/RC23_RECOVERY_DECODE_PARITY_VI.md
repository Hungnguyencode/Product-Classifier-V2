# RC.23 · Recovery giải mã ảnh lớn theo V1

Base `651d03fd7ee7f7767edc4ea39ceac7a06bf96c59` (RC.22), nhánh `claude/rc23-recovery-decode-parity`. Chưa deploy, chưa chạy lại 816 dòng. PO nghiệm thu lại mẫu 8 dòng sau khi Cập nhật AI.

## Bằng chứng
- Notebook Final Recovery cell 4/14: trần tải 140 MiB, JPEG draft, `MAX_SOURCE_PIXELS` 240 triệu, `MAX_NONJPEG_PIXELS` **120 triệu** áp cho ảnh non-JPEG và JPEG sau draft.
- Bundle nhúng trong notebook (cell 6, `baseline_failed_unresolved.csv`): cả 8 dòng mẫu đều `OVER_30MB`, đều nằm trong 152 dòng notebook cứu được, không còn lỗi (`errors=[]`). 6 dòng là PNG file in canvas/poster (12x18, 16x24, 18x24), 2 dòng là file DTG.
- Log Modal `RECOVERY_MEDIA` của call `fc-01M8Y7FCRMS0EZ7WXB06RN2WW2` (app `pc-c05-r03-v1`, đọc bằng `modal app logs`, chỉ đọc; log không chứa URL hay nội dung):
  - Pass đầu, cả 8 dòng: `BYTE_LIMIT` (chạm trần 30 MiB, không giải mã).
  - Pass Recovery, cả 8 dòng: `streamed=true`, nên điều kiện kích hoạt, ưu tiên file vượt trần và tải tới 140 MiB đã chạy đúng.
  - Dòng 0–5 (6 PNG canvas/poster): `IMAGE_DECODE_PIXEL_LIMIT`.
  - Dòng 6–7 (2 file DTG): `PDF_SOURCE_PIXEL_LIMIT`. Hai file này là **PDF**, không phải JPEG như giả thuyết trước.
  - Không dòng nào có mã HTTP, timeout, redirect, DNS hay `RECOVERY_INFERENCE`.
- RC.20 `_decode_file` từ chối mọi ảnh non-JPEG trên **24 triệu pixel**. Thử offline bằng ảnh tổng hợp cỡ file in: PNG 26,8M, 38,9M, 44,1M pixel bị V2 báo `IMAGE_DECODE_PIXEL_LIMIT`, còn logic notebook giải mã được.

## Sửa (chỉ `production_recovery.py`)
- `DECODE_PIXELS` 24M → 120M, bằng V1 `MAX_NONJPEG_PIXELS`. Vẫn giữ trần nguồn 240M, trần byte 140 MiB, một file lớn mỗi lần, HTTPS/allowlist/redirect.
- PDF dùng chung hằng số này cho tổng pixel ảnh nhúng mỗi trang (24M → 120M); V1 không có kiểm tra này. Trần raster trang và 4 trang giữ nguyên.
- Ảnh lớn hơn cạnh V2 1.400 được thu nhỏ một lần (LANCZOS) trước khi `image_to_rgb` tạo các bản RGB/alpha. Ảnh palette/1-bit được đổi sang RGB(A) trước để không bị resize nearest. Nền trắng cho alpha như đường V2 thường.
- Đo peak working set một lần giải mã PNG RGBA (Windows, Pillow 12.0): 44M px giảm từ 843 MB (chuỗi cũ) xuống 373 MB; 120M px giảm từ 2.290 MB xuống 977 MB. Notebook đo được lần lượt 506 MB và 1.374 MB. Chưa đo RSS thực trên container Modal 8 GiB.
- Pin phát hành: v8 `a350afa3…` vào `LEGACY_WORKER_SHA256`, bundle giữ `f0393884…`. Compatibility mới `39f90a4ee65a732ce7bb487b6d9b3f47b0013f30a2fb6157d691533f3c73f4bd`. Muốn bản sửa có hiệu lực trên Modal thì phải Cập nhật AI sau khi PO duyệt RC.23.

## Test
`python -m pytest -q tests`: 383 passed (lần 1: 382 passed, 1 failed `test_local_ui_demo_mode_and_server_protections` do socket cục bộ `ConnectionAbortedError`; chạy riêng và lần 2 đều đạt). `tests/parity/test_large_media_recovery.py` thêm 3 ca: PNG 27M pixel, RGBA và palette trong suốt. `runtime/c08-final-qa` (gitignored) có 2 lỗi, cũng lỗi y hệt ở base.

## Còn mở
- 6 dòng PNG: nguyên nhân đã xác minh bằng log. Bản sửa (24M → 120M pixel) khớp với V1.
- 2 dòng PDF DTG: log xác nhận lỗi nằm ở kiểm tra tổng pixel ảnh nhúng của PDF (`PDF_SOURCE_PIXEL_LIMIT`, trước đây 24M). Notebook V1 **không** có kiểm tra này, chỉ raster trang tối đa 1.800 cạnh, 4 trang. Bản sửa nâng trần này lên 120M. **Chưa biết** tổng pixel nhúng thực của 2 file. Nếu vượt 120M thì 2 dòng này vẫn bị từ chối và cần quyết định riêng (bỏ hoặc nới kiểm tra PDF); chưa đoán và chưa sửa thêm.
- Chưa đo RSS thực trên container Modal 8 GiB.
- Lỗi suy luận ở pass Recovery chỉ in `RECOVERY_INFERENCE` trong log. Artifact vẫn hiện `MEDIA_ERROR`.
- Khác biệt với V1 chưa đổi: không có User-Agent, Accept không có `*/*`, redirect chỉ trong allowlist. Không ảnh hưởng 8 mẫu theo log.
