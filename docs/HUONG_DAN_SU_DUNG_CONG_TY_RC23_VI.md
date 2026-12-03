# Product Classifier V2 · Hướng dẫn sử dụng và nghiệm thu cho công ty (bản RC.23)

Phiên bản: `0.4.0-rc.23` (Windows x64, **chưa ký số**). Cấu hình bàn giao: **một GPU T4 trên Modal**, không có lựa chọn GPU trong giao diện. Bản này là **ứng viên bàn giao để công ty tự nghiệm thu**, chưa phải phát hành production tự động. Thông tin kỹ thuật và hash: [HANDOFF.md](../HANDOFF.md). Cách đọc tệp đầu vào, ý nghĩa PER/FIX/FAILED, 5 tệp xuất và cấu hình quản trị: [R06](R06_PRODUCT_HANDOVER_GUIDE_VI.md) mục 3–8, 10–11 (các mục về phiên bản `rc.2` và danh mục cổng trong R06 đã được tài liệu này thay thế).

> **Quy tắc bắt buộc:** nhân viên **rà soát thủ công 100% dòng PER, FIX và FAILED** trước khi dùng kết quả cho nghiệp vụ. `FAILED` là trạng thái kỹ thuật (không tải/giải mã được ảnh hoặc model không trả kết quả hợp lệ), không phải nhãn thứ ba, và cột `classification` của dòng đó để trống.

## 1. Vai trò
| Vai trò | Việc |
|---|---|
| IT/quản trị | Nhận gói, đối chiếu hash, cài đặt, cấp tài khoản Modal, cấu hình `admin.json`, thiết lập/cập nhật AI |
| Nhân viên | Mở ứng dụng, nạp CSV/XLSX, chạy phân loại, rà soát kết quả, xuất tệp |
| Người nghiệm thu | Thực hiện checklist mục 8 và ký ghi nhận |

## 2. Cài đặt (IT)
1. Lấy `ProductClassifierV2-0.4.0-rc.23-x64-Setup.exe` (hoặc `...-Portable.zip`) từ kênh IT cho phép.
2. Đối chiếu SHA-256 với bảng trong `HANDOFF.md` mục 1 hoặc `SHA256.json` đi kèm. Lệnh PowerShell: `Get-FileHash <tệp> -Algorithm SHA256`. Sai một ký tự là dừng và báo người phát hành.
3. Gói chưa ký số nên Windows SmartScreen có thể cảnh báo. Chỉ tiếp tục khi chính sách IT cho phép.
4. Đóng ứng dụng nếu đang mở, chạy Setup. Cài vào `%LOCALAPPDATA%\Programs\ProductClassifierV2`, không cần quyền Administrator, tạo lối tắt Desktop/Start Menu. Dữ liệu và nhật ký ở `%LOCALAPPDATA%\ProductClassifierV2` (nằm ngoài thư mục cài, không bị Setup hay trình gỡ cài xóa).
5. Mở ứng dụng: cửa sổ điều khiển hiện, trình duyệt mở `http://127.0.0.1:8595` (nếu bận thì dùng cổng 8595–8615). Mới cài thì ở **Chế độ thử nghiệm (Demo)**: Demo chỉ giả lập, **không phải AI thật**.

Nâng cấp từ bản khác: đóng ứng dụng rồi chạy Setup bản mới (hoặc cũ hơn, nếu quay lui theo [RC23_HANDOFF_ROLLBACK_VI.md](engineering/RC23_HANDOFF_ROLLBACK_VI.md)). Sao chép thư mục `jobs` làm bản lưu trước khi đổi phiên bản.

## 3. Kết nối Modal và thiết lập AI (IT, một lần cho mỗi workspace)
Chi tiết từng bước và hình thức xác thực: [MODAL_ACCOUNT_ONBOARDING_GUIDE_VI.md](engineering/MODAL_ACCOUNT_ONBOARDING_GUIDE_VI.md). Tóm tắt:
1. **Cài đặt & Kết nối** (`Alt+7`) → **+ Thêm tài khoản** → đăng nhập Modal qua trình duyệt (khuyến nghị) hoặc nhập token do IT cấp qua cửa sổ bảo mật của Windows. Token không đi qua trình duyệt, không nằm trong Git, `admin.json` hay bộ cài.
2. Workspace **đã có** AI: chọn tài khoản → **Kết nối**.
3. Workspace **chưa có** AI: **Thiết lập AI**, đọc workspace và chi phí dự kiến, xác nhận. Thiết lập dựng ứng dụng trên CPU rồi chạy **một lượt GPU T4** (khoảng 3–6 phút, ước tính ~$0,05–$0,12 một lần) để tải 4 model đã ghim vào Volume. Lần sau dùng lại cache, không tải lại.
4. Cấu hình quản trị (`admin.json`, danh sách tên miền ảnh, giới hạn lượt) theo R06 mục 10. Phê duyệt dữ liệu và nhà cung cấp phải có văn bản của công ty cho đúng phạm vi.

