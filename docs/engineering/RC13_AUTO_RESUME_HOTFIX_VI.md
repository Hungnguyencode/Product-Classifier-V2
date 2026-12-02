# Bàn giao hotfix tự động tiếp tục RC.14

## Phạm vi và nguyên nhân

RC.14 thay thế RC.13 cho luồng tự động tiếp tục phân loại trên Modal. Commit dùng để build là `6b319b64d74e6f40d20cd5c4c0d9c4842fbeb327`, từ baseline RC.13 `38ea26212cd6a61237787dd6f7a44852c4b07490`. Deployment v5, worker, model, chính sách phân loại, quyền truy cập nguồn, Secret và billing giữ nguyên.

Bộ điều phối RC.13 thoát ngay khi nhận `UNKNOWN`. Trong nhánh `PARTIAL`, một ngoại lệ khi chuẩn bị Resume hoặc khi tạo bản xuất trung gian có thể làm kết thúc vòng lặp. Lựa chọn chạy tự động cũng chưa được lưu qua lần mở lại ứng dụng. Các lượt dừng được báo cáo vẫn có tiến độ đã đối soát và đều thấp hơn giới hạn cũ 250 lượt. Log hiện có chưa ghi chi tiết lỗi RPC để xác định nguyên nhân của từng lần `UNKNOWN` hoặc từng lần dừng ở `PARTIAL`.

RC.14 lưu lựa chọn chạy và yêu cầu tạm dừng riêng trong thư mục phiên, quản lý tiếp tục trên backend và dùng tối đa tám lần chờ backoff liên tiếp (1, 2, 4, 8, 15, 30, 30, 30 giây). Nếu mã lượt đã tăng khi phản hồi gửi bị mất, ứng dụng chỉ đối soát lượt đó. Phiên tự động kết thúc khi hoàn tất hoặc dừng ở checkpoint gần nhất khi người dùng yêu cầu, lỗi dứt điểm, hết lượt thử lại hoặc không có tiến độ mới. Tự động tiếp tục trên Modal dùng miền mã lượt đến 9999. Không thay đổi giới hạn chi phí của nhà cung cấp. Một yêu cầu tạm dừng chờ lượt đã gửi hoặc đang được gửi hoàn tất rồi lưu kết quả. Có thể đóng tab khi ứng dụng Windows tiếp tục chạy.

## Tiếp tục phiên RC.13 đang có

1. Cài RC.14 theo kênh nội bộ được duyệt hoặc giải nén Portable vào thư mục mới. Mở ứng dụng với dữ liệu hiện tại để giữ hồ sơ và lịch sử.
2. Chọn đúng hồ sơ Modal ban đầu, bấm **Kết nối**, rồi mở phiên cũ trong lịch sử. Bản cũ chưa lưu chế độ tự động nên RC.14 chỉ đối soát lượt đang có khi kết nối lại. Không nhập lại CSV hay tạo phiên khác.
3. Chờ lượt đã hoàn thành được nhận về và giao diện hiện `PARTIAL 991/4.409`. Số đã đối soát gồm 46 PER, 681 FIX, 264 FAILED. Nếu mốc này chưa hiện, giữ nguyên tiến độ hiện tại và chờ ứng dụng đối soát.
4. Bấm **Tiếp tục phiên** một lần khi sẵn sàng cấp lượt tiếp theo. Chế độ mặc định là **Tự động chạy đến hết tệp**. Có thể bấm **Tạm dừng an toàn** bất cứ lúc nào trong quá trình xử lý. Nếu đã chọn **Tạm dừng sau mỗi lượt**, dùng **Tiếp tục phiên** khi muốn chạy lượt kế tiếp.

Trước khi sửa, lượt 29 có 962 dòng đã xác minh ở máy local. Lượt 30 ở Modal đã `OUTPUT_READY`, checkpoint SHA-256 `60c59a738f39fbbcd0cf0d960b0ceab9e01ef04e1567bbba9faf6b91e46e1aed`. Đã xác minh receipt, ZIP, chuỗi checkpoint và kết quả 991 dòng, rồi diễn tập tạo lượt 31 bằng transport giả trên bản sao cô lập. Phiên, input, binding và SHA checkpoint khớp. File phiên thực tế giữ nguyên và lượt 31 chưa được đăng ký tại thời điểm kiểm tra. Lượt 31 trên GPU vẫn chờ người vận hành.

## Kiểm thử và gói phát hành nội bộ

| Kiểm tra | Kết quả |
| --- | --- |
| Toàn bộ Python (`python -X utf8 -m pytest -q tests -ra --tb=short`) | 339 đạt, 0 lỗi, 0 bỏ qua |
| Toàn bộ JavaScript (`node --test tests/ui/*.cjs`) | 13 đạt, 0 lỗi, 0 bỏ qua |
| Bộ kiểm thử điều phối | 4.409 dòng tổng hợp qua 37 lượt, có mất phản hồi, UNKNOWN, PARTIAL, chống gửi trùng, restart, tạm dừng và Resume |
| Root CSV qua C05 | 4.409 dòng qua 32 lượt offline, 31 hash checkpoint cha, đủ năm bản xuất, tổng kiểm thử 794 PER / 3.526 FIX / 89 FAILED từ bộ suy luận giả. Không mất hoặc trùng dòng và nhãn của FAILED để trống |
| Portable thực tế | Self-check đạt, Chrome đạt, Demo CSV/XLSX và năm bản xuất đạt, giữ trạng thái tạm dừng và lịch sử qua restart, chặn gửi trùng khi phiên trước còn đang chờ |
| Setup thực tế | Đúng hash và phiên bản, kiểm tra từ chối thư mục không thuộc ứng dụng và từ chối khi có phiên đang mở đều đạt. Cài/gỡ nâng cấp đầy đủ trên tài khoản Windows riêng chưa kiểm thử |
| Modal | Đối soát chỉ đọc lượt 30 và diễn tập Resume trên bản sao đạt. Chưa chạy GPU bằng RC.14 |

Bản x64 0.4.0-rc.14, Windows 0.4.0.14, build từ cây nguồn sạch, chưa ký số. Artifact ở `runtime/r04-dist/0.4.0-rc.14/`.

| Tệp | Byte | SHA-256 |
| --- | ---: | --- |
| ProductClassifierV2-0.4.0-rc.14-x64-Setup.exe | 23.359.402 | `6fe0e802e07ec219aac5ad87c215ef3339005d2d49f0bd91d955a0b05198a437` |
| ProductClassifierV2-0.4.0-rc.14-x64-Portable.zip | 30.891.347 | `5b08199e3053e24b6ff8ab536f518b51fb6a01def4db2aaabb8ff857ef9f21d8` |
| SHA256.json | | `db755aaf3f9a207d8aea98b01fa399f1b13b53c98b770edd0dbb957574f27db7` |
