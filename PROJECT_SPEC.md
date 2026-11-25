# PROJECT SPEC — v0.1
## Mục tiêu và phạm vi MVP
Công cụ nội bộ: chọn CSV/XLSX → validate → Start Classification → tiến trình → xuất PER/FIX/Failed và tổng hợp. Artwork đã xuất để in; không phải kiểm tra khả năng chỉnh sửa listing. Duy trì 4 model: Qwen/Qwen3.5-4B (NF4, double quant, float16), RapidOCR, YuNet, CLIP openai/clip-vit-base-patch32. Không thêm model hoặc fine-tune khi chưa duyệt.

## Input và output
Input có provider, title, product_type, size, thumbnail, designs; designs tách `|`, ưu tiên design, thumbnail chỉ fallback. Schema tương thích CSV `;` UTF-8 BOM; hỗ trợ CSV comma và XLSX qua validation rõ ràng, không tự đoán cột thiếu. Quyết định format bổ sung là đề xuất kỹ thuật. Giữ nguyên giá trị trường gốc và định danh row_index trong job; không dedup sản phẩm chỉ vì giống ảnh. Output: Personalized.csv, Fixed.csv, Failed.csv, combined CSV/XLSX, summary và technical log đã redact. Business label PER/FIX; failed không có business label. Review/confidence là metadata nội bộ, không là nhóm thứ ba. Không biến dự đoán lỗi thành FIX.

## UX và vận hành
Nhân viên không cần notebook/CUDA. Hiển thị total, completed, PER, FIX, failed, elapsed, throughput, trạng thái remote; resume/retry/cache xử lý phía sau. Khi mất kết nối không báo thành công giả. Xuất file chỉ từ kết quả hợp lệ; phân biệt partial và completed. MVP không bao gồm fine-tuning, live API 24/7, multi-tenant hay cross-product auto relabel. Cross-product là nghiên cứu sau baseline.

## Mục tiêu đo lường (không phải kết quả)
Coverage >=88,05% trên cùng cohort; weighted accuracy hướng 90%+, PER precision 90%+, recall 80%+, F1 84%+; tốc độ 5–7 s/dòng là mục tiêu nghiên cứu. Báo sample raw và weighted riêng; không ép tỷ lệ PER. So sánh trên cùng input, policy, media snapshot, model revision và điều kiện phần cứng. Xem BENCHMARK_BASELINE.md.

## Quyền hạn và bảo mật
PO quyết định policy và nghiệm thu. ChatGPT thiết kế/QA; Codex sở hữu core và integration; Antigravity phát triển module độc lập và test. Chưa cho phép upload dữ liệu công ty/URL/artwork/checkpoint lên cloud; cần duyệt quyền, giấy phép, điều khoản, retention và credentials. Không né quota, không dùng nhiều account. Không nhận diện danh tính người từ khuôn mặt; chỉ phát hiện presence. Log không chứa tên OCR, URL có token, ảnh, raw prompt hoặc credentials mặc định.
