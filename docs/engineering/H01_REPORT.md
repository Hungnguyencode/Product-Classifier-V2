# H01 · Bàn giao offline

Nhánh `feature/h01-independent-holdout`, base C10 `c7b9f1cde8d18c9da97ba080676c47681f5cda00`. Đã đọc A12 từ `d5d272e`. Report chọn candidate C10 local khớp SHA-256 `11c3a9ef8b063ca1478566dbecd722761d04b5a8096ae02fd336f81066f5afca` và chọn B `v2.1-b-1`.

- `verification/holdout/sampling.py` triển khai canonical frame theo cụm, 60/120/20 và phân tầng provider, reserve, xác suất chọn/trọng số tính theo frame thực tế.
- `blind.py` và `prepare.py` kiểm fingerprint sau freeze, sinh workbook mù, tính agreement/kappa, nhận phân xử, khóa nhãn và thực hiện pack có phê duyệt.
- `evaluate.py` báo metric known-label, coverage toàn mẫu, subgroup, lỗi kỹ thuật, cận thiếu nhãn, paired difference và CI phân tầng có hiệu chỉnh quần thể hữu hạn với 2.000 lần lặp.
- Kit C08/C09 tiếp tục làm bundle, ledger, worker và bootstrap. Marker H01 khóa bundle theo SHA-256 lock và giới hạn V2/B chạy độc lập cùng snapshot bằng một chunk mỗi arm. Không thay đổi `src/product_classifier/`, policy, model hay UI.

## Kiểm chứng

`python -X utf8 -m pytest -q tests/fixture_checks tests/parity tests/io -ra --tb=short` đạt **210 ca trong 40,39 giây**, 0 lỗi, 0 bỏ qua. `git diff --check` đạt.

Fixture khử trùng theo URL, ID, byte và fingerprint pixel. Kiểm định bootstrap có cận không suy biến, tái lập theo seed và census có CI delta coverage bằng 0. Fixture 4 dòng đi qua workbook mù hai người, phân xử, khóa, đóng gói, stage TAR và thư mục, chạy worker với model/GPU giả lập qua hai job V2/B, nhận checkpoint và chấm. Fixture có một dòng không thể gán nhãn, hai arm nhận 4/4 và coverage 3/4. Bundle thiếu nhãn, trọng số và strata. Kiểm thử từ chối B2, media sai, nhãn lock thay đổi và trùng fingerprint sau freeze.

## Điều kiện trước khi chạy thật

Cần PO duyệt lấy mẫu, chỉ định hai annotator và người phân xử, duyệt truy cập media và thiết lập quyền Kaggle cho đúng snapshot/lock. Cần nguồn product ID và fingerprint index đủ nhất có thể. Khi thiếu ID hoặc byte, ghi giới hạn vào biên bản. Kích thước frame cuối và phân bổ thực chỉ xác nhận sau lượt lấy mẫu được phép. Ước tính A12 khoảng 8,6 giờ công gán nhãn/phân xử và khoảng 46 phút suy luận T4 cho hai arm, cộng setup.

Chưa lấy mẫu thật, đọc media holdout thật, tải ảnh, chạy GPU, upload, merge hoặc promote. H01 không tạo kết quả chất lượng thật. [Protocol](H01_PROTOCOL.md) và [lệnh PowerShell](../../verification/holdout/README.md).
