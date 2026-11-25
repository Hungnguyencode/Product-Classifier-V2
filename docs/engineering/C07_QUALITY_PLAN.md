# C07 · Kế hoạch đo chất lượng offline

Chạy trên máy hoặc hạ tầng nội bộ được cấp quyền. Dùng một GPU cho V1 và V2, pin model đã review và ghi commit, runtime, phiên bản policy, prompt và thiết bị. Chuẩn bị trọng số công khai trong cache nội bộ trước khi chạy. Giữ workbook, media, nhãn và kết quả theo dòng trong thư mục kiểm soát truy cập ngoài repo. Hai engine đọc cùng snapshot media được duyệt, kiểm tra bằng SHA-256. Lượt chấm không truy cập URL gốc. Báo lỗi tải, thiếu byte hoặc decode và giữ các dòng này trong mẫu số coverage.

## Cohort 600 dòng cố định

1. Khóa SHA-256 của workbook gốc và bảng nhập, giữ 600 index duy nhất, sáu trường nguồn, nhãn người gốc, dự đoán V1 lịch sử, provider, tầng lấy mẫu ban đầu và trọng số gốc. Kiểm tra 200 AI V1 PER, 400 AI V1 FIX và tổng trọng số 3.882 trong sai số làm tròn, khớp bảng kiểm C01. Ghi riêng các quyết định phân xử chính sách V2 với phiên bản, lý do và người phân xử. Giữ nhãn gốc để so sánh chính. [Baseline đã khóa](../../BENCHMARK_BASELINE.md).
2. Tái lập báo cáo V1 lịch sử trên 600 dòng. Chạy V1 frozen và V2 Single trên chính các byte cục bộ đó khi media còn truy cập được. Lưu SHA-256, index, nguồn sử dụng, status, nhãn và mã lỗi. Ghi rõ chênh lệch giữa V1 chạy lại và V1 lịch sử nếu phiên bản media hoặc runtime đã thay đổi.
3. Báo ma trận nhầm lẫn raw và weighted theo tổng trọng số gốc trong từng ô. Giữ nguyên tầng V1/provider khi chấm V2. Báo coverage và lỗi kỹ thuật trên cả 600 dòng, kèm số PER/FIX người gán trong nhóm failed. Báo accuracy có điều kiện trên các dòng xử lý được và accuracy toàn bộ với failed tính là không đúng. Với recall toàn bộ, failed có nhãn người PER là trường hợp bỏ sót. Precision tính trên các dự đoán PER hợp lệ. So sánh V1/V2 trên tập cả hai trả kết quả và báo riêng số loại theo engine trong đối chiếu cặp. Tránh chia cho 0 bằng cách ghi metric không xác định.
4. Báo theo provider và phong cách đã định trước, nêu số dòng và độ bất định. Khi báo cải thiện, dùng chênh lệch cặp và khoảng tin cậy theo tầng lấy mẫu, gom dòng chung template khi ước lượng. Các trọng số của 600 chỉ đại diện phần V1 đã phân loại của cohort lịch sử. FN78 tiếp tục là dữ liệu phân tích phát triển.

## Holdout độc lập

1. PO xác định frame sản phẩm độc lập, khoảng thời gian, provider, các ca khó và tiêu chí đủ dữ liệu. Chọn cỡ mẫu dựa trên sai số mong muốn của precision/recall và số case PER dự kiến, sau đó khóa cỡ mẫu và seed trước khi xem dự đoán. Lấy mẫu phân tầng với xác suất chọn đã ghi, có thể bao gồm nhóm V1 failed của frame nếu mục tiêu cần xét coverage. Ghi trọng số thiết kế riêng theo xác suất chọn của holdout.
2. Loại trùng ID, ảnh và nhóm template với bộ 600, FN78 và mọi tập phát triển trước khi khóa. Hai người chấm độc lập theo policy được duyệt, ẩn dự đoán V1/V2. Một người phân xử xử lý bất đồng, giữ cả hai nhãn ban đầu và biên bản. Khóa manifest, snapshot, nhãn và phương pháp tính trước khi mở dự đoán.
3. Chạy cùng giao thức GPU và mẫu số đã đăng ký. Báo holdout riêng, raw và weighted của chính holdout nếu thiết kế cho phép, cùng coverage, lỗi và khoảng tin cậy. Giữ holdout khóa trong khi so sánh. Mọi sửa prompt hoặc policy từ phát hiện holdout cần một tập xác nhận mới độc lập.

PO xét mục tiêu của `PROJECT_SPEC.md` trên từng cohort đúng phạm vi. C07 cung cấp kế hoạch. Kết quả chất lượng cần lượt đánh giá nội bộ được cấp quyền và nhãn holdout đã khóa.
