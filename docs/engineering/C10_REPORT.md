# C10 · B2 và cổng chọn holdout

Nhánh `feature/c10-final-quality`, base `c265b7331b06c2f065970893552dc17c384eeb3d`. Đã đọc A11 tại `5ef4593` và đối chiếu artefact C08/C09 cục bộ.

| Kiểm tra | Bằng chứng |
| --- | --- |
| B chính thức | SHA-256 `67b4313a91c0df40f30b86a5187aced27f1ad5177368c5d00ad476f0aa2bd4d3`. Evaluator C09 tái lập đúng report đã lưu. TP 181, TN 304, FP 1, FN 80, failed 34. |
| Hai nhóm A11 | 29 dòng từ V2 TP sang B FN. Cả V2 và B cùng bỏ sót thêm 51 dòng. Cách giải thích bằng hai mệnh đề prompt là giả thuyết có bằng chứng, chưa được cô lập bằng thí nghiệm B2. |
| Tái lập B | Đối chiếu SQLite theo index gốc và cùng runtime. 95/95 trùng nhãn, reason/evidence, cờ review, confidence và mã lỗi. |
| Candidate B2 | Policy `v2.1-b2-1`. SHA-256 prompt `6bae29c69b0e7c225f18aad2e9734cb289d726a76415519fbb19ad5d9f094e58`. Prompt A/B/C giữ nguyên hash. |

B2 thay đúng hai đoạn trong prompt B. Một đoạn cụ thể hóa vai trò tên, số áo và lời đề tặng trong artwork minh họa. Đoạn còn lại cho phép ảnh đời thường, gia đình hoặc nhóm có bằng chứng cá nhân rõ hỗ trợ PER mà không cần kèm chữ. Giữ cách xử lý ảnh thú cưng, placeholder, stock, mockup, thương hiệu, chữ ký nghệ sĩ và fandom. Không thay alpha, parser, model, UI hoặc cấu hình suy luận. Không có fusion, ngưỡng CV mới, regex OCR hoặc second pass.

Bundle và ticket B2 khóa đúng policy cho một lượt 600 dòng. Fingerprint engine tách checkpoint/cache theo candidate. Evaluator kiểm SHA-256 và tính lại B chính thức trước khi chấm B2. Báo raw, weighted, conditional, all-cohort và paired, hai mốc B/V2, các nhóm hồi phục A11, FP/FN mới và media/inference failed. B2 chỉ được chọn khi đạt đủ sáu cổng đã định. Nếu trượt, dùng B cho holdout.

Kiểm thử offline gồm parity V1/V2, hash A/B/C, alpha/parser, cache/checkpoint, bundle 600 dòng, ledger, bootstrap TAR/thư mục và tiến độ native. Lệnh `python -X utf8 -m pytest -q tests/fixture_checks tests/parity tests/io -ra --tb=short` đạt **205 ca, 0 lỗi, 0 bỏ qua**.

Chưa chạy B2 trên GPU nên chưa có chất lượng hay tốc độ B2. Khoảng một giờ GPU cộng setup là dự toán dựa trên B. C08 là dữ liệu phát triển. Chưa mở holdout, tải lên dữ liệu hay merge. [PowerShell, cell Kaggle và lệnh đánh giá](../../verification/c10/README.md).
