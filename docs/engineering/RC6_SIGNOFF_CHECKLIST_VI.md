# Checklist nghiệm thu bên tiếp nhận

Nhãn gói và commit build được ghi trong `SHA256.json`. Dùng một thư mục dữ liệu mới cho buổi nghiệm thu. Ghi **Đạt / Lỗi / Chưa thử**, thời điểm, phiên bản và bằng chứng cho từng mục.

- [ ] IT xác minh SHA-256, nguồn phân phối và quyền thực thi. Cài/gỡ/cài lại bằng tài khoản chuẩn trên Windows x64 máy tiếp nhận. Xác nhận đúng phiên bản và lịch sử còn sau khi khởi động lại. Ghi G7 riêng.
- [ ] Mở app, xác nhận mặc định Disconnected/Demo. Nhập `demo-4-rows.csv`, chọn cả tệp (2 PER, 1 FIX, 1 FAILED) và chọn dòng 2–4 (1 PER, 1 FIX, 1 FAILED). Kiểm năm exports, mở Combined.xlsx bằng Excel native, đối chiếu dòng nguồn và ô phân loại trống của FAILED. Fixture dùng tên miền `.invalid` dành cho Demo.
- [ ] Liên kết tài khoản công ty bằng kênh chính thức hoặc hộp thoại Windows. Xác minh workspace, environment, app và phiên bản deploy với IT. Kiểm kê hạ tầng độc lập với bước xác minh scope AI. Sao lưu chỉ bằng chứng đã lọc.
- [ ] Nếu cần setup lần đầu và có phê duyệt riêng, ghi kết quả Bước 1 CPU và Bước 2 T4 tách biệt. Xác nhận preflight trả PASS ở tầng ứng dụng, tất cả bốn model khởi tạo và cache đã commit. Nếu app báo FAILED/UNKNOWN, dừng và đối soát trước khi gửi lại.
- [ ] Sau phê duyệt riêng, chuẩn bị một XLSX tổng hợp ba dòng và media HTTPS đã được IT phê duyệt. Chọn đúng sheet/range, tắt auto-resume, giới hạn lượt đầu 2 dòng. Lưu ID/receipt/hash tại PARTIAL 2/3, thoát app, mở lại, kết nối đúng hồ sơ gốc, Resume một lần, kiểm COMPLETED 3/3. So hai lượt, năm exports, nguồn dòng và tình trạng FAILED. Không dùng CSV nguồn 4.409 dòng hoặc URL `.invalid` cho thử AI thật.
- [ ] Rà soát thủ công tất cả PER, FIX, FAILED. PO ghi chấp thuận giới hạn chất lượng và ngoại lệ G6 nếu có. IT đối chiếu usage, chủ thể thanh toán và job ở đúng workspace công ty. Ghi độc lập kết quả từng workspace.
- [ ] Xác nhận hết phiên active/UNKNOWN. Disconnect, kiểm lịch sử vẫn xem được. Nếu được duyệt gỡ hồ sơ, xác nhận đúng ID trong app, thu hồi credential qua IT, kiểm tài nguyên cloud và áp dụng retention theo scope.
