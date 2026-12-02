# Checklist nghiệm thu công ty · Product Classifier V2 RC.12

- [ ] IT xác minh phiên bản, nguồn và SHA-256, duyệt phân phối gói unsigned theo chính sách máy trạm. Cài trên tài khoản Windows sạch, kiểm shortcuts và mở ứng dụng lần đầu. R04/R05 cài/gỡ/cài lại/rollback trên tài khoản riêng đang **NOT TESTED** cho RC.11/RC.12.
- [ ] Dùng RC.12 kiểm Demo từ bộ cài, chọn sheet/range, giữ lịch sử qua restart và đối soát năm export. Mở Combined.xlsx bằng Microsoft Excel native. FAILED trống classification.
- [ ] Liên kết tài khoản công ty với phạm vi đã duyệt. Kết nối, đổi hồ sơ và ngắt kết nối. Kiểm không dùng token mặc định và không đổi Secret chỉ vì Kết nối hay Start. Xác thực scope trên server và kiểm chứng chủ thể billing ở đúng workspace.
- [ ] Với phê duyệt riêng, thử Thiết lập AI cho workspace mới: deploy CPU rồi T4 bootstrap; xác minh bốn model và cache. Thử deployment cũ bằng thao tác có duyệt, đợi kết quả kiểm worker hash và đối soát cache không tải lại khi hợp lệ.
- [ ] Dùng ba dòng tổng hợp với HTTPS được phép để kiểm Start, PARTIAL 2/3, restart, Resume, COMPLETED 3/3, năm exports. Thử hồ sơ khác và xác minh Resume bị chặn. Ghi checkpoint và fingerprint; dùng workbook dữ liệu giả lập nếu chỉ kiểm Demo.
- [ ] Kiểm scope mới qua hộp thoại chỉ đề xuất host từ tệp lựa chọn. Đối soát ba chain redirect bằng endpoint được phép nếu thuộc phạm vi công ty. Kiểm lỗi hợp lệ và sự cố UNKNOWN. Không gửi Root CSV trong smoke.
- [ ] Rà soát thủ công toàn bộ PER/FIX/FAILED và ký G6 nếu chấp nhận giới hạn chất lượng. Ký G7 sau kiểm máy tiếp nhận và đối chiếu hoạt động Modal/billing. Đóng scope và giữ bằng chứng theo hạn lưu phê duyệt.
