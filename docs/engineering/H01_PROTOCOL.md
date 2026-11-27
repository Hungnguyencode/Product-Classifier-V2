# H01 · Thiết kế lấy mẫu và phân tích

## Quần thể và trọng số

A12 ghi nhận 4.409 dòng, loại 600 dòng C08 rồi 73 chồng URL, còn khung sơ bộ 3.736 dòng gồm 304 historical PER, 2.905 FIX và 527 FAILED. A12 còn ghi 62 cụm thiết kế trùng. Đây là mốc đối chiếu; chưa chạy lấy mẫu thật để tính kích thước frame cuối.

H01 chuẩn hóa URL bằng hostname chữ thường, bỏ fragment và cổng mặc định, đồng nhất HTTP/HTTPS theo host/path, giữ nguyên path và query. Dùng cả design và thumbnail. Nối cụm theo URL, ID sản phẩm có namespace provider và fingerprint byte/pixel sẵn có. Loại toàn bộ cụm nối tới một dòng phát triển. Giữ đại diện có index gốc nhỏ nhất ở mỗi cụm còn lại, kể cả khi các thành viên khác provider hoặc nhãn lịch sử. ID và fingerprint thiếu không được suy ra từ title. Report ghi số dòng có từng lớp thông tin trong index.

Đối tượng suy rộng là **các đại diện canonical còn đủ điều kiện trong lô nguồn đã khóa**, theo dấu vết trùng có thể quan sát. H01 không dùng trọng số cũ của 3.736 dòng. Trùng gần, biến thể template và media thiếu hash có thể còn. Exact pixel hash dùng ảnh decode theo V1 với EXIF, white composite, resize và giới hạn trang PDF. Kiểm sau freeze bao phủ mọi media khả dụng của mẫu và C08, kể cả thumbnail chưa được dùng. Không suy rộng sang thời kỳ khác hoặc mẫu chưa từng xuất hiện cùng phân phối.

Phân tầng theo nhãn lịch sử × provider của đại diện. Mục tiêu 60/120/20, FAILED chia 10 spokecustom và 10 còn lại nếu dung lượng và tối thiểu các tầng cho phép. Mỗi tầng có ít nhất hai mẫu hoặc là census nếu chỉ có một dòng. Phân bổ phần còn lại theo tỷ lệ lấy mẫu hiện thấp nhất, xử lý hòa theo tên provider. Nếu quota không đủ phủ tầng, dừng để PO duyệt protocol trước khi rút. Trong tầng, shuffle theo seed mặc định 20261127 rồi lấy prefix. Mỗi dòng có xác suất `n_h/N_h`, trọng số `N_h/n_h`. Tổng trọng số bằng số đại diện trong frame. Mẫu nguyên gốc và reserve lưu riêng ngoài Git.

Reserve là phần tiếp theo của hoán vị đã định. Không dùng reserve để thay dòng media thiếu. Khi có trùng hậu freeze, chỉ có thể rút lại trước nhãn/inference sau khi áp dụng quy tắc cập nhật cho **toàn frame** và tính lại N, n, trọng số, hash. Dùng cùng seed và chính sách cho frame mới. Nếu cập nhật chỉ theo các dòng đã lấy mẫu, không giữ cách diễn giải SRSWOR cho frame cũ hoặc frame được vá chọn lọc. Trường hợp không thể dựng lại frame toàn bộ đủ nhất quán thì dừng và báo giới hạn. Không điều chỉnh sau khi biết nhãn hay dự đoán.

## Đo lường và bất định

- Conditional tính trên dòng có nhãn người và có dự đoán hợp lệ. All-cohort quality tính trên mọi dòng có nhãn người, kỹ thuật failed tính sai và failed có người gán PER tính là bỏ sót. Paired-classified dùng nhãn biết và hai arm đều có dự đoán. Coverage raw và weighted dùng **toàn bộ dòng submit**, gồm `UNABLE_NO_MEDIA`.
- Cận accuracy và recall tính bằng cách thay đổi nhãn chưa biết ở hai cực mà không gán chúng vào confusion matrix. Với all-cohort accuracy, dòng failed có nhãn chưa biết đóng góp 0 vào tử số. Recall có thể giảm nếu các dòng chưa biết là PER. Cận là khoảng do thiếu nhãn, khác với khoảng tin cậy lấy mẫu.
- CI 95% percentile dùng 2.000 lần rescaled bootstrap phân tầng, seed 20261127. Trong tầng lấy lại `n_h-1` mẫu có hoàn lại từ `n_h` dòng. Với multiplicity `m_i`, hệ số trọng số replicate là `1 + sqrt(1-n_h/N_h) × (n_h m_i/(n_h-1) − 1)`. Tầng census giữ nguyên. Hai arm chia sẻ lần rút để tính CI hiệu số B trừ V2. Bootstrap xấp xỉ cho ratio estimates, có thể kém ổn định với ít PER. Khi dưới 1.900 replicate có mẫu số xác định, CI trả null và ghi số hợp lệ. CI được báo cho các ước lượng weighted tổng thể, các breakdown nhỏ chỉ có điểm ước lượng.
- Report kèm media/runtime failed, unlabelable, agreement và Cohen’s kappa trước phân xử. Các cổng vận hành là **kiểm tra điểm ước lượng**, gồm precision ≥90%, accuracy/F1 conditional không giảm, lỗi suy luận/runtime ≤1% toàn mẫu và 5–7 giây/dòng. Coverage thay đổi được ghi riêng. Mục tiêu nghiên cứu accuracy/precision/recall/F1 lần lượt 90/90/80/84% và tốc độ được xét riêng. Khoảng chứa 0 không chứng minh tương đương. H01 không tự động thăng hạng.

V2 và B dùng cùng media freeze và runtime đã pin. C10 đã chọn B. Policy V2 và Candidate B, model pins, protocol, cohort/trọng số, media, preview và nhãn chốt được gắn SHA trước khi pack. [Runbook](../../verification/holdout/README.md).
