# Checklist nghiệm thu bản thay thế RC.7

- [ ] IT xác minh hash và quyền thực thi trên Windows x64. Ghi nhận cài, gỡ và cài lại trên máy tiếp nhận.
- [ ] Khởi động Demo, nhập `demo-4-rows.csv`, chọn cả bốn dòng và một khoảng con. Kiểm năm export và mở Excel native. CSV `.invalid` chỉ dùng Demo.
- [ ] Dùng tài khoản công ty trên Modal. Kiểm tự nhận diện workspace, chọn lại hồ sơ cũ nếu có và xác minh không dùng credential khác. Ghi riêng kết quả liên kết, kiểm kê và xác minh scope server.
- [ ] Với phê duyệt riêng, dùng workspace mới để kiểm **Thiết lập AI**. Xác nhận thứ tự deploy CPU sau đó cache T4, PASS ở tầng ứng dụng và đủ bốn model. Với deployment tương thích đang khóa, kiểm thao tác **Bật AI** và Scope thay đổi đúng host đã chọn.
- [ ] Với phê duyệt riêng, nhập ba dòng tổng hợp có media HTTPS được phép. Chọn phạm vi, tắt auto-resume, giới hạn hai dòng lượt đầu. Lưu PARTIAL 2/3 và hash. Khởi động lại và Resume cùng hồ sơ. Đối chiếu COMPLETED 3/3, nguồn dòng, checkpoint, năm export và FAILED không có nhãn.
- [ ] Kiểm không cho chuyển/xóa hồ sơ khi có job active/UNKNOWN. Disconnect, kiểm xem lại kết quả, sau đó thử đổi hồ sơ theo phê duyệt. Kiểm không cho Resume sai workspace.
- [ ] IT ghi workspace/billing công ty, usage thực tế và biên bản đóng scope. G6 cần PO duyệt giới hạn chất lượng và rà soát tất cả PER/FIX/FAILED. G7 cần nghiệm thu trên máy tiếp nhận.