**Cập nhật AI:** khi ứng dụng báo "Worker Modal cũ. Chọn Cập nhật AI.", worker trên Modal khác bản ứng dụng. Chọn **Cập nhật AI** (không đổi Secret, Volume, model cache hay lịch sử). Cập nhật bị chặn nếu còn phiên đang chạy hoặc phiên `PARTIAL` chờ tiếp tục: hoàn tất các phiên đó trước. Bản sửa Recovery ảnh lớn của RC.23 chỉ có hiệu lực sau Cập nhật AI.

## 4. Chạy phân loại (nhân viên)
1. **Phân loại mới** (`Alt+2`): kéo thả `.csv` hoặc `.xlsx` (tối đa 15 MiB). Kiểm tra ánh xạ 6 cột (`provider`, `title`, `product_type`, `size`, `designs`, `thumbnail`), worksheet và khoảng dòng; xem trước tối đa 5 dòng.
2. Nhấn **Phân loại bằng AI thật** một lần. Chỉ dùng nút này khi trạng thái là **Đã kết nối · Modal**; **Chạy thử nghiệm (Giả lập)** chỉ để làm quen.
3. Phiên chạy nền trên Modal (một GPU T4). Có thể đóng trình duyệt; mở lại, vào **Lịch sử phiên** và theo dõi. Ứng dụng nên mở hoặc được mở lại để tải kết quả về máy.
4. Tiến độ chỉ cập nhật sau khi kết quả và checksum đã được xác minh, không có thanh tiến độ từng giây.
5. **Kết quả chi tiết** (`Alt+5`) để rà soát từng dòng; **Trung tâm xuất tệp** (`Alt+6`) tải 5 tệp: `Personalized.csv`, `Fixed.csv`, `Failed.csv`, `Combined.csv`, `Combined.xlsx`.

Tốc độ và chi phí tham khảo (PO báo cáo, benchmark 100 dòng trên T4): khoảng **636 giây, ~$0,15**, kết quả 4 PER, 92 FIX, 4 FAILED. Mẫu 8 dòng ảnh in lớn trước đây xong trong khoảng 2 phút khi nguồn ảnh bình thường. Số liệu thực tế phụ thuộc nguồn ảnh và mạng.

## 5. Phiên tạm dừng, tiếp tục và mất xác nhận
- **`PARTIAL`/Tạm dừng:** dòng đã xong được khóa trong checkpoint. Bấm **Tiếp tục phiên** để chạy nốt phần còn lại; không làm lại và không trùng dòng. Có thể tải bản xuất một phần.
- **Ảnh lớn tải chậm:** một số ảnh >30 MiB (PDF/PNG in) tải chậm hoặc bị treo. Hệ thống tự thử lại có giới hạn; nếu không tiến thêm, phiên dừng `PARTIAL` (NO_PROGRESS). Bấm **Tiếp tục phiên**: lần quan sát gần nhất, dòng bị treo tải được ngay ở lượt tiếp theo. Mỗi lượt Tiếp tục mở thêm một lần chạy GPU và nạp lại model (~1 phút), nên chỉ bấm khi thấy `PARTIAL`.
- **`UNKNOWN`:** mất xác nhận tạm thời. **Không tạo phiên mới.** Bấm **Theo dõi** để kiểm tra lại lượt đã gửi.
- Chỉ **một** phiên AI thật được hoạt động tại một thời điểm (lỗi `409` nếu gửi thêm). Mở **Lịch sử phiên** hay theo dõi lại **không** gửi thêm lượt GPU; chỉ nút **Tiếp tục phiên** mới gửi lượt mới cho phiên `PARTIAL`.
- Tắt máy/đóng ứng dụng giữa phiên: phiên đã gửi vẫn chạy trên Modal. Mở lại, kết nối đúng tài khoản, **Theo dõi**.

