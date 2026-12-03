# RC.21 · Cập nhật worker Modal

Ngày 03/12/2026, kiểm chỉ đọc tại `van21727 / main / pc-c05-r03-v1`, deployment v7. `run_gpu` và `run_background` có 0 backlog, 0 input đang chạy. Trong 410 mục claim/receipt của Dict, `cd56d29f5e9f48b1/a1` còn `RUNNING`. Receipt bắt đầu trên Volume khớp claim và call `fc-01M8XP7M635EFZFE8948VNX2YZ`. Volume không có receipt cuối. Modal trả lỗi cuối `Background worker interrupted (ValueError)`. Bản local cũng xác nhận FAILED. Không sửa Dict, Volume hay dữ liệu phiên.

Ở thời điểm đọc, guard RC.20 đã cho qua vì call cũ được Provider xác nhận kết thúc và AppList trả 0 task. Phép thử tích hợp tái hiện vấn đề của guard cũ khi AppList còn đếm container probe CPU đã rảnh. Guard mới kiểm backlog/input của các hàm đã xác minh và đối soát receipt theo đúng khóa, input SHA, call và function. Trạng thái không rõ, đang chạy, receipt mâu thuẫn và checkpoint PARTIAL vẫn chặn cập nhật. Guard mới đã được xác nhận chỉ đọc trên v7.

Kết nối cũ được giữ trong suốt thao tác và tái xác minh khi có lỗi. Nếu deployment đã bị thay thế và không còn xác minh được binding cũ, ứng dụng khóa Start và báo lỗi. Khi cập nhật thành công, worker xác nhận cả hai fingerprint, backend chuyển sang đúng deployment mới rồi mới báo hoàn tất. UI và Start dùng cùng tín hiệu khả năng gửi phiên. Bản cũ còn dùng để xem, đối soát và tiếp tục phiên đúng binding theo quy tắc hiện có.

Compatibility mới `a350afa33f1815f44e463efe0a0c8b4fac9617f6e0c0745be850257353699dfd`. Bundle C05 giữ nguyên từ RC.20 `f0393884a4070175c335d97229ef5748865faefd6a507f75529db4bcebaf32d8`. Model, policy, phần xử lý Recovery và điều kiện HTTPS giữ nguyên.

Kiểm thử tập trung qua API và provider giả lập: 80 Python và 14 JavaScript đạt. Ca kiểm gồm đang xếp hàng, receipt cũ, receipt mâu thuẫn, PARTIAL, mất kết nối lúc deploy, bundle sai và Start sau reconnect. Nghiệm thu deploy và GPU trên cloud còn NOT TESTED. PO mở RC.21, chọn hồ sơ đang dùng và bấm **Cập nhật AI**. Chờ thông báo hoàn tất và trạng thái AI sẵn sàng trước khi thử mẫu RC.20.
