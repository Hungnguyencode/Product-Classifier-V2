# Product Classifier V2 · Bàn giao RC.17 (UX kết nối, tự khôi phục, đồng bộ trạng thái)

Thay thế RC.16. Không đổi bốn model, prompt, policy, dữ liệu, bảo mật; không deploy, không GPU.

## Đã sửa
1. **Chuyển tài khoản.** Giao diện tách rõ "Tài khoản đang kết nối" và "Tài khoản đang xem". Nếu tài khoản đang xem chưa có hạ tầng AI, thông báo đúng nguyên nhân và nói rõ ứng dụng vẫn đang kết nối tài khoản cũ. Khi chuyển thất bại, thông báo ghi "Chưa chuyển sang X ... vẫn đang kết nối với Y".
2. **Tự khôi phục kết nối khi mở lại.** Ứng dụng ghi nhớ id hồ sơ đã kết nối gần nhất (`last-profile.json`, không chứa chứng thực). Khi khởi động, nền tự kết nối bằng đường kết nối đã xác minh thông thường (ưu tiên hồ sơ của phiên đang chạy, sau đó hồ sơ gần nhất, hoặc hồ sơ duy nhất), chỉ với hồ sơ đã duyệt, chưa hết hạn và có chứng thực. Lỗi thì giữ trạng thái chưa kết nối.
3. **Job Modal hoàn thành nhưng UI vẫn RUNNING.** Nguyên nhân: sau khi mở lại, không có luồng theo dõi nào cho phiên đang chạy cho đến khi bấm Kết nối; danh sách/Dashboard không được làm mới định kỳ. Nay máy chủ tự gắn lại luồng theo dõi mỗi lần đọc danh sách phiên (đối soát cả khi job đã xong trên cloud), và giao diện làm mới mỗi 4 giây khi còn phiên đang chạy.

## Safe Pause / Resume / b452ecc với worker v6
- Tạm dừng khi lượt vừa kết thúc không còn báo lỗi 503 (coi là đã dừng).
- v6 chưa có sửa Resume từ checkpoint rỗng của b452ecc. Nếu phiên dừng trước khi model nạp, Resume trên v6 nay báo rõ "hãy chạy lại phiên mới" thay vì gửi lượt chắc chắn thất bại. Cập nhật worker mới giải quyết hẳn.

## Chưa kiểm thử
Chạy 4 test tương thích mới và 13 test UI JS (đạt). Không chạy regression Python đầy đủ. Chưa kiểm thử live: chuyển tài khoản thật, tự kết nối lại sau khi thoát, theo dõi job hoàn thành trong lúc đóng ứng dụng, Pause/Resume trên v6.