## 6. Dữ liệu, bảo mật, chi phí
- Dữ liệu chỉ rời máy tới Modal workspace của công ty, qua tên miền HTTPS trong danh sách được duyệt. Không dùng thông tin xác thực hay mã phê duyệt của đợt nghiệm thu cũ cho dữ liệu mới.
- Lịch sử và kết quả ở `%LOCALAPPDATA%\ProductClassifierV2\jobs`, bản sao trên Volume Modal. Mỗi đợt dữ liệu cần thời hạn lưu giữ ghi trong văn bản phê duyệt; khi dọn, xóa đúng `job_id` ở cả hai nơi (R06 mục 11).
- Chi phí chỉ phát sinh khi chạy GPU (thiết lập lần đầu và mỗi phiên). Không GPU khi chỉ kết nối, xem lịch sử, xuất tệp.
- Ngắt kết nối sau ca làm việc theo hướng dẫn Onboarding Modal. Ngắt kết nối không xóa hồ sơ và không xóa kết quả.

## 7. Xử lý sự cố nhanh
| Triệu chứng | Cách xử lý |
|---|---|
| Chỉ có "Chạy thử nghiệm" | Chưa kết nối Modal hoặc `admin.json` thiếu/sai. IT kiểm tra (R06 mục 10) |
| "Worker Modal cũ. Chọn Cập nhật AI." | IT chọn **Cập nhật AI** (mục 3) |
| `JOB_ACTIVE_OR_UNKNOWN` | Còn phiên đang chạy/UNKNOWN. Theo dõi đến khi kết thúc |
| "Hoàn tất phiên tạm dừng trước khi đổi tài khoản…" | Còn phiên `PARTIAL`. Bấm **Tiếp tục phiên** đến hết hoặc xử lý theo IT |
| Lỗi 403/"tên miền chưa được phê duyệt" | URL ảnh ngoài danh sách tên miền. Báo quản trị |
| Dòng `FAILED` nhiều | Xem `errors` trong `Failed.csv`: `MEDIA_ERROR` (ảnh không tải/giải mã được) hay `NO_VALID_INFERENCE`. Không tự gán nhãn |
| Quota/hạn mức GPU Modal | Kiểm tra hạn mức và hóa đơn Modal; chờ rồi **Theo dõi**/**Tiếp tục phiên** |
| SmartScreen cảnh báo | Dừng, báo IT (gói chưa ký số) |

Khi báo lỗi, cung cấp `job_id`, trạng thái, lượt và mã lỗi hiển thị. Không gửi token, `admin.json` hay dữ liệu khách hàng.

## 8. Checklist tự nghiệm thu (đánh dấu và ghi ngày/người)
| # | Bước | Đạt |
|---|---|---|
| 1 | Hash `Setup.exe` khớp `HANDOFF.md` | ☐ |
| 2 | Cài đặt, mở được giao diện, Demo chạy xong và xuất 5 tệp | ☐ |
| 3 | Thêm tài khoản Modal, **Thiết lập AI** (hoặc Kết nối) tới "Đã kết nối · Modal" | ☐ |
| 4 | Chạy mẫu nhỏ (8–21 dòng): hoàn tất, tổng PER + FIX + FAILED = số dòng, FAILED có lý do | ☐ |
| 5 | Chạy 100 dòng: ghi thời gian và chi phí trên hóa đơn Modal, so với mục 4 (636 s, ~$0,15) | ☐ |
| 6 | Đóng ứng dụng giữa phiên (hoặc mô phỏng `PARTIAL`), mở lại, **Theo dõi**/**Tiếp tục phiên** hoàn tất, không mất hay trùng dòng | ☐ |
| 7 | Lịch sử phiên còn nguyên sau khi đóng/mở; xem lịch sử không tạo lượt GPU mới | ☐ |
| 8 | 5 tệp xuất: `Combined.xlsx` mở được trong Excel; `Failed.csv` có `classification` trống | ☐ |
| 9 | Rà soát thủ công mẫu PER/FIX/FAILED theo quy trình công ty | ☐ |
| 10 | Ngắt kết nối; xác nhận không còn phiên hoạt động | ☐ |
| 11 | (Nếu cần) Cập nhật AI khi ứng dụng báo worker cũ: hoàn tất, kết nối lại, lịch sử còn nguyên | ☐ |

## 9. Giới hạn đã biết
- Chưa ký số; chưa nghiệm thu trên máy sạch độc lập; chưa có bằng chứng inference end-to-end từ bản cài trên máy nhân viên (xem `HANDOFF.md` mục 3).
- Chất lượng phân loại có giới hạn đã công bố (R06 mục 14); bắt buộc rà soát thủ công.
- Chỉ T4. Không có lựa chọn GPU; thử nghiệm T4/L4 nằm ở nhánh nghiên cứu riêng và không thuộc bản này.
- Một dòng có thể `FAILED` ổn định vì ảnh hỏng hoặc model không trả kết quả hợp lệ (cùng kết quả khi chạy lại).
