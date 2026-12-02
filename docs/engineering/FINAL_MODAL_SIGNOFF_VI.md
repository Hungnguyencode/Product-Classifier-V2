# Bàn giao bản rút gọn kết nối Modal · RC.8

02/12/2026. RC.8 là bản Windows thay thế RC.7, chỉ thay đường kết nối, thiết lập và mở scope. Giữ V2 Baseline, bốn model, pipeline, HTTPS/SSRF guard, SQLite checkpoint, job binding và năm export.

## Cách dùng

**Thêm tài khoản → đăng nhập Modal → kiểm tra workspace → Kết nối**. Nếu thiếu hạ tầng, Owner/Manager dùng một hộp thoại **Thiết lập AI**. Backend xác minh workspace và vai trò bằng SDK 1.6.4, ghi xác nhận trước khi thay đổi, triển khai CPU trước rồi khởi tạo cache nếu thiếu. Có thể thiết lập hạ tầng khi chưa nhập tệp. Khi đó AI thật vẫn khóa cho đến lúc duyệt nguồn.

Khi cần mở phạm vi, nhập CSV/XLSX và **Cập nhật xem trước**. **Quản lý nguồn AI → Bật AI / cập nhật nguồn** dùng hostname thực tế của selection, chỉ lưu những host được đánh dấu. Backend tự ghi ID, thời gian, phạm vi, dấu vân tay người xác nhận và hash input. Hạn tự động bảy ngày. Chọn **Kết nối** để đối chiếu scope trên server. Chỉ Owner/Manager được xác minh mới tạo scope. Giữ các hồ sơ cũ có credential hợp lệ; placeholder RC.5 không đủ quyền AI. Nâng cao giữ trường app, environment và giới hạn lượt.

## Kiểm thử

| Phạm vi | Kết quả |
|---|---|
| `python -X utf8 -m pytest -q tests -ra --tb=short` · đủ chín private fixtures | **327/327 đạt**, 0 lỗi, 0 bỏ qua, 69,36 giây |
| `node --test tests/ui/*.cjs` | **11/11 đạt**, 0 lỗi, 0 bỏ qua |
| Windows và executable | Frozen self-check đạt. Chrome chạy executable thật, kiểm Dark/Light, hai hồ sơ thử RC.5, đăng nhập bị từ chối an toàn khi endpoint không hợp lệ, XLSX chọn sheet/ánh xạ/dòng, Demo, năm link export và phục hồi lịch sử sau restart. Kiểm dialog dùng fixture thay đúng phản hồi kiểm kê workspace, còn validate, upload và yêu cầu scope đi vào backend thật; backend từ chối và không ghi grant. |
| Installer RC.8 | Từ chối thư mục không thuộc app. Registry, shortcut và hash tệp hồ sơ hiện có giữ nguyên. Lifecycle cài/gỡ/cài lại R04 12/12 và R05 6/6 đã đạt trên RC.7 cùng mã NSIS. Chưa lặp cài/gỡ trọn vòng RC.8 vì Windows có cài đặt của PO. |
| Tính toàn vẹn | Đọc và đối chiếu cả hai gói theo manifest. Portable có 1.122 tệp, 21 nguồn worker C05 và `modal_worker.py` khớp baseline. Danh mục không chứa private fixtures, token, snapshot, model hoặc checkpoint. Authenticode của Setup là `NotSigned`. |

Lượt Python đầu lỗi duy nhất do cổng localhost 8595 đang được sử dụng. Ca test hiện tạo xung đột thật trên cổng riêng và vẫn kiểm bắt buộc sang đúng cổng thay thế. Notebook giữ LF theo `.gitattributes`.

## Artifact và Git

Bản Windows x64 `0.4.0.8`, build source sạch `0a364d4cbeb522447121ec1e5ce3968fe63a4651`, nhánh `feature/final-modal-simplification`, base `8783f96c27f50a75cd92d6a0d1b6efb7051c4c94`.

| Artifact | Byte | SHA-256 |
|---|---:|---|
| Setup.exe | 23.343.228 | `f02dc2c6839f3ec62f031c6b5e5e72b7175a4b718a33b37596148dac92ce6b98` |
| Portable.zip | 30.874.445 | `6536cc1d9bbceb971a031c57e7b4823c88d38e997be6a6f2674d540463d4e330` |
| SHA256.json | 770 | `86d4ce1d0a284f826289fa7b77b5ed7ff48421f04b9812edf0c7aa6adfe252a9` |

## Phạm vi còn mở

Chưa xác nhận phiên OAuth live, quyền của hai token thật, deploy, cập nhật Secret, T4 preflight, job thật hay billing trong workspace công ty. Kết quả browser/executable chạy offline và hai hồ sơ giả lập tương thích. Hai hồ sơ thực có tệp credential trên máy, giá trị credential giữ kín. App triển khai kiểu cũ áp dụng hạn ở client; app từ deploy mới cũng kiểm hạn scope ở server. G6/G7 và kiểm máy tiếp nhận là biên bản riêng.

Pilot yêu cầu người duyệt tất cả PER/FIX/FAILED. H03 dùng nhãn tham chiếu AI chưa được người duyệt, không xác lập chất lượng sản xuất. V2 trên H03 đạt recall/F1 conditional có trọng số 65,91%/78,55%; coverage raw 83,00%. Còn thiếu mục tiêu recall, F1 và coverage. Không thay đổi kết luận nghiên cứu.
